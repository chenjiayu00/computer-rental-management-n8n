import { api, detailTable, esc, facts, intakeNo, notice, openDialog, recordLink, statusName } from "./ui.js";

const intakePath = "/asset-intake";
const maxFileBytes = 2_000_000;

function previewTable(rows) {
  return `<div class="table-scroll intake-preview-table">
    <table class="list-table" aria-label="入库校验明细">
      <thead><tr><th scope="col">行号</th><th scope="col">设备型号</th><th scope="col">资产编号</th>
        <th scope="col">SN</th><th scope="col">存放位置</th><th scope="col">备注</th><th scope="col">校验结果</th></tr></thead>
      <tbody>${rows.map(row => `<tr><td>${esc(row.line)}</td>
        <td>${esc(row.model_code || "—")}${row.model ? `<small>${esc(row.model)}</small>` : ""}</td>
        <td>${esc(row.asset_code || "—")}</td><td>${esc(row.sn || "—")}</td>
        <td>${esc(row.location)}</td><td>${esc(row.notes || "—")}</td>
        <td>${row.errors.length ? `<ul class="intake-row-errors">${row.errors.map(message => `<li>${esc(message)}</li>`).join("")}</ul>`
          : '<span class="status-tag success">通过</span>'}</td></tr>`).join("")}</tbody>
    </table></div>`;
}

function historyTable(data) {
  const rows = data.rows.map(row => `<tr><td class="nowrap">${intakeNo(row.id)}</td><td>${row.item_count} 台</td>
    <td>${esc(row.operator)}</td><td class="nowrap">${esc(row.created_at)}</td><td><button type="button" class="quiet"
      data-intake-detail="${row.id}">查看设备</button></td></tr>`).join("");
  return `<div class="table-scroll"><table class="list-table" aria-label="入库批次记录">
    <thead><tr><th scope="col">入库批次</th><th scope="col">入库数量</th><th scope="col">操作人</th>
      <th scope="col">入库时间</th><th scope="col">操作</th></tr></thead>
    <tbody>${rows || '<tr><td colspan="5" class="empty">暂无批量入库记录</td></tr>'}</tbody></table></div>
    <footer class="table-footer"><span>共 ${data.total} 批</span><div class="inline-actions">
      <button class="button" type="button" data-intake-page="${data.page - 1}"${data.page <= 1 ? " disabled" : ""}>上一页</button>
      <span>${data.page} / ${data.pages}</span>
      <button class="button" type="button" data-intake-page="${data.page + 1}"${data.page >= data.pages ? " disabled" : ""}>下一页</button>
    </div></footer>`;
}

async function readCsv(file) {
  if (file.size > maxFileBytes) throw new Error("CSV 文件不能超过 2 MB");
  const bytes = await file.arrayBuffer();
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    try {
      return new TextDecoder("gb18030", { fatal: true }).decode(bytes);
    } catch {
      throw new Error("无法读取文件编码，请使用 UTF-8 CSV");
    }
  }
}

