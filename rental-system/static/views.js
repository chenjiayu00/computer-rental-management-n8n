import { action, billState, customerNo, esc, kindNames, may, moduleNames, optionList, orderNo, readDate, recordLink, state, statusName, tag, ticketNo, yuan } from "./ui.js";

export const navigation = [
  ["dashboard", "首页工作台", "⌂"], ["assets", "设备管理", "▣"], ["customers", "客户管理", "◇"],
  ["orders", "租赁管理", "▤"], ["delivery", "交付管理", "↗"], ["returns", "续退租管理", "↺"],
  ["tickets", "售后管理", "⚙"], ["finance", "财务管理", "¥"], ["reports", "数据统计", "▥"],
  ["employees", "员工管理", "◇"], ["system", "系统管理", "☷"],
];

export const roleLinks = { assets: "assets", system: "users" };
export const submenus = {
  assets: [["assets", "设备资产"], ["models", "设备型号"], ["asset-intake", "批量入库"]],
  system: [["users", "用户管理"], ["roles", "角色权限"], ["logs", "操作日志"]],
};

const enabled = [["active", "启用"], ["inactive", "停用"]];
const statuses = codes => codes.map(code => [code, statusName(code)]);
export const employeeStatuses = statuses(["on_duty", "on_leave", "departed"]);
const orderStatuses = statuses(["review", "delivery", "renting", "returning", "completed", "cancelled"]);
const activeView = (row, key) => may(key, true) ? action("active", row.active ? "停用" : "启用", row.id, row.active) : "";
const edit = (row, key) => may(key, true) ? action("edit", "编辑", row.id) : "";
const view = row => action("view", "详情", row.id);
const actualOrderStatus = row => row.status === "delivery" && row.shipped_at ? tag("shipped") : tag(row.status);
const orderPeriod = row => `${esc(row.start_on || row.planned_start)} 至 ${esc(row.due_on || "待签收")}`;

export function orderActions(row, scope) {
  const output = [];
  if (scope === "orders" && may("orders", true)) {
    if (row.status === "review") output.push(action("approve", "审核", row.id));
    if (row.status === "review" || (row.status === "delivery" && !row.shipped_at)) output.push(action("cancel-order", "取消订单", row.id, true));
  }
  if (scope === "delivery" && may("delivery", true) && row.status === "delivery") {
    if (row.shipped_at) output.push(action("sign", "登记签收", row.id));
    else output.push(action("allocate", "分配设备", row.id), action("ship", "登记出库", row.id));
  }
  if (scope === "returns") {
    if (may("returns", true)) {
      if (row.status === "renting") output.push(action("renew", "续租", row.id), action("request-return", "申请退租", row.id));
      if (row.return_status === "requested") output.push(action("receive", "登记归还", row.id));
      if (row.return_status === "received") output.push(action("inspect", "归还验收", row.id));
    }
    if (row.return_status === "inspected" && may("finance", true)) output.push(action("settle", "费用结算", row.id));
  }
  return output.join("");
}

