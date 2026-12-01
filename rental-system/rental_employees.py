from rental_core import audit, choice, integer, keyword_clause, lookup, paginate, text
from rental_db import Problem


EMPLOYEE_STATUSES = {"on_duty", "on_leave", "departed"}


def employees(cursor, keyword, status, page):
    clauses, values = [], []
    keyword_clause(("e.employee_no", "e.name", "e.position"), keyword, clauses, values)
    if status != "all":
        clauses.append("e.status=%s")
        values.append(choice(status, EMPLOYEE_STATUSES, "工作状态"))
    return paginate(cursor, "e.id,e.employee_no,e.name,e.position,e.status",
                    "employees e", "e.employee_no,e.id", clauses, values, page)


def employee_detail(cursor, employee_id, *, show_account=False, show_orders=False, show_tickets=False):
    employee = lookup(cursor, "employees", employee_id, "员工档案")
    account_id = employee.pop("user_id")
    if show_account:
        employee["user_id"] = account_id
        employee["account"] = None
        if account_id:
            cursor.execute("SELECT id,username,display_name,active,role FROM users WHERE id=%s", (account_id,))
            employee["account"] = cursor.fetchone()
    if show_orders:
        cursor.execute("""
            SELECT o.id,c.name AS customer,o.status,o.created_at FROM orders o
            JOIN customers c ON c.id=o.customer_id WHERE o.employee_id=%s ORDER BY o.id DESC LIMIT 30
            """, (employee_id,))
        employee["orders"] = cursor.fetchall()
    if show_tickets:
        cursor.execute("""
            SELECT t.id,a.asset_code,t.description,t.status,t.created_at FROM tickets t
            JOIN assets a ON a.id=t.asset_id WHERE t.employee_id=%s ORDER BY t.id DESC LIMIT 30
            """, (employee_id,))
        employee["tickets"] = cursor.fetchall()
    return employee


def employee_save(cursor, actor, employee_id, data):
    employee_no = text(data, "employee_no", "员工工号", 32, required=True)
    name = text(data, "name", "姓名", 64, required=True)
    position = text(data, "position", "职位", 80, required=True)
    status = choice(data.get("status"), EMPLOYEE_STATUSES, "工作状态")
    account_id = data.get("user_id")
    if account_id is not None:
        account = lookup(cursor, "users", integer(account_id, "登录账号"), "登录账号")
        if account["mysql_login"]:
            raise Problem("请选择员工登录账号")
        if actor["id"] == account_id and status == "departed":
            raise Problem("请由其他管理员处理当前登录员工的离职状态")
    fields = (employee_no, name, position, status, account_id)
    if employee_id is None:
        cursor.execute("INSERT INTO employees (employee_no,name,position,status,user_id) VALUES (%s,%s,%s,%s,%s)", fields)
        employee_id = cursor.lastrowid
        action = "新增员工档案"
    else:
        lookup(cursor, "employees", employee_id, "员工档案", lock=True)
        cursor.execute("UPDATE employees SET employee_no=%s,name=%s,position=%s,status=%s,user_id=%s WHERE id=%s",
                       (*fields, employee_id))
        action = "编辑员工档案"
    audit(cursor, actor, action, "employees", employee_id, f"{employee_no} {name}")
    return employee_id


def employee_options(cursor):
    cursor.execute("""
        SELECT id,employee_no,name,position FROM employees
        WHERE status='on_duty' ORDER BY employee_no,id
        """)
    return cursor.fetchall()


def account_options(cursor):
    cursor.execute("""
        SELECT u.id,u.username,u.display_name,e.id AS employee_id FROM users u
        LEFT JOIN employees e ON e.user_id=u.id WHERE NOT u.mysql_login ORDER BY u.username
        """)
    return cursor.fetchall()


def assigned_employee(cursor, value, label, *, required=False):
    if value is None and not required:
        return None
    employee = lookup(cursor, "employees", integer(value, label), "员工档案", lock=True)
    if employee["status"] != "on_duty":
        raise Problem(f"请为{label}选择在岗员工", 409)
    return employee