export function mountIntake(root) {
  root.innerHTML = `<form class="card card-inner intake-card">
    <div class="card-heading intake-heading"><h2>导入设备清单</h2>
      <a class="button" href="/api${intakePath}/template" download>下载 CSV 模板</a></div>
    <p class="muted intake-help">每行一台设备，每批最多 500 台。存放位置留空时使用「主仓库」。</p>
    <div class="intake-inputs">
      <div class="form-stack">
        <label>选择 CSV 文件<input name="csv" type="file" accept=".csv,text/csv" aria-describedby="intake-file-help"></label>
        <p class="muted" id="intake-file-help">文件最大 2 MB，每台设备填写型号编码、资产编号和 SN。</p>
        <a class="record-link" href="#models">查看设备型号编码</a>
      </div>
      <label class="intake-text">或粘贴表格数据（含表头）
        <textarea name="source" rows="6" required spellcheck="false" placeholder="型号编码,资产编号,设备SN,存放位置,备注"></textarea>
      </label>
    </div>
    <div class="inline-actions intake-actions"><button class="button primary" type="submit">校验并预览</button>
      <span class="form-error" data-intake-error role="alert" hidden></span></div>
  </form>
  <section class="card card-inner intake-card" data-intake-preview hidden>
    <div class="card-heading intake-heading"><h2>校验预览</h2>
      <button class="button primary" type="button" data-intake-commit disabled>确认入库</button></div>
    <p class="muted intake-help" data-preview-summary role="status"></p>
    <div data-preview-rows></div>
  </section>
  <section class="card intake-history"><div class="card-heading"><h2>批次记录</h2></div>
    <div data-intake-history><p class="loading" role="status">正在加载…</p></div>
  </section>`;

  const form = root.querySelector("form");
  const preview = root.querySelector("[data-intake-preview]");
  const history = root.querySelector("[data-intake-history]");
  const sources = form.elements;
  const check = form.querySelector('[type="submit"]');
  const commit = preview.querySelector("[data-intake-commit]");
  const alert = form.querySelector("[data-intake-error]");
  let ready;
  let busy = false;

  function showError(message = "") {
    alert.textContent = message;
    alert.hidden = !message;
  }

  function setBusy(value) {
    busy = value;
    sources.csv.disabled = sources.source.disabled = check.disabled = value;
    commit.disabled = value || !ready;
  }

  function resetPreview() {
    ready = null;
    preview.hidden = true;
    commit.disabled = true;
  }

  function showPreview(rows, requestKey, source, message = "") {
    ready = requestKey ? { request_key: requestKey, source } : null;
    const count = rows.filter(row => row.errors.length).length;
    const summary = preview.querySelector("[data-preview-summary]");
    summary.textContent = message || (count ? `共 ${rows.length} 台，${count} 行需要修正。请修正后重新校验。`
      : `${rows.length} 台设备已通过校验。确认后将入库为「在库可租」。`);
    summary.classList.toggle("intake-invalid", count > 0);
    preview.querySelector("[data-preview-rows]").innerHTML = previewTable(rows);
    commit.textContent = ready ? `确认入库 ${rows.length} 台` : "确认入库";
    commit.disabled = busy || !ready;
    preview.hidden = false;
  }

  async function loadHistory(page = 1) {
    try {
      const data = await api(`${intakePath}/batches?page=${page}`);
      if (history.isConnected) history.innerHTML = historyTable(data);
    } catch (error) {
      if (history.isConnected) history.innerHTML = `<div class="load-error"><p role="alert">${esc(error.message)}</p>
        <button type="button" class="button" data-intake-page="${page}">重试</button></div>`;
    }
  }

  sources.csv.addEventListener("change", async () => {
    const [file] = sources.csv.files;
    if (!file) return;
    resetPreview();
    showError();
    setBusy(true);
    let loaded = false;
    try {
      sources.source.value = await readCsv(file);
      loaded = true;
    } catch (error) {
      sources.csv.value = "";
      showError(error.message);
    } finally {
      setBusy(false);
      if (loaded && root.isConnected) sources.source.focus();
    }
  });

  sources.source.addEventListener("input", () => {
    resetPreview();
    sources.csv.value = "";
    showError();
  });

  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (busy) return;
    resetPreview();
    showError();
    setBusy(true);
    const source = sources.source.value;
    check.textContent = "正在校验…";
    try {
      const data = await api(`${intakePath}/preview`, { method: "POST", data: { source } });
      showPreview(data.rows, data.request_key, source);
    } catch (error) {
      showError(error.message);
    } finally {
      check.textContent = "校验并预览";
      setBusy(false);
    }
  });

  commit.addEventListener("click", async () => {
    if (!ready || busy) return;
    setBusy(true);
    showError();
    const pending = ready;
    try {
      const result = await api(`${intakePath}/batches`, { method: "POST", data: pending });
      if (!root.isConnected) return;
      resetPreview();
      form.reset();
      notice(`成功入库 ${result.item_count} 台，批次 ${result.batch_no}`);
      void loadHistory();
    } catch (error) {
      if (!root.isConnected) return;
      if (Array.isArray(error.payload?.rows)) {
        showPreview(error.payload.rows, null, pending.source, error.message);
      } else {
        notice(error.message, true);
      }
    } finally {
      setBusy(false);
    }
  });

  history.addEventListener("click", async event => {
    const navigation = event.target.closest("[data-intake-page]");
    if (navigation && !navigation.disabled) {
      navigation.disabled = true;
      await loadHistory(Number(navigation.dataset.intakePage));
      return;
    }
    const button = event.target.closest("[data-intake-detail]");
    if (!button || button.disabled) return;
    button.disabled = true;
    try {
      const batch = await api(`${intakePath}/batches/${button.dataset.intakeDetail}`);
      if (!history.isConnected) return;
      const assets = detailTable(["资产编号", "设备型号", "SN", "存放位置", "当前状态"],
        batch.assets.map(asset => [asset, `${asset.brand} ${asset.model}`, asset.sn, asset.location, statusName(asset.status)]),
        asset => recordLink("assets", asset.id, asset.asset_code));
      openDialog(`${intakeNo(batch.id)} 入库批次`, facts([
        ["入库数量", `${batch.item_count} 台`], ["操作人", batch.operator], ["入库时间", batch.created_at],
      ]) + `<div class="intake-batch-assets">${assets}</div>`, { wide: true });
    } catch (error) {
      if (history.isConnected) notice(error.message, true);
    } finally {
      button.disabled = false;
    }
  });

  void loadHistory();
}
