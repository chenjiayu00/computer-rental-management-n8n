import argparse
import json
import os
import subprocess
import sys
import time
from hmac import compare_digest
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

from flask import Flask, jsonify, request
from mysql.connector import Error
from waitress import serve

from rental_db import session
from security import load_settings, protect_bytes, state_path


PORT = 5002
SERVICE = "rental-workflow-events"
TOKEN_HEADER = "X-Rental-Event-Read-Key"
ORDER_COUNT = "(SELECT COALESCE(SUM(i.quantity),0) FROM order_items i WHERE i.order_id=o.id)"
ORDER_JOIN = "JOIN orders o ON o.id=a.record_id"
RETURN_JOIN = ORDER_JOIN + " JOIN return_cases r ON r.order_id=o.id"
TICKET_JOIN = "JOIN tickets t ON t.id=a.record_id"
TICKET_AGE = "TIMESTAMPDIFF(HOUR,t.created_at,CURRENT_TIMESTAMP)"
RULES = {
    "delivery": (
        ("order_approved", "R", "orders", "审核通过", ORDER_JOIN, ORDER_COUNT,
         """o.status='delivery' AND o.shipped_at IS NULL AND NOT EXISTS (
         SELECT 1 FROM allocations al JOIN order_items li ON li.id=al.item_id
         WHERE li.order_id=o.id AND al.status='reserved')"""),
        ("order_shipped", "R", "delivery", "登记整单出库", ORDER_JOIN, ORDER_COUNT,
         "o.status='delivery' AND o.shipped_at IS NOT NULL AND o.signed_at IS NULL"),
    ),
    "returns": (
        ("return_received", "R", "returns", "登记整单归还", RETURN_JOIN, ORDER_COUNT,
         "o.status='returning' AND r.status='received'"),
        ("return_inspected", "R", "returns", "完成归还验收", RETURN_JOIN, ORDER_COUNT,
         "o.status='returning' AND r.status='inspected'"),
    ),
    "support": (
        ("ticket_created", "W", "tickets", "登记报修", TICKET_JOIN, "NULL",
         f"t.status='pending' AND {TICKET_AGE}<24"),
        ("ticket_overdue", "W", "tickets", "登记报修", TICKET_JOIN, "NULL",
         f"t.status IN ('pending','assigned','working') AND {TICKET_AGE}>=24"),
    ),
    "intake": (
        ("batch_intake", "RK", "assets", "批量设备入库",
         "JOIN asset_intake_batches b ON b.id=a.record_id", "b.item_count", "TRUE"),
    ),
}


def event_token_path():
    return state_path().with_name("n8n-workflow-events.bin")


def load_event_token():
    return protect_bytes(event_token_path().read_bytes(), decrypt=True)


def pending_events(cursor, category, after_id):
    events = []
    for event_type, prefix, subject, action, join, count, condition in RULES[category]:
        cursor.execute(f"""
            SELECT a.id AS event_id, a.record_id, a.created_at, {count} AS quantity
            FROM audit_logs a {join}
            WHERE a.id>%s AND a.subject=%s AND a.action=%s AND {condition}
            ORDER BY a.id
        """, (after_id, subject, action))
        for row in cursor.fetchall():
            events.append({
                "event_id": row["event_id"],
                "event_type": event_type,
                "reference": f"{prefix}-{row['record_id']:06d}",
                "occurred_at": row["created_at"].isoformat(sep=" ", timespec="seconds"),
                "quantity": None if row["quantity"] is None else int(row["quantity"]),
            })
    return sorted(events, key=lambda event: event["event_id"])


def create_event_app(settings, token):
    app = Flask(__name__)
    app.config["TRUSTED_HOSTS"] = ["localhost", "127.0.0.1", "host.docker.internal"]

    @app.get("/healthz")
    def health():
        return jsonify(service=SERVICE)

    @app.get("/api/automation/workflow-events")
    def events():
        supplied = request.headers.get(TOKEN_HEADER, "")
        if not supplied or not compare_digest(supplied.encode(), token):
            return jsonify(error="自动化凭据无效"), 401
        category = request.args.get("category", "")
        after = request.args.get("after_id", "")
        if category not in RULES or not after.isascii() or not after.isdecimal() or len(after) > 18:
            return jsonify(error="通知类别或事件起点无效"), 400
        try:
            with session(settings) as cursor:
                result = pending_events(cursor, category, int(after))
        except Error as error:
            app.logger.warning("Event lookup failed with MySQL code %s", error.errno)
            return jsonify(error="暂时无法读取业务事件"), 503
        response = jsonify(events=result)
        response.headers["Cache-Control"] = "no-store"
        return response

    return app


def healthy():
    try:
        with urlopen(f"http://127.0.0.1:{PORT}/healthz", timeout=0.75) as response:
            return json.load(response).get("service") == SERVICE
    except (OSError, URLError, ValueError):
        return False


def ensure_running():
    if not event_token_path().is_file() or healthy():
        return 0
    script = Path(__file__).resolve()
    log = event_token_path().with_name("workflow-events.log")
    with log.open("ab") as output:
        subprocess.Popen(
            [sys.executable, "-B", "-X", "utf8", str(script)],
            cwd=script.parent,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    for _ in range(14):
        if healthy():
            return 0
        time.sleep(0.25)
    return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="电脑租赁业务通知读取服务")
    parser.add_argument("--ensure-running", action="store_true")
    args = parser.parse_args()
    if args.ensure_running:
        raise SystemExit(ensure_running())
    serve(create_event_app(load_settings(), load_event_token()), host="127.0.0.1", port=PORT, threads=4)

