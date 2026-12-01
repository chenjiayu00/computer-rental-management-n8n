from rental_core import TICKET_STATUSES, audit, choice, flag, integer, keyword_clause, lookup, money, paginate, require_state, text
from rental_db import Problem
from rental_employees import assigned_employee


TICKET_TABLE = """
    tickets t JOIN assets a ON a.id=t.asset_id JOIN asset_models m ON m.id=a.model_id
    LEFT JOIN customers c ON c.id=t.customer_id LEFT JOIN employees e ON e.id=t.employee_id
"""
TICKET_FIELDS = "t.*,a.asset_code,a.sn,a.status AS asset_status,a.needs_wipe,m.name AS model,c.name AS customer,e.employee_no"


def tickets(cursor, keyword, status, page):
    clauses, values = [], []
    keyword_clause(("a.asset_code", "a.sn", "c.name", "t.description", "t.technician", "e.employee_no", "e.name", "CONCAT('W-',LPAD(t.id,6,'0'))"), keyword, clauses, values)
    if status != "all":
        clauses.append("t.status=%s")
        values.append(choice(status, TICKET_STATUSES, "工单状态"))
    return paginate(cursor, TICKET_FIELDS, TICKET_TABLE, "t.id DESC", clauses, values, page)


def ticket_detail(cursor, ticket_id):
    cursor.execute(f"SELECT {TICKET_FIELDS} FROM {TICKET_TABLE} WHERE t.id=%s", (ticket_id,))
    ticket = cursor.fetchone()
    if ticket is None:
        raise Problem("维修工单不存在，请刷新后重试", 404)
    cursor.execute("""
        SELECT id,description,diagnosis,solution,result,status,cost,created_at FROM tickets
        WHERE asset_id=%s AND id<>%s ORDER BY id DESC LIMIT 30
        """, (ticket["asset_id"], ticket_id))
    ticket["history"] = cursor.fetchall()
    cursor.execute("""
        SELECT a.action,a.detail,a.created_at,u.display_name FROM audit_logs a JOIN users u ON u.id=a.user_id
        WHERE a.subject='tickets' AND a.record_id=%s ORDER BY a.id DESC LIMIT 50
        """, (ticket_id,))
    ticket["events"] = cursor.fetchall()
    return ticket


def ticket_create(cursor, user, data):
    asset_id = integer(data.get("asset_id"), "报修设备")
    mode = choice(data.get("mode"), {"remote", "shop"}, "售后方式")
    description = text(data, "description", "故障描述", 1000, required=True)
    cursor.execute("""
        SELECT o.id AS order_id,o.customer_id FROM allocations al JOIN order_items i ON i.id=al.item_id
        JOIN orders o ON o.id=i.order_id WHERE al.active_asset_id=%s AND al.status='rented'
        """, (asset_id,))
    binding = cursor.fetchone()
    if binding:
        order = lookup(cursor, "orders", binding["order_id"], "订单", lock=True)
        require_state(order, {"renting", "returning"}, "订单已归还，请从库存设备重新登记工单")
    asset = lookup(cursor, "assets", asset_id, "设备资产", lock=True)
    require_state(asset, {"available", "rented", "repair"}, "该设备当前无法登记售后，请核对库内或在租状态")
    cursor.execute("SELECT id FROM tickets WHERE open_asset_id=%s", (asset_id,))
    if cursor.fetchone():
        raise Problem("该设备已有在办工单", 409)
    if (binding and asset["status"] == "available") or (not binding and asset["status"] == "rented"):
        raise Problem("设备的租赁关联已变化，请重新选择", 409)
    order_id = binding["order_id"] if binding else None
    customer_id = binding["customer_id"] if binding else None
    cursor.execute("""
        INSERT INTO tickets (asset_id,order_id,customer_id,mode,description,previous_asset_status)
        VALUES (%s,%s,%s,%s,%s,%s)
        """, (asset_id, order_id, customer_id, mode, description, asset["status"] if mode == "shop" else None))
    ticket_id = cursor.lastrowid
    if mode == "shop":
        cursor.execute("UPDATE assets SET status='repair' WHERE id=%s", (asset_id,))
    audit(cursor, user, "登记报修", "tickets", ticket_id, asset["asset_code"])
    return ticket_id


