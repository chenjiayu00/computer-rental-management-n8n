import { api, customerNo, detailTable, esc, facts, field, formGrid, intakeNo, isoToday, kindNames, methodNames, openDialog, optionList, orderNo, recordLink, save, state, statusName, ticketNo, yuan } from "./ui.js";
import { employeeStatuses, orderActions, roleTitles, ticketActions } from "./views.js";

const means = { value: "bank", options: Object.entries(methodNames) };
const noteField = (label = "说明", required = false) => field("note", label, { type: "textarea", full: true, required });
const section = (title, content) => `<section class="detail-section"><h3>${title}</h3>${content}</section>`;
const posts = (path, data, numbers = []) => save(path, { ...data, ...Object.fromEntries(numbers.map(key => [key, Number(data[key])])) });
const command = (module, id, action) => `/${module}/${id}/${action}`;
const modelChoices = models => [["", "请选择型号"], ...models.map(item => [item.id, `${item.brand} ${item.name}（可租 ${item.available}）`])];
const employeeChoices = rows => rows.map(row => [row.id, `${row.employee_no} · ${row.name} · ${row.position}`]);

function submitForm(title, content, path, { numbers = [], label = "保存", wide = false, danger = false } = {}) {
  openDialog(title, content, { label, wide, danger, submit: data => posts(path, data, numbers) });
}

function confirm(title, message, path, data) {
  openDialog(title, `<p>${esc(message)}</p>`, { label: "确认", danger: true, submit: () => save(path, data) });
}

function noteDialog(title, factsContent, inputLabel, path, { label = "确认", required = true, danger = false } = {}) {
  submitForm(title, factsContent + `<div class="form-stack detail-section">${noteField(inputLabel, required)}</div>`, path, { label, danger });
}

async function newAsset() {
  const { models } = await api("/options");
  submitForm("设备入库", formGrid(
    field("asset_code", "资产编号", { limit: 40 }) + field("sn", "设备 SN", { limit: 80 }) +
    field("model_id", "设备型号", { options: modelChoices(models), full: true }) + field("location", "存放位置", { value: "主仓库", full: true, limit: 100 }) +
    field("notes", "备注", { type: "textarea", full: true, required: false })
  ), "/assets", { numbers: ["model_id"], label: "登记入库" });
}

function modelForm(item) {
  submitForm(item ? "编辑设备型号" : "新增设备型号", formGrid(
    (item ? "" : field("code", "型号编码", { limit: 32 })) + field("name", "型号名称", { value: item?.name, limit: 100 }) +
    field("brand", "品牌", { value: item?.brand, limit: 48 }) + field("form_factor", "设备类型", { value: item?.form_factor || "笔记本", limit: 32 }) +
    field("cpu", "处理器", { value: item?.cpu, limit: 80 }) + field("display_spec", "显示规格", { value: item?.display_spec, limit: 80, required: false }) +
    field("memory_gb", "内存 GB", { type: "number", value: item?.memory_gb || 16, min: 1, max: 4096 }) +
    field("storage_gb", "存储 GB", { type: "number", value: item?.storage_gb || 512, min: 1, max: 65535 }) +
    field("monthly_rent", "单台月租金（元）", { type: "number", value: item?.monthly_rent, min: 0.01, max: 100000, step: 0.01 }) +
    field("deposit", "单台押金（元）", { type: "number", value: item?.deposit || 0, min: 0, max: 100000, step: 0.01 })
  ), item ? command("models", item.id, "edit") : "/models", { numbers: ["memory_gb", "storage_gb"] });
}

function customerForm(item) {
  submitForm(item ? "编辑客户档案" : "新增客户档案", formGrid(
    field("name", "客户名称", { value: item?.name, limit: 100 }) +
    field("kind", "客户类型", { value: item?.kind || "company", options: [["company", "企业"], ["individual", "个人"]] }) +
    field("contact", "联系人", { value: item?.contact, limit: 60 }) + field("phone", "联系电话", { value: item?.phone, limit: 32, required: false }) +
    field("address", "联系地址", { value: item?.address, limit: 180, full: true, required: false }) +
    field("notes", "备注", { value: item?.notes, type: "textarea", full: true, required: false })
  ), item ? command("customers", item.id, "edit") : "/customers");
}

