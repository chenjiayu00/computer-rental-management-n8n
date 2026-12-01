from datetime import timedelta

from werkzeug.security import generate_password_hash

from rental_core import audit, choice, flag, keyword_clause, lookup, paginate, text
from rental_db import Problem, today
from security import READ, ROLE_NAMES, WRITE


def dashboard(cursor, show_money, days=7):
    current = today()
    first = current - timedelta(days=days - 1)
    horizon = current + timedelta(days=7)
    cursor.execute("""
        SELECT COUNT(*) AS assets_total,COUNT(CASE WHEN status='available' THEN 1 END) AS available,
               (SELECT COUNT(*) FROM allocations WHERE status='rented') AS rented,
               COUNT(CASE WHEN status<>'scrapped' THEN 1 END) AS in_inventory
        FROM assets
        """)
    assets = cursor.fetchone()
    cursor.execute("""
        SELECT COUNT(*) AS order_count, COUNT(CASE WHEN status='review' THEN 1 END) AS review,
               COUNT(CASE WHEN status='delivery' THEN 1 END) AS delivery,
               COUNT(CASE WHEN status='returning' THEN 1 END) AS returning,
               COUNT(CASE WHEN status='renting' AND due_on BETWEEN %s AND %s THEN 1 END) AS due,
               COUNT(CASE WHEN status='renting' AND due_on<%s THEN 1 END) AS overdue
        FROM orders
        """, (current, horizon, current))
    orders = cursor.fetchone()
    cursor.execute("SELECT COUNT(*) AS count FROM tickets WHERE status IN ('pending','assigned','working','confirm')")
    open_tickets = cursor.fetchone()["count"]
    cursor.execute("SELECT DATE(created_at) AS day, COUNT(*) AS count FROM orders WHERE created_at>=%s AND created_at<%s GROUP BY DATE(created_at)",
                   (first, current + timedelta(days=1)))
    order_trend = {row["day"]: row["count"] for row in cursor.fetchall()}
    rent = deposit = outstanding = refund = None
    cash_trend = {}
    if show_money:
        cursor.execute("""
            SELECT COALESCE(SUM(CASE WHEN kind='rent' THEN paid END),0) AS rent,
                   COALESCE(SUM(CASE WHEN kind='deposit' THEN paid END),0) AS deposit,
                   COALESCE(SUM(CASE WHEN NOT closed AND kind<>'refund' THEN amount-paid END),0) AS outstanding,
                   COALESCE(SUM(CASE WHEN NOT closed AND kind='refund' THEN amount-paid END),0) AS refund
            FROM bills
            """)
        totals = cursor.fetchone()
        rent, deposit, outstanding, refund = (totals[key] for key in ("rent", "deposit", "outstanding", "refund"))
        cursor.execute("""
            SELECT DATE(p.paid_at) AS day,SUM(p.amount) AS amount FROM payments p JOIN bills b ON b.id=p.bill_id
            WHERE b.kind='rent' AND p.paid_at>=%s AND p.paid_at<%s GROUP BY DATE(p.paid_at)
            """, (first, current + timedelta(days=1)))
        cash_trend = {row["day"]: row["amount"] for row in cursor.fetchall()}
    dates = [first + timedelta(days=offset) for offset in range(days)]
    return {**assets, **orders, "open_tickets": open_tickets, "rent": rent, "deposit": deposit,
            "outstanding": outstanding, "refund": refund,
            "utilization": round(assets["rented"] * 100 / assets["in_inventory"], 1) if assets["in_inventory"] else 0,
            "trend": [{"label": date.strftime("%m-%d"), "orders": order_trend.get(date, 0),
                       "rent": cash_trend.get(date, 0) if show_money else None} for date in dates]}


