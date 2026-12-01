import argparse
import json
import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import urlopen

from rental_db import session
from security import load_settings


ROOT = Path(__file__).resolve().parent
COMPOSE = ROOT.parent / "n8n"
OUTPUT = COMPOSE / "通知监控"
LOCAL_ZONE = timezone(timedelta(hours=8))
HIDDEN = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

WORKFLOWS = {
    "RtlDueDemo7fQm19": "租期到期与逾期",
    "RtlReviewLive01Q": "新订单待审核",
    "RtlDeliveryMsg01": "审核与交付",
    "RtlReturnsMsg01": "退租与财务",
    "RtlSupportMsg01": "售后工单",
    "RtlIntakeMsg01": "批量入库",
}

N8N_QUERY = """
const fs = require('node:fs');
const {DatabaseSync} = require('node:sqlite');
const root = '/usr/local/lib/node_modules/n8n/node_modules/.pnpm';
const parser = require(root + '/' + fs.readdirSync(root).find(name => name.startsWith('flatted@')) + '/node_modules/flatted');
const db = new DatabaseSync('/home/node/.n8n/database.sqlite', {readOnly:true});
const ids = __WORKFLOW_IDS__;
const status = db.prepare('SELECT active FROM workflow_entity WHERE id=?');
const schedule = db.prepare('SELECT enabled FROM scheduled_job WHERE ownerId=? OR payload LIKE ?');
const executions = db.prepare(
  "SELECT e.status,d.data FROM execution_entity e LEFT JOIN execution_data d ON d.executionId=e.id " +
  "WHERE e.workflowId=? AND e.mode NOT IN ('manual','cli') AND e.status IN ('success','error','crashed') " +
  "ORDER BY e.id DESC LIMIT 1");
console.log(JSON.stringify(ids.map(id => {
  const row = status.get(id);
  const schedules = schedule.all(id, '%' + id + '%');
  const latest = executions.get(id);
  const failed = latest && latest.status !== 'success';
  let error;
  if (failed && latest.data) {
    try {
      const data = parser.parse(latest.data);
      error = (data.resultData || data.data?.resultData)?.error;
    } catch {}
  }
  return {id, found: Boolean(row), active: row?.active===1,
    scheduled: schedules.some(job=>job.enabled===1), error: failed ? {
      node: error?.node?.name, code: error?.httpCode || error?.code || error?.name
    } : null};
})));
""".replace("__WORKFLOW_IDS__", json.dumps(list(WORKFLOWS)))

DELIVERY_QUERY = """
const {DatabaseSync} = require('node:sqlite');
const db = new DatabaseSync('/home/node/.n8n/reminders.sqlite', {readOnly:true});
console.log(JSON.stringify(db.prepare(
  "SELECT CASE WHEN status='sending' THEN 'uncertain' ELSE status END AS kind, COUNT(*) AS count " +
  "FROM delivery WHERE scope='live' AND (status IN ('failed','uncertain') OR " +
  "(status='sending' AND updated_at < strftime('%Y-%m-%dT%H:%M:%fZ','now','-15 minutes'))) " +
  "GROUP BY kind ORDER BY kind"
).all()));
"""


def docker(*arguments, input_text=None):
    executable = shutil.which("docker") or r"E:\DockerDesktop\resources\bin\docker.exe"
    result = subprocess.run(
        [executable, "compose", *arguments], cwd=COMPOSE, input=input_text,
        capture_output=True, encoding="utf-8", errors="replace", timeout=9,
        creationflags=HIDDEN,
    )
    if result.returncode:
        raise OSError("Docker 命令执行失败")
    return result.stdout.strip()


def container_state():
    raw = docker("ps", "--all", "--format", "json")
    rows = json.loads(raw) if raw.startswith("[") else [json.loads(line) for line in raw.splitlines() if line.strip()]
    return {row["Service"]: row for row in rows}


def container_query(service, source):
    return json.loads(docker("exec", "-T", service, "node", "-", input_text=source))


def http_ready(url):
    try:
        with urlopen(url, timeout=3) as response:
            return response.status == 200
    except (OSError, ValueError):
        return False