const configs = {
  assets: {
    title: "设备管理", create: "设备入库", placeholder: "搜索资产编号、SN、型号或入库批次",
    filters: statuses(["available", "reserved", "rented", "inspection", "repair", "scrap_review", "scrapped"]),
    columns: ["资产编号", "设备型号", "硬件配置", "SN", "月租", "状态", "操作"],
    cells: row => [esc(row.asset_code), esc(`${row.brand} ${row.model}`), esc(`${row.cpu} / ${row.memory_gb} GB / ${row.storage_gb} GB`), esc(row.sn), yuan(row.monthly_rent), tag(row.status),
      rowButtons(view(row), edit(row, "assets"), row.status === "scrap_review" && may("assets", true) ? action("scrap", "审核报废", row.id, true) : "")],
  },
  models: {
    title: "设备型号", section: "assets", create: "新增型号", placeholder: "搜索品牌、型号或编码", filters: enabled,
    columns: ["型号编码", "品牌与型号", "设备类型", "配置", "月租", "押金", "可租 / 总数", "状态", "操作"],
    cells: row => [esc(row.code), esc(`${row.brand} ${row.name}`), esc(row.form_factor), esc(`${row.memory_gb} GB / ${row.storage_gb} GB`), yuan(row.monthly_rent), yuan(row.deposit), `${row.available} / ${row.total_assets}`, tag(row.active ? "active" : "inactive"), rowButtons(view(row), edit(row, "models"), activeView(row, "models"))],
  },
  customers: {
    title: "客户管理", create: "新增客户", placeholder: "搜索客户、联系人或电话", filters: enabled,
    columns: ["客户编号", "客户名称", "客户类型", "联系人", "联系电话", "状态", "操作"],
    cells: row => [customerNo(row.id), esc(row.name), row.kind === "company" ? "企业" : "个人", esc(row.contact), esc(row.phone || "—"), tag(row.active ? "active" : "inactive"), rowButtons(view(row), edit(row, "customers"), activeView(row, "customers"))],
  },
  orders: {
    title: "租赁管理", create: "新建订单", placeholder: "搜索订单、客户或经办员工", filters: orderStatuses,
    columns: ["订单编号", "客户", "台数", "合同租金", "押金", "租赁期间", "经办员工", "状态", "操作"],
    cells: row => [orderNo(row.id), esc(row.customer), row.quantity, yuan(row.contract_rent), yuan(row.deposit), orderPeriod(row),
      recordLink("employees", row.employee_id, row.employee_name), actualOrderStatus(row), rowButtons(view(row), orderActions(row, "orders"))],
  },
  delivery: {
    title: "交付管理", placeholder: "搜索订单编号或客户", filters: statuses(["delivery", "renting", "returning", "completed"]),
    columns: ["订单编号", "客户", "交付台数", "出库时间", "经办员工", "签收人", "状态", "操作"],
    cells: row => [orderNo(row.id), esc(row.customer), row.quantity, esc(readDate(row.shipped_at)), recordLink("employees", row.employee_id, row.employee_name),
      esc(row.receiver || "—"), actualOrderStatus(row), rowButtons(view(row), orderActions(row, "delivery"))],
  },
  returns: {
    title: "续退租管理", placeholder: "搜索订单编号或客户", filters: [["due", "7 天内到期"], ["overdue", "已逾期"], ...statuses(["renting", "returning", "completed"])],
    columns: ["订单编号", "客户", "台数", "到期日", "订单状态", "退租进度", "操作"],
    cells: row => [orderNo(row.id), esc(row.customer), row.quantity, esc(readDate(row.due_on)), tag(row.status), row.return_status ? tag(row.return_status) : "—", rowButtons(view(row), orderActions(row, "returns"))],
  },
  tickets: {
    title: "售后管理", create: "报修登记", placeholder: "搜索资产、工单、客户或员工", filters: statuses(["pending", "assigned", "working", "confirm", "completed", "cancelled"]),
    columns: ["工单编号", "设备资产", "故障描述", "售后方式", "技术人员", "状态", "操作"],
    cells: row => [ticketNo(row.id), esc(`${row.asset_code} ${row.model}`), esc(row.description), row.mode === "remote" ? "远程支持" : "现场 / 送修",
      recordLink("employees", row.employee_id, row.technician), tag(row.status), rowButtons(view(row), ticketActions(row))],
  },
  finance: {
    title: "财务管理", placeholder: "搜索订单编号、客户或账单说明", filters: [["rent", "租金"], ["deposit", "押金"], ["extra", "额外应收"], ["refund", "应退押金"], ...statuses(["outstanding", "paid", "closed"])],
    columns: ["账单编号", "订单编号", "客户", "费用类型", "账单金额", "已登记金额", "状态", "操作"],
    cells: row => [`F-${String(row.id).padStart(5, "0")}`, orderNo(row.order_id), esc(row.customer), esc(kindNames[row.kind]), yuan(row.amount), yuan(row.paid), tag(billState(row)), rowButtons(view(row), may("finance", true) && !row.closed && Number(row.paid) < Number(row.amount) ? action("payment", row.kind === "refund" ? "登记退款" : "登记收款", row.id) : "")],
  },
  employees: {
    title: "员工管理", create: "新增员工", placeholder: "搜索工号、姓名或职位", filters: employeeStatuses,
    columns: ["员工工号", "姓名", "职位", "工作状态", "操作"],
    cells: row => [recordLink("employees", row.id, row.employee_no), esc(row.name), esc(row.position), tag(row.status),
      rowButtons(view(row), edit(row, "employees"))],
  },
  users: {
    title: "用户管理", section: "system", create: "新增账号", placeholder: "搜索账号或显示名称", filters: enabled,
    columns: ["登录账号", "显示名称", "角色", "关联员工", "状态", "操作"],
    cells: row => [esc(row.username), esc(row.display_name), esc(roleTitles[row.role]),
      recordLink("employees", row.employee_id, row.employee_name), row.employee_status === "departed" ? tag("departed") : tag(row.active ? "active" : "inactive"),
      rowButtons(edit(row, "system"), row.mysql_login || row.id === state.user?.id ? "" : activeView(row, "system"))],
  },
  logs: {
    title: "操作日志", section: "system", placeholder: "搜索操作人、动作或说明", filters: [],
    columns: ["时间", "操作人", "业务模块", "记录编号", "动作", "说明"],
    cells: row => [esc(row.created_at), esc(row.operator), esc(moduleNames[row.subject] ?? row.subject), row.record_id, esc(row.action), esc(row.detail || "—")],
  },
};

