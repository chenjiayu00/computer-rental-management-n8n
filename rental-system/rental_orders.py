from calendar import monthrange
from collections import Counter
from datetime import date, timedelta

from rental_core import ORDER_STATUSES, ZERO, audit, day, integer, keyword_clause, lookup, money, paginate, require_state, text
from rental_db import Problem, today
from rental_employees import assigned_employee


RENEWAL_WINDOW_DAYS = 7
ORDER_TABLE = """
    orders o JOIN customers c ON c.id=o.customer_id LEFT JOIN return_cases r ON r.order_id=o.id
    LEFT JOIN employees e ON e.id=o.employee_id
"""
ORDER_FIELDS = """
    o.*,c.name AS customer,c.contact,c.phone,r.status AS return_status,
    e.employee_no,e.name AS employee_name,
    (SELECT COALESCE(SUM(quantity),0) FROM order_items WHERE order_id=o.id) AS quantity,
    (SELECT COALESCE(SUM(rent),0) FROM renewals WHERE order_id=o.id) AS renewed_rent
"""


def add_months(start, months):
    year, offset = divmod(start.year * 12 + start.month - 1 + months, 12)
    month = offset + 1
    if year > 9999:
        raise Problem("租期超过可登记的日期范围")
    return date(year, month, min(start.day, monthrange(year, month)[1]))


def orders(cursor, mode, keyword, status, page):
    clauses, values = [], []
    keyword_clause(("c.name", "c.contact", "CAST(o.id AS CHAR)", "CONCAT('R-',LPAD(o.id,6,'0'))", "e.employee_no", "e.name"), keyword, clauses, values)
    if mode == "delivery":
        clauses.append("(o.status='delivery' OR o.signed_at IS NOT NULL)")
    elif mode == "returns":
        clauses.append("(o.status='renting' OR r.id IS NOT NULL)")
    if status in {"due", "overdue"} and mode == "returns":
        clauses.append("o.status='renting'")
        current = today()
        if status == "due":
            clauses.append("o.due_on BETWEEN %s AND %s")
            values.extend((current, current + timedelta(days=RENEWAL_WINDOW_DAYS)))
        else:
            clauses.append("o.due_on<%s")
            values.append(current)
    elif status != "all":
        if status not in ORDER_STATUSES:
            raise Problem("请选择有效的订单状态")
        clauses.append("o.status=%s")
        values.append(status)
    return paginate(cursor, ORDER_FIELDS, ORDER_TABLE, "o.id DESC", clauses, values, page)


def renewal_reminder_candidates(cursor, as_of):
    cursor.execute("""
        SELECT o.id, o.status, o.due_on, e.name AS employee_name
        FROM orders o
        LEFT JOIN employees e ON e.id=o.employee_id
        WHERE o.status='renting' AND o.due_on<=%s
        ORDER BY o.due_on, o.id
    """, (as_of + timedelta(days=RENEWAL_WINDOW_DAYS),))
    return [
        {"order_no": f"R-{row['id']:06d}", "status": row["status"],
         "due_on": row["due_on"], "employee_name": row["employee_name"]}
        for row in cursor.fetchall()
    ]


def pending_review_orders(cursor, after_id):
    cursor.execute("""
        SELECT o.id, o.created_at,
               (SELECT COALESCE(SUM(i.quantity),0) FROM order_items i WHERE i.order_id=o.id) AS quantity
        FROM orders o
        WHERE o.id>%s AND o.status='review'
        ORDER BY o.id
    """, (after_id,))
    return [
        {"order_no": f"R-{row['id']:06d}", "submitted_at": row["created_at"],
         "quantity": int(row["quantity"])}
        for row in cursor.fetchall()
    ]


def order_items(cursor, order_id):
    cursor.execute("SELECT * FROM order_items WHERE order_id=%s ORDER BY id", (order_id,))
    return cursor.fetchall()


def allocations(cursor, order_id, *, status=None):
    condition = " AND a.status=%s" if status else " AND a.status<>'released'"
    cursor.execute(f"""
        SELECT a.*,i.model_name,i.model_id,d.asset_code,d.sn,d.status AS asset_status
        FROM allocations a JOIN order_items i ON i.id=a.item_id JOIN assets d ON d.id=a.asset_id
        WHERE i.order_id=%s{condition} ORDER BY d.id
        """, (order_id, status) if status else (order_id,))
    return cursor.fetchall()