function userForm(item) {
  const roles = item?.mysql_login ? [["admin", "系统管理员"]] : Object.entries(roleTitles);
  submitForm(item ? "编辑账号" : "新增员工账号", formGrid(
    (item ? "" : field("username", "登录账号", { limit: 64 })) + field("display_name", "显示名称", { value: item?.display_name, limit: 64 }) +
    field("role", "角色", { value: item?.role || "operator", options: roles }) +
    (item?.mysql_login ? "" : field("password", item ? "重设密码（留空保留）" : "员工登录密码", { type: "password", full: true, limit: 256, required: !item }))
  ), item ? command("users", item.id, "edit") : "/users");
}

async function employeeForm(item) {
  const { rows } = await api("/employees/account-options");
  const options = [["", "暂不关联"], ...rows.filter(row => !row.employee_id || row.employee_id === item?.id)
    .map(row => [row.id, `${row.username} · ${row.display_name}`])];
  openDialog(item ? "编辑员工" : "新增员工", formGrid(
    field("employee_no", "员工工号", { value: item?.employee_no, limit: 32 }) +
    field("name", "姓名", { value: item?.name, limit: 64 }) +
    field("position", "职位", { value: item?.position, limit: 80 }) +
    field("status", "工作状态", { value: item?.status || "on_duty", options: employeeStatuses }) +
    field("user_id", "关联登录账号", { value: item?.user_id, options, required: false, full: true })
  ), { submit: data => save(item ? command("employees", item.id, "edit") : "/employees", {
    ...data, user_id: data.user_id ? Number(data.user_id) : null,
  }) });
}

function employeeDetail(item) {
  const account = Object.hasOwn(item, "account") ?
    [["关联登录账号", item.account ? `${item.account.username} · ${item.account.display_name}` : "暂未关联"]] : [];
  const orders = item.orders ? section("经办的租赁订单", detailTable(["订单", "客户", "状态", "创建日期"],
    item.orders.map(row => [row.id, row.customer, statusName(row.status), row.created_at]),
    id => recordLink("orders", id, orderNo(id)))) : "";
  const tickets = item.tickets ? section("负责的售后工单", detailTable(["工单", "资产编号", "故障描述", "状态"],
    item.tickets.map(row => [row.id, row.asset_code, row.description, statusName(row.status)]),
    id => recordLink("tickets", id, ticketNo(id)))) : "";
  openDialog(`${item.name} · 员工档案`, facts([["员工工号", item.employee_no], ["姓名", item.name], ["职位", item.position],
    ["工作状态", statusName(item.status)], ...account]) + orders + tickets, { wide: true });
}

function orderFacts(order) {
  return facts([["订单编号", orderNo(order.id)], ["客户", order.customer], ["联系人", order.contact], ["状态", statusName(order.status)],
    ["计划交付", order.planned_start], ["到期日", order.due_on], ["设备数量", `${order.quantity} 台`], ["月租金", yuan(order.monthly_rent)]]);
}

function orderDetail(order, scope) {
  const actions = orderActions(order, scope);
  const details = orderFacts(order) + facts([["合同租金", yuan(order.contract_rent)], ["押金", yuan(order.deposit)],
    ["签收人", order.receiver], ["生效日期", order.start_on], ["出库说明", order.shipping_note], ["备注", order.note]]) +
    (order.employee_id ? section("经办员工", recordLink("employees", order.employee_id, `${order.employee_no} · ${order.employee_name}`)) : "") +
    (actions ? section("处理操作", `<div class="inline-actions">${actions}</div>`) : "") +
    section("设备明细", detailTable(["型号", "数量", "记录月租金（台）", "记录押金（台）"], order.items.map(line =>
      [line.model_name, line.quantity, yuan(line.monthly_rent), yuan(line.deposit)]))) +
    section("交付资产", detailTable(["资产编号", "SN", "型号", "交付状态"], order.allocations.map(row => [row.asset_code, row.sn, row.model_name, statusName(row.status)]))) +
    (order.renewals.length ? section("续租历史", detailTable(["原到期日", "续租月数", "新到期日", "新增租金"], order.renewals.map(row =>
      [row.previous_due, row.months, row.new_due, yuan(row.rent)]))) : "") +
    (order.return_case ? returnDetail(order.return_case) : "") +
    (order.bills?.length ? section("账单", detailTable(["类型", "说明", "金额", "已登记"], order.bills.map(row =>
      [kindNames[row.kind], row.note, yuan(row.amount), yuan(row.paid)]))) : "") +
    section("处理记录", detailTable(["时间", "操作人", "动作", "说明"], order.events.map(row => [row.created_at, row.display_name, row.action, row.detail])));
  openDialog(orderNo(order.id) + " 订单详情", details, { wide: true });
}

