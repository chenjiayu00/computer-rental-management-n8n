import argparse
from datetime import date, datetime
from decimal import Decimal
from hmac import compare_digest
from io import BytesIO
from threading import Lock

from flask import Flask, Response, g, jsonify, render_template, request, send_file
from flask.json.provider import DefaultJSONProvider
from mysql.connector import Error, errorcode
from waitress import serve
from werkzeug.exceptions import HTTPException

import rental_account as accounts
import rental_employees as staff
import rental_intake as intake
import rental_inventory as inventory
import rental_orders as leasing
import rental_reporting as reporting
import rental_returns as returns
import rental_support as support
from rental_core import audit, integer, lookup, text
from rental_db import Problem, session, today
from rental_migrations import upgrade_schema
from security import COOKIE, READ, ROLE_NAMES, WRITE, Sessions, load_reminder_token, load_review_token, load_settings, save_settings


AUTOMATION_HOST = "host.docker.internal"
AUTOMATION_TOKEN_HEADER = "X-Rental-Automation-Token"


LISTS = {
    "assets": ("assets", inventory.assets), "models": ("models", inventory.models), "customers": ("customers", inventory.customers),
    "orders": ("orders", leasing.orders), "delivery": ("delivery", leasing.orders), "returns": ("returns", leasing.orders),
    "tickets": ("tickets", support.tickets), "finance": ("finance", returns.finance), "users": ("system", reporting.users),
    "employees": ("employees", staff.employees),
}
DETAILS = {
    "assets": ("assets", inventory.asset_detail), "customers": ("customers", inventory.customer_detail),
    "orders": ("orders", leasing.order_detail), "delivery": ("delivery", leasing.order_detail), "returns": ("returns", leasing.order_detail),
    "tickets": ("tickets", support.ticket_detail), "finance": ("finance", returns.bill_detail),
}
COMMANDS = {
    ("assets", "edit"): ("assets", inventory.asset_update, "资产资料已更新"),
    ("assets", "scrap"): ("assets", inventory.scrap_review, "报废审核已记录"),
    ("models", "edit"): ("models", inventory.model_save, "型号已保存"),
    ("models", "active"): ("models", lambda c, u, i, d: inventory.toggle_active(c, u, "asset_models", "models", "型号", i, d), "型号状态已更新"),
    ("customers", "edit"): ("customers", inventory.customer_save, "客户资料已保存"),
    ("customers", "active"): ("customers", lambda c, u, i, d: inventory.toggle_active(c, u, "customers", "customers", "客户", i, d), "客户状态已更新"),
    ("orders", "approve"): ("orders", leasing.order_approve, "订单审核通过"),
    ("orders", "cancel"): ("orders", leasing.order_cancel, "订单已取消，预留设备已释放"),
    ("orders", "allocate"): ("delivery", leasing.allocate, "设备已按型号分配"),
    ("orders", "ship"): ("delivery", leasing.ship, "整单出库已登记"),
    ("orders", "sign"): ("delivery", leasing.sign_delivery, "签收已登记，租赁生效"),
    ("orders", "renew"): ("returns", leasing.renew, "续租已登记，账单已生成"),
    ("orders", "request-return"): ("returns", returns.request_return, "退租申请已登记"),
    ("orders", "receive"): ("returns", returns.receive_return, "归还已登记，设备待验收"),
    ("orders", "inspect"): ("returns", returns.complete_inspection, "整单设备验收已完成"),
    ("orders", "settle"): ("finance", returns.settle, "退租费用已结算"),
    ("tickets", "accept"): ("tickets", support.accept_ticket, "工单已受理并分配"),
    ("tickets", "start"): ("tickets", support.start_ticket, "工单开始处理"),
    ("tickets", "report"): ("tickets", support.report_ticket, "维修处理结果待确认"),
    ("tickets", "close"): ("tickets", support.close_ticket, "工单已确认关闭"),
    ("tickets", "cancel"): ("tickets", support.cancel_ticket, "工单已取消"),
    ("finance", "payment"): ("finance", returns.record_payment, "款项登记已保存"),
    ("users", "edit"): ("system", reporting.user_save, "账号资料已保存"),
    ("users", "active"): ("system", reporting.user_status, "账号状态已更新"),
    ("employees", "edit"): ("employees", staff.employee_save, "员工档案已保存"),
}
CREATES = {
    "assets": ("assets", inventory.asset_create, "设备已入库"),
    "models": ("models", lambda c, u, d: inventory.model_save(c, u, None, d), "设备型号已新增"),
    "customers": ("customers", lambda c, u, d: inventory.customer_save(c, u, None, d), "客户档案已新增"),
    "orders": ("orders", leasing.order_create, "租赁订单已创建，待审核"),
    "tickets": ("tickets", support.ticket_create, "报修工单已登记"),
    "users": ("system", lambda c, u, d: reporting.user_save(c, u, None, d), "员工账号已创建"),
    "employees": ("employees", lambda c, u, d: staff.employee_save(c, u, None, d), "员工档案已创建"),
}