def order_detail(cursor, order_id):
    cursor.execute(f"SELECT {ORDER_FIELDS} FROM {ORDER_TABLE} WHERE o.id=%s", (order_id,))
    order = cursor.fetchone()
    if order is None:
        raise Problem("订单不存在，请刷新后重试", 404)
    order["items"] = order_items(cursor, order_id)
    order["allocations"] = allocations(cursor, order_id)
    cursor.execute("SELECT * FROM renewals WHERE order_id=%s ORDER BY id", (order_id,))
    order["renewals"] = cursor.fetchall()
    cursor.execute("SELECT * FROM bills WHERE order_id=%s ORDER BY id", (order_id,))
    order["bills"] = cursor.fetchall()
    cursor.execute("SELECT * FROM return_cases WHERE order_id=%s", (order_id,))
    order["return_case"] = case = cursor.fetchone()
    if case:
        cursor.execute("""
            SELECT v.*, d.asset_code,d.sn FROM inspections v
            JOIN allocations a ON a.id=v.allocation_id JOIN assets d ON d.id=a.asset_id
            WHERE v.return_id=%s ORDER BY d.id
            """, (case["id"],))
        case["inspections"] = cursor.fetchall()
        if case["status"] == "inspected":
            case["estimate"] = settlement_summary(cursor, order_id, case["id"], order["bills"])
    cursor.execute("""
        SELECT l.action,l.detail,l.created_at,u.display_name FROM audit_logs l JOIN users u ON u.id=l.user_id
        WHERE l.record_id=%s AND l.subject IN ('orders','delivery','returns') ORDER BY l.id DESC LIMIT 50
        """, (order_id,))
    order["events"] = cursor.fetchall()
    return order


def order_create(cursor, user, data):
    customer_id = integer(data.get("customer_id"), "客户")
    customer = lookup(cursor, "customers", customer_id, "客户", lock=True)
    if not customer["active"]:
        raise Problem("该客户已停用，请选择在用客户", 409)
    months = integer(data.get("months"), "租期月数", 1, 120)
    start = day(data.get("planned_start"), "计划交付日")
    note = text(data, "note", "备注")
    raw_lines = data.get("items")
    if not isinstance(raw_lines, list) or not 1 <= len(raw_lines) <= 30 or not all(isinstance(line, dict) for line in raw_lines):
        raise Problem("请添加至少一条设备型号明细")
    lines = {integer(line.get("model_id"), "设备型号"): line for line in raw_lines}
    if len(lines) != len(raw_lines):
        raise Problem("同一型号请合并数量")
    monthly, deposit_total, values = ZERO, ZERO, []
    for model_id, line in sorted(lines.items()):
        model = lookup(cursor, "asset_models", model_id, "设备型号", lock=True)
        if not model["active"]:
            raise Problem("订单含有已停用的设备型号", 409)
        count = integer(line.get("quantity"), "租赁数量", 1, 65535)
        rent = money(line.get("monthly_rent", model["monthly_rent"]), "单台月租金", positive=True)
        deposit = money(line.get("deposit", model["deposit"]), "单台押金")
        monthly += rent * count
        deposit_total += deposit * count
        values.append((model_id, f"{model['brand']} {model['name']}", count, rent, deposit))
    total = money(monthly * months, "合同租金", positive=True)
    deposit_total = money(deposit_total, "押金总额")
    employee = assigned_employee(cursor, data.get("employee_id"), "经办员工")
    cursor.execute("""
        INSERT INTO orders (customer_id,months,planned_start,monthly_rent,contract_rent,deposit,note,employee_id)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
        """, (customer_id, months, start, monthly, total, deposit_total, note, employee["id"] if employee else None))
    order_id = cursor.lastrowid
    cursor.executemany("""
        INSERT INTO order_items (order_id,model_id,model_name,quantity,monthly_rent,deposit) VALUES (%s,%s,%s,%s,%s,%s)
        """, [(order_id, *line) for line in values])
    audit(cursor, user, "新建租赁订单", "orders", order_id, customer["name"])
    return order_id


def order_approve(cursor, user, order_id, data):
    order = lookup(cursor, "orders", order_id, "订单", lock=True)
    require_state(order, {"review"}, "该订单已处理，请刷新")
    note = text(data, "note", "审核说明")
    cursor.execute("UPDATE orders SET status='delivery',approved_at=CURRENT_TIMESTAMP,review_note=%s WHERE id=%s", (note, order_id))
    audit(cursor, user, "审核通过", "orders", order_id, note)


