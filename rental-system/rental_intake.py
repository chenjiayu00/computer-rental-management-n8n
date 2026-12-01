import csv
import hashlib
import json
import re
from io import StringIO
from uuid import uuid4

from mysql.connector import IntegrityError, errorcode

from rental_core import audit, paginate, text
from rental_db import Problem
from rental_inventory import ASSET_INPUT


MAX_ROWS = 500
MAX_SOURCE_BYTES = 2_000_000
MAX_REQUEST_BYTES = MAX_SOURCE_BYTES * 3 + 4096
DEFAULT_LOCATION = "主仓库"
REQUIRED_HEADERS = {"model_code": "型号编码", "asset_code": "资产编号", "sn": "设备SN"}
TEMPLATE_HEADERS = (*REQUIRED_HEADERS.values(), "存放位置", "备注")
HEADERS = {
    "型号编码": "model_code", "model_code": "model_code",
    "资产编号": "asset_code", "asset_code": "asset_code",
    "设备sn": "sn", "sn": "sn", "序列号": "sn", "设备序列号": "sn",
    "存放位置": "location", "location": "location",
    "备注": "notes", "notes": "notes",
}

BATCH_TABLE = "asset_intake_batches b JOIN users u ON u.id=b.user_id"
BATCH_FIELDS = "b.id,b.item_count,b.created_at,u.display_name AS operator"


class IntakeConflict(Problem):
    def __init__(self, rows):
        super().__init__("校验未通过，请修改标记的行后重新校验", 409)
        self.rows = rows


def batch_no(batch_id):
    return f"RK-{batch_id:06d}"


def source_bytes(source):
    if not isinstance(source, str) or not source.strip("\ufeff \r\n\t"):
        raise Problem("请选择 CSV 文件或粘贴含表头的设备数据")
    try:
        encoded = source.encode("utf-8")
    except UnicodeError as error:
        raise Problem("设备数据包含无法读取的字符") from error
    if len(encoded) > MAX_SOURCE_BYTES:
        raise Problem("设备数据不能超过 2 MB", 413)
    return encoded


def parse_rows(source):
    content = source.removeprefix("\ufeff")
    first = next((line for line in content.splitlines() if line.strip()), "")
    reader = csv.reader(StringIO(content, newline=""), delimiter="\t" if "\t" in first else ",", strict=True)
    rows = []
    line = 1
    try:
        raw_header = next((row for row in reader if any(value.strip() for value in row)), [])
        columns = [HEADERS.get(value.strip().casefold().replace(" ", "")) for value in raw_header]
        if any(column is None for column in columns):
            raise Problem("表头包含无法识别的列，请使用批量入库模板")
        if len(set(columns)) != len(columns):
            raise Problem("表头有重复列，请保留每个字段一列")
        missing = [label for key, label in REQUIRED_HEADERS.items() if key not in columns]
        if missing:
            raise Problem("表头缺少" + "、".join(missing))
        while True:
            line = reader.line_num + 1
            raw = next(reader, None)
            if raw is None:
                break
            if not any(value.strip() for value in raw):
                continue
            if len(rows) == MAX_ROWS:
                raise Problem(f"每批最多入库 {MAX_ROWS} 台")
            values = dict(zip(columns, raw))
            values["location"] = values.get("location", "").strip() or DEFAULT_LOCATION
            errors = ["字段数超过表头列数"] if len(raw) > len(columns) else []
            row = {"line": line, "model": "", "errors": errors}
            for field, label, limit, required in (("model_code", "型号编码", 32, True), *ASSET_INPUT):
                value = values.get(field, "").strip()
                row[field] = value[:limit]
                try:
                    if "\x00" in value:
                        raise Problem(f"{label}含有无法入库的字符")
                    text(values, field, label, limit, required=required)
                except Problem as error:
                    errors.append(str(error))
            rows.append(row)
    except csv.Error as error:
        raise Problem(f"第 {line} 行的表格格式无效，请检查分隔符和引号") from error
    if not rows:
        raise Problem("请在表头下填写至少一行设备数据")
    return rows