class RentalJSON(DefaultJSONProvider):
    @staticmethod
    def default(value):
        if isinstance(value, datetime):
            return value.isoformat(sep=" ", timespec="seconds")
        if isinstance(value, date):
            return value.isoformat()
        if isinstance(value, Decimal):
            return str(value)
        return DefaultJSONProvider.default(value)


def body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise Problem("请提交有效的表单数据")
    return data


def public_user(user):
    role = user["role"]
    return {"id": user["id"], "username": user["username"], "display_name": user["display_name"],
            "employee_id": user["employee_id"], "avatar_key": user["avatar_key"], "avatar_revision": user["avatar_revision"],
            "has_custom_avatar": bool(user["has_custom_avatar"]),
            "role": role, "role_name": ROLE_NAMES[role], "read": sorted(READ[role]), "write": sorted(WRITE[role])}


def page_args():
    raw = request.args.get("page", "1")
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 7:
        raise Problem("页码无效")
    return text(request.args, "keyword", "关键词", 160), integer(int(raw), "页码")


def access(module, *, write=False):
    permissions = WRITE if write else READ
    if module not in permissions.get(g.user["role"], set()):
        raise Problem("当前账号没有该功能的权限", 403)


def create_app(config=None, *, directory=None):
    app = Flask(__name__)
    app.json = RentalJSON(app)
    app.config.update(TRUSTED_HOSTS=["localhost", "127.0.0.1", AUTOMATION_HOST], MAX_CONTENT_LENGTH=512_000)
    settings = config or load_settings(directory)
    try:
        upgrade_schema(settings)
    except Error as error:
        if error.errno != errorcode.ER_ACCESS_DENIED_ERROR:
            raise
    login_gate = Lock()
    tokens = Sessions()

    def identity():
        user_id = tokens.user(request.cookies.get(COOKIE))
        if user_id is None:
            return None
        with session(settings) as cursor:
            return accounts.get_account(cursor, user_id)

    @app.before_request
    def check_access():
        automation_request = request.endpoint in {"renewal_reminders", "pending_review_orders"}
        if request.host.partition(":")[0].lower().rstrip(".") == AUTOMATION_HOST and not automation_request:
            raise Problem("请求的功能不存在", 404)
        if automation_request or not request.path.startswith("/api/"):
            return
        origin = request.headers.get("Origin")
        if origin and request.method not in {"GET", "HEAD", "OPTIONS"} and origin != request.host_url.rstrip("/"):
            raise Problem("请从本机电脑租赁系统页面提交", 403)
        if request.endpoint not in {"login", "status", "logout"}:
            g.user = identity()
            if g.user is None:
                raise Problem("请先登录电脑租赁管理系统", 401)

    @app.after_request
    def security_headers(response):
        response.headers["Content-Security-Policy"] = "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.path == "/" or request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(Problem)
    def business_problem(error):
        return jsonify(message=str(error)), error.status

    @app.errorhandler(intake.IntakeConflict)
    def intake_conflict(error):
        return jsonify(message=str(error), rows=error.rows), error.status

    @app.errorhandler(Error)
    def mysql_problem(error):
        if error.errno == errorcode.ER_DUP_ENTRY:
            return jsonify(message="记录已存在，或设备已被其他订单或工单占用"), 409
        if error.errno in {errorcode.ER_LOCK_DEADLOCK, errorcode.ER_LOCK_WAIT_TIMEOUT}:
            return jsonify(message="数据正在处理，请稍后重试"), 409
        app.logger.warning("MySQL operation failed with code %s", error.errno)
        return jsonify(message="数据库暂时无法完成操作，请重试"), 503

    @app.errorhandler(HTTPException)
    def http_problem(error):
        if not request.path.startswith("/api/"):
            return error
        return jsonify(message={404: "请求的功能不存在", 405: "请求方式不受支持", 413: "提交内容过大"}.get(error.code, "请求无法处理")), error.code

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/auth/session")
    def status():
        user = identity()
        return jsonify(user=public_user(user) if user else None, default_username=settings.user)

    @app.post("/api/auth/login")
    def login():
        nonlocal settings
        data = body()
        username = text(data, "username", "账号", 64, required=True)
        password = data.get("password")
        if not accounts.valid_password(password, 1, 1024):
            raise Problem("请输入登录密码")
        is_admin = username == settings.user

        def verify(connection_settings):
            with session(connection_settings, write=True) as cursor:
                user = accounts.get_account(cursor, username, by_username=True)
                if not user or bool(user["mysql_login"]) != is_admin or not accounts.matches_password(
                    user, password, connection_settings.password
                ):
                    raise Problem("账号或密码不正确", 401)
                audit(cursor, user, "登录系统", "system", user["id"])
                return user

        with login_gate:
            try:
                user = verify(settings)
            except Error as error:
                if not is_admin or error.errno != errorcode.ER_ACCESS_DENIED_ERROR:
                    raise
                candidate = settings.with_password(password)
                try:
                    upgrade_schema(candidate)
                except Error as refresh_error:
                    if refresh_error.errno == errorcode.ER_ACCESS_DENIED_ERROR:
                        raise Problem("请输入当前 MySQL 密码以更新数据库连接", 401) from None
                    raise
                save_settings(candidate, directory)
                settings = candidate
                try:
                    user = verify(settings)
                except Problem as invalid_password:
                    if invalid_password.status == 401:
                        raise Problem("MySQL 连接已更新，请输入你设置的系统登录密码", 401) from None
                    raise
            token = tokens.put(user["id"], request.cookies.get(COOKIE))
        response = jsonify(user=public_user(user))
        response.set_cookie(COOKIE, token, httponly=True, secure=request.is_secure, samesite="Strict")
        return response

    @app.post("/api/auth/logout")
    def logout():
        tokens.revoke(request.cookies.get(COOKIE))
        response = jsonify(message="已退出登录")
        response.delete_cookie(COOKIE, httponly=True, secure=request.is_secure, samesite="Strict")
        return response

    @app.post("/api/account/password")
    def change_password():
        with login_gate:
            user_id = g.user["id"]
            if tokens.user(request.cookies.get(COOKIE)) != user_id:
                raise Problem("登录已失效，请重新登录", 401)
            with session(settings, write=True) as cursor:
                accounts.change_password(cursor, g.user, body(), settings.password)
            tokens.revoke_user(user_id)
        response = jsonify(message="密码已更新，请使用新密码登录")
        response.delete_cookie(COOKIE, httponly=True, secure=request.is_secure, samesite="Strict")
        return response

    @app.post("/api/account/avatar")
    def save_avatar():
        request.max_content_length = accounts.MAX_AVATAR_BYTES + 16_384
        if request.mimetype != "multipart/form-data":
            raise Problem("请选择头像后提交")
        with session(settings, write=True) as cursor:
            user = accounts.save_avatar(cursor, g.user, request.form.get("avatar"), request.files.get("image"))
        return jsonify(user=public_user(user), message="头像已保存")

    @app.get("/api/account/avatar")
    def show_avatar():
        with session(settings) as cursor:
            cursor.execute("SELECT avatar_png FROM user_profiles WHERE user_id=%s", (g.user["id"],))
            profile = cursor.fetchone()
        if not profile or profile["avatar_png"] is None:
            raise Problem("还没有上传头像", 404)
        return Response(profile["avatar_png"], mimetype="image/png")

    def check_automation_token(load_token, unavailable_message):
        submitted = request.headers.get(AUTOMATION_TOKEN_HEADER, "")
        if not submitted:
            raise Problem("自动化凭据无效", 401)
        try:
            expected = load_token(directory)
        except OSError:
            raise Problem(unavailable_message, 503)
        if not expected or not compare_digest(submitted.encode(), expected):
            raise Problem("自动化凭据无效", 401)

    @app.get("/api/automation/renewal-reminders")
    def renewal_reminders():
        check_automation_token(load_reminder_token, "到期提醒接口尚未配置")
        as_of = today()
        with session(settings) as cursor:
            orders = leasing.renewal_reminder_candidates(cursor, as_of)
        return jsonify(scenario="真实订单", as_of=as_of, orders=orders)

    @app.get("/api/automation/pending-review-orders")
    def pending_review_orders():
        check_automation_token(load_review_token, "待审核提醒接口尚未配置")
        raw_after = request.args.get("after_id", "")
        if not raw_after.isascii() or not raw_after.isdecimal() or len(raw_after) > 10:
            raise Problem("请提供有效的订单编号起点")
        after_id = integer(int(raw_after), "订单编号起点", minimum=0)
        with session(settings) as cursor:
            orders = leasing.pending_review_orders(cursor, after_id)
        return jsonify(orders=orders)

    @app.get("/api/dashboard")
    def dashboard():
        with session(settings) as cursor:
            return jsonify(reporting.dashboard(cursor, "finance" in READ[g.user["role"]]))

    @app.get("/api/reports")
    def reports():
        access("reports")
        days = {"7": 7, "30": 30, "90": 90}.get(request.args.get("days", "7"))
        if days is None:
            raise Problem("请选择有效的统计周期")
        with session(settings) as cursor:
            return jsonify(reporting.reports(cursor, days))

    @app.get("/api/options")
    def options():
        if READ[g.user["role"]].isdisjoint({"assets", "orders", "tickets", "delivery"}):
            raise Problem("当前账号无法查询设备和客户选项", 403)
        with session(settings) as cursor:
            return jsonify(inventory.form_options(cursor))

    @app.get("/api/asset-intake/template")
    def intake_template():
        access("assets", write=True)
        template = (",".join(intake.TEMPLATE_HEADERS) + "\r\n").encode("utf-8-sig")
        return send_file(BytesIO(template), mimetype="text/csv", as_attachment=True, download_name="设备批量入库模板.csv")

    @app.post("/api/asset-intake/preview")
    def intake_preview():
        access("assets", write=True)
        request.max_content_length = intake.MAX_REQUEST_BYTES
        source = body().get("source")
        with session(settings) as cursor:
            return jsonify(intake.preview(cursor, source))

    @app.route("/api/asset-intake/batches", methods=["GET", "POST"])
    def intake_batches():
        access("assets", write=True)
        if request.method == "GET":
            _, page = page_args()
            with session(settings) as cursor:
                return jsonify(intake.batches(cursor, page))
        request.max_content_length = intake.MAX_REQUEST_BYTES
        data = body()
        with session(settings, write=True) as cursor:
            result = intake.commit_batch(cursor, g.user, data.get("source"), data.get("request_key"))
        return jsonify(result), 200 if result["reused"] else 201

    @app.get("/api/asset-intake/batches/<int:batch_id>")
    def intake_batch_detail(batch_id):
        access("assets", write=True)
        with session(settings) as cursor:
            return jsonify(intake.batch_detail(cursor, batch_id))

    @app.get("/api/roles")
    def roles():
        access("system")
        return jsonify(rows=reporting.roles())

    @app.get("/api/employees/options")
    def employee_options():
        access("employees")
        with session(settings) as cursor:
            return jsonify(rows=staff.employee_options(cursor))

    @app.get("/api/employees/account-options")
    def employee_account_options():
        access("employees", write=True)
        with session(settings) as cursor:
            return jsonify(rows=staff.account_options(cursor))

    @app.get("/api/logs")
    def logs():
        access("system")
        keyword, page = page_args()
        with session(settings) as cursor:
            return jsonify(reporting.logs(cursor, keyword, page))

    @app.get("/api/<resource>")
    def collection(resource):
        if resource not in LISTS:
            raise Problem("功能不存在", 404)
        module, handler = LISTS[resource]
        access(module)
        keyword, page = page_args()
        filter_status = text(request.args, "status", "筛选状态", 24) or "all"
        with session(settings) as cursor:
            if resource in {"orders", "delivery", "returns"}:
                return jsonify(handler(cursor, resource, keyword, filter_status, page))
            return jsonify(handler(cursor, keyword, filter_status, page))

    @app.get("/api/<resource>/<int:record_id>")
    def detail(resource, record_id):
        if resource == "employees":
            access("employees")
            modules = READ[g.user["role"]]
            with session(settings) as cursor:
                return jsonify(staff.employee_detail(cursor, record_id,
                    show_account="system" in modules, show_orders="orders" in modules, show_tickets="tickets" in modules))
        if resource in {"models", "users"}:
            access("models" if resource == "models" else "system")
            with session(settings) as cursor:
                item = lookup(cursor, "asset_models" if resource == "models" else "users", record_id, "档案")
            item.pop("password_hash", None)
            return jsonify(item)
        if resource not in DETAILS:
            raise Problem("功能不存在", 404)
        module, handler = DETAILS[resource]
        access(module)
        with session(settings) as cursor:
            item = handler(cursor, record_id)
        if resource in {"orders", "delivery", "returns"} and "finance" not in READ[g.user["role"]]:
            item.pop("bills", None)
            if item["return_case"]:
                item["return_case"].pop("estimate", None)
        return jsonify(item)

    @app.post("/api/<resource>")
    def create(resource):
        if resource not in CREATES:
            raise Problem("功能不存在", 404)
        module, handler, message = CREATES[resource]
        access(module, write=True)
        with session(settings, write=True) as cursor:
            record_id = handler(cursor, g.user, body())
        return jsonify(id=record_id, message=message), 201

    @app.post("/api/<resource>/<int:record_id>/<action>")
    def command(resource, record_id, action):
        target = COMMANDS.get((resource, action))
        if target is None:
            raise Problem("功能不存在", 404)
        module, handler, message = target
        access(module, write=True)
        data = body()
        with session(settings, write=True) as cursor:
            result = handler(cursor, g.user, record_id, data)
        if resource == "users":
            tokens.revoke_user(record_id)
        return jsonify(message=message, result=result)

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="启动本机电脑租赁管理系统")
    parser.add_argument("--port", type=int, default=5001)
    args = parser.parse_args()
    app = create_app()
    print(f"电脑租赁管理系统 http://127.0.0.1:{args.port}", flush=True)
    serve(app, host="127.0.0.1", port=args.port, threads=6)