function returnDetail(item) {
  const label = { good: "正常", damaged: "损坏", fault: "故障", complete: "齐全", missing: "缺失" };
  return section("退租验收", facts([["退租进度", statusName(item.status)], ["申请原因", item.request_note], ["交接说明", item.received_note], ["结算说明", item.settle_note]]) +
    (item.inspections.length ? detailTable(["资产", "外观", "硬件", "配件", "数据清理", "去向", "费用"], item.inspections.map(row =>
      [row.asset_code, label[row.appearance], label[row.hardware], label[row.accessories], row.wiped ? "已清理" : "待清理", statusName(row.outcome), yuan(row.fee)])) : "") +
    (item.status === "settled" ? settlementFacts(item) : ""));
}

function settlementFacts(item) {
  return facts([["未付租金", yuan(item.rent_due)], ["验收赔偿", yuan(item.inspection_fee)], ["计费维修", yuan(item.repair_fee)], ["其他费用", yuan(item.other_fee)],
    ["实收押金", yuan(item.deposit_received)], ["应退押金", yuan(item.refund_due)], ["额外应收", yuan(item.extra_due)]]);
}

function assetDetail(item) {
  openDialog(`${item.asset_code} 资产详情`, facts([["型号", `${item.brand} ${item.model}`], ["状态", statusName(item.status)], ["SN", item.sn], ["月租金", yuan(item.monthly_rent)],
    ["处理器", item.cpu], ["内存 / 存储", `${item.memory_gb} GB / ${item.storage_gb} GB`], ["显示规格", item.display_spec], ["存放位置", item.location],
    ["入库时间", item.received_at], ["入库批次", item.intake_batch_id ? intakeNo(item.intake_batch_id) : null],
    ["数据清理", item.needs_wipe ? "待清理" : "无待清理任务"], ["备注", item.notes]]) +
    section("历史租赁", detailTable(["订单", "客户", "状态", "到期日"], item.rentals.map(row => [orderNo(row.order_id), row.customer, statusName(row.status), row.due_on]))) +
    section("维修历史", detailTable(["工单", "报修描述", "处理结果", "状态"], item.tickets.map(row => [ticketNo(row.id), row.description, row.result, statusName(row.status)]))), { wide: true });
}

function ticketDetail(item) {
  const controls = ticketActions(item);
  openDialog(ticketNo(item.id) + " 工单详情", facts([["设备", `${item.asset_code} ${item.model}`], ["客户", item.customer], ["订单", item.order_id ? orderNo(item.order_id) : "—"],
    ["方式", item.mode === "remote" ? "远程支持" : "现场 / 送修"], ["工单状态", statusName(item.status)], ["技术人员", item.technician], ["维修费用", yuan(item.cost)],
    ["费用归属", item.billable ? "计入退租结算" : "内部处理"], ["确认意见", item.feedback]]) +
    (item.employee_id ? section("关联员工", recordLink("employees", item.employee_id, `${item.employee_no} · ${item.technician}`)) : "") +
    (controls ? section("处理操作", `<div class="inline-actions">${controls}</div>`) : "") +
    section("故障描述", `<p>${esc(item.description)}</p>`) +
    section("处理详情", facts([["诊断", item.diagnosis], ["解决方案", item.solution], ["配件", item.parts], ["维修结果", item.result]])) +
    section("同设备维修历史", detailTable(["工单", "报修描述", "结果", "费用"], item.history.map(row => [ticketNo(row.id), row.description, row.result, yuan(row.cost)]))) +
    section("处理记录", detailTable(["时间", "操作人", "动作", "说明"], item.events.map(row => [row.created_at, row.display_name, row.action, row.detail]))), { wide: true });
}