export const pages = configs;
export const roleTitles = { admin: "系统管理员", operator: "运营人员", warehouse: "仓库管理员", technician: "售后技术人员", finance: "财务人员", manager: "企业管理人员" };

export function ticketActions(row) {
  if (!may("tickets", true)) return "";
  const statusesWithAction = { pending: ["accept", "受理分配"], assigned: ["start", "开始处理"], working: ["report", "提交结果"], confirm: ["close", "确认关闭"] };
  const current = statusesWithAction[row.status];
  return current ? action(current[0], current[1], row.id) + action("cancel-ticket", "取消", row.id, true) : "";
}

const rowButtons = (...controls) => `<div class="row-actions">${controls.join("")}</div>`;

export function listShell(page, preferences) {
  const item = configs[page];
  return `<form id="filter" class="toolbar" role="search" aria-label="${esc(item.title)}查询">
    <label>关键词<input type="search" name="keyword" value="${esc(preferences.keyword)}" placeholder="${esc(item.placeholder)}" maxlength="160"></label>
    ${item.filters.length ? `<label>筛选<select name="status">${optionList([["all", "全部"], ...item.filters], preferences.status)}</select></label>` : ""}
    <button class="button primary" type="submit">查询</button><button class="button" type="button" data-action="reset">重置</button>
    </form><div id="results"></div>`;
}