def collect():
    lines = []
    problems = {}
    checked = {"local"}

    def note(label, text):
        lines.append(f"{label}  {text}")

    def issue(identifier, label, detail, threshold=2, group="local"):
        note(label, f"异常 · {detail}")
        problems[identifier] = {"label": label, "detail": detail, "threshold": threshold, "group": group}

    if http_ready("http://127.0.0.1:5001/"):
        note("租赁系统", "正常")
    else:
        issue("flask", "租赁系统", "5001 端口没有响应")
    if http_ready("http://127.0.0.1:5002/healthz"):
        note("业务通知读取接口", "正常")
    else:
        issue("event-api", "业务通知读取接口", "5002 端口没有响应")
    try:
        with session(load_settings()) as cursor:
            cursor.execute("SELECT 1 AS ok")
            if cursor.fetchone()["ok"] != 1:
                raise OSError("MySQL 检查结果异常")
    except Exception:
        issue("mysql", "MySQL", "本机只读连接不可用")
    else:
        note("MySQL", "正常")

    try:
        containers = container_state()
    except (OSError, ValueError, subprocess.SubprocessError):
        issue("docker", "Docker", "无法读取本机 Compose 项目")
        return lines, problems, checked
    note("Docker", "正常")
    checked.add("containers")

    def running(service, label):
        entry = containers.get(service, {})
        state = entry.get("State")
        if state == "running":
            note(label, "运行中")
            return True
        if state in {"paused", "created"} or (state == "exited" and entry.get("ExitCode") == 0):
            note(label, "已暂停或停止")
        else:
            issue(service, label, f"容器状态 {state or '不存在'}", group="containers")
        return False

    if running("n8n", "n8n"):
        checked.add("n8n")
        if not http_ready("http://127.0.0.1:5678/healthz"):
            issue("n8n-http", "n8n", "5678 端口没有响应", group="n8n")
        try:
            rows = container_query("n8n", N8N_QUERY)
        except (OSError, ValueError, subprocess.SubprocessError):
            issue("n8n-status", "n8n", "无法读取工作流调度或执行记录", group="n8n")
        else:
            for row in rows:
                key = row["id"]
                label = WORKFLOWS[key]
                checked.add(key)
                if not row["found"]:
                    issue(f"missing:{key}", label, "找不到工作流", group=key)
                elif not row["active"]:
                    note(label, "已取消发布")
                    continue
                elif not row["scheduled"]:
                    issue(f"schedule:{key}", label, "已发布的定时任务未注册", group=key)
                else:
                    note(label, "定时已启用")
                error = row["error"]
                if error:
                    node = error.get("node") or "节点未记录"
                    code = error.get("code") or "执行异常"
                    issue(f"execution:{key}", label, f"最近一次自动执行失败 · {node} · {code}", 1, group=key)

    if running("reminder-state", "邮件发送记录服务"):
        checked.add("delivery-status")
        try:
            deliveries = container_query("reminder-state", DELIVERY_QUERY)
        except (OSError, ValueError, subprocess.SubprocessError):
            issue("delivery-status", "邮件发送记录", "无法查询正式投递状态", group="delivery-status")
        else:
            checked.add("deliveries")
            if not deliveries:
                note("正式邮件投递", "没有失败或待核对的记录")
            for row in deliveries:
                detail = "明确失败" if row["kind"] == "failed" else "结果待核对"
                issue(f"delivery:{row['kind']}", "正式邮件投递", f"{row['count']} 条{detail}", 1, group="deliveries")
    return lines, problems, checked


def transition(previous, observed, checked):
    current, alerts, recovered = {}, [], []
    for key, issue in observed.items():
        old = previous.get(key, {})
        streak = old.get("checks", 0) + 1
        announced = old.get("announced", False) or streak >= issue["threshold"]
        current[key] = {**issue, "checks": streak, "announced": announced}
        if announced and not old.get("announced"):
            alerts.append(issue)
    for key, issue in previous.items():
        if key in current:
            continue
        if issue["group"] not in checked:
            if issue.get("announced"):
                current[key] = issue
        elif issue.get("announced"):
            recovered.append(issue)
    return current, alerts, recovered


def atomic_write(path, text):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def popup(alerts):
    if not alerts or os.name != "nt":
        return
    summary = "\n".join(f"{issue['label']}  {issue['detail']}" for issue in alerts[:4])
    message = summary + "\n\n完整记录  " + str(OUTPUT / "告警.log")
    shell = "$s = New-Object -ComObject WScript.Shell; [void]$s.Popup($env:RENTAL_HEALTH_MESSAGE,15,'电脑租赁通知告警',48)"
    subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", shell],
        env={**os.environ, "RENTAL_HEALTH_MESSAGE": message},
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=HIDDEN,
    )


def main():
    parser = argparse.ArgumentParser(description="租赁通知本机健康检查")
    parser.add_argument("--preview", action="store_true", help="只输出本次检查")
    args = parser.parse_args()
    lines, observed, checked = collect()
    clock = datetime.now(LOCAL_ZONE).strftime("%Y-%m-%d %H:%M:%S")
    report = f"电脑租赁通知检查\n检查时间  {clock}（上海时间）\n\n" + "\n".join(lines) + "\n"
    if args.preview:
        print(report, end="")
        return

    OUTPUT.mkdir(parents=True, exist_ok=True)
    state_path = OUTPUT / "state.json"
    try:
        previous = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previous = {}
    current, alerts, recovered = transition(previous, observed, checked)
    atomic_write(OUTPUT / "状态.txt", report)
    with (OUTPUT / "告警.log").open("a", encoding="utf-8") as history:
        for status, changes in (("告警", alerts), ("恢复", recovered)):
            for issue in changes:
                history.write(f"{clock}  {status}  {issue['label']}  {issue['detail']}\n")
    atomic_write(state_path, json.dumps(current, ensure_ascii=False))
    popup(alerts)


if __name__ == "__main__":
    main()

