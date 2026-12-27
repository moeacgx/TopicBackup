const PAGES = ["备份任务", "备用频道", "恢复队列", "系统设置"];
const PAGE_ICONS = ["folder", "pool", "refresh", "setting"];
const GROUP_ICONS = ["folder", "code", "image", "book"];
const GROUP_COLORS = ["", "violet", "sand", "sky"];
const MAX_TELEGRAM_USER_ID = 4503599627370495n;
const ACTIVE_QUEUE_STATUSES = new Set(["pending", "running", "stopping", "waiting_standby"]);

const SVG_PATHS = {
  box: "M3 8l9 5 9-5-9-5z M3 12l9 5 9-5 M3 16l9 5 9-5",
  pool: "M4 5h16v5H4z M4 14h16v5H4z M7 8h.1M7 17h.1",
  refresh: "M20 11a8 8 0 1 0-2 6 M20 4v7h-7",
  setting: "M4 6h6m5 0h5M4 12h10m5 0h1M4 18h3m5 0h8 M10 4h5v4h-5zM14 10h5v4h-5zM7 16h5v4H7z",
  right: "M9 5l7 7-7 7",
  plus: "M12 5v14M5 12h14",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0M15 15l6 6",
  more: "M5 12h.1M12 12h.1M19 12h.1",
  plane: "M21 3L3 10l7 3 3 7z M10 13L21 3",
  arrow: "M3 12h17M15 7l5 5-5 5",
  book: "M4 4h5q3 0 3 3 0-3 3-3h5v15h-5q-3 0-3 2 0-2-3-2H4z M12 7v13",
  code: "M8 7l-5 5 5 5M16 7l5 5-5 5M14 4l-4 16",
  image: "M3 4h18v16H3z M3 16l6-6 6 6 3-3 3 3M16 8h.5",
  user: "M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21q0-7 8-7t8 7",
  users: "M13 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M2 20q0-6 7-6t7 6M17 5q5 4 0 7M18 15q4 1 4 5",
  up: "M12 16V3M7 8l5-5 5 5M4 16v4h16v-4",
  close: "M6 6l12 12M6 18L18 6",
  pause: "M8 5v14M16 5v14",
  play: "M6 4l13 8-13 8z",
  trash: "M3 6h18M8 6V3h8v3M5 6l1 15h12l1-15M10 10v7M14 10v7",
  folder: "M3 5h7l2 3h9v12H3z",
  timer: "M20 12a8 8 0 1 1-16 0 8 8 0 1 1 16 0 M12 8v5l3 1",
  ok: "M4 12l5 5L20 6",
};

const PERF_PROFILES = [
  { key: "saving", name: "节省", values: [1, 1, 1, 1] },
  { key: "balanced", name: "均衡", values: [2, 2, 1, 4] },
  { key: "high", name: "高性能", values: [4, 4, 2, 6] },
  { key: "full", name: "满速", values: [5, 6, 3, 8] },
];
const PERF_LIMITS = [
  { name: "历史下载", unit: "组", max: 5, hint: "一个相册算一组，按原顺序发送。" },
  { name: "实时重传", unit: "个任务", max: 6, hint: "同时下载并重传的任务数，影响磁盘占用。" },
  { name: "MD5 改写", unit: "个文件", max: 3, hint: "仅处理开启改写的任务，主要占用内存和处理器。" },
  { name: "单文件上传", unit: "条连接", max: 8, hint: "每个文件的连接上限，小文件自动减少。" },
];
const PERF_CLEANUP_OPTIONS = [1, 6, 12, 24, 48, 72];
const QUEUE_STATUS_META = {
  pending: { label: "待执行", tone: "info" },
  running: { label: "执行中", tone: "warning" },
  stopping: { label: "停止中", tone: "warning" },
  waiting_standby: { label: "等待备用频道", tone: "paused" },
  failed: { label: "失败", tone: "error" },
  stopped: { label: "已停止", tone: "paused" },
  done: { label: "已完成", tone: "ok" },
};

const state = {
  page: 0,
  settingsOpen: 0,
  sourceGroups: [],
  topics: [],
  bindings: [],
  standby: [],
  queue: [],
  banned: [],
  authStatus: null,
  updateStatus: null,
  updateProgress: null,
  adminData: { admins: [], count: 0 },
  adminUidInput: "",
  adminInputError: "",
  perf: {
    saved: null,
    draft: null,
    tempDir: "",
    saving: false,
  },
  filter: 0,
  query: "",
  openedGroupId: null,
  openedQueueId: null,
  standbySelected: new Set(),
  groupModalId: null,
  topicModal: null,
  wizard: null,
  range: null,
  login: null,
  updateBusy: false,
};

let modalResolver = null;
let toastTimer = null;
let modalRenderSeq = 0;

function icon(key, cls = "") {
  return `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${
    key === "more" ? "3.4" : "1.8"
  }" stroke-linecap="round" stroke-linejoin="round" class="${esc(cls)}"><path d="${SVG_PATHS[key] || ""}"/></svg>`;
}

function esc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function errorMessage(error) {
  return error && error.message ? error.message : String(error || "未知错误");
}

function formatDateTime(value) {
  if (!value) {
    return "-";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return String(value);
  }
  return date.toLocaleString("zh-CN", { hour12: false });
}

function normalizeVersionText(value) {
  return String(value || "").trim().replace(/^v/i, "");
}

async function api(path, options = {}) {
  const isFormData = options && options.body instanceof FormData;
  const headers = isFormData ? {} : { "Content-Type": "application/json" };
  const response = await fetch(path, {
    headers,
    credentials: "same-origin",
    ...options,
  });

  const text = await response.text();
  const contentType = String(response.headers.get("content-type") || "").toLowerCase();
  let data = {};
  if (text) {
    if (contentType.includes("application/json")) {
      try {
        data = JSON.parse(text);
      } catch (error) {
        throw new Error(`接口返回 JSON 解析失败（HTTP ${response.status}）`);
      }
    } else {
      const snippet = text.slice(0, 120).trim();
      if (snippet.startsWith("<!DOCTYPE") || snippet.startsWith("<html")) {
        if (response.redirected && String(response.url || "").includes("/login")) {
          window.location.href = "/login";
          throw new Error("后台会话已过期，请重新登录");
        }
        throw new Error(`接口返回了 HTML 页面（HTTP ${response.status}），可能请求超时或会话失效`);
      }
      data = { detail: snippet };
    }
  }

  if (!response.ok) {
    if (response.status === 401 && !String(path).startsWith("/api/panel-auth/")) {
      window.location.href = "/login";
      throw new Error("后台会话已过期，请重新登录");
    }
    const detail = data.detail || (text ? text.slice(0, 300) : `请求失败（HTTP ${response.status}）`);
    throw new Error(detail);
  }
  return data;
}

function toast(text, type = "info") {
  const el = document.getElementById("toast");
  if (!el) {
    return;
  }
  if (toastTimer) {
    clearTimeout(toastTimer);
  }
  el.textContent = String(text || "");
  el.className = `toast${type && type !== "info" ? ` is-${type}` : ""}`;
  if (!text) {
    return;
  }
  const duration = type === "error" ? 6000 : 3200;
  toastTimer = setTimeout(() => {
    el.textContent = "";
    el.className = "toast";
  }, duration);
}

function showError(error, prefix = "操作失败") {
  toast(`${prefix}：${errorMessage(error)}`, "error");
}

function setBusy(button, busy, busyText = "处理中...") {
  if (!button) {
    return;
  }
  if (busy) {
    if (button.dataset.busy === "1") {
      return;
    }
    button.dataset.busy = "1";
    button.dataset.previousDisabled = button.disabled ? "1" : "0";
    button.dataset.originalHtml = button.innerHTML;
    button.disabled = true;
    button.textContent = busyText;
    return;
  }
  if (button.dataset.busy !== "1") {
    return;
  }
  button.disabled = button.dataset.previousDisabled === "1";
  if (button.dataset.originalHtml !== undefined) {
    button.innerHTML = button.dataset.originalHtml;
  }
  delete button.dataset.busy;
  delete button.dataset.originalHtml;
  delete button.dataset.previousDisabled;
}

function isEditingField() {
  const active = document.activeElement;
  if (!active) {
    return false;
  }
  const tag = String(active.tagName || "").toUpperCase();
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
}

function setModal({ title, body = "", footer = "" }) {
  const modal = document.getElementById("modal");
  if (!modal) {
    return;
  }
  modalRenderSeq += 1;
  modal.innerHTML = `
    <div class="top between">
      <h2 id="modal-heading">${esc(title)}</h2>
      <button type="button" class="icon" data-action="modal-close" aria-label="关闭">${icon("close")}</button>
    </div>
    <div class="stage">${body}<p class="error" id="modal-error" role="alert"></p></div>
    ${footer ? `<div class="bottom">${footer}</div>` : ""}
  `;
  if (!modal.open) {
    modal.showModal();
  }
  modal.scrollTop = 0;
}

function setModalError(message) {
  const el = document.getElementById("modal-error");
  if (el) {
    el.textContent = message || "";
  }
}

function closeModal() {
  const modal = document.getElementById("modal");
  if (!modal || !modal.open) {
    return;
  }
  modal.close();
}

function modalDismiss() {
  if (modalResolver) {
    resolveModal(false);
    return;
  }
  cancelModalOperations();
  closeModal();
}

function cancelModalOperations() {
  if (state.wizard && state.wizard.modalToken === modalRenderSeq) {
    state.wizard.cancelled = true;
    state.wizard = null;
  }
  if (state.topicModal && state.topicModal.modalToken === modalRenderSeq) {
    state.topicModal.cancelled = true;
    state.topicModal = null;
  }
}

function wizardSubmissionActive(wizard) {
  return state.wizard === wizard && !wizard.cancelled;
}

function topicModalActive(tm) {
  return state.topicModal === tm && !tm.cancelled;
}

function wizardOwnsModal(wizard) {
  return wizardSubmissionActive(wizard) && wizard.modalToken === modalRenderSeq;
}

function topicModalOwns(tm) {
  return topicModalActive(tm) && tm.modalToken === modalRenderSeq;
}

function resolveModal(result) {
  const resolver = modalResolver;
  modalResolver = null;
  closeModal();
  if (resolver) {
    resolver(Boolean(result));
  }
}

function askConfirm({
  title,
  message = "",
  details = [],
  confirmText = "确认",
  cancelText = "取消",
  tone = "primary",
}) {
  const detailHtml = details.length
    ? `<ul class="modal-details">${details.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>`
    : "";
  const body = `${message ? `<p style="margin:0 0 8px">${esc(message)}</p>` : ""}${detailHtml}`;
  const confirmClass = tone === "danger" ? "danger" : "primary";
  const footer = `<button type="button" class="outline" data-action="modal-cancel">${esc(cancelText)}</button><button type="button" class="${confirmClass}" data-action="modal-confirm">${esc(confirmText)}</button>`;
  setModal({ title, body, footer });
  return new Promise((resolve) => {
    modalResolver = resolve;
  });
}

function showInfo({ title, message = "", details = [], confirmText = "知道了" }) {
  const detailHtml = details.length
    ? `<ul class="modal-details">${details.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>`
    : "";
  const body = `${message ? `<p style="margin:0 0 8px">${esc(message)}</p>` : ""}${detailHtml}`;
  const footer = `<button type="button" class="primary" data-action="modal-confirm">${esc(confirmText)}</button>`;
  setModal({ title, body, footer });
  return new Promise((resolve) => {
    modalResolver = resolve;
  });
}

/* ---------- 数据加载 ---------- */

function perfFromApi(data) {
  const values = (data && data.values) || {};
  const baseKey = String((data && data.base_profile) || "balanced");
  let level = PERF_PROFILES.findIndex((item) => item.key === baseKey);
  if (level < 0) {
    level = 1;
  }
  return {
    level,
    values: [
      Number(values.history_download ?? 2),
      Number(values.realtime_retransfer ?? 2),
      Number(values.md5_mutation ?? 1),
      Number(values.upload_connections ?? 4),
    ],
    cleanup: Number((data && data.cleanup_hours) ?? 24),
    md5: !!(data && data.md5_mutation_enabled),
  };
}

function clonePerf(config) {
  return {
    level: config.level,
    values: [...config.values],
    cleanup: config.cleanup,
    md5: !!config.md5,
  };
}

function perfDirty() {
  if (!state.perf.saved || !state.perf.draft) {
    return false;
  }
  return JSON.stringify(state.perf.saved) !== JSON.stringify(state.perf.draft);
}

function perfValuesEqual(left, right) {
  return (
    Array.isArray(left) &&
    Array.isArray(right) &&
    left.length === right.length &&
    left.every((value, index) => Number(value) === Number(right[index]))
  );
}

function applyPerfFromApi(data, force = false) {
  const incoming = perfFromApi(data);
  const previousSaved = state.perf.saved;
  const previousDraft = state.perf.draft;
  state.perf.saved = incoming;
  state.perf.tempDir = String((data && data.download_temp_dir) || "");
  if (force || !previousSaved || !previousDraft) {
    state.perf.draft = clonePerf(incoming);
    return;
  }
  const draft = clonePerf(previousDraft);
  if (Number(draft.cleanup) === Number(previousSaved.cleanup)) {
    draft.cleanup = incoming.cleanup;
  }
  if (!!draft.md5 === !!previousSaved.md5) {
    draft.md5 = incoming.md5;
  }
  if (
    Number(draft.level) === Number(previousSaved.level) &&
    perfValuesEqual(draft.values, previousSaved.values)
  ) {
    draft.level = incoming.level;
    draft.values = [...incoming.values];
  } else {
    for (let index = 0; index < draft.values.length; index += 1) {
      if (Number(draft.values[index]) === Number(previousSaved.values[index])) {
        draft.values[index] = incoming.values[index];
      }
    }
    if (Number(draft.level) === Number(previousSaved.level)) {
      draft.level = incoming.level;
    }
  }
  state.perf.draft = draft;
}

async function loadAll() {
  const specs = [
    ["sourceGroups", "/api/source-groups"],
    ["topics", "/api/topics"],
    ["bindings", "/api/bindings"],
    ["standby", "/api/channels/standby"],
    ["queue", "/api/queue/recovery"],
    ["banned", "/api/channels/banned"],
    ["authStatus", "/api/auth/status"],
    ["adminData", "/api/settings/bot-admins"],
    ["updateStatus", "/api/update/status"],
  ];
  const results = await Promise.allSettled(specs.map(([, url]) => api(url)));
  let firstError = null;
  results.forEach((result, index) => {
    const key = specs[index][0];
    if (result.status === "fulfilled") {
      state[key] = result.value;
    } else if (!firstError) {
      firstError = result.reason;
    }
  });
  try {
    const perfData = await api("/api/settings/performance");
    applyPerfFromApi(perfData, false);
  } catch (error) {
    if (!firstError) {
      firstError = error;
    }
  }

  for (const key of ["sourceGroups", "topics", "bindings", "standby", "queue", "banned"]) {
    if (!Array.isArray(state[key])) {
      state[key] = [];
    }
  }
  if (!state.adminData || !Array.isArray(state.adminData.admins)) {
    state.adminData = { admins: [], count: 0 };
  }
  const validStandbyIds = new Set(state.standby.map((item) => Number(item.chat_id)));
  for (const id of Array.from(state.standbySelected)) {
    if (!validStandbyIds.has(id)) {
      state.standbySelected.delete(id);
    }
  }
  if (
    state.updateStatus &&
    !state.updateBusy &&
    state.updateStatus.progress
  ) {
    state.updateProgress = state.updateStatus.progress;
  }
  return firstError;
}

async function reloadAndRender() {
  const error = await loadAll();
  if (error) {
    showError(error, "刷新数据失败");
  }
  render();
}

/* ---------- 通用展示辅助 ---------- */

function findGroup(groupId) {
  return state.sourceGroups.find((item) => Number(item.id) === Number(groupId)) || null;
}

function findTopic(groupId, topicId) {
  return (
    state.topics.find(
      (item) =>
        Number(item.source_group_id) === Number(groupId) &&
        Number(item.topic_id) === Number(topicId)
    ) || null
  );
}

function getBinding(groupId, topicId) {
  return (
    state.bindings.find(
      (item) =>
        Number(item.source_group_id) === Number(groupId) &&
        Number(item.topic_id) === Number(topicId) &&
        Number(item.active) === 1
    ) || null
  );
}

function topicsForGroup(groupId) {
  return state.topics.filter((item) => Number(item.source_group_id) === Number(groupId));
}

function bindingLabel(binding) {
  if (!binding) {
    return "";
  }
  return String(binding.channel_title || binding.channel_chat_id || "");
}

function channelRefLabel(binding) {
  if (!binding) {
    return "";
  }
  if (binding.channel_title) {
    return `${binding.channel_title}（${binding.channel_chat_id}）`;
  }
  return String(binding.channel_chat_id || "");
}

function isTelegramConnected() {
  return !!(
    state.authStatus &&
    state.authStatus.user_authorized &&
    state.authStatus.bot_authorized
  );
}

function footerTelegramText() {
  return isTelegramConnected() ? "Telegram 已连接" : "Telegram 待登录";
}

