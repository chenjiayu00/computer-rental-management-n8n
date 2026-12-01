import { api, byId, dismissDialog, esc, may, moduleNames, notice, state } from "./ui.js";
import { dashboard, drawTrend, listShell, listTable, navigation, pages, renderTabs, reports, roleLinks, trendMetrics } from "./views.js";
import { flow } from "./flows.js";
import { avatarDialog, passwordDialog, renderAccount } from "./account.js";
import { mountIntake } from "./intake.js";

const workspace = byId("workspace");
const login = byId("login-form");
const passwordToggle = byId("password-toggle");
const accountMenu = byId("account-menu");
const preferences = {};
let activePage = "dashboard";
let controller;
let chartObserver;
let reportDays = "7";
let defaultUsername = "root";

function currentPreferences(page = activePage) {
  return preferences[page] ??= { keyword: "", status: "all", page: 1 };
}

function showPassword(visible) {
  login.elements.password.type = visible ? "text" : "password";
  passwordToggle.textContent = visible ? "隐藏密码" : "显示密码";
  passwordToggle.setAttribute("aria-pressed", String(visible));
}

function showLogin(message = "") {
  controller?.abort();
  chartObserver?.disconnect();
  dismissDialog();
  state.user = null;
  accountMenu.open = false;
  workspace.replaceChildren();
  byId("shell").hidden = true;
  byId("startup").hidden = true;
  byId("login-screen").hidden = false;
  login.elements.username.value = defaultUsername;
  login.elements.password.value = "";
  showPassword(false);
  const error = byId("login-error");
  error.hidden = !message;
  error.textContent = message;
  document.title = "登录 · 电脑租赁管理系统";
  login.elements.password.focus();
}

function showWorkspace(user) {
  state.user = user;
  byId("login-screen").hidden = true;
  byId("startup").hidden = true;
  byId("shell").hidden = false;
  renderAccount(user);
  void route();
}

login.addEventListener("submit", async event => {
  event.preventDefault();
  const target = byId("login-error");
  const button = login.querySelector('button[type="submit"]');
  target.hidden = true;
  button.disabled = true;
  button.textContent = "正在登录…";
  try {
    const result = await api("/auth/login", { method: "POST", data: Object.fromEntries(new FormData(login)) });
    login.elements.password.value = "";
    showWorkspace(result.user);
  } catch (error) {
    target.textContent = error.message;
    target.hidden = false;
    login.elements.password.focus();
  } finally {
    button.disabled = false;
    button.textContent = "登录";
  }
});

passwordToggle.onclick = () => showPassword(login.elements.password.type === "password");

byId("sign-out").onclick = async () => {
  try {
    await api("/auth/logout", { method: "POST", data: {} });
    showLogin();
  } catch (error) {
    notice(error.message, true);
  }
};

byId("change-password").onclick = () => {
  accountMenu.open = false;
  passwordDialog(message => {
    showLogin();
    notice(message);
  });
};

byId("change-avatar").onclick = () => {
  accountMenu.open = false;
  avatarDialog(state.user, user => {
    state.user = user;
    renderAccount(user);
  });
};

document.addEventListener("pointerdown", event => {
  if (accountMenu.open && !accountMenu.contains(event.target)) accountMenu.open = false;
});

accountMenu.addEventListener("keydown", event => {
  if (event.key === "Escape" && accountMenu.open) {
    accountMenu.open = false;
    accountMenu.querySelector("summary").focus();
  }
});

document.addEventListener("rental:expired", () => showLogin("登录已失效，请重新登录。"));

const sectionFor = page => pages[page]?.section ?? ({ roles: "system", "asset-intake": "assets" }[page] ?? page);

function requestedPage() {
  const hash = location.hash.slice(1);
  const actual = Object.hasOwn(roleLinks, hash) ? roleLinks[hash] : hash;
  if (actual === "asset-intake" && may("assets", true)) return actual;
  if (actual !== "dashboard" && (Object.hasOwn(pages, actual) || actual === "roles" || actual === "reports") && may(sectionFor(actual))) return actual;
  return "dashboard";
}

function navFor(page) {
  const section = sectionFor(page);
  byId("navigation").innerHTML = navigation.filter(([key]) => key === "dashboard" || may(key)).map(([key, title, icon]) =>
    `<a href="#${key}"${key === section ? ' aria-current="page"' : ""}><span class="nav-icon" aria-hidden="true">${icon}</span>${title}</a>`).join("");
  const heading = pages[page]?.title ?? ({ roles: "角色权限", reports: "数据统计", "asset-intake": "批量入库" }[page] ?? "首页工作台");
  document.title = `${heading} · 电脑租赁管理系统`;
  const trail = page === "dashboard" ? '<span aria-current="page">首页工作台</span>' :
    `<a href="#dashboard">首页工作台</a><span aria-hidden="true">›</span>${section !== page ? `<a href="#${section}">${esc(moduleNames[section])}</a><span aria-hidden="true">›</span>` : ""}<span aria-current="page">${esc(heading)}</span>`;
  byId("breadcrumbs").innerHTML = trail;
  return heading;
}