def check_inventory(cursor, rows):
    candidates = [{key: row[key] for key in ("line", "model_code", "asset_code", "sn")}
                  for row in rows if not row["errors"]]
    if not candidates:
        return
    cursor.execute("""
        WITH incoming AS (
            SELECT src.line_no,
                   CONVERT(src.model_code USING utf8mb4) COLLATE utf8mb4_0900_ai_ci AS model_code,
                   CONVERT(src.asset_code USING utf8mb4) COLLATE utf8mb4_0900_ai_ci AS asset_code,
                   CONVERT(src.sn USING utf8mb4) COLLATE utf8mb4_0900_ai_ci AS sn
            FROM JSON_TABLE(%s, '$[*]' COLUMNS (
                line_no INT PATH '$.line',
                model_code VARCHAR(32) PATH '$.model_code',
                asset_code VARCHAR(40) PATH '$.asset_code',
                sn VARCHAR(80) PATH '$.sn'
            )) src
        ), ranked AS (
            SELECT incoming.*,
                   COUNT(*) OVER (PARTITION BY asset_code) AS code_count,
                   COUNT(*) OVER (PARTITION BY sn) AS sn_count
            FROM incoming
        )
        SELECT r.line_no,r.code_count,r.sn_count,m.id AS model_id,m.active,m.name,m.brand,
               a.id AS existing_code,s.id AS existing_sn
        FROM ranked r LEFT JOIN asset_models m ON m.code=r.model_code
        LEFT JOIN assets a ON a.asset_code=r.asset_code
        LEFT JOIN assets s ON s.sn=r.sn
        """, (json.dumps(candidates, ensure_ascii=False),))
    matches = {match["line_no"]: match for match in cursor.fetchall()}
    for row in rows:
        if row["errors"]:
            continue
        match = matches[row["line"]]
        row["model_id"] = match["model_id"]
        if match["model_id"] is None:
            row["errors"].append("型号编码不存在")
        else:
            row["model"] = f"{match['brand']} {match['name']}"
            if not match["active"]:
                row["errors"].append("设备型号已停用")
        if match["code_count"] > 1:
            row["errors"].append("本批次资产编号重复")
        if match["sn_count"] > 1:
            row["errors"].append("本批次 SN 重复")
        if match["existing_code"] is not None:
            row["errors"].append("资产编号已在系统登记")
        if match["existing_sn"] is not None:
            row["errors"].append("SN 已在系统登记")


def preview(cursor, source):
    source_bytes(source)
    rows = parse_rows(source)
    check_inventory(cursor, rows)
    ready = all(not row["errors"] for row in rows)
    return {"rows": rows, "request_key": uuid4().hex if ready else None}


def insert_batch(cursor, user, key, source_hash, item_count):
    try:
        cursor.execute("""
            INSERT INTO asset_intake_batches (user_id,request_key,source_hash,item_count) VALUES (%s,%s,%s,%s)
            """, (user["id"], key, source_hash, item_count))
        return cursor.lastrowid, False
    except IntegrityError as error:
        if error.errno != errorcode.ER_DUP_ENTRY:
            raise
    cursor.execute("""
        SELECT id,source_hash FROM asset_intake_batches WHERE user_id=%s AND request_key=%s FOR UPDATE
        """, (user["id"], key))
    previous = cursor.fetchone()
    if previous is None:
        raise Problem("批次登记冲突，请重新校验", 409)
    if previous["source_hash"] != source_hash:
        raise Problem("提交内容已变化，请重新校验后再入库", 409)
    return previous["id"], True


def commit_batch(cursor, user, source, request_key):
    if not isinstance(request_key, str) or not re.fullmatch(r"[a-f0-9]{32}", request_key):
        raise Problem("请先校验并预览本批次设备")
    payload = source_bytes(source)
    rows = parse_rows(source)
    batch_id, reused = insert_batch(cursor, user, bytes.fromhex(request_key), hashlib.sha256(payload).digest(), len(rows))
    if not reused:
        check_inventory(cursor, rows)
        if any(row["errors"] for row in rows):
            raise IntakeConflict(rows)
        ids = sorted({row["model_id"] for row in rows})
        placeholders = ",".join(["%s"] * len(ids))
        cursor.execute(f"SELECT id,active FROM asset_models WHERE id IN ({placeholders}) ORDER BY id FOR SHARE", ids)
        active = {model["id"] for model in cursor.fetchall() if model["active"]}
        for row in rows:
            if row["model_id"] not in active:
                row["errors"].append("设备型号已停用或变更")
        if any(row["errors"] for row in rows):
            raise IntakeConflict(rows)
        try:
            cursor.executemany("""
                INSERT INTO assets (model_id,asset_code,sn,location,notes,intake_batch_id)
                VALUES (%s,%s,%s,%s,%s,%s)
                """, [(row["model_id"], row["asset_code"], row["sn"], row["location"], row["notes"], batch_id)
                      for row in rows])
        except IntegrityError as error:
            if error.errno == errorcode.ER_DUP_ENTRY:
                raise Problem("部分编号或 SN 已被其他操作登记，请重新校验本批次", 409) from None
            raise
        audit(cursor, user, "批量设备入库", "assets", batch_id, f"{batch_no(batch_id)} · {len(rows)} 台")
    return {"id": batch_id, "batch_no": batch_no(batch_id), "item_count": len(rows), "reused": reused}


def batches(cursor, page):
    return paginate(cursor, BATCH_FIELDS, BATCH_TABLE, "b.id DESC", [], [], page)


def batch_detail(cursor, batch_id):
    cursor.execute(f"SELECT {BATCH_FIELDS} FROM {BATCH_TABLE} WHERE b.id=%s", (batch_id,))
    batch = cursor.fetchone()
    if batch is None:
        raise Problem("找不到这个入库批次", 404)
    cursor.execute("""
        SELECT a.id,a.asset_code,a.sn,a.location,a.status,m.code AS model_code,m.name AS model,m.brand
        FROM assets a JOIN asset_models m ON m.id=a.model_id WHERE a.intake_batch_id=%s ORDER BY a.id
        """, (batch_id,))
    batch["assets"] = cursor.fetchall()
    return batch