function accountText(account) {
  if (!account) {
    return "暂无账号信息";
  }
  const parts = [];
  if (account.first_name) {
    parts.push(String(account.first_name));
  }
  if (account.username) {
    parts.push(`@${account.username}`);
  }
  if (account.id) {
    parts.push(`ID ${account.id}`);
  }
  return parts.length ? parts.join(" · ") : "暂无账号信息";
}

function statusTextClass(ok, error = "") {
  if (ok) {
    return "status";
  }
  return error ? "status error" : "status paused";
}

function recoveryRangeLabel(job) {
  const mode = String((job && job.range_mode) || "auto");
  const start = Math.max(0, Number((job && job.range_start) || 0));
  const rawEnd = job ? job.range_end : null;
  const end =
    rawEnd === null || rawEnd === undefined || rawEnd === "" || Number(rawEnd) === 0
      ? null
      : Number(rawEnd);
  if (mode === "auto" || end === null) {
    return "自动恢复（从断点至最新消息）";
  }
  const startLabel = start === 0 ? "最早消息" : `#${start}`;
  if (mode === "all") {
    return `${startLabel} 至 #${end}（全部历史）`;
  }
  if (mode === "range") {
    return `${startLabel} 至 #${end}`;
  }
  return `${startLabel} 至 #${end}（创建时最新）`;
}

function queueStatusMeta(status) {
  return QUEUE_STATUS_META[status] || { label: status || "未知状态", tone: "paused" };
}

/* ---------- 顶部栏、页脚与页面渲染 ---------- */

function renderBar() {
  const bar = document.getElementById("bar");
  if (!bar) {
    return;
  }
  const queueCount = state.queue.length;
  const connected = isTelegramConnected();
  bar.innerHTML = `
    <button type="button" class="brand" data-action="nav" data-page="0"><span class="logo">${icon("box")}</span>TopicBackup</button>
    <nav class="nav" aria-label="后台导航">
      ${PAGES.map((label, index) => {
        const badge =
          index === 2 && queueCount > 0
            ? `<span class="number">${esc(queueCount)}</span>`
            : "";
        return `<button type="button" class="${index === state.page ? "on" : ""}" data-action="nav" data-page="${index}" ${
          index === state.page ? 'aria-current="page"' : ""
        }>${icon(PAGE_ICONS[index])}${esc(label)}${badge}</button>`;
      }).join("")}
    </nav>
    <button type="button" class="profile${connected ? "" : " offline"}" data-action="open-profile" aria-label="账号菜单">
      <span>管</span><b>管理员</b>${icon("right", "rot")}
    </button>
  `;
}

function renderFooter() {
  const version = normalizeVersionText((state.updateStatus && state.updateStatus.current_version) || "") || "-";
  const connected = isTelegramConnected();
  return `
    <footer>
      <div class="flex">
        <button type="button" data-action="footer-telegram"><span class="status${connected ? "" : " warning"}">${esc(footerTelegramText())}</span></button>
        <span>·</span>
        <button type="button" data-action="footer-version"><span data-footer-version>v${esc(version)}</span></button>
      </div>
    </footer>
  `;
}

function render() {
  renderBar();
  const pageEl = document.getElementById("page");
  if (!pageEl) {
    return;
  }
  let body = "";
  if (state.page === 0) {
    body = renderTasksPage();
  } else if (state.page === 1) {
    body = renderStandbyPage();
  } else if (state.page === 2) {
    body = renderRecoveryPage();
  } else {
    body = renderSettingsPage();
  }
  pageEl.innerHTML = body + renderFooter();
  if (state.page === 3) {
    updatePerformanceView();
    updateUpdateSummaryDom();
  }
  bindPageToggleEvents();
}

function bindPageToggleEvents() {
  document.querySelectorAll("details[data-setting-index]").forEach((details) => {
    details.addEventListener("toggle", () => {
      const index = Number(details.dataset.settingIndex);
      if (details.open) {
        state.settingsOpen = index;
        document.querySelectorAll("details[data-setting-index]").forEach((other) => {
          if (other !== details && other.open) {
            other.open = false;
          }
        });
      } else if (state.settingsOpen === index) {
        state.settingsOpen = -1;
      }
    });
  });
  document.querySelectorAll("details[data-queue-id]").forEach((details) => {
    details.addEventListener("toggle", () => {
      const id = Number(details.dataset.queueId);
      if (details.open) {
        state.openedQueueId = id;
      } else if (state.openedQueueId === id) {
        state.openedQueueId = null;
      }
    });
  });
}

function pageHeader(note, actionHtml = "") {
  return `
    <div class="between head">
      <div>
        <h1>${esc(PAGES[state.page])}</h1>
        <p>${esc(note)}</p>
      </div>
      ${actionHtml}
    </div>
  `;
}

/* ---------- 备份任务页 ---------- */

function renderTasksPage() {
  const groups = state.sourceGroups || [];
  let boundCount = 0;
  for (const topic of state.topics || []) {
    if (getBinding(topic.source_group_id, topic.topic_id)) {
      boundCount += 1;
    }
  }
  const filters = ["全部", "运行中", "已暂停"]
    .map(
      (label, index) =>
        `<button type="button" class="${index === state.filter ? "on" : ""}" data-action="task-filter" data-filter="${index}">${esc(label)}</button>`
    )
    .join("");
  return (
    pageHeader(
      `${groups.length} 个任务组　${boundCount} 个频道绑定`,
      `<button type="button" class="primary" data-action="wizard-open">${icon("plus")}新建任务组</button>`
    ) +
    `<div class="quick">
      <div class="filters" role="group" aria-label="任务组筛选">${filters}</div>
      <label class="search">${icon("search")}<input id="searchInput" data-input="search" aria-label="搜索任务组或话题" placeholder="搜索任务组或话题" value="${esc(state.query)}" autocomplete="off"></label>
    </div>
    <div id="groups">${renderGroupCards()}</div>`
  );
}

function topicMatchesQuery(topic, binding, query) {
  if (!query) {
    return true;
  }
  const haystack = `${topic.title || ""} ${bindingLabel(binding)}`.toLowerCase();
  return haystack.includes(query);
}

function renderGroupCards() {
  const groups = state.sourceGroups || [];
  const query = state.query.trim().toLowerCase();
  const rendered = [];
  groups.forEach((group, groupIndex) => {
    if (state.filter === 1 && Number(group.enabled) !== 1) {
      return;
    }
    if (state.filter === 2 && Number(group.enabled) === 1) {
      return;
    }
    const topics = topicsForGroup(group.id);
    const groupTitle = String(group.title || "未命名任务组");
    const groupMatches = query && groupTitle.toLowerCase().includes(query);
    const visibleTopics = topics.filter((topic) => {
      if (!query || groupMatches) {
        return true;
      }
      return topicMatchesQuery(topic, getBinding(group.id, topic.topic_id), query);
    });
    if (query && !groupMatches && visibleTopics.length === 0) {
      return;
    }
    const expanded = query ? true : Number(state.openedGroupId) === Number(group.id);
    const boundTopics = topics.filter((topic) => getBinding(group.id, topic.topic_id));
    const iconKey = GROUP_ICONS[groupIndex % GROUP_ICONS.length];
    const colorClass = GROUP_COLORS[groupIndex % GROUP_COLORS.length];
    const enabled = Number(group.enabled) === 1;
    const main = `
      <div class="group">
        <button type="button" aria-expanded="${expanded}" data-action="toggle-group" data-group-id="${esc(group.id)}">
          <span class="avatar ${esc(colorClass)}">${icon(iconKey)}</span>
          <span class="grow">
            <span class="lead"><span class="title">${esc(groupTitle)}</span></span>
            <span class="sub">${esc(topics.length)} 个话题　${esc(boundTopics.length)} 个已绑定</span>
          </span>
          <span class="status${enabled ? "" : " paused"}">${enabled ? "运行中" : "已暂停"}</span>
          ${icon("right", `fold ${expanded ? "rot" : ""}`)}
        </button>
        <button type="button" class="icon" data-action="group-options" data-group-id="${esc(group.id)}" aria-label="${esc(groupTitle)} 更多操作">${icon("more")}</button>
      </div>
    `;
    let table = "";
    if (expanded) {
      const rows = visibleTopics
        .map((topic) => renderMappingRow(group, topic))
        .join("");
      const emptyRow = topics.length === 0
        ? `<div class="empty">该任务组暂无话题，请点击同步话题获取。</div>`
        : "";
      table = `
        <div class="mapping labels"><span>源话题</span><i></i><span>目标频道</span><span>启用</span><i></i></div>
        ${rows}${emptyRow}
        <div class="between groupfoot">
          <button type="button" class="link" data-action="sync-group" data-group-id="${esc(group.id)}">${icon("refresh")}同步话题</button>
          <button type="button" class="muted" data-action="toggle-group-enabled" data-group-id="${esc(group.id)}">${enabled ? "暂停任务组" : "启动任务组"}</button>
        </div>
      `;
    }
    rendered.push(`<article class="box">${main}${table}</article>`);
  });
  if (rendered.length === 0) {
    const message = groups.length
      ? "没有匹配的任务组"
      : "新建任务组，开始备份第一个话题";
    return `<div class="box empty">${esc(message)}</div>`;
  }
  return rendered.join("");
}

function renderMappingRow(group, topic) {
  const binding = getBinding(group.id, topic.topic_id);
  const enabled = Number(topic.enabled) === 1;
  const title = String(topic.title || `话题 ${topic.topic_id}`);
  const target = binding
    ? `<button type="button" class="name" data-action="topic-open" data-group-id="${esc(group.id)}" data-topic-id="${esc(topic.topic_id)}">${icon("plane", "plane")}<span>${esc(bindingLabel(binding))}</span></button>`
    : `<button type="button" class="name link" data-action="topic-open" data-group-id="${esc(group.id)}" data-topic-id="${esc(topic.topic_id)}">${icon("plus")}绑定频道</button>`;
  return `
    <div class="mapping">
      <button type="button" class="name" data-action="topic-open" data-group-id="${esc(group.id)}" data-topic-id="${esc(topic.topic_id)}">
        <b class="hash">#</b><span>${esc(title)}</span>
      </button>
      <span class="arrow">${icon("arrow")}</span>
      ${target}
      <button type="button" class="switch${enabled ? " active" : ""}" role="switch" aria-checked="${enabled}" aria-label="启用 ${esc(title)}" data-action="toggle-topic" data-group-id="${esc(group.id)}" data-topic-id="${esc(topic.topic_id)}"></button>
      <button type="button" class="icon" data-action="topic-open" data-group-id="${esc(group.id)}" data-topic-id="${esc(topic.topic_id)}" aria-label="管理 ${esc(title)}">${icon("right")}</button>
    </div>
  `;
}

/* ---------- 备用频道页 ---------- */

function renderStandbyPage() {
  const list = state.standby || [];
  const rows = list
    .map((item, index) => {
      const title = String(item.title || `频道 ${item.chat_id}`);
      const username = item.username ? ` · @${item.username}` : "";
      return `
        <div class="row">
          <span class="avatar sky">${icon("plane")}</span>
          <div class="grow">
            <strong>${esc(title)}</strong>
            <small>取用顺序 ${index + 1}${esc(username)}</small>
          </div>
          <span class="status">可用</span>
          <button type="button" class="icon" data-action="standby-remove" data-chat-id="${esc(item.chat_id)}" aria-label="移除 ${esc(title)}">${icon("trash")}</button>
        </div>
      `;
    })
    .join("");
  return (
    pageHeader(
      `可用频道 ${list.length} 个，按列表顺序取用`,
      `<button type="button" class="primary" data-action="standby-add">${icon("plus")}添加频道</button>`
    ) +
    `<div class="box">${rows || `<div class="empty">暂无可用频道，添加后可自动换绑。</div>`}</div>
    <div class="between">
      <button type="button" class="link" data-action="standby-check">${icon("refresh")}检查可用性</button>
      <button type="button" class="muted" data-action="standby-organize">批量整理</button>
    </div>`
  );
}

/* ---------- 恢复队列页 ---------- */

function renderRecoveryPage() {
  const jobs = state.queue || [];
  const banned = state.banned || [];
  const jobHtml = jobs.length
    ? `<div class="box recovery">${jobs.map((job, index) => renderRecoveryJob(job, index)).join("")}</div>`
    : `<div class="box empty">暂无恢复任务</div>`;
  const bannedRows = banned.length
    ? banned
        .map((item) => {
          const channelTitle = item.channel_title || "未知频道";
          const sourceTitle = item.source_title || `任务组 #${item.source_group_id}`;
          const topicTitle = item.topic_title || `话题 #${item.topic_id}`;
          return `
            <div class="banned-row">
              <div class="grow">
                <strong>${esc(channelTitle)}</strong>
                <small>${esc(sourceTitle)} / ${esc(topicTitle)} · 频道 ID ${esc(item.channel_chat_id)} · ${esc(formatDateTime(item.detected_at))}</small>
                <small>原因：${esc(item.reason || "频道不可访问")}</small>
              </div>
              <span class="tag">频道失效</span>
            </div>
          `;
        })
        .join("")
    : `<div class="empty">暂无封禁频道记录。</div>`;
  const bannedClear = banned.length
    ? `<div class="line" style="margin-top:12px"><button type="button" class="red sm" data-action="banned-clear">清空封禁列表</button></div>`
    : "";
  return (
    pageHeader(
      `队列中有 ${jobs.length} 个任务`,
      `<button type="button" class="outline" data-action="monitor-run">${icon("refresh")}手动巡检</button>`
    ) +
    jobHtml +
    `<div class="box">
      <details>
        <summary>
          <span class="avatar">${icon("folder")}</span>
          <span class="grow"><strong>封禁记录</strong><span class="muted">${banned.length ? `${banned.length} 个失效频道` : "暂无失效频道"}</span></span>
          ${icon("right", "fold")}
        </summary>
        <div class="body">${bannedRows}${bannedClear}</div>
      </details>
      <details>
        <summary>
          <span class="avatar">${icon("setting")}</span>
          <span class="grow"><strong>队列维护</strong><span class="muted">重置卡住的任务或清理队列</span></span>
          ${icon("right", "fold")}
        </summary>
        <div class="body">
          <div class="line" style="margin-top:2px">
            <button type="button" class="outline sm" data-action="queue-run-next">执行下一个任务</button>
            <button type="button" class="outline sm" data-action="queue-reset-running">重置运行中任务</button>
            <button type="button" class="red sm" data-action="queue-clear-pending">清空待处理任务</button>
          </div>
        </div>
      </details>
    </div>`
  );
}

function renderRecoveryJob(job, index) {
  const id = Number(job.id);
  const status = String(job.status || "");
  const meta = queueStatusMeta(status);
  const topicTitle = job.topic_title || `话题 #${job.topic_id}`;
  const groupTitle = job.source_title || `任务组 #${job.source_group_id}`;
  const rangeText = recoveryRangeLabel(job);
  const targetChannel = job.new_channel_chat_id
    ? `${job.new_channel_title || "未知频道"}（${job.new_channel_chat_id}）`
    : job.old_channel_chat_id
      ? `待分配（原频道：${job.old_channel_title || "未知频道"} ${job.old_channel_chat_id}）`
      : "待分配";
  const canRun = ["pending", "waiting_standby"].includes(status);
  const canContinue = ["failed", "stopped"].includes(status);
  const canStop = ["running", "pending", "stopping", "waiting_standby"].includes(status);
  const canRestart = !["done", "running", "stopping"].includes(status);
  const canDelete = !["running", "stopping"].includes(status);
  const isOpen =
    Number(state.openedQueueId) === id ||
    (state.openedQueueId === null && index === 0);

  const buttons = [];
  if (canRun) {
    buttons.push(
      `<button type="button" class="primary sm" data-action="queue-run" data-id="${esc(id)}">立即执行</button>`
    );
  } else if (canContinue) {
    buttons.push(
      `<button type="button" class="primary sm" data-action="queue-continue" data-id="${esc(id)}">继续回补</button>`
    );
  } else if (canStop) {
    buttons.push(
      `<button type="button" class="outline sm" data-action="queue-stop" data-id="${esc(id)}">${status === "stopping" ? "强制停止" : "停止任务"}</button>`
    );
  }
  if (status !== "running" && status !== "stopping") {
    buttons.push(
      `<button type="button" class="outline sm" data-action="queue-restart" data-id="${esc(id)}" ${canRestart ? "" : "disabled"}>按原范围重跑</button>`
    );
  }
  if (canStop && canRun) {
    buttons.push(
      `<button type="button" class="outline sm" data-action="queue-stop" data-id="${esc(id)}">停止任务</button>`
    );
  }
  buttons.push(
    `<button type="button" class="red sm right" data-action="queue-delete" data-id="${esc(id)}" ${canDelete ? "" : "disabled"}>删除任务</button>`
  );

  const errorText = String(job.last_error || "").trim();
  const detailText =
    errorText ||
    (status === "running"
      ? "正在处理，断点会自动保存。"
      : "只处理本次选定的消息范围。");
  return `
    <details data-queue-id="${esc(id)}" ${isOpen ? "open" : ""}>
      <summary>
        <span class="avatar">${icon("timer")}</span>
        <span class="grow">
          <strong>${esc(topicTitle)}</strong>
          <span class="muted">${esc(groupTitle)} · ${esc(rangeText)}</span>
        </span>
        <span class="tag ${esc(meta.tone)}">${esc(meta.label)}</span>
        ${icon("right", "fold")}
      </summary>
      <div class="body">
        <p class="${status === "stopped" || status === "failed" ? "notice" : "note"}" style="margin:0 0 12px">${esc(detailText)}</p>
        <div class="range-fact"><small>任务组</small><strong>${esc(groupTitle)}</strong></div>
        <div class="range-fact"><small>话题</small><strong>${esc(topicTitle)}</strong></div>
        <div class="range-fact"><small>目标频道</small><strong>${esc(targetChannel)}</strong></div>
        <div class="range-fact"><small>消息范围</small><strong>${esc(rangeText)}</strong></div>
        <div class="range-fact"><small>状态</small><strong>${esc(meta.label)}</strong></div>
        <div class="range-fact"><small>断点</small><strong>${esc(job.last_cloned_message_id || 0)}</strong></div>
        <div class="range-fact"><small>重试次数</small><strong>${esc(job.retry_count || 0)}</strong></div>
        <p class="muted" style="margin-top:10px">创建时间：${esc(formatDateTime(job.created_at))} · 更新时间：${esc(formatDateTime(job.updated_at))}</p>
        <div class="line" style="margin-top:15px">${buttons.join("")}</div>
      </div>
    </details>
  `;
}