function clientDetail(item) {
  openDialog(`${customerNo(item.id)} 客户档案`, facts([["客户名称", item.name], ["客户类型", item.kind === "company" ? "企业" : "个人"],
    ["联系人", item.contact], ["联系电话", item.phone], ["地址", item.address], ["备注", item.notes]]) +
    section("租赁历史", detailTable(["订单", "起租", "到期", "合同租金", "状态"], item.orders.map(row =>
      [orderNo(row.id), row.start_on, row.due_on, yuan(row.contract_rent), statusName(row.status)]))), { wide: true });
}

function billDetail(item) {
  openDialog("账单详情", facts([["订单", orderNo(item.order_id)], ["费用类型", kindNames[item.kind]], ["应登记金额", yuan(item.amount)],
    ["已登记金额", yuan(item.paid)], ["到期日", item.due_on], ["说明", item.note]]) +
    section("款项登记记录", detailTable(["时间", "金额", "方式", "经办人", "备注"], item.payments.map(row =>
      [row.paid_at, yuan(row.amount), methodNames[row.method], row.operator, row.note]))), { wide: true });
}

async function orderWizard() {
  const [{ models, customers }, { rows: staff }] = await Promise.all([api("/options"), api("/employees/options")]);
  if (!models.length || !customers.length) throw new Error("请先添加在用的客户和设备型号");
  const assigned = staff.find(row => row.id === state.user?.employee_id);
  const draft = { customer_id: "", employee_id: assigned?.id ?? "", note: "", planned_start: isoToday(), months: 1, items: [{}] };
  const steps = ["选择客户", "选择设备", "填写租期", "确认订单"];
  let step = 0;

  function capture(data) {
    if (step === 0) Object.assign(draft, data);
    if (step === 1) draft.items = draft.items.map((_, index) => ({
      model_id: data[`model_${index}`], quantity: data[`quantity_${index}`],
      monthly_rent: data[`monthly_${index}`], deposit: data[`deposit_${index}`],
    }));
    if (step === 2) Object.assign(draft, data);
  }

  function render() {
    let content;
    if (step === 0) {
      content = `<div class="form-stack">${field("customer_id", "客户", {
        value: draft.customer_id, options: [["", "请选择客户"], ...customers.map(item => [item.id, `${item.name} · ${item.contact}`])],
      })}${field("employee_id", "经办员工", {
        value: draft.employee_id, options: [["", "暂不选择"], ...employeeChoices(staff)], required: false,
      })}${field("note", "订单备注", { type: "textarea", value: draft.note, required: false })}</div>`;
    } else if (step === 1) {
      content = draft.items.map((line, index) => `<fieldset class="item-card"><legend>设备明细 ${index + 1}</legend>
        ${formGrid(field(`model_${index}`, "设备型号", { value: line.model_id, options: modelChoices(models), full: true }) +
        field(`quantity_${index}`, "数量", { type: "number", value: line.quantity || 1, min: 1, max: 65535 }) +
        field(`monthly_${index}`, "单台月租金（元）", { type: "number", value: line.monthly_rent, min: 0.01, step: 0.01 }) +
        field(`deposit_${index}`, "单台押金（元）", { type: "number", value: line.deposit, min: 0, step: 0.01 }))}
        ${draft.items.length > 1 ? `<button type="button" class="quiet danger" data-remove-line="${index}">移除此明细</button>` : ""}</fieldset>`).join("") +
        '<div class="detail-section"><button type="button" class="button" id="add-order-line">＋ 添加型号</button></div>';
    } else if (step === 2) {
      content = formGrid(field("planned_start", "计划交付日", { type: "date", value: draft.planned_start }) +
        field("months", "租期（月）", { type: "number", min: 1, max: 120, value: draft.months }));
    } else {
      const monthly = draft.items.reduce((total, line) => total + Math.round(Number(line.monthly_rent) * 100) * Number(line.quantity), 0);
      const deposit = draft.items.reduce((total, line) => total + Math.round(Number(line.deposit) * 100) * Number(line.quantity), 0);
      content = facts([["客户", customers.find(item => item.id === Number(draft.customer_id))?.name], ["经办员工", staff.find(row => row.id === Number(draft.employee_id))?.name], ["租期", `${draft.months} 个月`],
        ["计划交付", draft.planned_start], ["月租金", yuan(monthly / 100)], ["合同租金", yuan(monthly * Number(draft.months) / 100)], ["押金", yuan(deposit / 100)]]) +
        section("本单设备", detailTable(["型号", "数量", "单台月租", "单台押金"], draft.items.map(line =>
          [models.find(model => model.id === Number(line.model_id))?.name, line.quantity, yuan(line.monthly_rent), yuan(line.deposit)])));
    }
    openDialog("新建租赁订单", `<div class="wizard-steps" aria-label="订单步骤">${steps.map((name, index) =>
      `<span class="wizard-step${index === step ? " current" : ""}"${index === step ? ' aria-current="step"' : ""}>${index + 1}. ${name}</span>`).join("")}</div>${content}`, {
      label: step === 3 ? "提交审核" : "下一步",
      back: step ? () => { capture(Object.fromEntries(new FormData(document.getElementById("modal-form")))); step--; render(); } : null,
      wide: step === 1,
      submit: async data => {
        capture(data);
        if (step === 1 && new Set(draft.items.map(item => item.model_id)).size !== draft.items.length) throw new Error("同一型号请合并数量");
        if (step < 3) { step++; render(); return false; }
        return save("/orders", { ...draft, customer_id: Number(draft.customer_id), employee_id: draft.employee_id ? Number(draft.employee_id) : null, months: Number(draft.months), items: draft.items.map(line => ({
          ...line, model_id: Number(line.model_id), quantity: Number(line.quantity),
        })) });
      },
      opened: (root, form) => {
        if (step !== 1) return;
        draft.items.forEach((_, index) => {
          form.elements[`model_${index}`].onchange = event => {
            const model = models.find(item => item.id === Number(event.target.value));
            form.elements[`monthly_${index}`].value = model?.monthly_rent ?? "";
            form.elements[`deposit_${index}`].value = model?.deposit ?? "";
          };
        });
        root.querySelector("#add-order-line").onclick = () => {
          capture(Object.fromEntries(new FormData(form)));
          draft.items.push({}); render();
        };
        root.querySelectorAll("[data-remove-line]").forEach(button => { button.onclick = () => {
          capture(Object.fromEntries(new FormData(form)));
          draft.items.splice(Number(button.dataset.removeLine), 1); render();
        }; });
      },
    });
  }
  render();
}

