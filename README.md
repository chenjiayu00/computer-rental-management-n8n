# 电脑租赁管理系统与 n8n 工作流

电脑租赁管理系统用 Flask、MySQL 和 Axure 展示从设备入库、订单审核和签收，到续租、退租验收及费用结算的流程。n8n 根据订单状态和岗位待办生成通知，并记录投递结果。

## 项目内容

- [产品需求文档（PRD）](docs/PRD.md)说明订单全流程、岗位权限、n8n 通知规则和验收用例。
- [租赁管理系统](rental-system/)包含源码、数据库建表和迁移代码、Windows 启动脚本及 Axure 交互原型。
- [批量入库演示资料](rental-system/导入资料/)包含 200 台演示设备的 CSV 和批次截图。
- [n8n 工作流](n8n/)包含待审核提醒、租期到期和逾期提醒，以及审核与交付、退租与财务、售后、批量入库四类通知。测试及预览版本也可导入查看。

## 本地运行

1. 在 Windows 安装 Python 并启动 MySQL 8.0。运行 [系统启动脚本](rental-system/启动电脑租赁管理系统.cmd)，按提示初始化，随后用浏览器打开 `http://127.0.0.1:5001/`。模块和演示数据见[系统说明](rental-system/README.md)。
2. 在 `n8n` 目录运行 `docker compose up -d`，然后打开 `http://127.0.0.1:5678/`。Compose 同时启动记录防重复投递状态的 `reminder-state` 服务。
3. 在 n8n 导入对应 JSON。`租赁四类通知工作流.json` 含四个工作流，可用 [n8n 命令行](https://docs.n8n.io/hosting/cli-commands/#workflows)批量导入。导入副本默认停用，待配置完成后先手动预览，再按需启用定时或事件入口。

## 配置通知

| 读取节点 | n8n Header Auth 的 Header Name | 密钥文件 |
| --- | --- | --- |
| 读取待审核订单 | `X-Rental-Automation-Token` | `instance/n8n-order-review.bin` |
| 读取租期提醒候选 | `X-Rental-Automation-Token` | `instance/n8n-reminders.bin` |
| 读取四类业务事件 | `X-Rental-Event-Read-Key` | `instance/n8n-workflow-events.bin` |

首次配置时，在系统启动脚本已完成初始化的 `rental-system` 目录运行以下 PowerShell。它使用项目的 Windows 加密方式为缺失的文件生成密钥，并在本机终端显示对应的 Header Value。

```powershell
@'
from secrets import token_urlsafe
from rental_workflow_events import event_token_path
from security import protect_bytes, reminder_token_path, review_token_path

for path in (review_token_path(), reminder_token_path(), event_token_path()):
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(protect_bytes(token_urlsafe(32).encode()))
    print(f'{path.name}: {protect_bytes(path.read_bytes(), decrypt=True).decode()}')
'@ | .\.venv\Scripts\python.exe -X utf8 -
```

配置读取节点的 Header Auth，重启系统启动脚本以启动四类业务事件服务。邮箱节点需要绑定自己的 SMTP 凭据。把邮件节点中的 `sender@example.com`、`recipient@example.com` 改成使用的邮箱，并同步更新投递结果节点中的收件人地址。读取 URL 的 `after_id` 默认为 `0`，可按要处理的订单或业务事件范围设置起点。