/* ---------- 系统设置页 ---------- */

function settingsSummary(iconKey, title, subtitleHtml) {
  return `
    <summary>
      <span class="avatar">${icon(iconKey)}</span>
      <span class="grow"><strong>${esc(title)}</strong>${subtitleHtml}</span>
      ${icon("right", "fold")}
    </summary>
  `;
}

function authSummaryText() {
  const auth = state.authStatus;
  if (!auth) {
    return "正在读取登录状态...";
  }
  if (auth.user_authorized && auth.bot_authorized) {
    return "用户账号、Bot 均已连接";
  }
  if (!auth.user_authorized && auth.bot_authorized) {
    return "用户待登录，Bot 已连接";
  }
  if (auth.user_authorized && !auth.bot_authorized) {
    return "用户已登录，Bot 待连接";
  }
  return "用户待登录，Bot 待连接";
}

function renderAuthSettingsBody() {
  const auth = state.authStatus;
  if (!auth) {
    return `<p class="empty">正在读取登录状态...</p>`;
  }
  const userOk = !!auth.user_authorized;
  const botOk = !!auth.bot_authorized;
  return `
    <div class="between">
      <strong>用户账号</strong>
      <span class="${statusTextClass(userOk, auth.user_error)}">${userOk ? "已登录" : auth.user_error ? "异常" : "未登录"}</span>
    </div>
    <p class="muted" style="margin:0 0 10px">${esc(accountText(auth.user))}</p>
    ${auth.user_error ? `<p class="error" style="margin:0 0 10px">${esc(auth.user_error)}</p>` : ""}
    <div class="between">
      <strong>Bot 账号</strong>
      <span class="${statusTextClass(botOk, auth.bot_error)}">${botOk ? "已连接" : auth.bot_error ? "异常" : "未连接"}</span>
    </div>
    <p class="muted" style="margin:0 0 10px">${esc(accountText(auth.bot))}</p>
    ${auth.bot_error ? `<p class="error" style="margin:0 0 10px">${esc(auth.bot_error)}</p>` : ""}
    <button type="button" class="link" data-action="open-login">${userOk ? "重新登录 / 切换账号" : "选择登录方式"}</button>
  `;
}

function normalizeBotAdminUserId(raw) {
  const text = String(raw ?? "").trim();
  if (!/^[1-9][0-9]{0,15}$/.test(text)) {
    return {
      ok: false,
      message: "Telegram 用户 ID 必须是正整数，不能包含符号、小数点、科学计数法或其他字符",
    };
  }
  if (BigInt(text) > MAX_TELEGRAM_USER_ID) {
    return {
      ok: false,
      message: "Telegram 用户 ID 不能超过 4503599627370495",
    };
  }
  return { ok: true, userId: BigInt(text).toString() };
}

function renderAdminSettingsBody() {
  const admins = (state.adminData && state.adminData.admins) || [];
  const listHtml = admins.length
    ? admins
        .map((item) => {
          const userId = String(item.user_id || "");
          const fromEnv = !!(item.from_env || item.source === "env");
          return `
            <div class="admin">
              <b>${esc(userId)}</b>
              <small>${fromEnv ? "环境变量" : "面板添加"}</small>
              <button type="button" class="red" data-action="admin-delete" data-user-id="${esc(userId)}" data-from-env="${fromEnv ? "1" : "0"}">删除</button>
            </div>
          `;
        })
        .join("")
    : `<div class="empty">暂无 Bot 管理员，可在环境变量 ADMIN_IDS 中配置或在上方添加。</div>`;
  return `
    <div class="line">
      <input id="botAdminUid" data-input="admin-uid" aria-label="Telegram 用户 ID" inputmode="numeric" autocomplete="off" placeholder="Telegram 用户 ID" value="${esc(state.adminUidInput)}" aria-invalid="${state.adminInputError ? "true" : "false"}" aria-describedby="adminError" />
      <button type="button" class="primary sm" data-action="admin-add">添加管理员</button>
    </div>
    <p class="error${state.adminInputError ? "" : " is-hidden"}" id="adminError" role="alert">${esc(state.adminInputError)}</p>
    ${listHtml}
  `;
}

function perfIsProfileMatch(config) {
  if (!config) {
    return false;
  }
  const profile = PERF_PROFILES[config.level];
  if (!profile) {
    return false;
  }
  return profile.values.every((value, index) => Number(value) === Number(config.values[index]));
}

function perfBaseName(config) {
  const profile = PERF_PROFILES[config ? config.level : 1] || PERF_PROFILES[1];
  return profile.name;
}

function perfSavedLabel() {
  const saved = state.perf.saved;
  if (!saved) {
    return "加载中...";
  }
  const name = perfIsProfileMatch(saved) ? perfBaseName(saved) : "自定义";
  return `已保存 · ${name} · 媒体 MD5 ${saved.md5 ? "开启" : "关闭"}`;
}

function renderPerformanceBody() {
  const draft = state.perf.draft;
  if (!draft) {
    return `<p class="empty">正在读取性能设置...</p>`;
  }
  const ticks = PERF_PROFILES.map(
    (profile, index) =>
      `<button type="button" data-action="perf-tick" data-level="${index}" aria-pressed="${index === draft.level ? "true" : "false"}">${esc(profile.name)}</button>`
  ).join("");
  const metrics = PERF_LIMITS.map(
    (limit, index) =>
      `<div><small>${esc(limit.name)}</small><div><b id="perfCount${index}">${esc(draft.values[index])}</b> <span>${esc(limit.unit)}</span></div></div>`
  ).join("");
  const fineFields = PERF_LIMITS.map(
    (limit, index) => `
      <label>
        <span class="between"><strong>${esc(limit.name)}</strong><output id="perfValue${index}">${esc(draft.values[index])} ${esc(limit.unit)}</output></span>
        <input type="range" min="1" max="${limit.max}" step="1" aria-label="${esc(limit.name)}" id="perfLimit${index}" data-input="perf-value" data-index="${index}" value="${esc(draft.values[index])}" />
        <small>${esc(limit.hint)}</small>
      </label>
    `
  ).join("");
  const cleanupValues = PERF_CLEANUP_OPTIONS.includes(Number(draft.cleanup))
    ? PERF_CLEANUP_OPTIONS
    : [...PERF_CLEANUP_OPTIONS, Number(draft.cleanup)].sort((a, b) => a - b);
  const cleanupOptions = cleanupValues.map(
    (hours) =>
      `<option value="${hours}" ${Number(draft.cleanup) === hours ? "selected" : ""}>超过 ${hours} 小时</option>`
  ).join("");
  const tempDir = state.perf.tempDir || "系统默认临时目录";
  return `
    <section class="tuning" id="perfPanel">
      <div class="between">
        <strong id="profileName"></strong>
        <span id="pending" class="muted" role="status"></span>
      </div>
      <div class="dial">
        <input id="perfLevel" type="range" min="0" max="${PERF_PROFILES.length - 1}" step="1" aria-label="性能档位" data-input="perf-level" value="${draft.level}" />
        <div class="ticks">${ticks}</div>
      </div>
      <div class="metrics">${metrics}</div>
      <p id="pressure" class="muted"></p>
      <details class="fine">
        <summary>高级微调${icon("right", "fold")}</summary>
        <div class="fine-grid">${fineFields}</div>
        <label class="optrow">
          <strong class="grow">异常残留清理</strong>
          <select id="perfCleanup" aria-label="异常残留清理" data-change="perf-cleanup">${cleanupOptions}</select>
        </label>
        <p class="muted">任务结束即清理。程序异常退出后，每小时清理一次已超时且未被占用的本程序临时文件。</p>
      </details>
      <label class="optrow">
        <input type="checkbox" id="perfMd5" data-change="perf-md5" ${draft.md5 ? "checked" : ""} />
        <span>下载后修改媒体 MD5</span>
      </label>
      <div class="between tune-actions">
        <button type="button" class="link" data-action="perf-restore">恢复默认</button>
        <div class="flex">
          <button type="button" id="perfUndo" class="outline sm" data-action="perf-undo">撤销更改</button>
          <button type="button" id="perfSave" class="primary sm" data-action="perf-save">保存设置</button>
        </div>
      </div>
      <p class="muted" style="margin-top:10px">保存后立即生效，无需重启。下载临时目录：${esc(tempDir)}</p>
    </section>
  `;
}

function updateStatusChip(status) {
  if (!status) {
    return { label: "状态未知", tone: "paused" };
  }
  if (!status.ok) {
    return { label: "检查失败", tone: "error" };
  }
  if (!status.enabled) {
    return { label: "自动更新已关闭", tone: "paused" };
  }
  if (status.restart_requested) {
    return { label: "等待重启", tone: "warning" };
  }
  if (status.has_update && status.can_apply) {
    return { label: "发现新版本", tone: "warning" };
  }
  if (status.has_update) {
    return { label: "有新版本但暂不可更新", tone: "error" };
  }
  return { label: "已是最新版本", tone: "ok" };
}

function renderUpdateProgressHtml() {
  const progress = state.updateProgress || (state.updateStatus && state.updateStatus.progress);
  if (!progress) {
    return "";
  }
  const stage = String(progress.stage || "idle");
  const active = !!progress.active;
  const visible = active || stage === "failed" || stage === "restarting";
  if (!visible) {
    return "";
  }
  const stageLabels = {
    idle: "暂无更新任务",
    preparing: "准备更新",
    downloading: "下载更新包",
    extracting: "解压并校验",
    installing: "部署新版本",
    rollback: "回退上一版本",
    restarting: "重启应用",
    failed: "更新失败",
  };
  const percent = Math.max(0, Math.min(100, Math.round(Number(progress.percent || 0))));
  const downloaded = Number(progress.downloaded_bytes || 0);
  const total = Number(progress.total_bytes || 0);
  const percentText =
    stage === "downloading" && total > 0
      ? `${percent}%（${formatBytes(downloaded)} / ${formatBytes(total)}）`
      : `${percent}%`;
  const detail = String(progress.message || "").trim() || "正在处理，请稍候...";
  return `
    <div class="update-progress${stage === "failed" ? " is-error" : ""}" role="status" aria-live="polite">
      <div class="update-progress-head">
        <span>${esc(stageLabels[stage] || "更新状态")}</span>
        <span>${esc(percentText)}</span>
      </div>
      <div class="update-progress-bar"><div class="update-progress-fill" style="width:${percent}%"></div></div>
      <p class="update-progress-detail">${esc(detail)}</p>
    </div>
  `;
}

function formatBytes(value) {
  const bytes = Number(value || 0);
  if (!Number.isFinite(bytes) || bytes <= 0) {
    return "0 B";
  }
  const units = ["B", "KB", "MB", "GB"];
  let size = bytes;
  let index = 0;
  while (size >= 1024 && index < units.length - 1) {
    size /= 1024;
    index += 1;
  }
  return `${size.toFixed(index === 0 ? 0 : 1)} ${units[index]}`;
}

function renderUpdatePanelHtml() {
  const status = state.updateStatus;
  if (!status) {
    return `<p class="empty">正在读取更新状态...</p>`;
  }
  const chip = updateStatusChip(status);
  const message = String(status.message || status.blocked_reason || status.error || "").trim();
  const messageText =
    message ||
    (status.has_update
      ? `当前版本 ${status.current_version || "-"}，可更新到 ${status.latest_tag || "-"}。`
      : "当前已是最新版本。");
  const notes = String(status.notes || "").trim() || "暂无更新日志";
  const applyError = String(status.last_apply_error || "").trim();
  const busy = state.updateBusy;
  const rollbackLabel = status.rollback_version
    ? `回退到 ${status.rollback_version}`
    : "回退到上一版本";
  return `
    <p class="muted">更新源　${esc(status.repository || "-")}</p>
    <div class="between" style="padding-top:10px"><strong>更新状态</strong><span class="status ${esc(chip.tone)}">${esc(chip.label)}</span></div>
    <div class="range-fact"><small>当前版本</small><strong>${esc(status.current_version || "-")}</strong></div>
    <div class="range-fact"><small>最新版本</small><strong>${esc(status.latest_tag || "-")}</strong></div>
    <div class="range-fact"><small>更新包</small><strong>${esc(status.asset_name || "-")}</strong></div>
    <div class="range-fact"><small>发布时间</small><strong>${esc(status.published_at ? formatDateTime(status.published_at) : "-")}</strong></div>
    <p class="note" style="margin-top:12px">${esc(messageText)}</p>
    ${applyError ? `<p class="error">上次更新失败：${esc(applyError)}</p>` : ""}
    <details class="box">
      ${settingsSummary("folder", "版本说明", `<span class="muted">查看更新内容</span>`)}
      <div class="body"><pre class="update-notes">${esc(notes)}</pre></div>
    </details>
    <div id="updateProgressBox">${renderUpdateProgressHtml()}</div>
    <div class="line" style="margin-top:14px">
      <button type="button" class="outline sm" data-action="update-check">检查更新</button>
      <button type="button" class="primary sm" data-action="update-apply" ${
        !status.can_apply || busy || status.restart_requested ? "disabled" : ""
      }>执行更新并重启</button>
      <button type="button" class="red sm" data-action="update-rollback" ${
        !status.can_rollback || busy || status.restart_requested ? "disabled" : ""
      }>${esc(rollbackLabel)}</button>
    </div>
  `;
}

function renderSettingsPage() {
  const admins = (state.adminData && state.adminData.admins) || [];
  const version = normalizeVersionText((state.updateStatus && state.updateStatus.current_version) || "") || "-";
  const rows = [
    {
      iconKey: "user",
      title: "Telegram 账号",
      subtitle: `<span class="muted">${esc(authSummaryText())}</span>`,
      body: renderAuthSettingsBody(),
    },
    {
      iconKey: "users",
      title: "Bot 管理员",
      subtitle: `<span class="muted">${esc(admins.length)} 位管理员</span>`,
      body: renderAdminSettingsBody(),
    },
    {
      iconKey: "setting",
      title: "性能设置",
      subtitle: `<span class="muted" data-perf-saved-label>${esc(perfSavedLabel())}</span>`,
      body: renderPerformanceBody(),
    },
    {
      iconKey: "up",
      title: "版本更新",
      subtitle: `<span class="muted" data-update-summary>当前版本 v${esc(version)}</span>`,
      body: `<div id="updatePanel">${renderUpdatePanelHtml()}</div>`,
    },
  ];
  return (
    pageHeader("") +
    `<div class="box settings">${rows
      .map(
        (row, index) => `
          <details name="prefs" data-setting-index="${index}" ${state.settingsOpen === index ? "open" : ""}>
            ${settingsSummary(row.iconKey, row.title, row.subtitle)}
            <div class="body">${row.body}</div>
          </details>
        `
      )
      .join("")}</div>`
  );
}