export function listTable(page, payload) {
  const item = configs[page];
  const rows = payload.rows.length ? payload.rows.map(row => `<tr>${item.cells(row).map(value => `<td>${value}</td>`).join("")}</tr>`).join("")
    : `<tr><td colspan="${item.columns.length}" class="empty">暂无符合条件的记录</td></tr>`;
  return `<section class="card"><div class="table-scroll"><table class="list-table" aria-label="${esc(item.title)}">
    <thead><tr>${item.columns.map(column => `<th scope="col">${esc(column)}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table></div>
    <footer class="table-footer"><span>共 ${payload.total} 条</span><div class="inline-actions">
      <button class="button" type="button" data-action="previous"${payload.page <= 1 ? " disabled" : ""}>上一页</button>
      <span>${payload.page} / ${payload.pages}</span>
      <button class="button" type="button" data-action="next"${payload.page >= payload.pages ? " disabled" : ""}>下一页</button>
    </div></footer></section>`;
}

export function renderTabs(page, section) {
  const links = submenus[section];
  if (!links) return "";
  return `<nav class="subnav" aria-label="子菜单">${links.filter(([key]) => (key !== "models" || may("models")) && (key !== "asset-intake" || may("assets", true)))
    .map(([key, label]) => `<a href="#${key}"${key === page ? ' aria-current="page"' : ""}>${esc(label)}</a>`).join("")}</nav>`;
}

function metric(label, value, highlighted = false) {
  return `<div class="card stat${highlighted ? " stat-highlight" : ""}"><dt><span aria-hidden="true"></span>${label}</dt><dd>${value}</dd></div>`;
}

export function dashboard(data) {
  const tasks = [["待审核订单", data.review, "orders"], ["待交付订单", data.delivery, "delivery"],
    ["7 天内到期", data.due, "returns"], ["逾期未归还", data.overdue, "returns"], ["待处理工单", data.open_tickets, "tickets"]];
  const links = [["assets", "设备入库", true], ["orders", "新建订单", true], ["tickets", "报修登记", true],
    ["returns", "续退租处理"], ["employees", "员工管理"]];
  return `<dl class="stats" aria-label="业务指标">
    ${metric("资产总数", data.assets_total, true)}${metric("在库可租", data.available)}${metric("租赁中", data.rented)}
    ${metric("出租率", `${data.utilization}%`)}${data.rent !== null ? metric("实收租金", yuan(data.rent)) : ""}${metric("待处理工单", data.open_tickets)}
    </dl>
    <div class="dashboard-grid">
      <section class="card card-inner"><div class="card-heading"><h2>近 7 天业务趋势</h2><label>指标 <select id="trend-mode"><option value="orders">新增订单</option>${data.rent !== null ? '<option value="rent">实收租金</option>' : ""}</select></label></div>
        <p class="chart-unit" id="trend-unit">新增订单（单）</p><canvas class="chart" id="trend-chart" role="img" aria-label="近 7 天新增订单趋势（单）"></canvas></section>
      <section class="card card-inner"><div class="card-heading"><h2>待处理业务</h2></div><div class="task-list">
        ${tasks.filter(([, , target]) => may(target)).map(([label, number, target]) => `<a class="task" href="#${target}" data-task="${esc(label)}">${label}<strong>${number}</strong></a>`).join("") || '<p class="muted">暂无可查看的业务待办</p>'}
      </div></section>
    </div>
    <section class="card card-inner shortcuts"><div class="card-heading"><h2>快捷入口</h2></div><div class="shortcut-links">
      ${links.filter(([key]) => may(key)).map(([target, label, create]) => `<a href="#${target}"${create && may(target, true) ? ` data-quick-create="${target}"` : ""}>${label}<span aria-hidden="true">↗</span></a>`).join("") || '<p class="muted">暂无操作入口</p>'}
    </div></section>`;
}

export function reports(data, days) {
  const group = (heading, rows, name, value) => `<section class="card card-inner"><div class="card-heading"><h2>${heading}</h2></div><dl class="report-list">
    ${rows.map(row => `<div><dt>${esc(name(row))}</dt><dd>${value(row)}</dd></div>`).join("") || '<p class="muted">该时段暂无记录</p>'}</dl></section>`;
  return `<div class="toolbar"><label>统计周期<select id="report-days">${optionList([[7, "近 7 天"], [30, "近 30 天"], [90, "近 90 天"]], days)}</select></label></div>
    <section class="card card-inner"><div class="card-heading"><h2>租金实收趋势</h2><span class="muted">近 ${days} 天</span></div>
      <p class="chart-unit" id="trend-unit">实收租金（元）</p><canvas class="chart" id="trend-chart" role="img" aria-label="实收租金趋势（元）"></canvas></section>
    <div class="report-grid">
      ${group("当前资产状态", data.asset_groups, row => statusName(row.status), row => `${row.count} 台`)}
      ${group("订单状态", data.order_groups, row => statusName(row.status), row => `${row.count} 单`)}
      ${group("款项分类", data.income_groups, row => kindNames[row.kind], row => yuan(row.amount))}
      ${group("售后工单", data.ticket_groups, row => statusName(row.status), row => `${row.count} 单 · ${yuan(row.cost)}`)}
    </div>`;
}

export const trendMetrics = { orders: { name: "新增订单", unit: "单" }, rent: { name: "实收租金", unit: "元" } };

export function drawTrend(canvas, trend, key) {
  const { width, height } = canvas.getBoundingClientRect();
  if (width < 30 || height < 30) return;
  const scale = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  ctx.scale(scale, scale);
  const values = trend.map(point => Number(point[key] || 0));
  const max = Math.max(1, ...values);
  const steps = Math.max(1, Math.ceil(max / 4));
  const ceiling = steps * 4;
  const left = Math.min(100, Math.max(32, String(ceiling).length * 8 + 10));
  const right = width - 24, top = 15, base = height - 30;
  ctx.font = '12px "Microsoft YaHei UI", system-ui, sans-serif';
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  for (let tick = 0; tick <= 4; tick++) {
    const y = base - (base - top) * (tick / 4);
    ctx.fillStyle = "#546b84";
    ctx.fillText(String(steps * tick), left - 9, y);
    ctx.strokeStyle = "#e0e8f1";
    ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(right, y); ctx.stroke();
  }
  const points = values.map((value, i) => ({ x: left + (right - left) * i / Math.max(1, values.length - 1), y: base - (base - top) * value / ceiling }));
  const interval = Math.max(1, Math.ceil(trend.length / Math.max(3, Math.floor(width / 63))));
  ctx.textAlign = "center";
  ctx.fillStyle = "#546b84";
  points.forEach(({x}, i) => { if (i % interval === 0) ctx.fillText(trend[i].label, x, base + 16); });
  ctx.beginPath();
  points.forEach(({x, y}, index) => index ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
  ctx.strokeStyle = "#1677ff";
  ctx.lineWidth = 2;
  ctx.stroke();
  if (points.length <= 12) {
    ctx.fillStyle = "#1677ff";
    for (const {x, y} of points) { ctx.beginPath(); ctx.arc(x, y, 3.2, 0, Math.PI * 2); ctx.fill(); }
  }
  const { name, unit } = trendMetrics[key];
  canvas.setAttribute("aria-label", `${name}（${unit}），${trend.map((point, i) => `${point.label} ${values[i]}`).join("，")}`);
}