def lock_assets(cursor, asset_ids):
    if not asset_ids:
        return {}
    sequence = sorted(asset_ids)
    placeholders = ",".join(["%s"] * len(sequence))
    cursor.execute(f"SELECT * FROM assets WHERE id IN ({placeholders}) ORDER BY id FOR UPDATE", tuple(sequence))
    assets = {row["id"]: row for row in cursor.fetchall()}
    if len(assets) != len(sequence):
        raise Problem("存在无效的设备资产，请刷新设备清单", 409)
    return assets


def order_cancel(cursor, user, order_id, data):
    order = lookup(cursor, "orders", order_id, "订单", lock=True)
    require_state(order, {"review", "delivery"}, "该订单已交付或已处理")
    if order["shipped_at"]:
        raise Problem("设备已出库，请完成签收及退租流程", 409)
    reason = text(data, "note", "取消原因", required=True)
    reserved = allocations(cursor, order_id, status="reserved")
    lock_assets(cursor, {row["asset_id"] for row in reserved})
    for row in reserved:
        cursor.execute("UPDATE allocations SET status='released' WHERE id=%s", (row["id"],))
        cursor.execute("UPDATE assets SET status='available' WHERE id=%s", (row["asset_id"],))
    cursor.execute("UPDATE orders SET status='cancelled',cancel_note=%s WHERE id=%s", (reason, order_id))
    audit(cursor, user, "取消订单", "orders", order_id, reason)


def allocate(cursor, user, order_id, data):
    order = lookup(cursor, "orders", order_id, "订单", lock=True)
    require_state(order, {"delivery"}, "当前订单无法分配设备")
    if order["shipped_at"]:
        raise Problem("设备已出库，分配已锁定", 409)
    items = {line["model_id"]: line for line in order_items(cursor, order_id)}
    raw_ids = data.get("asset_ids")
    if not isinstance(raw_ids, list) or len(raw_ids) != sum(line["quantity"] for line in items.values()):
        raise Problem("请按订单明细选齐整单设备，库存不足时可先补充设备", 409)
    selected = {integer(value, "设备编号") for value in raw_ids}
    if len(selected) != len(raw_ids):
        raise Problem("同一设备只能分配一次", 409)
    previous = {row["asset_id"]: row["id"] for row in allocations(cursor, order_id, status="reserved")}
    assets = lock_assets(cursor, set(previous) | selected)
    counts = Counter(assets[asset_id]["model_id"] for asset_id in selected)
    if counts != {model_id: item["quantity"] for model_id, item in items.items()}:
        raise Problem("所选设备的型号和数量须匹配订单明细", 409)
    for asset_id in selected:
        asset = assets[asset_id]
        expected = "reserved" if asset_id in previous else "available"
        if asset["status"] != expected or asset["needs_wipe"]:
            raise Problem(f"设备 {asset['asset_code']} 当前不可租，请重新选择", 409)
    for asset_id in sorted(set(previous) - selected):
        cursor.execute("UPDATE allocations SET status='released' WHERE id=%s", (previous[asset_id],))
        cursor.execute("UPDATE assets SET status='available' WHERE id=%s", (asset_id,))
    for asset_id in sorted(selected - set(previous)):
        cursor.execute("INSERT INTO allocations (item_id,asset_id) VALUES (%s,%s)", (items[assets[asset_id]["model_id"]]["id"], asset_id))
        cursor.execute("UPDATE assets SET status='reserved' WHERE id=%s", (asset_id,))
    audit(cursor, user, "分配整单设备", "delivery", order_id, f"已预留 {len(selected)} 台")


def ship(cursor, user, order_id, data):
    order = lookup(cursor, "orders", order_id, "订单", lock=True)
    require_state(order, {"delivery"}, "当前订单无法出库")
    if order["shipped_at"]:
        raise Problem("该订单已出库", 409)
    note = text(data, "note", "交付说明", required=True)
    reserved = allocations(cursor, order_id, status="reserved")
    if not reserved or len(reserved) != sum(line["quantity"] for line in order_items(cursor, order_id)):
        raise Problem("请先分配整单设备", 409)
    assets = lock_assets(cursor, {row["asset_id"] for row in reserved})
    if any(asset["status"] != "reserved" for asset in assets.values()):
        raise Problem("设备预留状态已变化，请检查分配", 409)
    cursor.executemany("UPDATE allocations SET status='shipped' WHERE id=%s", [(row["id"],) for row in reserved])
    cursor.execute("UPDATE orders SET shipped_at=CURRENT_TIMESTAMP,shipping_note=%s WHERE id=%s", (note, order_id))
    audit(cursor, user, "登记整单出库", "delivery", order_id, note)


