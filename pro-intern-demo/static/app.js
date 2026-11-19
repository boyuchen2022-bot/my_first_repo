const state = {
  page: 1,
  size: 8,
  status: "all", // all | pending | completed
  priority: "",
  q: "",
  totalPages: 1,
};

const PRIORITY_TEXT = { high: "高", normal: "普通", low: "低" };

const $ = (selector) => document.querySelector(selector);

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });

  if (!response.ok) {
    let detail = `请求失败（${response.status}）`;
    try {
      const data = await response.json();
      if (typeof data.detail === "string") {
        detail = data.detail;
      } else if (Array.isArray(data.detail) && data.detail.length) {
        detail = data.detail[0].msg || detail;
      }
    } catch {
      /* 保持默认提示 */
    }
    throw new Error(detail);
  }

  return response.status === 204 ? null : response.json();
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[char]);
}

function formatTime(value) {
  if (!value) return "";
  return String(value).replace("T", " ").slice(0, 16);
}

function toast(message) {
  const el = $("#toast");
  el.textContent = message;
  el.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => {
    el.hidden = true;
  }, 2200);
}

function buildQuery() {
  const params = new URLSearchParams({ page: state.page, size: state.size });
  if (state.status !== "all") {
    params.set("completed", state.status === "completed");
  }
  if (state.priority) params.set("priority", state.priority);
  if (state.q) params.set("q", state.q);
  return params.toString();
}

function renderItems(items) {
  const list = $("#list");
  list.innerHTML = items
    .map((todo) => `
      <li class="item ${todo.completed ? "done" : ""}" data-id="${todo.id}">
        <button type="button" class="check" data-action="toggle"
                title="${todo.completed ? "标记为未完成" : "标记为已完成"}"
                aria-label="${todo.completed ? "标记为未完成" : "标记为已完成"}"></button>
        <div class="item-main">
          <div class="item-title">${escapeHtml(todo.title)}</div>
          ${todo.description ? `<p class="item-desc">${escapeHtml(todo.description)}</p>` : ""}
          <div class="item-meta">
            <span class="badge ${todo.priority}">${PRIORITY_TEXT[todo.priority] ?? todo.priority}</span>
            <span>创建于 ${formatTime(todo.created_at)}</span>
          </div>
        </div>
        <div class="item-actions">
          <button type="button" class="ghost danger" data-action="delete">删除</button>
        </div>
      </li>
    `)
    .join("");

  $("#empty").hidden = items.length > 0;
}

function renderStats(stats) {
  $("#stat-total").textContent = stats.total;
  $("#stat-pending").textContent = stats.pending;
  $("#stat-completed").textContent = stats.completed;
  $("#stat-high").textContent = stats.by_priority.high ?? 0;
}

function renderPager() {
  $("#page-info").textContent = `第 ${state.page} / ${state.totalPages} 页`;
  $("#prev").disabled = state.page <= 1;
  $("#next").disabled = state.page >= state.totalPages;
}

async function load() {
  try {
    const [data, stats] = await Promise.all([
      api(`/api/todos?${buildQuery()}`),
      api("/api/todos/stats"),
    ]);

    state.totalPages = Math.max(1, Math.ceil(data.total / state.size));
    if (state.page > state.totalPages) {
      state.page = state.totalPages;
      return load();
    }

    renderItems(data.items);
    renderStats(stats);
    renderPager();
  } catch (error) {
    toast(error.message);
  }
}

/* ---------- 事件绑定 ---------- */

$("#create-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const title = $("#title").value.trim();
  if (!title) return;

  const payload = {
    title,
    description: $("#description").value.trim() || null,
    priority: $("#priority").value,
  };

  try {
    await api("/api/todos", { method: "POST", body: JSON.stringify(payload) });
    event.target.reset();
    $("#priority").value = "normal";
    state.page = 1;
    await load();
    toast("已添加");
  } catch (error) {
    toast(error.message);
  }
});

$("#list").addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-action]");
  if (!button) return;

  const item = button.closest(".item");
  const id = item.dataset.id;
  const action = button.dataset.action;

  try {
    if (action === "toggle") {
      item.classList.toggle("done");
      button.disabled = true;
      await api(`/api/todos/${id}/toggle`, { method: "PATCH" });
    } else if (action === "delete") {
      await api(`/api/todos/${id}`, { method: "DELETE" });
      toast("已删除");
    }
    await load();
  } catch (error) {
    toast(error.message);
    await load();
  }
});

$("#filters").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-status]");
  if (!button) return;

  state.status = button.dataset.status;
  state.page = 1;
  document
    .querySelectorAll("#filters .chip")
    .forEach((chip) => chip.classList.toggle("active", chip === button));
  load();
});

$("#filter-priority").addEventListener("change", (event) => {
  state.priority = event.target.value;
  state.page = 1;
  load();
});