function updatePerformanceView() {
  const saved = state.perf.saved;
  const draft = state.perf.draft;
  if (!saved || !draft) {
    return;
  }
  const root = document.getElementById("perfPanel");
  const summaryLabel = document.querySelector("[data-perf-saved-label]");
  if (summaryLabel) {
    summaryLabel.textContent = perfSavedLabel();
  }
  if (!root) {
    return;
  }
  const match = perfIsProfileMatch(draft);
  const baseName = perfBaseName(draft);
  const displayName = match ? `${baseName}模式` : `自定义 · 基于${baseName}档`;
  const dirty = perfDirty();
  const saving = state.perf.saving;
  const nameEl = root.querySelector("#profileName");
  if (nameEl) {
    nameEl.textContent = displayName;
  }
  const levelEl = root.querySelector("#perfLevel");
  if (levelEl) {
    levelEl.value = String(draft.level);
    levelEl.setAttribute("aria-valuetext", displayName);
  }
  const pendingEl = root.querySelector("#pending");
  if (pendingEl) {
    pendingEl.textContent = saving ? "保存中..." : dirty ? "待保存" : "已保存";
    pendingEl.style.color = dirty ? "var(--warn)" : "var(--sea)";
  }
  root.querySelectorAll(".ticks button").forEach((button, index) => {
    button.setAttribute(
      "aria-pressed",
      index === draft.level && match ? "true" : "false"
    );
  });
  PERF_LIMITS.forEach((limit, index) => {
    const value = draft.values[index];
    const countEl = root.querySelector(`#perfCount${index}`);
    if (countEl) {
      countEl.textContent = String(value);
    }
    const outEl = root.querySelector(`#perfValue${index}`);
    if (outEl) {
      outEl.textContent = `${value} ${limit.unit}`;
    }
    const input = root.querySelector(`#perfLimit${index}`);
    if (input) {
      input.value = String(value);
      input.setAttribute("aria-valuetext", `${value} ${limit.unit}`);
    }
  });
  const busyLevel = draft.values.some((value, index) => value > PERF_PROFILES[1].values[index]);
  const pressure = root.querySelector("#pressure");
  if (pressure) {
    pressure.textContent = busyLevel
      ? "并发提高会增加内存、临时磁盘或带宽占用，实际速度还受 Telegram 限制。"
      : "以上为并发上限。内存或带宽紧张时，可调至节省档。";
    pressure.classList.toggle("busy", busyLevel);
  }
  const undoBtn = root.querySelector("#perfUndo");
  const saveBtn = root.querySelector("#perfSave");
  const cleanupSelect = root.querySelector("#perfCleanup");
  if (cleanupSelect) {
    if (
      !Array.from(cleanupSelect.options).some(
        (option) => Number(option.value) === Number(draft.cleanup)
      )
    ) {
      const option = document.createElement("option");
      option.value = String(draft.cleanup);
      option.textContent = `超过 ${draft.cleanup} 小时`;
      cleanupSelect.appendChild(option);
    }
    cleanupSelect.value = String(draft.cleanup);
  }
  const md5El = root.querySelector("#perfMd5");
  if (md5El) {
    md5El.checked = !!draft.md5;
  }
  if (undoBtn) {
    undoBtn.disabled = !dirty || saving;
  }
  if (saveBtn) {
    saveBtn.disabled = !dirty || saving;
    saveBtn.textContent = saving ? "保存中..." : "保存设置";
  }
}

function updateUpdateSummaryDom() {
  const el = document.querySelector("[data-update-summary]");
  if (!el) {
    return;
  }
  const version = normalizeVersionText((state.updateStatus && state.updateStatus.current_version) || "") || "-";
  el.textContent = `当前版本 v${version}`;
}

function refreshUpdatePanelDom() {
  const panel = document.getElementById("updatePanel");
  if (panel) {
    panel.innerHTML = renderUpdatePanelHtml();
  }
  updateUpdateSummaryDom();
  updateFooterDom();
}

function updateFooterDom() {
  const versionEl = document.querySelector("[data-footer-version]");
  if (versionEl) {
    const version = normalizeVersionText((state.updateStatus && state.updateStatus.current_version) || "") || "-";
    versionEl.textContent = `v${version}`;
  }
  const telegramBtn = document.querySelector('[data-action="footer-telegram"]');
  if (telegramBtn) {
    const span = telegramBtn.querySelector(".status");
    if (span) {
      const connected = isTelegramConnected();
      span.className = `status${connected ? "" : " warning"}`;
      span.textContent = footerTelegramText();
    }
  }
  const profile = document.querySelector(".profile");
  if (profile) {
    profile.classList.toggle("offline", !isTelegramConnected());
  }
}

/* ---------- 弹窗：账号、登录、任务组选项、话题、向导、回补 ---------- */

function openProfileDialog() {
  const options = [
    ["user", "Telegram 登录状态", 0],
    ["users", "Bot 管理员", 1],
    ["setting", "性能设置", 2],
    ["up", "版本更新", 3],
  ]
    .map(
      ([iconKey, label, section]) =>
        `<button type="button" class="option" data-action="profile-go" data-section="${section}">${icon(iconKey)}${esc(label)}${icon("right", "fold")}</button>`
    )
    .join("");
  const body = `${options}<div class="under" style="margin-top:8px;padding-top:10px"><button type="button" class="option red" data-action="logout">${icon("close")}退出登录</button></div>`;
  setModal({ title: "管理账号", body });
}

function openLoginDialog(step = "choose") {
  state.login = {
    step,
    phone: "",
    code: "",
    password: "",
    qrSessionId: null,
    qrImage: "",
    qrStatus: "",
    qrPassword: "",
  };
  renderLoginDialog();
}

function renderLoginDialog() {
  const login = state.login;
  if (!login) {
    return;
  }
  if (login.step === "choose") {
    const body = `
      <p class="muted">选择登录方式</p>
      <button type="button" class="option" data-action="login-phone">${icon("user")}手机号登录${icon("right", "fold")}</button>
      <button type="button" class="option" data-action="login-qr">${icon("box")}扫码登录${icon("right", "fold")}</button>
    `;
    const footer = `<button type="button" class="outline" data-action="modal-close">取消</button>`;
    setModal({ title: "登录 Telegram", body, footer });
    return;
  }
  if (login.step === "phone") {
    const body = `
      <label class="field">手机号<input id="loginPhone" data-input="login-phone" inputmode="tel" autocomplete="tel" placeholder="例如 +8613800000000" value="${esc(login.phone)}" /></label>
      <div class="line" style="margin:-6px 0 10px"><button type="button" class="outline sm" data-action="login-send-code">发送验证码</button></div>
      <label class="field">验证码<input id="loginCode" data-input="login-code" inputmode="numeric" autocomplete="one-time-code" placeholder="请输入验证码" value="${esc(login.code)}" /></label>
      <label class="field">二步验证密码<input id="loginPassword" data-input="login-password" type="password" autocomplete="current-password" placeholder="未开启可留空" value="${esc(login.password)}" /></label>
    `;
    const footer = `<button type="button" class="outline" data-action="login-back">切换方式</button><button type="button" class="primary" data-action="login-phone-submit">登录</button>`;
    setModal({ title: "手机号登录", body, footer });
    return;
  }
  const hasQr = !!login.qrSessionId;
  const body = `
    <p class="note" id="loginQrStatus" style="margin-top:0">${esc(login.qrStatus || "点击生成扫码登录二维码")}</p>
    <div class="qr-wrap">${login.qrImage ? `<img id="loginQrImage" src="${esc(login.qrImage)}" alt="登录二维码" />` : ""}</div>
    <div class="line">
      <button type="button" class="outline sm" data-action="login-qr-create">${hasQr ? "重新生成二维码" : "生成扫码登录二维码"}</button>
      <button type="button" class="outline sm" data-action="login-qr-poll" ${hasQr ? "" : "disabled"}>检查扫码状态</button>
    </div>
    <label class="field">二步验证密码<input id="loginQrPassword" data-input="login-qr-password" type="password" autocomplete="current-password" placeholder="扫码提示需要时填写" value="${esc(login.qrPassword)}" /></label>
  `;
  const footer = `<button type="button" class="outline" data-action="login-back">切换方式</button><button type="button" class="primary" data-action="login-qr-submit" ${hasQr ? "" : "disabled"}>扫码后提交二级密码</button>`;
  setModal({ title: "扫码登录", body, footer });
}

function md5OverrideMode(group) {
  const override = group ? group.md5_mutation_override : null;
  if (override === null || override === undefined || override === "" || override === "inherit") {
    return "inherit";
  }
  if (override === true || override === 1 || override === "1" || override === "on") {
    return "on";
  }
  if (override === false || override === 0 || override === "0" || override === "off") {
    return "off";
  }
  return "inherit";
}

function bindingCleanupDetails(preview) {
  const impact = (preview && preview.impact) || {};
  const queued = Number(impact.queued_tasks || 0);
  const running = Number(impact.running_tasks || 0);
  const stopping = Number(impact.stopping_tasks || 0);
  const banned = Number(impact.banned_records || 0);
  const details = [];
  if (queued > 0) {
    details.push(`删除 ${queued} 个非运行恢复任务（含待执行、等待备用、已停止、失败任务及断点）`);
  }
  if (running > 0) {
    details.push(`停止 ${running} 个运行中恢复任务`);
  }
  if (stopping > 0) {
    details.push(`${stopping} 个正在停止的恢复任务会继续保持停止`);
  }
  if (banned > 0) {
    details.push(`清除 ${banned} 条封禁记录`);
  }
  return { details, total: queued + running + stopping + banned };
}

async function confirmBindingPreview(preview, { topicTitle, channelRef }) {
  if (!preview || preview.same_target) {
    return true;
  }
  const { details, total } = bindingCleanupDetails(preview);
  if (!preview.existing_binding && total === 0) {
    return true;
  }
  const targetLabel = preview.channel_title || channelRef;
  const targetText = `${targetLabel}（${preview.channel_chat_id}）`;
  const message = preview.existing_binding
    ? `话题「${topicTitle}」将从频道 ${preview.current_channel_chat_id || "未知"} 更换为目标频道 ${targetText}。`
    : `绑定话题「${topicTitle}」到目标频道 ${targetText} 前，将清理该话题已有的恢复与封禁状态。`;
  return await askConfirm({
    title: preview.existing_binding ? "更换目标频道？" : "清理并绑定频道？",
    message,
    details,
    confirmText: preview.existing_binding ? "确认更换" : "确认绑定",
    cancelText: "取消",
    tone: preview.existing_binding ? "danger" : "primary",
  });
}

function openGroupOptions(groupId) {
  const group = findGroup(groupId);
  if (!group) {
    return;
  }
  state.groupModalId = groupId;
  const current = md5OverrideMode(group);
  const enabled = Number(group.enabled) === 1;
  const globalMd5 = !!(state.perf.saved && state.perf.saved.md5);
  const body = `
    <button type="button" class="option" data-action="sync-group" data-group-id="${esc(group.id)}">${icon("refresh")}同步话题${icon("right", "fold")}</button>
    <button type="button" class="option" data-action="toggle-group-enabled" data-group-id="${esc(group.id)}">${icon(enabled ? "pause" : "play")}${enabled ? "暂停任务组" : "启动任务组"}${icon("right", "fold")}</button>
    <div class="optrow under">
      <span class="grow">媒体 MD5 策略</span>
      <select data-change="group-md5" aria-label="媒体策略">
        <option value="inherit" ${current === "inherit" ? "selected" : ""}>跟随全局</option>
        <option value="on" ${current === "on" ? "selected" : ""}>强制开启</option>
        <option value="off" ${current === "off" ? "selected" : ""}>强制关闭</option>
      </select>
    </div>
    <p class="muted" style="margin:0">全局 MD5：${globalMd5 ? "开启" : "关闭"}</p>
    <button type="button" class="option red" data-action="delete-group" data-group-id="${esc(group.id)}">${icon("trash")}删除任务组${icon("right", "fold")}</button>
  `;
  setModal({ title: group.title || "任务组操作", body });
}

function renderTopicModal() {
  const tm = state.topicModal;
  if (!tm) {
    return;
  }
  const group = findGroup(tm.groupId);
  const topic = findTopic(tm.groupId, tm.topicId);
  if (!group || !topic) {
    closeModal();
    return;
  }
  const binding = getBinding(tm.groupId, tm.topicId);
  const hasBinding = !!binding;
  const topicTitle = String(topic.title || `话题 ${topic.topic_id}`);
  const saving = !!tm.saving;
  const disabled = saving ? " disabled" : "";
  const avatarConfigured = !!(topic.avatar_path && String(topic.avatar_path).trim());
  const avatarVersion = encodeURIComponent(topic.avatar_updated_at || topic.updated_at || "");
  const avatarUrl = avatarConfigured
    ? `/api/topics/${encodeURIComponent(tm.groupId)}/${encodeURIComponent(tm.topicId)}/avatar?v=${avatarVersion}`
    : "";
  const avatarBox = `
    <details class="box">
      <summary>话题头像${icon("right", "fold")}</summary>
      <div class="body">
        ${avatarConfigured ? `<img class="topic-avatar-preview" src="${esc(avatarUrl)}" alt="话题头像预览" />` : ""}
        <label class="field">选择本地图片<input id="topic-photo" type="file" accept="image/*"${disabled} /></label>
        <small>${avatarConfigured ? "已配置头像，绑定或恢复频道时会同步。" : "支持 JPG/PNG/WebP，最大 15MB。"}</small>
        <div class="line" style="margin-top:12px">
          <button type="button" class="outline sm" data-action="topic-upload-avatar"${disabled}>${avatarConfigured ? "更新头像" : "上传头像"}</button>
          ${avatarConfigured ? `<button type="button" class="red sm" data-action="topic-clear-avatar"${disabled}>清除头像</button>` : ""}
        </div>
      </div>
    </details>
  `;
  const ops = hasBinding
    ? `
      <button type="button" class="option" data-action="topic-backfill"${disabled}>${icon("timer")}回补历史消息${icon("right", "fold")}</button>
      <button type="button" class="option red" data-action="topic-unbind"${disabled}>${icon("close")}解除绑定${icon("right", "fold")}</button>
    `
    : "";
  const body = `
    <p class="muted">${esc(group.title || "未命名任务组")}　/　# ${esc(topicTitle)}</p>
    <label class="field">目标频道<input data-input="topic-channel" value="${esc(tm.channelValue)}" placeholder="频道 ID、@用户名或 t.me 链接" autocomplete="off"${disabled} /></label>
    <div class="note">绑定后会将频道标题同步为「${esc(topicTitle)}」。配置了话题头像时也会同步头像。</div>
    ${avatarBox}
    ${ops}
  `;
  const footer = `<button type="button" class="outline" data-action="modal-close">取消</button><button type="button" class="primary" data-action="topic-save"${disabled}>${saving ? "保存中..." : hasBinding ? "保存设置" : "绑定并启用"}</button>`;
  setModal({ title: hasBinding ? "管理话题" : "绑定频道", body, footer });
  tm.modalToken = modalRenderSeq;
}

function openTopicModal(groupId, topicId) {
  const group = findGroup(groupId);
  const topic = findTopic(groupId, topicId);
  if (!group || !topic) {
    return;
  }
  const binding = getBinding(groupId, topicId);
  state.topicModal = {
    groupId: Number(groupId),
    topicId: Number(topicId),
    channelValue: binding ? String(binding.channel_chat_id) : "",
  };
  renderTopicModal();
}

function openWizard() {
  state.wizard = {
    step: 0,
    saving: false,
    groupId: null,
    sourceRef: "",
    sourceChatId: null,
    existingGroupId: null,
    sourceTitle: "",
    topics: [],
    selectedTopicId: null,
    selectedTopicTitle: "",
    channelRef: "",
  };
  renderWizardDialog();
}

function renderWizardDialog() {
  const wizard = state.wizard;
  if (!wizard) {
    return;
  }
  const saving = !!wizard.saving;
  const disabled = saving ? " disabled" : "";
  const stepLabels = ["选择来源", "选择话题", "绑定频道"];
  const steps = `<div class="steps">${stepLabels
    .map(
      (label, index) =>
        `<span class="step ${wizard.step >= index ? "on" : ""}">${index + 1}　${esc(label)}</span>`
    )
    .join("")}</div>`;
  let content = "";
  if (wizard.step === 0) {
    content = `<label class="field">源超级群<input data-input="wizard-source" value="${esc(wizard.sourceRef)}" placeholder="输入群 ID、@用户名或链接" autocomplete="off"${disabled} /></label>`;
  } else if (wizard.step === 1) {
    const topicsHtml = wizard.topics.length
      ? wizard.topics
          .map(
            (topic) =>
              `<label class="choice"><input type="radio" name="wizard-topic" data-change="wizard-topic" value="${esc(topic.topic_id)}" ${
                Number(wizard.selectedTopicId) === Number(topic.topic_id) ? "checked" : ""
              }${disabled} />${esc(topic.title || `话题 ${topic.topic_id}`)}</label>`
          )
          .join("")
      : `<div class="empty">该任务组暂无话题，请确认来源群已开启论坛话题且用户账号可访问。</div>`;
    content = `<p class="muted">${esc(wizard.sourceTitle)} · 先选择一个话题，其他话题可稍后绑定。</p>${topicsHtml}`;
  } else {
    content = `
      <p class="muted">${esc(wizard.sourceTitle)}　/　# ${esc(wizard.selectedTopicTitle)}</p>
      <label class="field">目标频道<input data-input="wizard-channel" value="${esc(wizard.channelRef)}" placeholder="频道 ID、@用户名或 t.me 链接" autocomplete="off"${disabled} /></label>
      <p class="note">确认后开始备份新消息。频道标题将同步为「${esc(wizard.selectedTopicTitle)}」，历史消息可在话题详情中回补。</p>
    `;
  }
  const nextLabel = saving
    ? "绑定中..."
    : wizard.step === 0
      ? "同步话题"
      : wizard.step === 1
        ? "下一步"
        : "绑定并启用";
  const backLabel = wizard.step > 0 ? "上一步" : "取消";
  const nextDisabled = saving || (wizard.step === 1 && !wizard.selectedTopicId);
  const footer = `
    <button type="button" class="outline" data-action="${wizard.step > 0 ? "wizard-prev" : "wizard-cancel"}"${disabled}>${backLabel}</button>
    <button type="button" class="primary" data-action="wizard-next" ${nextDisabled ? "disabled" : ""}>${esc(nextLabel)}</button>
  `;
  setModal({ title: "新建任务组", body: steps + content, footer });
  wizard.modalToken = modalRenderSeq;
}