async function allocationForm(order) {
  const { assets } = await api("/options");
  const reserved = order.allocations.filter(row => row.status === "reserved");
  const possible = [...assets.filter(row => row.status === "available"), ...reserved.map(row => ({ ...row, id: row.asset_id }))];
  const chosen = new Set(reserved.map(row => row.asset_id));
  const body = orderFacts(order) + order.items.map(line => {
    const choices = possible.filter(row => row.model_id === line.model_id);
    return `<fieldset class="item-card"><legend>${esc(line.model_name)} · 需 ${line.quantity} 台</legend><div class="check-list">
      ${choices.map(row => `<label><input type="checkbox" name="asset_ids" value="${row.id}"${chosen.has(row.id) ? " checked" : ""}>${esc(row.asset_code)} · ${esc(row.sn)}</label>`).join("") || '<p class="muted">该型号暂无可分配设备</p>'}</div></fieldset>`;
  }).join("");
  openDialog("分配整单设备", body, { wide: true, label: "保存分配", submit: (_, form) =>
    save(command("orders", order.id, "allocate"), { asset_ids: new FormData(form).getAll("asset_ids").map(Number) }) });
}

const resultFields = [["good", "通过"], ["damaged", "损坏"]];
function inspectionForm(order) {
  const received = order.allocations.filter(row => row.status === "received");
  const body = received.map(row => `<fieldset class="item-card"><legend>${esc(row.asset_code)} · ${esc(row.model_name)}</legend>${formGrid(
    field(`appearance_${row.id}`, "外观", { value: "good", options: resultFields }) +
    field(`hardware_${row.id}`, "硬件", { value: "good", options: [["good", "通过"], ["fault", "有故障"]] }) +
    field(`accessories_${row.id}`, "配件", { value: "complete", options: [["complete", "齐全"], ["missing", "缺失"]] }) +
    field(`outcome_${row.id}`, "设备去向", { value: "available", options: [["available", "在库可租"], ["repair", "送修"], ["scrap_review", "报废审核"]] }) +
    field(`fee_${row.id}`, "维修或配件赔偿（元）", { value: 0, type: "number", min: 0, step: 0.01 }) +
    field(`wiped_${row.id}`, "已完成个人数据清理", { type: "checkbox" }) +
    field(`note_${row.id}`, "验收备注", { required: false, full: true })
  )}</fieldset>`).join("");
  openDialog("整单归还验收", body, { wide: true, label: "提交验收", submit: raw => save(command("orders", order.id, "inspect"), {
    items: received.map(row => ({ allocation_id: row.id, appearance: raw[`appearance_${row.id}`], hardware: raw[`hardware_${row.id}`],
      accessories: raw[`accessories_${row.id}`], outcome: raw[`outcome_${row.id}`], fee: raw[`fee_${row.id}`],
      wiped: Boolean(raw[`wiped_${row.id}`]), note: raw[`note_${row.id}`] })),
  }) });
}