let searchTimer;
$("#search").addEventListener("input", (event) => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    state.q = event.target.value.trim();
    state.page = 1;
    load();
  }, 300);
});

$("#clear-completed").addEventListener("click", async () => {
  try {
    const result = await api("/api/todos/completed", { method: "DELETE" });
    state.page = 1;
    await load();
    toast(result.deleted ? `已清除 ${result.deleted} 条` : "没有已完成的待办");
  } catch (error) {
    toast(error.message);
  }
});

$("#prev").addEventListener("click", () => {
  if (state.page > 1) {
    state.page -= 1;
    load();
  }
});

$("#next").addEventListener("click", () => {
  if (state.page < state.totalPages) {
    state.page += 1;
    load();
  }
});

/* ---------- 自然语言助手：一次一个任务，确认 / 补充都在弹窗里 ---------- */

const STATUS_TEXT = {
  pending: "待确认",
  success: "已执行",
  cancelled: "已取消",
  failed: "失败",
};

const INTENT_TEXT = {
  recommend: "查看建议",
  stats: "查看统计",
  search: "查询待办",
  create_todo: "新增待办",
  update_todo: "修改待办",
  delete_old_completed: "清理旧完成",
  clear_completed: "清除已完成",
  delete_todo: "删除待办",
  toggle_todo: "切换完成",
  answer: "直接回答",
  irrelevant: "无关输入",
  unknown: "未识别",
};

const STEP_TEXT = {
  api: "接口",
  llm: "模型",
  parse: "规则",
  sql: "SQL",
  logic: "逻辑",
  confirm: "确认",
  cancel: "取消",
};

const task = {
  sessionId: (() => {
    let id = sessionStorage.getItem("task-session-id");
    if (!id) {
      id = window.crypto && crypto.randomUUID
        ? crypto.randomUUID()
        : `s-${Date.now()}-${Math.random().toString(16).slice(2)}`;
      sessionStorage.setItem("task-session-id", id);
    }
    return id;
  })(),
  mode: null, // info | clarify | confirm
  action: null,
  busy: false,
};

function selectableAction(action) {
  return [
    "delete_todo",
    "delete_old_completed",
    "clear_completed",
    "toggle_todo",
    "update_todo",
  ].includes(action.kind);
}

function showModalShell({
  title,
  hint,
  mode,
  okText,
  showCancel,
  showInput,
}) {
  task.mode = mode;
  task.action = null;

  $("#modal-title").textContent = title;
  const hintEl = $("#modal-hint");
  hintEl.textContent = hint || "";
  hintEl.hidden = !hint;

  $("#modal-input-wrap").hidden = !showInput;
  $("#modal-input").value = "";
  $("#modal-items").innerHTML = "";
  $("#modal-items").hidden = true;

  $("#modal-ok").textContent = okText;
  $("#modal-ok").hidden = false;
  $("#modal-ok").disabled = false;
  $("#modal-cancel").hidden = !showCancel;

  $("#modal").hidden = false;
  document.body.classList.add("modal-open");
}

function openInfo(title, text) {
  showModalShell({
    title,
    hint: text,
    mode: "info",
    okText: "知道了",
    showCancel: false,
    showInput: false,
  });
  $("#modal-ok").focus();
}

function openClarify(question) {
  showModalShell({
    title: "需要补充信息",
    hint: question,
    mode: "clarify",
    okText: "继续",
    showCancel: true,
    showInput: true,
  });
  updateModalOk();
  $("#modal-input").focus();
}

function openConfirm(action, reply) {
  const selectable = selectableAction(action);
  showModalShell({
    title: action.title,
    hint: [reply, action.hint].filter(Boolean).join("\n"),
    mode: "confirm",
    okText: action.confirm_text || "确认",
    showCancel: true,
    showInput: false,
  });

  task.action = action;
  $("#modal-items").hidden = !action.items.length;
  $("#modal-items").innerHTML = action.items
    .map((item) => {
      const inner = `
        <div class="modal-item-main">
          <div class="modal-item-title">${escapeHtml(item.title)}</div>
          ${item.meta ? `<div class="modal-item-meta">${escapeHtml(item.meta)}</div>` : ""}
        </div>`;
      return `
        <li class="modal-item">
          ${
            selectable
              ? `<label><input type="checkbox" data-id="${item.id}" checked />${inner}</label>`
              : inner
          }
        </li>`;
    })
    .join("");

  if (selectable) {
    $("#modal-items")
      .querySelectorAll("input[type=checkbox]")
      .forEach((box) => box.addEventListener("change", updateModalOk));
  }
  updateModalOk();
  $("#modal-ok").focus();
}

function updateModalOk() {
  if (task.mode === "clarify") {
    $("#modal-ok").disabled = $("#modal-input").value.trim() === "";
    return;
  }
  const boxes = $("#modal-items").querySelectorAll("input[type=checkbox]");
  $("#modal-ok").disabled =
    boxes.length > 0 && !Array.from(boxes).some((box) => box.checked);
}