function renderRangeFieldsHtml() {
  const range = state.range;
  if (!range) {
    return "";
  }
  if (range.mode === "all") {
    const latest = range.latest
      ? `当前最新消息 #${range.latest}，创建任务后固定，不追随后续新消息。`
      : range.loadingLatest
        ? "正在读取当前最新消息..."
        : range.latestError || "尚未获取到当前最新消息";
    return `<div class="note">从话题最早的可备份消息（起点 0）回补到创建任务时的最新消息。</div><small class="range-latest">${esc(latest)}</small>`;
  }
  const startInput = `<label>起始 ID<input data-input="range-start" inputmode="numeric" placeholder="例如 1200" value="${esc(range.start)}" /></label>`;
  if (range.mode === "range") {
    const endInput = `<label>结束 ID<input data-input="range-end" inputmode="numeric" placeholder="例如 1500" value="${esc(range.end)}" /></label>`;
    const latestInfo = range.latest
      ? `当前最新消息 #${range.latest}`
      : range.loadingLatest
        ? "正在读取当前最新消息..."
        : range.latestError || "尚未获取到当前最新消息";
    return `<div class="range-inputs">${startInput}${endInput}</div><small>起始 ID 填 0 表示从头开始。${esc(latestInfo)}</small>`;
  }
  const endLabel = range.latest
    ? `最新消息 #${range.latest}`
    : range.loadingLatest
      ? "读取中..."
      : "待获取";
  return `<div class="range-inputs">${startInput}<label>结束位置<span>${esc(endLabel)}</span></label></div><small>起始 ID 填 0 表示从头开始。结束位置固定为创建时最新消息。</small>`;
}

function renderRangeModeButtonsHtml() {
  const range = state.range;
  if (!range) {
    return "";
  }
  const modes = [
    ["all", "全部历史"],
    ["range", "指定区间"],
    ["from_to_latest", "从指定 ID 到最新"],
  ];
  return modes
    .map(
      ([key, label]) =>
        `<button type="button" class="${range.mode === key ? "selected" : ""}" aria-pressed="${range.mode === key ? "true" : "false"}" data-action="range-mode" data-mode="${key}">${esc(label)}</button>`
    )
    .join("");
}

function renderRangeDialog() {
  const range = state.range;
  if (!range) {
    return;
  }
  const body = `
    <div class="range-path"><strong># ${esc(range.topicTitle)}</strong>${icon("arrow")}<span>${esc(range.targetLabel)}</span></div>
    <div class="range-label">源群消息范围</div>
    <div class="modes" role="group" aria-label="回补方式">${renderRangeModeButtonsHtml()}</div>
    <div id="rangeFields">${renderRangeFieldsHtml()}</div>
    <p class="range-tip">仅回补该话题的消息。起止 ID 都包含在内，相册只取区间内的成员。</p>
  `;
  const disabled = range.loadingLatest || !range.latest;
  const footer = `
    <button type="button" class="outline" data-action="modal-close">取消</button>
    <button type="button" class="primary" data-action="range-review" ${disabled ? "disabled" : ""}>核对范围</button>
  `;
  setModal({ title: "回补历史消息", body, footer });
}

function renderRangeReviewDialog() {
  const range = state.range;
  if (!range || !range.validated) {
    renderRangeDialog();
    return;
  }
  const { mode, start, end } = range.validated;
  const startLabel = start === 0 ? "最早消息" : `#${start}`;
  const rangeLabel = `${startLabel} 至 #${end}`;
  const facts = [
    ["源话题", `${range.groupTitle} / ${range.topicTitle}`],
    ["目标频道", range.targetLabel],
    ["消息范围", rangeLabel],
    ["结束位置", mode === "range" ? "指定消息（含）" : "创建时固定，不追随后续新消息"],
  ];
  const lines = facts
    .map(
      ([label, value]) =>
        `<div class="range-fact"><small>${esc(label)}</small><strong>${esc(value)}</strong></div>`
    )
    .join("");
  const body = `${lines}<p class="notice" style="margin:16px 0 0">目标频道中已有的消息可能重复。消息 ID 可能不连续，实际条数以该话题为准。</p>`;
  const footer = `<button type="button" class="outline" data-action="range-back">修改范围</button><button type="button" class="primary" data-action="range-submit">加入恢复队列</button>`;
  setModal({ title: "确认回补范围", body, footer });
}

/* ---------- 更新中心进度 ---------- */

function startUpdateProgressPolling() {
  const timer = setInterval(async () => {
    try {
      const progress = await api("/api/update/progress");
      state.updateProgress = progress;
      const box = document.getElementById("updateProgressBox");
      if (box) {
        box.innerHTML = renderUpdateProgressHtml();
      }
    } catch (error) {
      // 应用重启期间接口不可用属于预期情况。
    }
  }, 600);
  return () => clearInterval(timer);
}

function waitForRestartAndReload(expectedVersion, maxWaitMs = 90000) {
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  return (async () => {
    await sleep(3500);
    const startedAt = Date.now();
    const expected = normalizeVersionText(expectedVersion);
    while (Date.now() - startedAt < maxWaitMs) {
      try {
        const response = await fetch("/api/update/status", {
          credentials: "same-origin",
          cache: "no-store",
        });
        if (response.ok) {
          const status = await response.json();
          const current = normalizeVersionText(status.current_version);
          if (!expected || current === expected) {
            toast("应用已重启并运行目标版本，正在刷新页面", "success");
            setTimeout(() => window.location.reload(), 800);
            return;
          }
        }
      } catch (error) {
        // 服务重启期间连接失败属于预期情况，继续等待。
      }
      await sleep(2000);
    }
    toast("应用重启时间较长，请稍后手动刷新页面", "warning");
  })();
}

async function refreshUpdateStatus() {
  const status = await api("/api/update/status");
  state.updateStatus = status;
  if (status && status.progress && !state.updateBusy) {
    state.updateProgress = status.progress;
  }
  return status;
}

/* ---------- 事件处理 ---------- */

function setAdminInputError(message) {
  state.adminInputError = message || "";
  const el = document.getElementById("adminError");
  const input = document.getElementById("botAdminUid");
  if (el) {
    el.textContent = message || "";
    el.classList.toggle("is-hidden", !message);
  }
  if (input) {
    input.setAttribute("aria-invalid", message ? "true" : "false");
  }
}

async function navTo(page, section = -1) {
  state.page = page;
  if (section >= 0) {
    state.settingsOpen = section;
  }
  closeModal();
  render();
  window.scrollTo(0, 0);
  await loadAll();
  if (state.page === page && !document.getElementById("modal").open && !isEditingField()) {
    render();
  }
}

async function toggleGroup(groupId) {
  if (state.query.trim()) {
    state.query = "";
    state.openedGroupId = Number(groupId);
    render();
    return;
  }
  state.openedGroupId =
    Number(state.openedGroupId) === Number(groupId) ? null : Number(groupId);
  render();
}

async function syncGroup(groupId, button) {
  const group = findGroup(groupId);
  if (!group) {
    return;
  }
  try {
    setBusy(button, true, "同步中...");
    const result = await api(`/api/source-groups/${encodeURIComponent(groupId)}/sync-topics`, {
      method: "POST",
    });
    closeModal();
    await reloadAndRender();
    const changed = Number(result.changed || 0);
    toast(
      `同步完成，共 ${Number(result.total ?? 0)} 个话题${changed ? `（标题变更 ${changed} 个）` : ""}`,
      "success"
    );
  } catch (error) {
    showError(error, "同步话题失败");
    setBusy(button, false);
    if (document.getElementById("modal").open) {
      setModalError(errorMessage(error));
    }
  }
}

async function toggleGroupEnabled(groupId, button) {
  const group = findGroup(groupId);
  if (!group) {
    return;
  }
  const enabled = Number(group.enabled) !== 1;
  try {
    setBusy(button, true, enabled ? "启动中..." : "暂停中...");
    await api(`/api/source-groups/${encodeURIComponent(groupId)}/enabled`, {
      method: "POST",
      body: JSON.stringify({ enabled }),
    });
    closeModal();
    await reloadAndRender();
    toast(enabled ? "任务组已启动" : "任务组已暂停", "success");
  } catch (error) {
    showError(error, "切换任务组状态失败");
    setBusy(button, false);
    if (document.getElementById("modal").open) {
      setModalError(errorMessage(error));
    }
  }
}

async function deleteGroup(groupId) {
  const group = findGroup(groupId);
  if (!group) {
    return;
  }
  const confirmed = await askConfirm({
    title: "删除任务组？",
    message: `将移除「${group.title || "未命名任务组"}」和关联的话题、绑定及恢复记录。`,
    details: ["该操作不可撤销。"],
    confirmText: "确认删除",
    cancelText: "取消",
    tone: "danger",
  });
  if (!confirmed) {
    openGroupOptions(groupId);
    return;
  }
  try {
    await api(`/api/source-groups/${encodeURIComponent(groupId)}`, { method: "DELETE" });
    state.openedGroupId = null;
    await reloadAndRender();
    toast("已删除任务组", "success");
  } catch (error) {
    showError(error, "删除任务组失败");
    openGroupOptions(groupId);
    setModalError(errorMessage(error));
  }
}

async function handleGroupMd5Change(select) {
  const groupId = state.groupModalId;
  if (!groupId) {
    return;
  }
  const group = findGroup(groupId);
  const previous = select.value;
  const oldMode = md5OverrideMode(group);
  select.disabled = true;
  try {
    await api(`/api/source-groups/${encodeURIComponent(groupId)}/md5-override`, {
      method: "POST",
      body: JSON.stringify({ mode: select.value }),
    });
    await loadAll();
    render();
    const label =
      select.value === "on" ? "强制开启" : select.value === "off" ? "强制关闭" : "跟随全局";
    toast(`MD5 策略已切换为：${label}`, "success");
  } catch (error) {
    select.value = oldMode || previous;
    showError(error, "切换 MD5 策略失败");
    setModalError(errorMessage(error));
  } finally {
    select.disabled = false;
  }
}

async function toggleTopic(groupId, topicId, button) {
  const topic = findTopic(groupId, topicId);
  if (!topic) {
    return;
  }
  if (!getBinding(groupId, topicId)) {
    openTopicModal(groupId, topicId);
    return;
  }
  const enabled = Number(topic.enabled) !== 1;
  const title = String(topic.title || `话题 ${topic.topic_id}`);
  button.disabled = true;
  try {
    await api(
      `/api/topics/${encodeURIComponent(groupId)}/${encodeURIComponent(topicId)}/enabled`,
      {
        method: "POST",
        body: JSON.stringify({ enabled }),
      }
    );
    topic.enabled = enabled ? 1 : 0;
    render();
    toast(`${title} ${enabled ? "已启用" : "已暂停"}`, "success");
  } catch (error) {
    button.disabled = false;
    showError(error, "切换话题启用状态失败");
  }
}

async function saveTopic(button) {
  const tm = state.topicModal;
  if (!tm) {
    return;
  }
  if (tm.saving) {
    return;
  }
  tm.saving = true;
  const channelRef = String(tm.channelValue || "").trim();
  if (!channelRef) {
    tm.saving = false;
    setModalError("请填写目标频道");
    const input = document.querySelector('#modal [data-input="topic-channel"]');
    if (input) {
      input.focus();
    }
    return;
  }
  setModalError("");
  setBusy(button, true, "检查中...");
  let preview;
  try {
    preview = await api("/api/bindings/preview", {
      method: "POST",
      body: JSON.stringify({
        source_group_id: tm.groupId,
        topic_id: tm.topicId,
        channel_ref: channelRef,
      }),
    });
  } catch (error) {
    tm.saving = false;
    if (!topicModalActive(tm)) {
      return;
    }
    showError(error, "检查目标频道失败");
    if (!topicModalOwns(tm)) {
      state.topicModal = null;
      return;
    }
    setBusy(button, false);
    setModalError(errorMessage(error));
    return;
  }
  if (!topicModalActive(tm)) {
    tm.saving = false;
    return;
  }
  if (!topicModalOwns(tm)) {
    tm.saving = false;
    state.topicModal = null;
    return;
  }
  if (preview.same_target && preview.binding_active) {
    tm.saving = false;
    state.topicModal = null;
    closeModal();
    toast("话题设置未变更", "info");
    return;
  }
  const topic = findTopic(tm.groupId, tm.topicId);
  const topicTitle = String((topic && topic.title) || `话题 ${tm.topicId}`);
  const confirmed = await confirmBindingPreview(preview, { topicTitle, channelRef });
  if (!confirmed) {
    tm.saving = false;
    if (state.topicModal !== tm || tm.cancelled) {
      return;
    }
    renderTopicModal();
    return;
  }
  if (!topicModalActive(tm)) {
    tm.saving = false;
    return;
  }
  renderTopicModal();
  const reactivated = !!(
    preview.reactivated ||
    (preview.same_target && !preview.binding_active)
  );
  setBusy(button, true, "保存中...");
  try {
    const result = await api("/api/bindings", {
      method: "POST",
      body: JSON.stringify({
        source_group_id: tm.groupId,
        topic_id: tm.topicId,
        channel_ref: channelRef,
      }),
    });
    if (!topicModalActive(tm)) {
      tm.saving = false;
      return;
    }
    if (!preview.binding_active) {
      await api(
        `/api/topics/${encodeURIComponent(tm.groupId)}/${encodeURIComponent(tm.topicId)}/enabled`,
        { method: "POST", body: JSON.stringify({ enabled: true }) }
      );
      if (!topicModalActive(tm)) {
        tm.saving = false;
        return;
      }
    }
    const ownsModal = topicModalOwns(tm);
    tm.saving = false;
    state.topicModal = null;
    if (ownsModal) {
      closeModal();
    }
    await reloadAndRender();
    const cleanup = (result && result.cleanup) || {};
    const extras = [];
    if (Number(cleanup.banned_deleted || 0) > 0) {
      extras.push(`清理封禁记录 ${cleanup.banned_deleted} 条`);
    }
    if (Number(cleanup.queue_deleted || 0) > 0) {
      extras.push(`清理旧恢复任务 ${cleanup.queue_deleted} 个`);
    }
    if (Number(cleanup.running_marked_stopping || 0) > 0) {
      extras.push(`标记停止运行中任务 ${cleanup.running_marked_stopping} 个`);
    }
    toast(
      `${reactivated ? "已重新绑定并启用" : preview.binding_active ? "已保存话题绑定" : "已绑定并启用"}${extras.length ? `（${extras.join("，")}）` : ""}`,
      "success"
    );
  } catch (error) {
    tm.saving = false;
    if (!topicModalActive(tm)) {
      return;
    }
    showError(error, "保存话题失败");
    if (!topicModalOwns(tm)) {
      state.topicModal = null;
      return;
    }
    setBusy(button, false);
    renderTopicModal();
    setModalError(errorMessage(error));
  }
}

async function uploadTopicAvatar(button) {
  const tm = state.topicModal;
  if (!tm) {
    return;
  }
  const input = document.getElementById("topic-photo");
  const file = input && input.files && input.files.length ? input.files[0] : null;
  if (!file) {
    toast("请先选择头像图片", "warning");
    if (input) {
      input.focus();
    }
    return;
  }
  if (file.type && !file.type.startsWith("image/")) {
    toast("请选择图片格式的文件作为头像", "warning");
    input.focus();
    return;
  }
  if (file.size > 15 * 1024 * 1024) {
    toast("头像文件过大，请控制在 15MB 内", "warning");
    input.focus();
    return;
  }
  try {
    setBusy(button, true, "上传中...");
    const formData = new FormData();
    formData.append("avatar", file);
    await api(
      `/api/topics/${encodeURIComponent(tm.groupId)}/${encodeURIComponent(tm.topicId)}/avatar`,
      { method: "POST", body: formData }
    );
    await loadAll();
    render();
    renderTopicModal();
    toast("头像已保存，绑定或恢复频道时自动应用", "success");
  } catch (error) {
    showError(error, "上传头像失败");
    setModalError(errorMessage(error));
    setBusy(button, false);
  }
}

async function clearTopicAvatar() {
  const tm = state.topicModal;
  if (!tm) {
    return;
  }
  const confirmed = await askConfirm({
    title: "清空头像",
    message: `确认清空话题 #${tm.topicId} 的头像配置吗？`,
    details: ["已上传的头像文件会被删除，频道现有头像不会被立即修改。"],
    confirmText: "清空头像",
    cancelText: "取消",
    tone: "danger",
  });
  if (!confirmed) {
    renderTopicModal();
    return;
  }
  try {
    await api(
      `/api/topics/${encodeURIComponent(tm.groupId)}/${encodeURIComponent(tm.topicId)}/avatar`,
      { method: "DELETE" }
    );
    await loadAll();
    render();
    renderTopicModal();
    toast(`话题 #${tm.topicId} 的头像配置已清空`, "success");
  } catch (error) {
    showError(error, "清空头像失败");
    renderTopicModal();
    setModalError(errorMessage(error));
  }
}