async function route() {
  if (!state.user) return;
  controller?.abort();
  chartObserver?.disconnect();
  activePage = requestedPage();
  const page = activePage;
  const heading = navFor(page);
  const item = pages[page];
  const create = item?.create && may(sectionFor(page), true) ? `<button class="button primary" type="button" data-action="create">＋ ${esc(item.create)}</button>` : "";
  const batch = page === "assets" && may("assets", true) ? '<a class="button" href="#asset-intake">批量入库</a>' : "";
  workspace.innerHTML = `<div class="page-heading"><h1>${esc(heading)}</h1>${create || batch ? `<div class="page-actions">${batch}${create}</div>` : ""}</div>
    ${renderTabs(page, sectionFor(page))}${item ? listShell(page, currentPreferences(page)) : '<div id="results"></div>'}`;
  if (page === "asset-intake") {
    mountIntake(byId("results"));
    return;
  }
  await loadPage();
}

function mountChart(data, initialKey) {
  const canvas = byId("trend-chart");
  if (!canvas) return;
  chartObserver?.disconnect();
  let key = initialKey;
  const mode = byId("trend-mode");
  if (mode) mode.onchange = () => {
    key = mode.value;
    const { name, unit } = trendMetrics[key];
    byId("trend-unit").textContent = `${name}（${unit}）`;
    drawTrend(canvas, data.trend, key);
  };
  chartObserver = new ResizeObserver(() => drawTrend(canvas, data.trend, key));
  chartObserver.observe(canvas);
  drawTrend(canvas, data.trend, key);
}

function roleView(data) {
  return `<div class="card table-scroll"><table class="list-table" aria-label="角色权限"><thead><tr><th>角色</th><th>可查看</th><th>可操作</th></tr></thead>
    <tbody>${data.rows.map(row => `<tr><td>${esc(row.name)}</td><td>${summary(row.read)}</td><td>${summary(row.write)}</td></tr>`).join("")}</tbody></table></div>`;
}

const summary = modules => modules.map(key => esc(moduleNames[key])).join("、") || "仅查看";

async function loadPage() {
  if (!state.user || activePage === "asset-intake") return;
  controller?.abort();
  const current = new AbortController();
  controller = current;
  const page = activePage;
  const target = byId("results");
  const prefs = currentPreferences(page);
  if (!target.hasChildNodes()) target.innerHTML = '<p class="loading" role="status">正在加载…</p>';
  target.setAttribute("aria-busy", "true");
  const suffix = page === "reports" ? `?days=${reportDays}` : pages[page] ? `?${new URLSearchParams(prefs)}` : "";
  try {
    const result = await api(`/${page}${suffix}`, { signal: current.signal });
    if (current.signal.aborted || !target.isConnected) return;
    if (page === "dashboard") {
      target.innerHTML = dashboard(result);
      mountChart(result, "orders");
    } else if (page === "reports") {
      target.innerHTML = reports(result, reportDays);
      byId("report-days").onchange = event => { reportDays = event.target.value; void loadPage(); };
      mountChart(result, "rent");
    } else if (page === "roles") {
      target.innerHTML = roleView(result);
    } else {
      prefs.page = result.page;
      target.innerHTML = listTable(page, result);
    }
  } catch (error) {
    if (current.signal.aborted || !target.isConnected) return;
    target.innerHTML = `<div class="card load-error"><p role="alert">${esc(error.message)}</p><button type="button" class="button" data-action="retry">重试</button></div>`;
  } finally {
    target.removeAttribute("aria-busy");
  }
}

document.addEventListener("submit", event => {
  if (event.target.id !== "filter") return;
  event.preventDefault();
  const { keyword, status = "all" } = Object.fromEntries(new FormData(event.target));
  preferences[activePage] = { keyword: keyword.trim(), status, page: 1 };
  void loadPage();
});

const taskFilter = { 待审核订单: "review", 待交付订单: "delivery", "7 天内到期": "due", 逾期未归还: "overdue" };

document.addEventListener("click", async event => {
  if (!state.user) return;
  const record = event.target.closest("[data-record-page]");
  if (record) {
    event.preventDefault();
    const page = record.dataset.recordPage;
    if (page !== activePage) location.hash = page;
    try { await flow("view", page, Number(record.dataset.id)); }
    catch (error) { notice(error.message, true); }
    return;
  }
  const fast = event.target.closest("[data-quick-create]");
  if (fast) {
    event.preventDefault();
    const page = fast.dataset.quickCreate;
    location.hash = page;
    try { await flow("create", page); } catch (error) { notice(error.message, true); }
    return;
  }
  const task = event.target.closest("[data-task]");
  if (task && taskFilter[task.dataset.task]) {
    preferences[task.hash.slice(1)] = { keyword: "", status: taskFilter[task.dataset.task], page: 1 };
  }
  const button = event.target.closest("button[data-action]");
  if (!button || button.disabled) return;
  const action = button.dataset.action;
  if (["retry", "previous", "next"].includes(action)) {
    const prefs = currentPreferences();
    if (action === "previous") prefs.page--;
    if (action === "next") prefs.page++;
    void loadPage();
    return;
  }
  if (action === "reset") {
    delete preferences[activePage];
    void route();
    return;
  }
  button.disabled = true;
  try { await flow(action, activePage, Number(button.dataset.id || 0)); }
  catch (error) { notice(error.message, true); }
  finally { button.disabled = false; }
});

window.addEventListener("hashchange", () => { void route(); });
document.addEventListener("rental:updated", () => { void loadPage(); });

try {
  const status = await api("/auth/session");
  defaultUsername = status.default_username;
  if (status.user) showWorkspace(status.user);
  else showLogin();
} catch (error) {
  showLogin(error.message);
}