function settlementForm(order) {
  const estimate = order.return_case?.estimate;
  if (!estimate) throw new Error("请先完成归还验收");
  const amounts = Object.fromEntries(Object.entries(estimate).map(([key, value]) => [key, Math.round(Number(value) * 100)]));
  const otherForm = formGrid(field("other_fee", "其他费用（元）", { value: 0, type: "number", min: 0, step: 0.01 }) + noteField("结算说明"));
  openDialog("退租费用结算", `<div id="estimate">${settlementFacts(estimate)}</div><div class="detail-section">${otherForm}</div>`, {
    label: "确认结算",
    submit: data => save(command("orders", order.id, "settle"), data),
    opened: (root, form) => { form.elements.other_fee.oninput = event => {
      const other = Math.max(0, Math.round(Number(event.target.value) * 100));
      const due = amounts.rent_due + amounts.inspection_fee + amounts.repair_fee + other;
      root.querySelector("#estimate").innerHTML = settlementFacts({ ...estimate, other_fee: other / 100,
        refund_due: Math.max(0, amounts.deposit_received - due) / 100, extra_due: Math.max(0, due - amounts.deposit_received) / 100 });
    }; },
  });
}

async function newTicket() {
  const { assets } = await api("/options");
  submitForm("报修登记", formGrid(field("asset_id", "报修设备", { full: true, options: [["", "请选择设备"], ...assets.map(row => [row.id, `${row.asset_code} · ${row.model} · ${statusName(row.status)}`])] }) +
    field("mode", "售后方式", { options: [["remote", "远程支持"], ["shop", "现场 / 送修"]] }) +
    field("description", "故障描述", { type: "textarea", full: true, limit: 1000 })), "/tickets", { numbers: ["asset_id"], label: "登记报修" });
}

async function ticketFlow(action, id) {
  const path = command("tickets", id, action === "cancel-ticket" ? "cancel" : action);
  if (action === "accept") {
    const { rows } = await api("/employees/options");
    if (!rows.length) throw new Error("请先在员工管理中添加在岗员工");
    return submitForm("受理及分配", formGrid(field("employee_id", "技术人员", {
      options: [["", "请选择在岗员工"], ...employeeChoices(rows)], full: true,
    })), path, { numbers: ["employee_id"], label: "确认受理" });
  }
  if (action === "start") return confirm("开始维修处理", `将 ${ticketNo(id)} 标记为处理中。`, path, {});
  if (action === "close") return noteDialog("确认并关闭工单", "", "客户或内部确认意见", path, { label: "确认关闭" });
  if (action === "cancel-ticket") return noteDialog("取消维修工单", "", "取消原因", path, { label: "确认取消", danger: true });
  const item = await api(`/tickets/${id}`);
  const fields = field("diagnosis", "诊断 / 故障原因", { type: "textarea", full: true, limit: 1000 }) +
    field("solution", "处理方式", { type: "textarea", full: true, limit: 1000 }) +
    field("parts", "配件及更换记录", { full: true, required: false, limit: 500 }) +
    field("result", "处理结果", { type: "textarea", full: true, limit: 1000 }) +
    field("outcome", "维修结论", { options: [["fixed", "已修复"], ["irreparable", "无法修复"]] }) +
    field("cost", "维修费用（元）", { type: "number", min: 0, step: 0.01, value: 0 }) +
    (item.order_id ? field("billable", "计入订单退租结算", { type: "checkbox" }) : "") +
    (item.mode === "shop" ? field("wiped", "已完成数据清理", { type: "checkbox" }) : "");
  openDialog("提交维修结果", formGrid(fields), { label: "提交待确认", submit: data =>
    save(path, { ...data, billable: Boolean(data.billable), wiped: Boolean(data.wiped) }) });
}