async function unbindTopic() {
  const tm = state.topicModal;
  if (!tm) {
    return;
  }
  const binding = getBinding(tm.groupId, tm.topicId);
  if (!binding) {
    return;
  }
  const topic = findTopic(tm.groupId, tm.topicId);
  const title = String((topic && topic.title) || `话题 ${tm.topicId}`);
  const target = bindingLabel(binding);
  const confirmed = await askConfirm({
    title: "解除绑定？",
    message: `「${title}」将停止向「${target}」备份。`,
    details: ["解除后会同时清理该话题相关的封禁记录与未执行恢复任务。"],
    confirmText: "解除绑定",
    cancelText: "取消",
    tone: "danger",
  });
  if (!confirmed) {
    renderTopicModal();
    return;
  }
  try {
    const result = await api(
      `/api/bindings/${encodeURIComponent(tm.groupId)}/${encodeURIComponent(tm.topicId)}`,
      { method: "DELETE" }
    );
    const cleanup = (result && result.cleanup) || {};
    state.topicModal = null;
    closeModal();
    await reloadAndRender();
    const extras = [];
    if (Number(cleanup.banned_deleted || 0) > 0) {
      extras.push(`清理封禁记录 ${cleanup.banned_deleted} 条`);
    }
    if (Number(cleanup.queue_deleted || 0) > 0) {
      extras.push(`删除恢复任务 ${cleanup.queue_deleted} 个`);
    }
    toast(`已解除绑定${extras.length ? `（${extras.join("，")}）` : ""}`, "success");
  } catch (error) {
    showError(error, "解除绑定失败");
    renderTopicModal();
    setModalError(errorMessage(error));
  }
}

async function startBackfillFromTopic() {
  const tm = state.topicModal;
  if (!tm) {
    return;
  }
  const binding = getBinding(tm.groupId, tm.topicId);
  if (!binding) {
    return;
  }
  const boundRef = String(binding.channel_chat_id);
  const currentRef = String(tm.channelValue || "").trim();
  if (currentRef !== boundRef) {
    setModalError("请先保存目标频道的变更，再回补历史消息。");
    return;
  }
  const active = (state.queue || []).find(
    (item) =>
      Number(item.source_group_id) === Number(tm.groupId) &&
      Number(item.topic_id) === Number(tm.topicId) &&
      ACTIVE_QUEUE_STATUSES.has(String(item.status || ""))
  );
  if (active) {
    state.topicModal = null;
    closeModal();
    state.page = 2;
    render();
    toast("该话题已有恢复任务，请继续或删除原任务", "warning");
    return;
  }
  const group = findGroup(tm.groupId);
  const topic = findTopic(tm.groupId, tm.topicId);
  state.range = {
    groupId: tm.groupId,
    topicId: tm.topicId,
    groupTitle: String((group && group.title) || `任务组 #${tm.groupId}`),
    topicTitle: String((topic && topic.title) || `话题 ${tm.topicId}`),
    targetLabel: bindingLabel(binding) || boundRef,
    expectedChannelChatId: Number(binding.channel_chat_id),
    mode: "all",
    start: "",
    end: "",
    latest: null,
    loadingLatest: true,
    latestError: "",
    validated: null,
  };
  state.topicModal = null;
  renderRangeDialog();
  const range = state.range;
  try {
    const result = await api(
      `/api/queue/recovery/topic-latest?source_group_id=${encodeURIComponent(tm.groupId)}&topic_id=${encodeURIComponent(tm.topicId)}`
    );
    if (state.range !== range) {
      return;
    }
    range.latest = Number(result.latest_message_id) || null;
    range.loadingLatest = false;
  } catch (error) {
    if (state.range !== range) {
      return;
    }
    range.loadingLatest = false;
    range.latestError = errorMessage(error);
  }
  if (state.range === range && document.getElementById("modal")?.open) {
    renderRangeDialog();
    if (range.latestError) {
      setModalError(range.latestError);
    }
  }
}

function parseRangeInput(raw, allowZeroOnly = false) {
  const text = String(raw ?? "").trim();
  if (!/^[0-9]+$/.test(text)) {
    return null;
  }
  const value = Number(text);
  if (!Number.isSafeInteger(value)) {
    return null;
  }
  if (!allowZeroOnly && value < 0) {
    return null;
  }
  return value;
}

function reviewRange() {
  const range = state.range;
  if (!range) {
    return;
  }
  const latest = Number(range.latest || 0);
  if (!latest) {
    setModalError("尚未获取到话题最新消息，请稍后重试。");
    return;
  }
  let start = 0;
  let end = latest;
  if (range.mode === "all") {
    start = 0;
    end = latest;
  } else {
    const parsedStart = parseRangeInput(range.start);
    if (parsedStart === null) {
      setModalError("起始 ID 请输入 0 或正整数。");
      return;
    }
    start = parsedStart;
    if (range.mode === "range") {
      const parsedEnd = parseRangeInput(range.end);
      if (parsedEnd === null || parsedEnd < 1) {
        setModalError("结束 ID 请输入正整数。");
        return;
      }
      end = parsedEnd;
    } else {
      end = latest;
    }
  }
  if (start > end) {
    setModalError("起始 ID 不能大于结束 ID。");
    return;
  }
  if (end > latest) {
    setModalError(`所选范围超过当前最新消息 #${latest}。`);
    return;
  }
  range.validated = { mode: range.mode, start, end };
  renderRangeReviewDialog();
}

async function submitRange(button) {
  const range = state.range;
  if (!range || !range.validated) {
    return;
  }
  const { mode, start, end } = range.validated;
  setBusy(button, true, "加入中...");
  setModalError("");
  try {
    await api("/api/queue/recovery/backfill", {
      method: "POST",
      body: JSON.stringify({
        source_group_id: range.groupId,
        topic_id: range.topicId,
        mode,
        start_message_id: mode === "all" ? 0 : start,
        end_message_id: mode === "range" ? end : null,
        expected_channel_chat_id: range.expectedChannelChatId,
      }),
    });
    state.range = null;
    closeModal();
    state.page = 2;
    state.openedQueueId = null;
    await reloadAndRender();
    toast("已加入恢复队列", "success");
  } catch (error) {
    showError(error, "加入恢复队列失败");
    setBusy(button, false);
    setModalError(errorMessage(error));
  }
}

async function wizardAdvance(button) {
  const wizard = state.wizard;
  if (!wizard) {
    return;
  }
  if (wizard.step === 0) {
    const sourceRef = String(wizard.sourceRef || "").trim();
    if (!sourceRef) {
      setModalError("请填写源超级群");
      return;
    }
    setBusy(button, true, "同步中...");
    setModalError("");
    try {
      const preview = await api("/api/source-groups/preview", {
        method: "POST",
        body: JSON.stringify({ chat_ref: sourceRef }),
      });
      if (!wizardSubmissionActive(wizard)) {
        return;
      }
      if (!wizardOwnsModal(wizard)) {
        state.wizard = null;
        return;
      }
      wizard.sourceRef = sourceRef;
      wizard.sourceChatId = preview.chat_id ?? null;
      wizard.existingGroupId = preview.existing_group_id ?? null;
      wizard.groupId = null;
      wizard.sourceTitle = String(preview.title || sourceRef);
      wizard.topics = Array.isArray(preview.topics) ? preview.topics : [];
      wizard.selectedTopicId = null;
      wizard.selectedTopicTitle = "";
      wizard.step = 1;
      renderWizardDialog();
    } catch (error) {
      if (!wizardSubmissionActive(wizard)) {
        return;
      }
      showError(error, "预览来源群失败");
      if (!wizardOwnsModal(wizard)) {
        state.wizard = null;
        return;
      }
      setModalError(errorMessage(error));
      setBusy(button, false);
    }
    return;
  }
  if (wizard.step === 1) {
    if (!wizard.selectedTopicId) {
      setModalError("请先选择一个话题");
      return;
    }
    wizard.step = 2;
    renderWizardDialog();
    return;
  }
  if (wizard.saving) {
    return;
  }
  wizard.saving = true;
  const submission = {
    sourceRef: String(wizard.sourceRef || "").trim(),
    existingGroupId: wizard.existingGroupId ?? null,
    selectedTopicId: Number(wizard.selectedTopicId),
    selectedTopicTitle: String(wizard.selectedTopicTitle || ""),
    channelRef: String(wizard.channelRef || "").trim(),
  };
  const channelRef = submission.channelRef;
  if (!channelRef) {
    wizard.saving = false;
    setModalError("请填写目标频道");
    return;
  }
  document
    .querySelectorAll('#modal [data-action="wizard-prev"], #modal input[data-change="wizard-topic"]')
    .forEach((element) => {
      element.disabled = true;
    });
  setBusy(button, true, "绑定中...");
  setModalError("");
  try {
    if (submission.existingGroupId) {
      const preview = await api("/api/bindings/preview", {
        method: "POST",
        body: JSON.stringify({
          source_group_id: submission.existingGroupId,
          topic_id: submission.selectedTopicId,
          channel_ref: submission.channelRef,
        }),
      });
      if (!wizardSubmissionActive(wizard)) {
        wizard.saving = false;
        return;
      }
      if (!wizardOwnsModal(wizard)) {
        wizard.saving = false;
        state.wizard = null;
        return;
      }
      const confirmed = await confirmBindingPreview(preview, {
        topicTitle: submission.selectedTopicTitle,
        channelRef: submission.channelRef,
      });
      if (!confirmed) {
        wizard.saving = false;
        if (state.wizard !== wizard || wizard.cancelled) {
          return;
        }
        renderWizardDialog();
        return;
      }
      if (!wizardSubmissionActive(wizard)) {
        wizard.saving = false;
        return;
      }
      renderWizardDialog();
    }
    const group = await api("/api/source-groups", {
      method: "POST",
      body: JSON.stringify({ chat_ref: submission.sourceRef }),
    });
    if (!wizardSubmissionActive(wizard)) {
      wizard.saving = false;
      return;
    }
    wizard.groupId = group.id;
    await api(
      `/api/source-groups/${encodeURIComponent(group.id)}/sync-topics`,
      { method: "POST" }
    );
    if (!wizardSubmissionActive(wizard)) {
      wizard.saving = false;
      return;
    }
    await api("/api/bindings", {
      method: "POST",
      body: JSON.stringify({
        source_group_id: wizard.groupId,
        topic_id: submission.selectedTopicId,
        channel_ref: submission.channelRef,
      }),
    });
    if (!wizardSubmissionActive(wizard)) {
      wizard.saving = false;
      return;
    }
    await api(
      `/api/topics/${encodeURIComponent(wizard.groupId)}/${encodeURIComponent(submission.selectedTopicId)}/enabled`,
      { method: "POST", body: JSON.stringify({ enabled: true }) }
    );
    if (!wizardSubmissionActive(wizard)) {
      wizard.saving = false;
      return;
    }
    const ownsModal = wizardOwnsModal(wizard);
    const groupId = wizard.groupId;
    const topicTitle = submission.selectedTopicTitle;
    state.wizard = null;
    if (ownsModal) {
      closeModal();
    }
    state.page = 0;
    state.filter = 0;
    state.query = "";
    state.openedGroupId = Number(groupId);
    await reloadAndRender();
    toast(`已启用「${topicTitle}」备份`, "success");
  } catch (error) {
    wizard.saving = false;
    if (!wizardSubmissionActive(wizard)) {
      return;
    }
    showError(error, "绑定频道失败");
    if (!wizardOwnsModal(wizard)) {
      state.wizard = null;
      return;
    }
    renderWizardDialog();
    setModalError(errorMessage(error));
    setBusy(button, false);
  }
}

function wizardPrev() {
  const wizard = state.wizard;
  if (!wizard || wizard.saving) {
    return;
  }
  if (wizard.step > 0) {
    wizard.step -= 1;
  }
  renderWizardDialog();
}

function openStandbyAdd() {
  const body = `
    <label class="field">每行填写一个频道<textarea id="standbyInput" rows="4" placeholder="@channel_name"></textarea></label>
    <small>支持 -100 开头频道 ID、@用户名、t.me 链接或频道消息链接。</small>
  `;
  const footer = `<button type="button" class="outline" data-action="modal-close">取消</button><button type="button" class="primary" data-action="standby-submit">加入备用池</button>`;
  setModal({ title: "添加备用频道", body, footer });
}

async function submitStandbyAdd(button) {
  const input = document.getElementById("standbyInput");
  const refsText = String((input && input.value) || "").trim();
  if (!refsText) {
    setModalError("请至少填写一个频道");
    if (input) {
      input.focus();
    }
    return;
  }
  try {
    setBusy(button, true, "添加中...");
    setModalError("");
    const result = await api("/api/channels/standby/batch", {
      method: "POST",
      body: JSON.stringify({ refs_text: refsText }),
    });
    closeModal();
    await reloadAndRender();
    const failed = Array.isArray(result.failed) ? result.failed : [];
    if (failed.length > 0) {
      await showInfo({
        title: "批量添加完成（部分失败）",
        message: `新增 ${result.added ?? 0} 个，更新 ${result.updated ?? 0} 个，失败 ${failed.length} 个。`,
        details: failed.slice(0, 8).map((item) => `${item.ref}：${item.error}`),
      });
    } else {
      toast(
        `已添加 ${result.added ?? 0} 个备用频道${Number(result.updated ?? 0) ? `，更新 ${result.updated} 个` : ""}`,
        "success"
      );
    }
  } catch (error) {
    showError(error, "添加备用频道失败");
    setModalError(errorMessage(error));
    setBusy(button, false);
  }
}

async function removeStandby(chatId) {
  const confirmed = await askConfirm({
    title: "移除备用频道？",
    message: `将频道 ${chatId} 移出备用池。`,
    details: [],
    confirmText: "确认移除",
    cancelText: "取消",
    tone: "danger",
  });
  if (!confirmed) {
    return;
  }
  try {
    await api(`/api/channels/standby/${encodeURIComponent(chatId)}`, { method: "DELETE" });
    state.standbySelected.delete(Number(chatId));
    await reloadAndRender();
    toast("已移除备用频道", "success");
  } catch (error) {
    showError(error, "移除备用频道失败");
  }
}

async function checkStandby(button) {
  try {
    setBusy(button, true, "检查中...");
    const result = await api("/api/channels/refresh-standby", { method: "POST" });
    await reloadAndRender();
    if (result.warning) {
      toast(result.warning, "warning");
    } else {
      const removed = Number(result.removed || 0);
      toast(
        `可用频道 ${Number(result.standby_count ?? result.discovered ?? 0)} 个${removed ? `，移除失效 ${removed} 个` : ""}`,
        "success"
      );
    }
  } catch (error) {
    showError(error, "检查备用频道失败");
    setBusy(button, false);
  }
}

function openStandbyOrganize() {
  const list = state.standby || [];
  if (!list.length) {
    toast("暂无可整理的频道", "info");
    return;
  }
  const choices = list
    .map(
      (item) =>
        `<label class="choice"><input type="checkbox" data-change="standby-select" data-chat-id="${esc(item.chat_id)}" ${
          state.standbySelected.has(Number(item.chat_id)) ? "checked" : ""
        } />${esc(item.title || `频道 ${item.chat_id}`)}</label>`
    )
    .join("");
  const body = `${choices}<div class="line" style="margin-top:14px"><button type="button" class="red sm" data-action="standby-clear">清空备用池</button></div>`;
  const footer = `<button type="button" class="outline" data-action="modal-close">取消</button><button type="button" class="danger" data-action="standby-bulk-remove">移除所选</button>`;
  setModal({ title: "批量整理", body, footer });
}

async function bulkRemoveStandby() {
  const ids = Array.from(state.standbySelected);
  if (!ids.length) {
    setModalError("请选择要移除的频道");
    return;
  }
  const confirmed = await askConfirm({
    title: "移除所选频道？",
    message: `将从备用池移除 ${ids.length} 个频道。`,
    details: [],
    confirmText: "确认移除",
    cancelText: "取消",
    tone: "danger",
  });
  if (!confirmed) {
    openStandbyOrganize();
    return;
  }
  try {
    const result = await api("/api/channels/standby/delete", {
      method: "POST",
      body: JSON.stringify({ chat_ids: ids }),
    });
    state.standbySelected.clear();
    await reloadAndRender();
    const failedCount = Array.isArray(result.failed) ? result.failed.length : 0;
    toast(
      `已移除 ${result.removed ?? 0} 个频道${failedCount ? `，失败 ${failedCount} 个` : ""}`,
      "success"
    );
  } catch (error) {
    showError(error, "移除所选频道失败");
    openStandbyOrganize();
    setModalError(errorMessage(error));
  }
}

async function clearStandby() {
  const confirmed = await askConfirm({
    title: "清空备用频道池",
    message: "确认清空整个备用频道池吗？",
    details: ["正在绑定使用的频道不会被删除。"],
    confirmText: "确认清空",
    cancelText: "取消",
    tone: "danger",
  });
  if (!confirmed) {
    openStandbyOrganize();
    return;
  }
  try {
    const result = await api("/api/channels/standby/clear", { method: "POST" });
    state.standbySelected.clear();
    await reloadAndRender();
    toast(`已清空备用池，删除 ${result.cleared ?? 0} 个频道`, "success");
  } catch (error) {
    showError(error, "清空备用频道池失败");
    openStandbyOrganize();
    setModalError(errorMessage(error));
  }
}

