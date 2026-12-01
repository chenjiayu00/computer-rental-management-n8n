from rental_core import audit, choice, flag, integer, keyword_clause, lookup, money, paginate, require_state, text
from rental_db import Problem, today
from rental_orders import add_bill, allocations, lock_assets, settlement_summary


def request_return(cursor, user, order_id, data):
    order = lookup(cursor, "orders", order_id, "订单", lock=True)
    require_state(order, {"renting"}, "只有在租订单可以申请退租")
    reason = text(data, "note", "退租原因", required=True)
    cursor.execute("INSERT INTO return_cases (order_id,request_note) VALUES (%s,%s)", (order_id, reason))
    cursor.execute("UPDATE orders SET status='returning' WHERE id=%s", (order_id,))
    audit(cursor, user, "申请整单退租", "returns", order_id, reason)


def lock_return(cursor, order_id, status):
    order = lookup(cursor, "orders", order_id, "订单", lock=True)
    require_state(order, {"returning"}, "该订单当前没有可处理的退租流程")
    cursor.execute("SELECT * FROM return_cases WHERE order_id=%s FOR UPDATE", (order_id,))
    case = cursor.fetchone()
    if not case or case["status"] != status:
        raise Problem("退租进度已变化，请刷新后查看", 409)
    return case


def receive_return(cursor, user, order_id, data):
    case = lock_return(cursor, order_id, "requested")
    note = text(data, "note", "归还交接说明", required=True)
    rented = allocations(cursor, order_id, status="rented")
    if not rented:
        raise Problem("订单没有待归还设备", 409)
    assets = lock_assets(cursor, {row["asset_id"] for row in rented})
    cursor.execute("SELECT id FROM tickets WHERE order_id=%s AND mode='shop' AND open_asset_id IS NOT NULL LIMIT 1", (order_id,))
    if cursor.fetchone():
        raise Problem("该订单有未关闭的送修工单，请先完成交接确认", 409)
    if any(asset["status"] not in {"rented", "repair"} for asset in assets.values()):
        raise Problem("有设备不在可归还状态，请核对资产", 409)
    cursor.executemany("UPDATE assets SET status='inspection',needs_wipe=TRUE WHERE id=%s", [(asset_id,) for asset_id in assets])
    cursor.executemany("UPDATE allocations SET status='received' WHERE id=%s", [(row["id"],) for row in rented])
    cursor.execute("UPDATE return_cases SET status='received',received_at=CURRENT_TIMESTAMP,received_note=%s WHERE id=%s", (note, case["id"]))
    audit(cursor, user, "登记整单归还", "returns", order_id, note)


def complete_inspection(cursor, user, order_id, data):
    case = lock_return(cursor, order_id, "received")
    received = {row["id"]: row for row in allocations(cursor, order_id, status="received")}
    raw = data.get("items")
    if not received or not isinstance(raw, list) or len(raw) != len(received) or not all(isinstance(item, dict) for item in raw):
        raise Problem("请完成整单设备的逐台验收")
    results = {integer(item.get("allocation_id"), "设备交付记录"): item for item in raw}
    if results.keys() != received.keys():
        raise Problem("验收设备清单与订单归还记录不符")
    assets = lock_assets(cursor, {row["asset_id"] for row in received.values()})
    if any(asset["status"] != "inspection" for asset in assets.values()):
        raise Problem("部分设备已离开待验收状态，请刷新", 409)
    for allocation_id, item in results.items():
        appearance = choice(item.get("appearance"), {"good", "damaged"}, "外观结果")
        hardware = choice(item.get("hardware"), {"good", "fault"}, "硬件结果")
        accessories = choice(item.get("accessories"), {"complete", "missing"}, "配件结果")
        wiped = flag(item.get("wiped"), "数据清理结果")
        outcome = choice(item.get("outcome"), {"available", "repair", "scrap_review"}, "设备处理结果")
        fee = money(item.get("fee", 0), "赔偿费用")
        note = text(item, "note", "验收备注")
        if outcome == "available" and (not wiped or appearance != "good" or hardware != "good" or accessories != "complete"):
            raise Problem(f"{received[allocation_id]['asset_code']} 须通过验收并完成数据清理才能重新出租", 409)
        cursor.execute("""
            INSERT INTO inspections (return_id,allocation_id,appearance,hardware,accessories,wiped,outcome,fee,note)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """, (case["id"], allocation_id, appearance, hardware, accessories, wiped, outcome, fee, note))
        cursor.execute("UPDATE allocations SET status='returned' WHERE id=%s", (allocation_id,))
        cursor.execute("UPDATE assets SET status=%s,needs_wipe=%s WHERE id=%s", (outcome, not wiped, received[allocation_id]["asset_id"]))
    cursor.execute("UPDATE return_cases SET status='inspected',inspected_at=CURRENT_TIMESTAMP WHERE id=%s", (case["id"],))
    audit(cursor, user, "完成归还验收", "returns", order_id, f"已验收 {len(received)} 台")


