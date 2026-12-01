from datetime import date
from decimal import Decimal, InvalidOperation

from rental_db import Problem


PAGE_SIZE = 10
ZERO = Decimal("0.00")
MAX_MONEY = Decimal("9999999999.99")
ASSET_STATUSES = {"available", "reserved", "rented", "inspection", "repair", "scrap_review", "scrapped"}
ORDER_STATUSES = {"review", "delivery", "renting", "returning", "completed", "cancelled"}
TICKET_STATUSES = {"pending", "assigned", "working", "confirm", "completed", "cancelled"}


def text(data, key, label, limit=500, *, required=False):
    value = data.get(key, "")
    if not isinstance(value, str):
        raise Problem(f"请填写有效的{label}")
    value = value.strip()
    if required and not value:
        raise Problem(f"请填写{label}")
    if len(value) > limit:
        raise Problem(f"{label}最多填写 {limit} 个字符")
    return value


def integer(value, label, minimum=1, maximum=2147483647):
    if type(value) is not int or not minimum <= value <= maximum:
        raise Problem(f"{label}应为 {minimum} 至 {maximum} 的整数")
    return value


def money(value, label, *, positive=False, maximum=MAX_MONEY):
    if type(value) not in (str, int, float, Decimal):
        raise Problem(f"请输入有效的{label}")
    try:
        number = Decimal(str(value))
        if not number.is_finite() or not (ZERO <= number <= maximum):
            raise InvalidOperation
        rounded = number.quantize(Decimal("0.01"))
        if rounded != number or (positive and not rounded):
            raise InvalidOperation
    except InvalidOperation:
        raise Problem(f"请填写有效的{label}，保留两位小数") from None
    return rounded


def choice(value, allowed, label):
    if not isinstance(value, str) or value not in allowed:
        raise Problem(f"请选择有效的{label}")
    return value


def flag(value, label):
    if type(value) is not bool:
        raise Problem(f"请选择{label}")
    return value


def day(value, label):
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value and 2000 <= parsed.year <= 2100:
            return parsed
    except (TypeError, ValueError):
        pass
    raise Problem(f"请填写有效的{label}")


def lookup(cursor, table, record_id, label, *, lock=False):
    suffix = " FOR UPDATE" if lock else ""
    cursor.execute(f"SELECT * FROM {table} WHERE id=%s{suffix}", (record_id,))
    record = cursor.fetchone()
    if record is None:
        raise Problem(f"{label}不存在，请刷新后重试", 404)
    return record


def require_state(record, states, message):
    if record["status"] not in states:
        raise Problem(message, 409)


def audit(cursor, user, action, subject, record_id, detail=""):
    cursor.execute("INSERT INTO audit_logs (user_id,action,subject,record_id,detail) VALUES (%s,%s,%s,%s,%s)",
                   (user["id"], action, subject, record_id, detail[:500]))


def keyword_clause(columns, keyword, clauses, values):
    if keyword:
        term = "%" + keyword.translate(str.maketrans({"!": "!!", "%": "!%", "_": "!_"})) + "%"
        clauses.append("(" + " OR ".join(f"{column} LIKE %s ESCAPE '!'" for column in columns) + ")")
        values.extend([term] * len(columns))


def paginate(cursor, fields, source, order, clauses, values, page):
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    cursor.execute(f"SELECT COUNT(*) AS count FROM {source}{where}", tuple(values))
    total = cursor.fetchone()["count"]
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, pages)
    cursor.execute(f"SELECT {fields} FROM {source}{where} ORDER BY {order} LIMIT %s OFFSET %s",
                   (*values, PAGE_SIZE, (page - 1) * PAGE_SIZE))
    return {"rows": cursor.fetchall(), "total": total, "page": page, "pages": pages}