function outcomeToast(result) {
  const outcome = String((result && result.outcome) || "");
  const map = {
    done: ["恢复任务已完成", "success"],
    stopped: ["恢复任务已停止", "warning"],
    failed_retry: ["恢复任务失败，将自动重试", "error"],
    failed_final: ["恢复任务失败，已达最大重试次数", "error"],
    waiting_standby: ["没有可用备用频道，任务等待中", "warning"],
    none: ["没有可处理的恢复任务", "info"],
    not_run: ["任务已入队，等待后台执行", "info"],
  };
  const [fallback, tone] = map[outcome] || ["操作完成", "success"];
  toast((result && result.message) || fallback, tone);
}

async function runQueueAction(action, queueId, button) {
  const id = Number(queueId);
  const job = state.queue.find((item) => Number(item.id) === id);
  if (!id) {
    return;
  }
  let path = "";
  let options = { method: "POST" };
  if (action === "run") {
    path = `/api/queue/recovery/${encodeURIComponent(id)}/run-once`;
  } else if (action === "continue") {
    const confirmed = await askConfirm({
      title: "继续回补",
      message: `确认从断点继续执行恢复任务 #${id} 吗？`,
      details: [
        job && job.last_cloned_message_id
          ? `将从断点 #${job.last_cloned_message_id} 之后继续，不超过原范围终点。`
          : "当前没有断点，将从原范围起点开始。",
      ],
      confirmText: "继续执行",
      cancelText: "取消",
      tone: "primary",
    });
    if (!confirmed) {
      return;
    }
    path = `/api/queue/recovery/${encodeURIComponent(id)}/continue`;
    options.body = JSON.stringify({ run_now: true });
  } else if (action === "restart") {
    const rangeText = recoveryRangeLabel(job || {});
    const confirmed = await askConfirm({
      title: "按原范围重跑？",
      message: `将清除断点并重新回补 ${rangeText}，已发送的消息可能重复。`,
      details: ["原回补范围保持不变。"],
      confirmText: "确认重跑",
      cancelText: "取消",
      tone: "danger",
    });
    if (!confirmed) {
      return;
    }
    path = `/api/queue/recovery/${encodeURIComponent(id)}/restart`;
    options.body = JSON.stringify({ run_now: true });
  } else if (action === "stop") {
    const confirmed = await askConfirm({
      title: "停止恢复任务",
      message: `确认停止恢复任务 #${id} 吗？`,
      details: ["停止后会保留当前断点，可稍后继续执行。"],
      confirmText: "停止任务",
      cancelText: "取消",
      tone: "danger",
    });
    if (!confirmed) {
      return;
    }
    path = `/api/queue/recovery/${encodeURIComponent(id)}/stop`;
  } else if (action === "delete") {
    const confirmed = await askConfirm({
      title: "删除恢复任务？",
      message: `将移除恢复任务 #${id} 的记录与断点。`,
      details: ["删除后无法恢复该任务的执行进度。"],
      confirmText: "确认删除",
      cancelText: "取消",
      tone: "danger",
    });
    if (!confirmed) {
      return;
    }
    path = `/api/queue/recovery/${encodeURIComponent(id)}`;
    options = { method: "DELETE" };
  } else {
    return;
  }

  try {
    setBusy(button, true, "处理中...");
    const result = await api(path, options);
    await reloadAndRender();
    if (action === "stop") {
      toast(`已请求停止任务 #${id}`, "success");
    } else if (action === "delete") {
      toast(`任务 #${id} 已删除`, "success");
    } else {
      outcomeToast(result);
    }
  } catch (error) {
    showError(error, "恢复任务操作失败");
    setBusy(button, false);
  }
}

async function runMonitorOnce(button) {
  try {
    setBusy(button, true, "巡检中...");
    const result = await api("/api/queue/monitor/run-once", { method: "POST" });
    await reloadAndRender();
    const elapsedSeconds = Number(result.elapsed_ms || 0) / 1000;
    const summary =
      `扫描 ${result.scanned ?? 0} 个频道，不可访问 ${result.unavailable ?? 0} 个，` +
      `新增入队 ${result.enqueued ?? 0} 个，已在队列 ${result.already_queued ?? 0} 个，` +
      `临时错误 ${result.transient_errors ?? 0} 个，跳过停用任务组 ${result.skipped_source_disabled ?? 0} 个`;
    toast(`巡检完成（${elapsedSeconds.toFixed(1)} 秒）：${summary}`, "success");
  } catch (error) {
    showError(error, "手动巡检失败");
    setBusy(button, false);
  }
}

async function runNextQueueJob(button) {
  try {
    setBusy(button, true, "执行中...");
    const result = await api("/api/queue/recovery/run-once", { method: "POST" });
    await reloadAndRender();
    outcomeToast(result);
  } catch (error) {
    showError(error, "执行恢复任务失败");
    setBusy(button, false);
  }
}

async function resetRunningQueue() {
  const confirmed = await askConfirm({
    title: "重置运行中任务",
    message: "确认把所有运行中的恢复任务重置为待执行吗？",
    details: ["仅在任务异常卡住时使用；重置后任务可能被重新领取执行。"],
    confirmText: "确认重置",
    cancelText: "取消",
    tone: "danger",
  });
  if (!confirmed) {
    return;
  }
  try {
    const result = await api("/api/queue/recovery/reset-running", { method: "POST" });
    await reloadAndRender();
    toast(`已重置 ${result.reset_count ?? 0} 个运行中任务`, "success");
  } catch (error) {
    showError(error, "重置运行中任务失败");
  }
}

async function clearPendingQueue() {
  const confirmed = await askConfirm({
    title: "清空待处理任务？",
    message: "确认清空恢复队列中的待处理任务吗？",
    details: ["执行中的任务会被保留。"],
    confirmText: "确认清空",
    cancelText: "取消",
    tone: "danger",
  });
  if (!confirmed) {
    return;
  }
  try {
    const result = await api("/api/queue/recovery/clear", {
      method: "POST",
      body: JSON.stringify({ include_running: false }),
    });
    await reloadAndRender();
    toast(
      `已删除 ${result.deleted ?? 0} 个任务，保留运行中任务 ${result.skipped_running ?? 0} 个`,
      "success"
    );
  } catch (error) {
    showError(error, "清空待处理任务失败");
  }
}

async function clearBanned() {
  const confirmed = await askConfirm({
    title: "清空封禁列表",
    message: "确认清空全部封禁频道记录吗？",
    details: [],
    confirmText: "确认清空",
    cancelText: "取消",
    tone: "danger",
  });
  if (!confirmed) {
    return;
  }
  try {
    const result = await api("/api/channels/banned/clear", { method: "POST" });
    await reloadAndRender();
    toast(`已清空封禁列表 ${result.cleared ?? 0} 条`, "success");
  } catch (error) {
    showError(error, "清空封禁列表失败");
  }
}

async function sendLoginCode(button) {
  const login = state.login;
  if (!login) {
    return;
  }
  const phone = String(login.phone || "").trim();
  const input = document.getElementById("loginPhone");
  if (!phone) {
    toast("请输入手机号，例如 +8613800000000", "warning");
    if (input) {
      input.focus();
    }
    return;
  }
  if (phone.replace(/\D/g, "").length < 6) {
    toast("手机号格式不正确，请输入包含国家区号的完整号码", "warning");
    if (input) {
      input.focus();
    }
    return;
  }
  try {
    setBusy(button, true, "发送中...");
    setModalError("");
    await api("/api/auth/phone/send", {
      method: "POST",
      body: JSON.stringify({ phone }),
    });
    toast("验证码已发送，请查看 Telegram 消息", "success");
    setBusy(button, false);
  } catch (error) {
    showError(error, "发送验证码失败");
    setModalError(errorMessage(error));
    setBusy(button, false);
  }
}

async function submitPhoneLogin(button) {
  const login = state.login;
  if (!login) {
    return;
  }
  const phone = String(login.phone || "").trim();
  const code = String(login.code || "").trim();
  const password = String(login.password || "").trim();
  if (!phone) {
    toast("请输入手机号", "warning");
    document.getElementById("loginPhone")?.focus();
    return;
  }
  if (!code) {
    toast("请输入验证码", "warning");
    document.getElementById("loginCode")?.focus();
    return;
  }
  try {
    setBusy(button, true, "登录中...");
    setModalError("");
    const result = await api("/api/auth/phone/login", {
      method: "POST",
      body: JSON.stringify({ phone, code, password: password || null }),
    });
    if (result.ok) {
      login.password = "";
      state.login = null;
      closeModal();
      try {
        state.authStatus = await api("/api/auth/status");
      } catch (error) {
        // 忽略状态刷新失败
      }
      render();
      toast("手机号登录成功", "success");
      return;
    }
    const message = result.error || "登录未完成，请检查验证码或账号状态";
    if (result.need_password) {
      toast(message, "warning");
      setModalError(message);
      document.getElementById("loginPassword")?.focus();
    } else {
      toast(message, "error");
      setModalError(message);
    }
    try {
      state.authStatus = await api("/api/auth/status");
      render();
    } catch (error) {
      // 忽略状态刷新失败
    }
    setBusy(button, false);
  } catch (error) {
    showError(error, "手机号登录失败");
    setModalError(errorMessage(error));
    setBusy(button, false);
  }
}

async function createQrLogin(button) {
  const login = state.login;
  if (!login) {
    return;
  }
  try {
    setBusy(button, true, "生成中...");
    setModalError("");
    login.qrStatus = "正在生成登录二维码...";
    const statusEl = document.getElementById("loginQrStatus");
    if (statusEl) {
      statusEl.textContent = login.qrStatus;
    }
    const result = await api("/api/auth/qr/create", { method: "POST" });
    login.qrSessionId = result.session_id;
    login.qrImage = `data:image/png;base64,${result.qr_image_base64}`;
    login.qrStatus =
      "二维码已生成，请使用 Telegram 扫码；扫码后可直接提交二级密码，系统会自动等待最多 20 秒确认。";
    renderLoginDialog();
  } catch (error) {
    login.qrStatus = "生成二维码失败，请重试。";
    renderLoginDialog();
    setModalError(errorMessage(error));
    showError(error, "生成二维码失败");
  }
}

async function pollQrLogin(button) {
  const login = state.login;
  if (!login || !login.qrSessionId) {
    toast("请先生成登录二维码", "warning");
    return;
  }
  try {
    setBusy(button, true, "检查中...");
    const result = await api(
      `/api/auth/qr/poll/${encodeURIComponent(login.qrSessionId)}`
    );
    const statusMap = {
      pending: "等待扫码确认",
      authorized: "已扫码并确认登录",
      need_password: "已扫码，需要输入二步验证密码",
      expired: "二维码已过期，请重新生成",
      failed: "扫码登录失败，请重新生成二维码",
    };
    const statusLabel = statusMap[result.status] || result.status || "未知状态";
    login.qrStatus = `扫码状态：${statusLabel}`;
    if (result.status === "authorized") {
      state.login = null;
      closeModal();
      try {
        state.authStatus = await api("/api/auth/status");
      } catch (error) {
        // 忽略状态刷新失败
      }
      render();
      toast("扫码登录成功", "success");
      return;
    }
    renderLoginDialog();
    if (result.error && result.status !== "pending") {
      toast(
        result.error,
        result.status === "failed" || result.status === "expired" ? "error" : "warning"
      );
      setModalError(result.error);
    }
  } catch (error) {
    showError(error, "检查扫码状态失败");
    setBusy(button, false);
  }
}

async function submitQrPassword(button) {
  const login = state.login;
  if (!login || !login.qrSessionId) {
    toast("请先生成二维码并完成扫码", "warning");
    return;
  }
  const password = String(login.qrPassword || "").trim();
  if (!password) {
    toast("请输入二步验证密码", "warning");
    document.getElementById("loginQrPassword")?.focus();
    return;
  }
  try {
    setBusy(button, true, "处理中...");
    login.qrStatus = "正在处理：自动等待扫码确认（最多 20 秒）...";
    const statusEl = document.getElementById("loginQrStatus");
    if (statusEl) {
      statusEl.textContent = login.qrStatus;
    }
    const result = await api("/api/auth/password/login", {
      method: "POST",
      body: JSON.stringify({
        password: password,
        session_id: login.qrSessionId,
      }),
    });
    if (result.ok) {
      state.login = null;
      closeModal();
      try {
        state.authStatus = await api("/api/auth/status");
      } catch (error) {
        // 忽略状态刷新失败
      }
      render();
      toast("扫码登录成功", "success");
      return;
    }
    login.qrStatus = `扫码状态：${result.error || "二步验证密码登录失败"}`;
    renderLoginDialog();
    toast(result.error || "二步验证密码登录失败", "error");
    setModalError(result.error || "二步验证密码登录失败");
  } catch (error) {
    showError(error, "二步验证密码登录失败");
    if (state.login) {
      renderLoginDialog();
      setModalError(errorMessage(error));
    } else {
      setBusy(button, false);
    }
  }
}

async function addBotAdmin(button) {
  const input = document.getElementById("botAdminUid");
  const raw = input ? input.value : state.adminUidInput;
  const normalized = normalizeBotAdminUserId(raw);
  if (!normalized.ok) {
    state.adminUidInput = String(raw || "");
    setAdminInputError(normalized.message);
    if (input) {
      input.focus();
    }
    return;
  }
  const userId = normalized.userId;
  const admins = (state.adminData && state.adminData.admins) || [];
  if (admins.some((item) => String(item.user_id) === userId)) {
    state.adminUidInput = String(raw || "");
    setAdminInputError("该用户已经是管理员");
    if (input) {
      input.focus();
    }
    return;
  }
  state.adminUidInput = String(raw || "");
  setAdminInputError("");
  const confirmed = await askConfirm({
    title: "添加 Bot 管理员？",
    message: `用户 ${userId} 将获得 Bot 管理权限。`,
    details: ["添加后该用户可在 Telegram 私聊 Bot 登录并管理任务、更新。"],
    confirmText: "确认添加",
    cancelText: "取消",
    tone: "primary",
  });
  if (!confirmed) {
    return;
  }
  try {
    setBusy(button, true, "添加中...");
    const result = await api("/api/settings/bot-admins", {
      method: "POST",
      body: JSON.stringify({ user_id: userId }),
    });
    state.adminData = {
      admins: Array.isArray(result.admins) ? result.admins : state.adminData.admins,
      count: Number.isFinite(Number(result.count))
        ? Number(result.count)
        : (result.admins || []).length,
    };
    state.adminUidInput = "";
    state.adminInputError = "";
    render();
    toast(`已添加 Bot 管理员 ${userId}`, "success");
  } catch (error) {
    const message = errorMessage(error);
    if (
      message.includes("Telegram 用户 ID") ||
      message.includes("已是 Bot 管理员") ||
      message.includes("已经是管理员")
    ) {
      setAdminInputError(message);
      document.getElementById("botAdminUid")?.focus();
    } else {
      showError(error, "添加 Bot 管理员失败");
    }
    setBusy(button, false);
  }
}

async function deleteBotAdmin(userId, fromEnv) {
  const admins = (state.adminData && state.adminData.admins) || [];
  const isLast = admins.length <= 1;
  const details = ["删除后该用户将立即失去 Bot 管理权限，正在进行的登录或扫码流程会被取消。"];
  if (fromEnv) {
    details.push("该管理员来源为环境变量 ADMIN_IDS；重启后仍保持移除，重新添加可恢复。");
  }
  if (isLast) {
    details.push("这是最后一位管理员，之后可在面板里重新添加。");
  }
  const confirmed = await askConfirm({
    title: "删除 Bot 管理员？",
    message: `用户 ${userId} 将失去管理权限。`,
    details,
    confirmText: "确认删除",
    cancelText: "取消",
    tone: "danger",
  });
  if (!confirmed) {
    return;
  }
  try {
    const result = await api(`/api/settings/bot-admins/${encodeURIComponent(userId)}`, {
      method: "DELETE",
    });
    if (result && Array.isArray(result.admins)) {
      state.adminData = {
        admins: result.admins,
        count: Number.isFinite(Number(result.count))
          ? Number(result.count)
          : result.admins.length,
      };
    } else {
      state.adminData = await api("/api/settings/bot-admins");
    }
    render();
    if (result && result.removed === false) {
      toast("该用户已不是 Bot 管理员", "info");
    } else {
      toast(`已删除 Bot 管理员 ${userId}`, "success");
    }
  } catch (error) {
    showError(error, "删除 Bot 管理员失败");
    try {
      state.adminData = await api("/api/settings/bot-admins");
      render();
    } catch (refreshError) {
      // 保留原始错误提示
    }
  }
}

function setPerfLevel(level) {
  if (!state.perf.draft) {
    return;
  }
  const profile = PERF_PROFILES[level];
  if (!profile) {
    return;
  }
  state.perf.draft.level = level;
  state.perf.draft.values = [...profile.values];
  updatePerformanceView();
}