def settle(cursor, user, order_id, data):
    case = lock_return(cursor, order_id, "inspected")
    other_fee = money(data.get("other_fee", 0), "其他费用")
    note = text(data, "note", "结算说明", required=bool(other_fee))
    cursor.execute("SELECT id FROM tickets WHERE order_id=%s AND open_asset_id IS NOT NULL LIMIT 1", (order_id,))
    if cursor.fetchone():
        raise Problem("该订单仍有未关闭工单，请先确认处理结果与费用", 409)
    cursor.execute("SELECT * FROM bills WHERE order_id=%s ORDER BY id FOR UPDATE", (order_id,))
    bills = cursor.fetchall()
    amounts = settlement_summary(cursor, order_id, case["id"], bills, other_fee)
    for label, amount in amounts.items():
        amounts[label] = money(amount, "结算金额")
    cursor.execute("UPDATE bills SET closed=TRUE WHERE order_id=%s AND kind IN ('rent','deposit')", (order_id,))
    add_bill(cursor, order_id, "refund", amounts["refund_due"], today(), "退租结算应退押金")
    add_bill(cursor, order_id, "extra", amounts["extra_due"], today(), "退租结算额外应收")
    cursor.execute("""
        UPDATE return_cases SET status='settled',settled_at=CURRENT_TIMESTAMP,settle_note=%s,
            rent_due=%s,inspection_fee=%s,repair_fee=%s,other_fee=%s,deposit_received=%s,refund_due=%s,extra_due=%s
        WHERE id=%s
        """, (note, amounts["rent_due"], amounts["inspection_fee"], amounts["repair_fee"], other_fee,
              amounts["deposit_received"], amounts["refund_due"], amounts["extra_due"], case["id"]))
    cursor.execute("UPDATE orders SET status='completed',completed_at=CURRENT_TIMESTAMP WHERE id=%s", (order_id,))
    audit(cursor, user, "完成退租结算", "returns", order_id, f"应退 {amounts['refund_due']} 元，额外应收 {amounts['extra_due']} 元")
    return amounts


def finance(cursor, keyword, status, page):
    clauses, values = [], []
    keyword_clause(("c.name", "b.note", "CAST(b.order_id AS CHAR)", "CONCAT('R-',LPAD(o.id,6,'0'))"), keyword, clauses, values)
    predicates = {"outstanding": "b.paid<b.amount AND NOT b.closed", "paid": "b.paid=b.amount", "closed": "b.closed"}
    if status in predicates:
        clauses.append(predicates[status])
    elif status != "all":
        clauses.append("b.kind=%s")
        values.append(choice(status, {"rent", "deposit", "extra", "refund"}, "账单类型"))
    return paginate(cursor, "b.*,c.name AS customer", "bills b JOIN orders o ON o.id=b.order_id JOIN customers c ON c.id=o.customer_id",
                    "b.id DESC", clauses, values, page)


def bill_detail(cursor, bill_id):
    bill = lookup(cursor, "bills", bill_id, "账单")
    cursor.execute("""
        SELECT p.*,u.display_name AS operator FROM payments p JOIN users u ON u.id=p.user_id
        WHERE p.bill_id=%s ORDER BY p.id DESC
        """, (bill_id,))
    bill["payments"] = cursor.fetchall()
    return bill


def record_payment(cursor, user, bill_id, data):
    original = lookup(cursor, "bills", bill_id, "账单")
    lookup(cursor, "orders", original["order_id"], "订单", lock=True)
    bill = lookup(cursor, "bills", bill_id, "账单", lock=True)
    if bill["closed"] or bill["paid"] >= bill["amount"]:
        raise Problem("该账单已结清或关闭", 409)
    amount = money(data.get("amount"), "登记金额", positive=True)
    if amount > bill["amount"] - bill["paid"]:
        raise Problem("登记金额不能超过账单余额", 409)
    method = choice(data.get("method"), {"bank", "cash", "offline"}, "款项方式")
    note = text(data, "note", "款项备注")
    cursor.execute("INSERT INTO payments (bill_id,user_id,amount,method,note) VALUES (%s,%s,%s,%s,%s)",
                   (bill_id, user["id"], amount, method, note))
    cursor.execute("UPDATE bills SET paid=paid+%s WHERE id=%s", (amount, bill_id))
    audit(cursor, user, "登记退款" if bill["kind"] == "refund" else "登记收款", "finance", bill_id, f"{amount} 元")