def accept_ticket(cursor, user, ticket_id, data):
    record = lookup(cursor, "tickets", ticket_id, "工单", lock=True)
    require_state(record, {"pending"}, "该工单已受理")
    employee = assigned_employee(cursor, data.get("employee_id"), "技术人员", required=True)
    cursor.execute("UPDATE tickets SET status='assigned',technician=%s,employee_id=%s WHERE id=%s",
                   (employee["name"], employee["id"], ticket_id))
    audit(cursor, user, "受理并分配工单", "tickets", ticket_id, f"{employee['employee_no']} {employee['name']}")


def start_ticket(cursor, user, ticket_id, data):
    record = lookup(cursor, "tickets", ticket_id, "工单", lock=True)
    require_state(record, {"assigned"}, "请先受理并分配工单")
    cursor.execute("UPDATE tickets SET status='working' WHERE id=%s", (ticket_id,))
    audit(cursor, user, "开始处理工单", "tickets", ticket_id)


def lock_ticket(cursor, ticket_id):
    original = lookup(cursor, "tickets", ticket_id, "工单")
    if original["order_id"]:
        lookup(cursor, "orders", original["order_id"], "订单", lock=True)
    asset = lookup(cursor, "assets", original["asset_id"], "设备资产", lock=True)
    return lookup(cursor, "tickets", ticket_id, "工单", lock=True), asset


def report_ticket(cursor, user, ticket_id, data):
    ticket, asset = lock_ticket(cursor, ticket_id)
    require_state(ticket, {"working"}, "工单不在处理中，请刷新后操作")
    diagnosis = text(data, "diagnosis", "故障诊断", 1000, required=True)
    solution = text(data, "solution", "处理方式", 1000, required=True)
    parts = text(data, "parts", "配件")
    result = text(data, "result", "处理结果", 1000, required=True)
    cost = money(data.get("cost", 0), "维修费用")
    billable = flag(data.get("billable", False), "维修费用归属")
    outcome = choice(data.get("outcome"), {"fixed", "irreparable"}, "维修结论")
    wiped = flag(data.get("wiped", False), "数据清理结果")
    if billable and not ticket["order_id"]:
        raise Problem("计入退租费用须关联一笔租赁订单")
    if ticket["mode"] == "shop" and outcome == "fixed" and asset["needs_wipe"] and not wiped:
        raise Problem("请先完成数据清理，再确认设备修复", 409)
    cursor.execute("""
        UPDATE tickets SET status='confirm',diagnosis=%s,solution=%s,parts=%s,result=%s,cost=%s,billable=%s,outcome=%s,wiped=%s WHERE id=%s
        """, (diagnosis, solution, parts, result, cost, billable, outcome, wiped, ticket_id))
    audit(cursor, user, "提交处理结果", "tickets", ticket_id, result)


def close_ticket(cursor, user, ticket_id, data):
    ticket, asset = lock_ticket(cursor, ticket_id)
    require_state(ticket, {"confirm"}, "请先填写处理结果再确认工单")
    feedback = text(data, "note", "确认意见", required=True)
    if ticket["mode"] == "shop" and asset["status"] == "repair":
        cursor.execute("SELECT id FROM allocations WHERE active_asset_id=%s", (asset["id"],))
        still_rented = cursor.fetchone() is not None
        if ticket["outcome"] == "fixed":
            status = "rented" if still_rented else "available"
        else:
            status = "repair" if still_rented else "scrap_review"
        cursor.execute("UPDATE assets SET status=%s,needs_wipe=%s WHERE id=%s", (status, asset["needs_wipe"] and not ticket["wiped"], asset["id"]))
    cursor.execute("UPDATE tickets SET status='completed',feedback=%s,closed_at=CURRENT_TIMESTAMP WHERE id=%s", (feedback, ticket_id))
    audit(cursor, user, "确认并关闭工单", "tickets", ticket_id, feedback)


def cancel_ticket(cursor, user, ticket_id, data):
    ticket, asset = lock_ticket(cursor, ticket_id)
    require_state(ticket, {"pending", "assigned", "working", "confirm"}, "该工单已经关闭")
    reason = text(data, "note", "取消原因", required=True)
    if ticket["mode"] == "shop" and asset["status"] == "repair":
        cursor.execute("UPDATE assets SET status=%s WHERE id=%s", (ticket["previous_asset_status"], asset["id"]))
    cursor.execute("UPDATE tickets SET status='cancelled',feedback=%s,closed_at=CURRENT_TIMESTAMP WHERE id=%s", (reason, ticket_id))
    audit(cursor, user, "取消维修工单", "tickets", ticket_id, reason)
