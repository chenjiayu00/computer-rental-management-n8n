export const state = { user: null };
export const byId = id => document.getElementById(id);
export const may = (module, write = false) => state.user?.[write ? "write" : "read"].includes(module) ?? false;
export const esc = value => String(value ?? "").replace(/[&<>"']/g, x => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[x]);
export const readDate = value => value || "—";
export const orderNo = id => `R-${String(id).padStart(6, "0")}`;
export const ticketNo = id => `W-${String(id).padStart(6, "0")}`;
export const intakeNo = id => `RK-${String(id).padStart(6, "0")}`;
export const customerNo = id => `C-${String(id).padStart(5, "0")}`;
export const yuan = value => value == null ? "—" : `¥${Number(value).toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

const labels = {
  available: ["在库可租", "success"], reserved: ["已预留", "info"], rented: ["租赁中", "info"],
  inspection: ["待验收", "warning"], repair: ["维修中", "warning"], scrap_review: ["报废审核", "danger"], scrapped: ["已报废", ""],
  review: ["待审核", "warning"], delivery: ["待交付", "info"], renting: ["租赁中", "success"], returning: ["待归还", "warning"],
  completed: ["已完成", "success"], cancelled: ["已取消", ""],
  shipped: ["已出库", "info"], received: ["已归还", "info"], returned: ["已验收", "success"], released: ["已释放", ""],
  requested: ["待归还", "warning"], inspected: ["待结算", "warning"], settled: ["已结算", "success"],
  pending: ["待受理", "warning"], assigned: ["待处理", "info"], working: ["处理中", "info"], confirm: ["待确认", "warning"],
  active: ["启用", "success"], inactive: ["停用", ""], paid: ["已结清", "success"], partial: ["部分登记", "info"],
  outstanding: ["待登记", "warning"], closed: ["已结算", ""],
  on_duty: ["在岗", "success"], on_leave: ["休假", "warning"], departed: ["离职", ""],
};
export const kindNames = { rent: "租金", deposit: "押金", extra: "额外应收", refund: "应退押金" };
export const methodNames = { bank: "银行转账", cash: "现金", offline: "其他线下方式" };
export const moduleNames = { assets: "设备管理", models: "设备型号", customers: "客户管理", orders: "租赁管理", delivery: "交付管理", returns: "续退租管理", tickets: "售后管理", finance: "财务管理", reports: "数据统计", employees: "员工管理", system: "系统管理" };
export const statusName = name => labels[name]?.[0] ?? name;
export function tag(name) {
  const [label, style] = labels[name] ?? [name, ""];
  return `<span class="status-tag ${style}">${esc(label)}</span>`;
}
export const billState = row => Number(row.paid) >= Number(row.amount) ? "paid" : row.closed ? "closed" : Number(row.paid) ? "partial" : "outstanding";

let noticeTimer;
export function notice(message, error = false) {
  const target = byId("notice");
  clearTimeout(noticeTimer);
  target.textContent = message;
  target.classList.toggle("error", error);
  target.hidden = false;
  noticeTimer = setTimeout(() => { target.hidden = true; }, 4400);
}

export async function api(path, { method = "GET", data, signal } = {}) {
  const headers = { Accept: "application/json" };
  const multipart = data instanceof FormData;
  if (data !== undefined && !multipart) headers["Content-Type"] = "application/json";
  let response;
  try {
    response = await fetch(`/api${path}`, { method, headers, signal, body: multipart ? data : JSON.stringify(data) });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error("暂时无法连接电脑租赁管理系统");
  }
  const payload = await response.json().catch(() => null);
  if (!response.ok || payload == null) {
    if (response.status === 401 && state.user && !path.startsWith("/auth/")) document.dispatchEvent(new Event("rental:expired"));
    const error = new Error(payload?.message || "请求未完成，请重试");
    error.payload = payload;
    throw error;
  }
  return payload;
}

export async function save(path, data = {}) {
  const response = await api(path, { method: "POST", data });
  document.dispatchEvent(new Event("rental:updated"));
  return response.message;
}

export function action(key, label, id = "", danger = false) {
  return `<button type="button" class="quiet${danger ? " danger" : ""}" data-action="${esc(key)}" data-id="${esc(id)}">${esc(label)}</button>`;
}

export function recordLink(page, id, label) {
  return id && may(page) ? `<a class="record-link" href="#${esc(page)}" data-record-page="${esc(page)}" data-id="${esc(id)}">${esc(label)}</a>`
    : esc(label || "—");
}

export function optionList(options, value) {
  return options.map(([key, label]) => `<option value="${esc(key)}"${String(key) === String(value) ? " selected" : ""}>${esc(label)}</option>`).join("");
}

export function field(key, label, { value = "", type = "text", options, required = true, full = false, min, max, step, limit, autocomplete } = {}) {
  const name = esc(key);
  const req = required ? " required" : "";
  const classes = full ? ' class="full"' : "";
  if (options) return `<label${classes}>${esc(label)}<select name="${name}"${req}>${optionList(options, value)}</select></label>`;
  if (type === "textarea") return `<label${classes}>${esc(label)}<textarea name="${name}" maxlength="${limit || 500}"${req}>${esc(value)}</textarea></label>`;
  if (type === "checkbox") return `<label class="check${full ? " full" : ""}"><input name="${name}" type="checkbox"${value ? " checked" : ""}>${esc(label)}</label>`;
  const completion = autocomplete ?? (type === "password" ? "new-password" : "");
  return `<label${classes}>${esc(label)}<input name="${name}" type="${esc(type)}" value="${esc(value)}"${req}${min !== undefined ? ` min="${min}"` : ""}${max !== undefined ? ` max="${max}"` : ""}${step ? ` step="${step}"` : ""}${limit ? ` maxlength="${limit}"` : ""}${completion ? ` autocomplete="${esc(completion)}"` : ""}></label>`;
}

export const formGrid = content => `<div class="form-grid">${content}</div>`;
export function facts(rows) {
  return `<dl class="facts">${rows.map(([key, value]) => `<div><dt>${esc(key)}</dt><dd>${esc(value || value === 0 ? value : "—")}</dd></div>`).join("")}</dl>`;
}

export function detailTable(columns, rows, firstCell = value => esc(value ?? "—")) {
  if (!rows.length) return '<p class="muted">暂无记录</p>';
  return `<div class="table-scroll detail-table"><table class="list-table"><thead><tr>${columns.map(label => `<th scope="col">${esc(label)}</th>`).join("")}</tr></thead><tbody>${rows.map(row => `<tr>${row.map((value, index) => `<td>${index === 0 ? firstCell(value) : esc(value ?? "—")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

const modal = byId("modal");
const form = byId("modal-form");
let onSubmit = null;
let busy = false;

export function openDialog(title, content, { submit, label = "保存", wide = false, danger = false, back, opened } = {}) {
  modal.classList.toggle("wide", wide);
  byId("modal-title").textContent = title;
  byId("modal-content").innerHTML = content;
  byId("modal-error").hidden = true;
  onSubmit = submit ?? null;
  byId("modal-actions").innerHTML = `<button class="button" type="button" id="modal-cancel">${submit ? "取消" : "关闭"}</button>` +
    (back ? '<button class="button" type="button" id="modal-back">上一步</button>' : "") +
    (submit ? `<button class="button ${danger ? "danger" : "primary"}" type="submit">${esc(label)}</button>` : "");
  byId("modal-cancel").onclick = closeDialog;
  if (back) byId("modal-back").onclick = back;
  if (!modal.open) modal.showModal();
  modal.scrollTop = 0;
  const focusTarget = danger ? byId("modal-cancel") : modal.querySelector("input:not([type=hidden]), select, textarea") || byId("modal-close");
  focusTarget.focus();
  if (opened) opened(byId("modal-content"), form);
}

export function closeDialog() {
  if (!busy && modal.open) modal.close();
}

export function dismissDialog() {
  if (modal.open) modal.close();
}

byId("modal-close").onclick = closeDialog;
modal.addEventListener("cancel", event => { if (busy) event.preventDefault(); });
form.addEventListener("submit", async event => {
  event.preventDefault();
  if (busy || !onSubmit) return;
  const errorArea = byId("modal-error");
  errorArea.hidden = true;
  busy = true;
  const button = form.querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    const result = await onSubmit(Object.fromEntries(new FormData(form)), form);
    if (result !== false) {
      dismissDialog();
      if (result) notice(result);
    }
  } catch (error) {
    if (modal.open) {
      errorArea.textContent = error.message;
      errorArea.hidden = false;
    }
  } finally {
    busy = false;
    button.disabled = false;
  }
});

export function isoToday() {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date());
  return ["year", "month", "day"].map(name => parts.find(item => item.type === name).value).join("-");
}