def reports(cursor, days):
    result = dashboard(cursor, True, days)
    first = today() - timedelta(days=days - 1)
    cursor.execute("SELECT status,COUNT(*) AS count FROM assets GROUP BY status")
    result["asset_groups"] = cursor.fetchall()
    cursor.execute("SELECT status,COUNT(*) AS count FROM orders WHERE created_at>=%s GROUP BY status", (first,))
    result["order_groups"] = cursor.fetchall()
    cursor.execute("""
        SELECT b.kind,SUM(p.amount) AS amount FROM payments p JOIN bills b ON b.id=p.bill_id
        WHERE p.paid_at>=%s GROUP BY b.kind
        """, (first,))
    result["income_groups"] = cursor.fetchall()
    cursor.execute("""
        SELECT status,COUNT(*) AS count,COALESCE(SUM(cost),0) AS cost FROM tickets WHERE created_at>=%s GROUP BY status
        """, (first,))
    result["ticket_groups"] = cursor.fetchall()
    return result


def users(cursor, keyword, status, page):
    clauses, values = [], []
    keyword_clause(("u.username", "u.display_name", "e.name", "e.employee_no"), keyword, clauses, values)
    if status != "all":
        clauses.append("u.active=%s")
        values.append(choice(status, {"active", "inactive"}, "账号状态") == "active")
    return paginate(cursor, """
        u.id,u.username,u.display_name,u.role,u.mysql_login,u.active,u.created_at,
        e.id AS employee_id,e.name AS employee_name,e.status AS employee_status
        """, "users u LEFT JOIN employees e ON e.user_id=u.id", "u.id", clauses, values, page)


def roles():
    return [{"code": role, "name": name, "read": sorted(READ[role]), "write": sorted(WRITE[role])}
            for role, name in ROLE_NAMES.items()]


def user_save(cursor, actor, user_id, data):
    creating = user_id is None
    name = text(data, "display_name", "显示名称", 64, required=True)
    role = choice(data.get("role"), ROLE_NAMES, "角色")
    password = data.get("password", "")
    if not isinstance(password, str) or ((creating or password) and not 8 <= len(password) <= 256):
        raise Problem("员工登录密码应为 8 至 256 个字符")
    if creating:
        username = text(data, "username", "账号", 64, required=True)
        cursor.execute("INSERT INTO users (username,display_name,role,password_hash) VALUES (%s,%s,%s,%s)",
                       (username, name, role, generate_password_hash(password)))
        user_id = cursor.lastrowid
    else:
        old = lookup(cursor, "users", user_id, "账号", lock=True)
        if old["mysql_login"] and (role != old["role"] or password):
            raise Problem("请在账号菜单修改管理员登录密码，管理员角色须保留", 409)
        if user_id == actor["id"] and role != old["role"]:
            raise Problem("请由其他管理员调整当前登录账号的角色", 409)
        password_hash = generate_password_hash(password) if password else old["password_hash"]
        cursor.execute("UPDATE users SET display_name=%s,role=%s,password_hash=%s WHERE id=%s", (name, role, password_hash, user_id))
    audit(cursor, actor, "新增员工账号" if creating else "编辑员工账号", "system", user_id, name)
    return user_id


def user_status(cursor, actor, user_id, data):
    account = lookup(cursor, "users", user_id, "账号", lock=True)
    active = flag(data.get("active"), "账号状态")
    if not active and (account["mysql_login"] or user_id == actor["id"]):
        raise Problem("MySQL 管理员或当前登录账号须保持启用", 409)
    cursor.execute("UPDATE users SET active=%s WHERE id=%s", (active, user_id))
    audit(cursor, actor, "启用员工账号" if active else "停用员工账号", "system", user_id, account["username"])


def logs(cursor, keyword, page):
    clauses, values = [], []
    keyword_clause(("u.display_name", "l.action", "l.detail"), keyword, clauses, values)
    return paginate(cursor, "l.*,u.display_name AS operator", "audit_logs l JOIN users u ON u.id=l.user_id",
                    "l.id DESC", clauses, values, page)