export async function flow(action, page, id) {
  if (action === "create") {
    if (page === "assets") return newAsset();
    if (page === "models") return modelForm();
    if (page === "customers") return customerForm();
    if (page === "orders") return orderWizard();
    if (page === "tickets") return newTicket();
    if (page === "users") return userForm();
    if (page === "employees") return employeeForm();
  }
  if (action === "view" || action === "edit" || action === "active") {
    const item = await api(`/${page}/${id}`);
    if (action === "active") {
      const active = !item.active;
      return confirm(active ? "启用档案" : "停用档案", `确认${active ? "启用" : "停用"}「${item.name || item.display_name}」？`, command(page, id, action), { active });
    }
    if (action === "edit") {
      if (page === "employees") return employeeForm(item);
      if (page === "assets") return submitForm("编辑设备", formGrid(field("location", "存放位置", { value: item.location, limit: 100 }) + field("notes", "备注", { type: "textarea", full: true, value: item.notes, required: false })), command(page, id, "edit"));
      if (page === "models") return modelForm(item);
      if (page === "customers") return customerForm(item);
      if (page === "users") return userForm(item);
    }
    if (page === "assets") return assetDetail(item);
    if (page === "models") return openDialog("设备型号详情", facts([["型号编码", item.code], ["品牌", item.brand], ["型号", item.name], ["处理器", item.cpu], ["内存", `${item.memory_gb} GB`], ["存储", `${item.storage_gb} GB`], ["显示规格", item.display_spec], ["月租", yuan(item.monthly_rent)], ["押金", yuan(item.deposit)]]));
    if (page === "customers") return clientDetail(item);
    if (page === "tickets") return ticketDetail(item);
    if (page === "finance") return billDetail(item);
    if (page === "employees") return employeeDetail(item);
    return orderDetail(item, page);
  }
  if (page === "tickets") return ticketFlow(action, id);
  if (action === "scrap") return openDialog("设备报废审核", formGrid(field("decision", "审核结果", { options: [["yes", "批准报废"], ["no", "驳回并转维修"]] }) + noteField("审核说明", true)),
    { label: "提交审核", danger: true, submit: data => save(command("assets", id, "scrap"), { approved: data.decision === "yes", note: data.note }) });
  if (action === "payment") {
    const bill = await api(`/finance/${id}`);
    const remainder = (Number(bill.amount) - Number(bill.paid)).toFixed(2);
    const label = bill.kind === "refund" ? "登记退款" : "登记收款";
    return submitForm(label, formGrid(field("amount", "登记金额（元）", { type: "number", value: remainder, min: 0.01, max: remainder, step: 0.01 }) +
      field("method", "款项方式", means) + noteField("款项备注")), command("finance", id, action), { label });
  }
  const order = await api(`/${["delivery", "returns"].includes(page) ? page : "orders"}/${id}`);
  const overview = orderFacts(order);
  if (action === "allocate") return allocationForm(order);
  if (action === "inspect") return inspectionForm(order);
  if (action === "settle") return settlementForm(order);
  if (action === "approve") return noteDialog("审核租赁订单", overview, "审核说明", command("orders", id, action), { label: "确认通过", required: false });
  if (action === "cancel-order") return noteDialog("取消租赁订单", overview, "取消原因", command("orders", id, "cancel"), { label: "确认取消订单", danger: true });
  if (action === "ship") return noteDialog("登记整单出库", overview, "交付说明", command("orders", id, action), { label: "确认出库" });
  if (action === "sign") return submitForm("登记客户签收", overview + `<div class="detail-section">${formGrid(field("receiver", "签收人", { limit: 60 }) + noteField("签收说明"))}</div>`, command("orders", id, action), { label: "确认签收" });
  if (action === "renew") return submitForm("办理续租", overview + `<div class="detail-section">${formGrid(field("months", "续租月数", { type: "number", min: 1, max: 120, value: 1 }) + noteField("续租备注"))}</div>`, command("orders", id, action), { numbers: ["months"], label: "确认续租" });
  if (action === "request-return") return noteDialog("申请整单退租", overview, "退租原因", command("orders", id, action), { label: "提交退租申请" });
  if (action === "receive") return noteDialog("登记整单归还", overview, "归还交接说明", command("orders", id, action), { label: "确认归还" });
}