function restorePerfDefault() {
  if (!state.perf.draft) {
    return;
  }
  state.perf.draft.level = 1;
  state.perf.draft.values = [...PERF_PROFILES[1].values];
  state.perf.draft.cleanup = 24;
  updatePerformanceView();
  toast("已恢复均衡档和默认清理时间，MD5 开关独立设置", "info");
}

function undoPerfChanges() {
  if (!state.perf.saved) {
    return;
  }
  state.perf.draft = clonePerf(state.perf.saved);
  updatePerformanceView();
}

async function savePerfSettings(button) {
  if (state.perf.saving || !state.perf.draft) {
    return;
  }
  if (!perfDirty()) {
    toast("当前设置已保存", "info");
    return;
  }
  const draft = state.perf.draft;
  const saved = state.perf.saved;
  const payload = {};
  const changedValues = {};
  const valueKeys = [
    "history_download",
    "realtime_retransfer",
    "md5_mutation",
    "upload_connections",
  ];
  let hasChangedValues = false;
  valueKeys.forEach((key, index) => {
    if (Number(draft.values[index]) !== Number(saved.values[index])) {
      changedValues[key] = Number(draft.values[index]);
      hasChangedValues = true;
    }
  });
  if (hasChangedValues) {
    payload.values = changedValues;
  }
  if (Number(draft.cleanup) !== Number(saved.cleanup)) {
    payload.cleanup_hours = Number(draft.cleanup);
  }
  if (!!draft.md5 !== !!saved.md5) {
    payload.md5_mutation_enabled = !!draft.md5;
  }
  if (Number(draft.level) !== Number(saved.level)) {
    payload.base_profile = PERF_PROFILES[draft.level].key;
  }
  if (Object.keys(payload).length === 0) {
    toast("当前设置已保存", "info");
    return;
  }
  state.perf.saving = true;
  updatePerformanceView();
  try {
    const result = await api("/api/settings/performance", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
    state.perf.saving = false;
    applyPerfFromApi(result, true);
    updatePerformanceView();
    const name = perfIsProfileMatch(state.perf.saved)
      ? perfBaseName(state.perf.saved)
      : "自定义";
    toast(`已保存 · ${name}`, "success");
  } catch (error) {
    state.perf.saving = false;
    updatePerformanceView();
    showError(error, "保存性能设置失败");
  }
}

async function checkUpdate(button) {
  try {
    setBusy(button, true, "检查中...");
    const result = await api("/api/update/check", { method: "POST" });
    state.updateStatus = result;
    if (result.progress) {
      state.updateProgress = result.progress;
    }
    refreshUpdatePanelDom();
    if (!result.ok) {
      toast(result.error || "更新检查失败", "error");
    } else if (result.has_update) {
      toast(
        `当前版本 ${result.current_version || "-"}，最新版本 ${result.latest_tag || "-"}`,
        "warning"
      );
    } else {
      toast(result.message || "当前已是最新版本", "success");
    }
    setBusy(button, false);
  } catch (error) {
    showError(error, "检查更新失败");
    setBusy(button, false);
  }
}

async function applyUpdate() {
  if (state.updateBusy) {
    return;
  }
  const confirmed = await askConfirm({
    title: "下载更新并重启",
    message: "确认下载更新包并重启应用吗？",
    details: [
      "系统会先下载并部署到持久目录，再请求容器重启。",
      "部署前会保留当前版本，可在更新中心回退。",
    ],
    confirmText: "开始更新",
    cancelText: "取消",
    tone: "primary",
  });
  if (!confirmed) {
    return;
  }
  let stopPolling = () => {};
  try {
    state.updateBusy = true;
    state.updateProgress = {
      active: true,
      stage: "preparing",
      message: "正在准备下载更新包...",
      downloaded_bytes: 0,
      total_bytes: 0,
      percent: 0,
    };
    refreshUpdatePanelDom();
    stopPolling = startUpdateProgressPolling();
    const result = await api("/api/update/confirm", { method: "POST" });
    if (result.triggered) {
      state.updateProgress = {
        active: true,
        stage: "restarting",
        message: "更新已部署，正在重启应用...",
        downloaded_bytes: 100,
        total_bytes: 100,
        percent: 100,
      };
      refreshUpdatePanelDom();
      toast("更新包已部署，应用即将重启", "success");
      stopPolling();
      stopPolling = () => {};
      await waitForRestartAndReload(result.latest_tag);
    } else {
      await refreshUpdateStatus();
      refreshUpdatePanelDom();
      toast(result.message || "当前已是最新版本", "info");
    }
  } catch (error) {
    showError(error, "更新失败");
    try {
      await refreshUpdateStatus();
    } catch (refreshError) {
      // 保留原始错误提示
    }
  } finally {
    stopPolling();
    state.updateBusy = false;
    try {
      await refreshUpdateStatus();
    } catch (error) {
      // 重启期间允许状态接口暂时失败
    }
    refreshUpdatePanelDom();
  }
}

async function rollbackUpdate() {
  if (state.updateBusy) {
    return;
  }
  const status = state.updateStatus || {};
  const target = status.rollback_version || "上一版本";
  const confirmed = await askConfirm({
    title: "回退到上一版本",
    message: `确认回退到“${target}”并重启应用吗？`,
    details: ["当前版本会被替换为上一次更新前保留的备份版本。"],
    confirmText: "确认回退",
    cancelText: "取消",
    tone: "danger",
  });
  if (!confirmed) {
    return;
  }
  let stopPolling = () => {};
  try {
    state.updateBusy = true;
    state.updateProgress = {
      active: true,
      stage: "rollback",
      message: `正在回退到 ${target}...`,
      downloaded_bytes: 100,
      total_bytes: 100,
      percent: 100,
    };
    refreshUpdatePanelDom();
    stopPolling = startUpdateProgressPolling();
    const result = await api("/api/update/rollback", { method: "POST" });
    const rolledBackTo = result.rolled_back_to || target;
    state.updateProgress = {
      active: true,
      stage: "restarting",
      message: `已回退到 ${rolledBackTo}，正在重启应用...`,
      downloaded_bytes: 100,
      total_bytes: 100,
      percent: 100,
    };
    refreshUpdatePanelDom();
    toast(`已回退到 ${rolledBackTo}，应用即将重启`, "success");
    stopPolling();
    stopPolling = () => {};
    await waitForRestartAndReload(rolledBackTo);
  } catch (error) {
    showError(error, "回退失败");
    try {
      await refreshUpdateStatus();
    } catch (refreshError) {
      // 保留原始错误提示
    }
  } finally {
    stopPolling();
    state.updateBusy = false;
    try {
      await refreshUpdateStatus();
    } catch (error) {
      // 重试期间允许状态接口暂时失败
    }
    refreshUpdatePanelDom();
  }
}

async function logout() {
  try {
    const button = document.querySelector('[data-action="logout"]');
    setBusy(button, true, "正在退出...");
    await api("/api/panel-auth/logout", { method: "POST" });
    window.location.href = "/login";
  } catch (error) {
    showError(error, "退出登录失败");
    const button = document.querySelector('[data-action="logout"]');
    setBusy(button, false);
  }
}

async function handleAction(action, el) {
  switch (action) {
    case "modal-close":
      if (modalResolver) {
        resolveModal(false);
      } else {
        cancelModalOperations();
        closeModal();
      }
      return;
    case "modal-confirm":
      resolveModal(true);
      return;
    case "modal-cancel":
      resolveModal(false);
      return;
    case "nav":
      await navTo(Number(el.dataset.page || 0));
      return;
    case "footer-telegram":
      await navTo(3, 0);
      return;
    case "footer-version":
      await navTo(3, 3);
      return;
    case "open-profile":
      openProfileDialog();
      return;
    case "profile-go":
      await navTo(3, Number(el.dataset.section || 0));
      return;
    case "logout":
      await logout();
      return;
    case "task-filter":
      state.filter = Number(el.dataset.filter || 0);
      render();
      return;
    case "toggle-group":
      await toggleGroup(el.dataset.groupId);
      return;
    case "group-options":
      openGroupOptions(Number(el.dataset.groupId));
      return;
    case "sync-group":
      await syncGroup(Number(el.dataset.groupId || state.groupModalId), el);
      return;
    case "toggle-group-enabled":
      await toggleGroupEnabled(Number(el.dataset.groupId || state.groupModalId), el);
      return;
    case "delete-group":
      await deleteGroup(Number(el.dataset.groupId || state.groupModalId));
      return;
    case "toggle-topic":
      await toggleTopic(Number(el.dataset.groupId), Number(el.dataset.topicId), el);
      return;
    case "topic-open":
      openTopicModal(Number(el.dataset.groupId), Number(el.dataset.topicId));
      return;
    case "topic-save":
      await saveTopic(el);
      return;
    case "topic-upload-avatar":
      await uploadTopicAvatar(el);
      return;
    case "topic-clear-avatar":
      await clearTopicAvatar();
      return;
    case "topic-unbind":
      await unbindTopic();
      return;
    case "topic-backfill":
      await startBackfillFromTopic();
      return;
    case "wizard-open":
      openWizard();
      return;
    case "wizard-next":
      await wizardAdvance(el);
      return;
    case "wizard-prev":
      wizardPrev();
      return;
    case "wizard-cancel": {
      const hadGroup = !!(state.wizard && state.wizard.groupId);
      if (state.wizard) {
        state.wizard.cancelled = true;
      }
      state.wizard = null;
      closeModal();
      if (hadGroup) {
        await reloadAndRender();
      }
      return;
    }
    case "range-mode":
      if (state.range) {
        state.range.mode = String(el.dataset.mode || "all");
        state.range.validated = null;
        renderRangeDialog();
      }
      return;
    case "range-review":
      reviewRange();
      return;
    case "range-back":
      renderRangeDialog();
      return;
    case "range-submit":
      await submitRange(el);
      return;
    case "standby-add":
      openStandbyAdd();
      return;
    case "standby-submit":
      await submitStandbyAdd(el);
      return;
    case "standby-remove":
      await removeStandby(Number(el.dataset.chatId));
      return;
    case "standby-check":
      await checkStandby(el);
      return;
    case "standby-organize":
      openStandbyOrganize();
      return;
    case "standby-bulk-remove":
      await bulkRemoveStandby();
      return;
    case "standby-clear":
      await clearStandby();
      return;
    case "queue-run":
      await runQueueAction("run", Number(el.dataset.id), el);
      return;
    case "queue-continue":
      await runQueueAction("continue", Number(el.dataset.id), el);
      return;
    case "queue-restart":
      await runQueueAction("restart", Number(el.dataset.id), el);
      return;
    case "queue-stop":
      await runQueueAction("stop", Number(el.dataset.id), el);
      return;
    case "queue-delete":
      await runQueueAction("delete", Number(el.dataset.id), el);
      return;
    case "monitor-run":
      await runMonitorOnce(el);
      return;
    case "queue-run-next":
      await runNextQueueJob(el);
      return;
    case "queue-reset-running":
      await resetRunningQueue();
      return;
    case "queue-clear-pending":
      await clearPendingQueue();
      return;
    case "banned-clear":
      await clearBanned();
      return;
    case "open-login":
      openLoginDialog("choose");
      return;
    case "login-phone":
      if (state.login) {
        state.login.step = "phone";
        renderLoginDialog();
      }
      return;
    case "login-qr":
      if (state.login) {
        state.login.step = "qr";
        renderLoginDialog();
      }
      return;
    case "login-back":
      if (state.login) {
        state.login.step = "choose";
        renderLoginDialog();
      }
      return;
    case "login-send-code":
      await sendLoginCode(el);
      return;
    case "login-phone-submit":
      await submitPhoneLogin(el);
      return;
    case "login-qr-create":
      await createQrLogin(el);
      return;
    case "login-qr-poll":
      await pollQrLogin(el);
      return;
    case "login-qr-submit":
      await submitQrPassword(el);
      return;
    case "admin-add":
      await addBotAdmin(el);
      return;
    case "admin-delete":
      await deleteBotAdmin(String(el.dataset.userId || ""), el.dataset.fromEnv === "1");
      return;
    case "perf-tick":
      setPerfLevel(Number(el.dataset.level));
      return;
    case "perf-restore":
      restorePerfDefault();
      return;
    case "perf-undo":
      undoPerfChanges();
      return;
    case "perf-save":
      await savePerfSettings(el);
      return;
    case "update-check":
      await checkUpdate(el);
      return;
    case "update-apply":
      await applyUpdate();
      return;
    case "update-rollback":
      await rollbackUpdate();
      return;
    default:
      return;
  }
}

function handleInputEvent(event) {
  const el = event.target;
  if (!el || !el.dataset) {
    return;
  }
  const type = el.dataset.input;
  if (type === "search") {
    state.query = el.value;
    const container = document.getElementById("groups");
    if (container) {
      container.innerHTML = renderGroupCards();
    }
    return;
  }
  if (type === "admin-uid") {
    state.adminUidInput = el.value;
    if (state.adminInputError) {
      setAdminInputError("");
    }
    return;
  }
  if (type === "topic-channel") {
    if (state.topicModal) {
      state.topicModal.channelValue = el.value;
    }
    return;
  }
  if (type === "wizard-source") {
    if (state.wizard) {
      state.wizard.sourceRef = el.value;
    }
    return;
  }
  if (type === "wizard-channel") {
    if (state.wizard) {
      state.wizard.channelRef = el.value;
    }
    return;
  }
  if (type === "range-start") {
    if (state.range) {
      state.range.start = el.value;
      state.range.validated = null;
      setModalError("");
    }
    return;
  }
  if (type === "range-end") {
    if (state.range) {
      state.range.end = el.value;
      state.range.validated = null;
      setModalError("");
    }
    return;
  }
  if (type === "login-phone") {
    if (state.login) {
      state.login.phone = el.value;
    }
    return;
  }
  if (type === "login-code") {
    if (state.login) {
      state.login.code = el.value;
    }
    return;
  }
  if (type === "login-password") {
    if (state.login) {
      state.login.password = el.value;
    }
    return;
  }
  if (type === "login-qr-password") {
    if (state.login) {
      state.login.qrPassword = el.value;
    }
    return;
  }
  if (type === "perf-level") {
    setPerfLevel(Number(el.value));
    return;
  }
  if (type === "perf-value") {
    if (!state.perf.draft) {
      return;
    }
    const index = Number(el.dataset.index);
    const value = Number(el.value);
    if (Number.isInteger(index) && index >= 0 && index < 4 && Number.isFinite(value)) {
      state.perf.draft.values[index] = value;
      updatePerformanceView();
    }
  }
}

async function handleChangeEvent(event) {
  const el = event.target;
  if (!el || !el.dataset) {
    return;
  }
  const type = el.dataset.change;
  if (type === "group-md5") {
    await handleGroupMd5Change(el);
    return;
  }
  if (type === "standby-select") {
    const chatId = Number(el.dataset.chatId);
    if (el.checked) {
      state.standbySelected.add(chatId);
    } else {
      state.standbySelected.delete(chatId);
    }
    return;
  }
  if (type === "wizard-topic") {
    if (state.wizard && !state.wizard.saving) {
      state.wizard.selectedTopicId = Number(el.value);
      const topic = state.wizard.topics.find(
        (item) => Number(item.topic_id) === Number(el.value)
      );
      state.wizard.selectedTopicTitle = String(
        (topic && topic.title) || `话题 ${el.value}`
      );
      const nextBtn = document.querySelector('#modal [data-action="wizard-next"]');
      if (nextBtn) {
        nextBtn.disabled = !state.wizard.selectedTopicId;
      }
    }
    return;
  }
  if (type === "perf-cleanup") {
    if (state.perf.draft) {
      state.perf.draft.cleanup = Number(el.value);
      updatePerformanceView();
    }
    return;
  }
  if (type === "perf-md5") {
    if (state.perf.draft) {
      state.perf.draft.md5 = !!el.checked;
      updatePerformanceView();
    }
  }
}

function initModal() {
  const modal = document.getElementById("modal");
  if (!modal) {
    return;
  }
  modal.addEventListener("click", (event) => {
    if (event.target !== modal) {
      return;
    }
    const rect = modal.getBoundingClientRect();
    if (
      event.clientX < rect.left ||
      event.clientX > rect.right ||
      event.clientY < rect.top ||
      event.clientY > rect.bottom
    ) {
      modalDismiss();
    }
  });
  modal.addEventListener("cancel", (event) => {
    event.preventDefault();
    modalDismiss();
  });
}

function initEvents() {
  document.addEventListener("click", async (event) => {
    const el = event.target.closest("[data-action]");
    if (!el || el.disabled || el.dataset.busy === "1") {
      return;
    }
    event.preventDefault();
    try {
      await handleAction(el.dataset.action, el);
    } catch (error) {
      showError(error, "操作失败");
    }
  });
  document.addEventListener("input", handleInputEvent);
  document.addEventListener("change", (event) => {
    handleChangeEvent(event).catch((error) => showError(error, "操作失败"));
  });
}

(async function bootstrap() {
  initModal();
  initEvents();
  const error = await loadAll();
  if (error) {
    showError(error, "加载数据失败");
  }
  render();
})();