def add_bill(cursor, order_id, kind, amount, due_on, note):
    if amount:
        cursor.execute("INSERT INTO bills (order_id,kind,amount,due_on,note) VALUES (%s,%s,%s,%s,%s)",
                       (order_id, kind, amount, due_on, note))


def sign_delivery(cursor, user, order_id, data):
    order = lookup(cursor, "orders", order_id, "订单", lock=True)
    require_state(order, {"delivery"}, "该订单已完成交付或不可签收")
    if not order["shipped_at"]:
        raise Problem("请先登记出库交付", 409)
    name = text(data, "receiver", "签收人", 60, required=True)
    note = text(data, "note", "签收说明")
    shipped = allocations(cursor, order_id, status="shipped")
    assets = lock_assets(cursor, {row["asset_id"] for row in shipped})
    if len(shipped) != sum(line["quantity"] for line in order_items(cursor, order_id)) or any(asset["status"] != "reserved" for asset in assets.values()):
        raise Problem("整单设备状态不符，无法签收", 409)
    start = today()
    due = add_months(start, order["months"])
    cursor.executemany("UPDATE allocations SET status='rented' WHERE id=%s", [(row["id"],) for row in shipped])
    cursor.executemany("UPDATE assets SET status='rented' WHERE id=%s", [(asset_id,) for asset_id in assets])
    cursor.execute("""
        UPDATE orders SET status='renting',start_on=%s,due_on=%s,signed_at=CURRENT_TIMESTAMP,receiver=%s,signature_note=%s WHERE id=%s
        """, (start, due, name, note, order_id))
    add_bill(cursor, order_id, "rent", order["contract_rent"], start, "首期合同租金")
    add_bill(cursor, order_id, "deposit", order["deposit"], start, "合同押金")
    audit(cursor, user, "客户签收生效", "delivery", order_id, name)


def renew(cursor, user, order_id, data):
    order = lookup(cursor, "orders", order_id, "订单", lock=True)
    require_state(order, {"renting"}, "只有在租订单可以续租")
    months = integer(data.get("months"), "续租月数", 1, 120)
    note = text(data, "note", "续租备注")
    previous_due = order["due_on"]
    new_due = add_months(previous_due, months)
    amount = money(order["monthly_rent"] * months, "续租租金", positive=True)
    cursor.execute("INSERT INTO renewals (order_id,months,previous_due,new_due,rent,note) VALUES (%s,%s,%s,%s,%s,%s)",
                   (order_id, months, previous_due, new_due, amount, note))
    cursor.execute("UPDATE orders SET due_on=%s WHERE id=%s", (new_due, order_id))
    add_bill(cursor, order_id, "rent", amount, previous_due, f"续租 {months} 个月")
    audit(cursor, user, "办理续租", "returns", order_id, f"续租 {months} 个月，有效至 {new_due}")


def settlement_summary(cursor, order_id, return_id, bills, other_fee=ZERO):
    unpaid = sum((row["amount"] - row["paid"] for row in bills if row["kind"] == "rent" and not row["closed"]), ZERO)
    deposit = sum((row["paid"] for row in bills if row["kind"] == "deposit"), ZERO)
    cursor.execute("SELECT COALESCE(SUM(fee),0) AS fee FROM inspections WHERE return_id=%s", (return_id,))
    inspection_fee = cursor.fetchone()["fee"]
    cursor.execute("SELECT COALESCE(SUM(cost),0) AS fee FROM tickets WHERE order_id=%s AND status='completed' AND billable", (order_id,))
    repair_fee = cursor.fetchone()["fee"]
    due = unpaid + inspection_fee + repair_fee + other_fee
    return {"rent_due": unpaid, "inspection_fee": inspection_fee, "repair_fee": repair_fee, "other_fee": other_fee,
            "deposit_received": deposit, "refund_due": max(deposit - due, ZERO), "extra_due": max(due - deposit, ZERO)}
