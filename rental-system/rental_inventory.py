from rental_core import ASSET_STATUSES, audit, choice, flag, integer, keyword_clause, lookup, money, paginate, require_state, text
from rental_db import Problem


ASSET_FIELDS = "a.*, m.name AS model, m.brand, m.code AS model_code, m.cpu, m.memory_gb, m.storage_gb, m.display_spec, m.monthly_rent"
ASSET_TABLE = "assets a JOIN asset_models m ON m.id=a.model_id"
MODEL_FIELDS = """m.*, (SELECT COUNT(*) FROM assets a WHERE a.model_id=m.id AND a.status='available') AS available,
                  (SELECT COUNT(*) FROM assets a WHERE a.model_id=m.id) AS total_assets"""
ASSET_INPUT = (
    ("asset_code", "资产编号", 40, True), ("sn", "SN", 80, True),
    ("location", "存放位置", 100, True), ("notes", "备注", 500, False),
)


def assets(cursor, keyword, status, page):
    clauses, values = [], []
    keyword_clause(("a.asset_code", "a.sn", "m.name", "m.brand",
                    "CONCAT('RK-', LPAD(a.intake_batch_id, GREATEST(6,LENGTH(a.intake_batch_id)), '0'))"),
                   keyword, clauses, values)
    if status != "all":
        clauses.append("a.status=%s")
        values.append(choice(status, ASSET_STATUSES, "设备状态"))
    return paginate(cursor, ASSET_FIELDS, ASSET_TABLE, "a.id DESC", clauses, values, page)


def asset_detail(cursor, record_id):
    cursor.execute(f"SELECT {ASSET_FIELDS} FROM {ASSET_TABLE} WHERE a.id=%s", (record_id,))
    data = cursor.fetchone()
    if data is None:
        raise Problem("设备资产不存在，请刷新后重试", 404)
    cursor.execute("""
        SELECT o.id AS order_id,c.name AS customer,al.status,o.start_on,o.due_on
        FROM allocations al JOIN order_items oi ON oi.id=al.item_id JOIN orders o ON o.id=oi.order_id
        JOIN customers c ON c.id=o.customer_id WHERE al.asset_id=%s AND al.status<>'released' ORDER BY al.id DESC
        """, (record_id,))
    data["rentals"] = cursor.fetchall()
    cursor.execute("SELECT id,status,description,result,created_at FROM tickets WHERE asset_id=%s ORDER BY id DESC", (record_id,))
    data["tickets"] = cursor.fetchall()
    return data


def asset_create(cursor, user, data):
    model_id = integer(data.get("model_id"), "设备型号")
    model = lookup(cursor, "asset_models", model_id, "设备型号", lock=True)
    if not model["active"]:
        raise Problem("该型号已停用，请选择在用型号", 409)
    code, sn, location, note = (text(data, key, label, limit, required=required)
                                for key, label, limit, required in ASSET_INPUT)
    cursor.execute("INSERT INTO assets (model_id,asset_code,sn,location,notes) VALUES (%s,%s,%s,%s,%s)",
                   (model_id, code, sn, location, note))
    record_id = cursor.lastrowid
    audit(cursor, user, "登记设备入库", "assets", record_id, code)
    return record_id


def asset_update(cursor, user, record_id, data):
    lookup(cursor, "assets", record_id, "设备资产", lock=True)
    location = text(data, "location", "存放位置", 100, required=True)
    note = text(data, "notes", "备注")
    cursor.execute("UPDATE assets SET location=%s,notes=%s WHERE id=%s", (location, note, record_id))
    audit(cursor, user, "编辑资产资料", "assets", record_id, location)


def scrap_review(cursor, user, record_id, data):
    asset = lookup(cursor, "assets", record_id, "设备资产", lock=True)
    require_state(asset, {"scrap_review"}, "该设备没有待处理的报废审核")
    decision = flag(data.get("approved"), "审核结果")
    note = text(data, "note", "审核说明", required=True)
    cursor.execute("SELECT id FROM allocations WHERE active_asset_id=%s", (record_id,))
    if cursor.fetchone():
        raise Problem("请先办理设备归还再审核报废", 409)
    cursor.execute("UPDATE assets SET status=%s WHERE id=%s", ("scrapped" if decision else "repair", record_id))
    audit(cursor, user, "批准报废" if decision else "驳回报废", "assets", record_id, note)