function closeModal() {
  $("#modal").hidden = true;
  document.body.classList.remove("modal-open");
  task.mode = null;
  task.action = null;
}

function setBusy(busy) {
  task.busy = busy;
  $("#task-submit").disabled = busy;
  $("#task-input").disabled = busy;
  $("#task-submit").textContent = busy ? "处理中…" : "执行";
}

async function submitTask(message) {
  if (task.busy) return;
  setBusy(true);

  try {
    const data = await api("/api/chat", {
      method: "POST",
      body: JSON.stringify({ session_id: task.sessionId, message }),
    });
    handleTaskResponse(data);
    await load();
    await loadLogs();
  } catch (error) {
    openInfo("执行失败", error.message);
  } finally {
    setBusy(false);
  }
}

function handleTaskResponse(data) {
  if (data.type === "confirm" && data.action) {
    openConfirm(data.action, data.reply);
    return;
  }
  if (data.type === "clarify") {
    openClarify(data.reply);
    return;
  }
  openInfo("执行结果", data.reply);
}

async function onModalOk() {
  if (task.mode === "info") {
    closeModal();
    return;
  }

  if (task.mode === "clarify") {
    const answer = $("#modal-input").value.trim();
    if (!answer) return;
    closeModal();
    await submitTask(answer);
    return;
  }

  if (task.mode !== "confirm") return;

  const action = task.action;
  if (!action) return;

  const selectable = selectableAction(action);
  const selectedIds = selectable
    ? Array.from(
        document.querySelectorAll("#modal-items input[type=checkbox]:checked")
      ).map((box) => Number(box.dataset.id))
    : [];

  closeModal();

  try {
    const data = await api("/api/chat/confirm", {
      method: "POST",
      body: JSON.stringify({
        session_id: task.sessionId,
        action_id: action.action_id,
        selected_ids: selectedIds,
      }),
    });
    handleTaskResponse(data);
  } catch (error) {
    openInfo("执行失败", error.message);
  }

  await load();
  await loadLogs();
}

async function onModalCancel() {
  const mode = task.mode;
  const action = task.action;
  closeModal();

  if (mode === "info") return;

  try {
    if (mode === "clarify") {
      await api("/api/chat/cancel", {
        method: "POST",
        body: JSON.stringify({ session_id: task.sessionId }),
      });
      toast("已取消，没有创建任何待办");
    } else if (mode === "confirm" && action) {
      await api("/api/chat/cancel", {
        method: "POST",
        body: JSON.stringify({
          session_id: task.sessionId,
          action_id: action.action_id,
        }),
      });
      toast("已取消，没有修改数据");
    }
  } catch (error) {
    toast(error.message);
  }

  await loadLogs();
}

async function loadLogs() {
  try {
    const data = await api("/api/chat/logs?limit=30");
    renderLogs(data.items);
  } catch (error) {
    /* 历史操作加载失败不打扰主流程 */
  }
}

function renderLogs(items) {
  const box = $("#logs");
  if (!items.length) {
    box.innerHTML = `<p class="empty">还没有历史操作，用上方的输入框发起一个任务试试。</p>`;
    return;
  }

  box.innerHTML = items
    .map(
      (log) => `
      <details class="log">
        <summary>
          <span class="log-status ${log.status}">${STATUS_TEXT[log.status] ?? log.status}</span>
          <span class="log-summary">${escapeHtml(log.summary)}</span>
          <span class="log-time">${formatTime(log.created_at)}</span>
        </summary>
        <div class="log-body">
          <p>任务：「${escapeHtml(log.user_message)}」</p>
          <p>意图：${escapeHtml(INTENT_TEXT[log.intent] ?? log.intent)}</p>
          <ol class="log-steps">
            ${(log.steps || [])
              .map(
                (step) => `
              <li>
                <span class="step-kind ${step.kind}">${STEP_TEXT[step.kind] ?? step.kind}</span>
                <div class="step-main">
                  <div class="step-title">${escapeHtml(step.title)}</div>
                  <pre class="step-detail">${escapeHtml(step.detail)}</pre>
                </div>
              </li>`
              )
              .join("")}
          </ol>
        </div>
      </details>`
    )
    .join("");
}

$("#task-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const message = $("#task-input").value.trim();
  if (!message) return;
  $("#task-input").value = "";
  submitTask(message);
});

$("#modal-ok").addEventListener("click", onModalOk);
$("#modal-cancel").addEventListener("click", onModalCancel);
$(".modal-mask").addEventListener("click", onModalCancel);

$("#modal-input").addEventListener("input", updateModalOk);
$("#modal-input").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !$("#modal-ok").disabled) {
    event.preventDefault();
    onModalOk();
  }
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !$("#modal").hidden) {
    onModalCancel();
  }
});

$("#refresh-logs").addEventListener("click", loadLogs);

load();
loadLogs();