def models(cursor, keyword, status, page):
    clauses, values = [], []
    keyword_clause(("m.name", "m.brand", "m.code"), keyword, clauses, values)
    if status != "all":
        clauses.append("m.active=%s")
        values.append(choice(status, {"active", "inactive"}, "型号状态") == "active")
    return paginate(cursor, MODEL_FIELDS, "asset_models m", "m.id", clauses, values, page)


def model_save(cursor, user, record_id, data):
    details = (
        text(data, "name", "型号名称", 100, required=True), text(data, "brand", "品牌", 48, required=True),
        text(data, "form_factor", "设备类型", 32, required=True), text(data, "cpu", "处理器", 80, required=True),
        integer(data.get("memory_gb"), "内存 GB", 1, 4096), integer(data.get("storage_gb"), "存储 GB", 1, 65535),
        text(data, "display_spec", "显示规格", 80), money(data.get("monthly_rent"), "月租金", positive=True, maximum=100000),
        money(data.get("deposit"), "押金", maximum=100000),
    )
    creating = record_id is None
    if creating:
        code = text(data, "code", "型号编码", 32, required=True)
        cursor.execute("""
            INSERT INTO asset_models (name,brand,form_factor,cpu,memory_gb,storage_gb,display_spec,monthly_rent,deposit,code)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """, (*details, code))
        record_id = cursor.lastrowid
    else:
        lookup(cursor, "asset_models", record_id, "设备型号", lock=True)
        cursor.execute("""
            UPDATE asset_models SET name=%s,brand=%s,form_factor=%s,cpu=%s,memory_gb=%s,storage_gb=%s,
                                    display_spec=%s,monthly_rent=%s,deposit=%s WHERE id=%s
            """, (*details, record_id))
    audit(cursor, user, "新增型号" if creating else "编辑型号", "models", record_id, details[0])
    return record_id


def toggle_active(cursor, user, table, subject, label, record_id, data):
    lookup(cursor, table, record_id, label, lock=True)
    active = flag(data.get("active"), "档案状态")
    cursor.execute(f"UPDATE {table} SET active=%s WHERE id=%s", (active, record_id))
    audit(cursor, user, f"{'启用' if active else '停用'}{label}", subject, record_id)


def customers(cursor, keyword, status, page):
    clauses, values = [], []
    keyword_clause(("c.name", "c.contact", "c.phone"), keyword, clauses, values)
    if status != "all":
        clauses.append("c.active=%s")
        values.append(choice(status, {"active", "inactive"}, "客户状态") == "active")
    return paginate(cursor, "c.*", "customers c", "c.id DESC", clauses, values, page)


def customer_detail(cursor, record_id):
    customer = lookup(cursor, "customers", record_id, "客户档案")
    cursor.execute("SELECT id,status,start_on,due_on,contract_rent,created_at FROM orders WHERE customer_id=%s ORDER BY id DESC", (record_id,))
    customer["orders"] = cursor.fetchall()
    return customer


def customer_save(cursor, user, record_id, data):
    values = (
        text(data, "name", "客户名称", 100, required=True), choice(data.get("kind"), {"company", "individual"}, "客户类型"),
        text(data, "contact", "联系人", 60, required=True), text(data, "phone", "联系电话", 32),
        text(data, "address", "联系地址", 180), text(data, "notes", "备注"),
    )
    creating = record_id is None
    if creating:
        cursor.execute("INSERT INTO customers (name,kind,contact,phone,address,notes) VALUES (%s,%s,%s,%s,%s,%s)", values)
        record_id = cursor.lastrowid
    else:
        lookup(cursor, "customers", record_id, "客户档案", lock=True)
        cursor.execute("UPDATE customers SET name=%s,kind=%s,contact=%s,phone=%s,address=%s,notes=%s WHERE id=%s", (*values, record_id))
    audit(cursor, user, "新增客户" if creating else "编辑客户", "customers", record_id, values[0])
    return record_id


def form_options(cursor):
    cursor.execute(f"SELECT {MODEL_FIELDS} FROM asset_models m WHERE m.active ORDER BY m.id")
    model_options = cursor.fetchall()
    cursor.execute("SELECT id,name,contact FROM customers WHERE active ORDER BY name,id")
    customer_options = cursor.fetchall()
    cursor.execute("""
        SELECT a.id,a.model_id,a.asset_code,a.sn,a.status,m.name AS model FROM assets a
        JOIN asset_models m ON m.id=a.model_id WHERE a.status IN ('available','rented','repair') ORDER BY a.asset_code
        """)
    return {"models": model_options, "customers": customer_options, "assets": cursor.fetchall()}
