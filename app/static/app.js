const PAGES = ["备份任务", "频道管理", "恢复队列", "系统设置"];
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
  bell: "M5 10a7 7 0 0 1 14 0c0 3 1 5 2 7H3c1-2 2-4 2-7 M10 20q2 3 4 0",
  out: "M14 4h6v6M20 4L9 15M10 5H5a1 1 0 0 0-1 1v13a1 1 0 0 0 1 1h13a1 1 0 0 0 1-1v-5",
};

const TOPIC_AVATAR_FILTERS = ["all", "yes", "no"];
const DEFAULT_USERNAME_PATTERN = "{字母}{数字}";
const LEGACY_DEMO_PATTERN = "habit{字母:3}{数字:4}{时间戳}";
const DEFAULT_AUTO_USERNAME_RETRIES = 3;
const MAX_AUTO_USERNAME_RETRIES = 10;
const MAX_USERNAME_PATTERN_LENGTH = 160;
const USERNAME_PLACEHOLDER_RE = /\{(字母|数字)(?::([1-9][0-9]?))?\}|\{时间戳\}/g;
const FINAL_USERNAME_RE = /^[a-zA-Z][a-zA-Z0-9_]*$/;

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
const NOTIFY_MAX_CHAT_ABS = 4503599627370495;
const NOTIFY_MAX_THREAD_ID = 2147483647;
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
  automation: null,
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
  notify: {
    saved: null,
    draft: null,
    saving: false,
    sending: false,
    examples: {},
    template: "",
    feedback: "",
    error: "",
  },
  filter: 0,
  avatarFilter: "all",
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

function setModal({ title, body = "", footer = "", login = null }) {
  if (state.login !== login) clearLogin();
  if (login?.accountName) title += ` · ${login.accountName}`;
  const modal = document.getElementById("modal");
  if (!modal) {
    return;
  }
  modal.classList?.remove("channel4");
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
  if (state.login) {
    clearLogin();
    document.getElementById("modal")?.replaceChildren();
  }
  const modal = document.getElementById("modal");
  if (!modal || !modal.open) {
    return;
  }
  if (document.getElementById("factorSecret")) modal.replaceChildren();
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

let authRequest = null;

async function refreshTelegramStatus(afterLogin = false) {
  if (authRequest && !afterLogin) return;
  authRequest?.abort();
  const request = new AbortController();
  authRequest = request;
  const timer = setTimeout(() => request.abort(), 35000);
  try {
    const status = await api("/api/auth/status", { signal: request.signal });
    if (request !== authRequest) return;
    state.authStatus = status;
  } catch (error) {
    if (request !== authRequest) return;
    state.authStatus = { statusError: request.signal.aborted ? "Telegram 状态查询超时" : errorMessage(error) };
  } finally {
    clearTimeout(timer);
    if (request === authRequest) authRequest = null;
  }
  // 仅更新账号区域，避免迟到的响应清空正在填写的设置。
  updateFooterDom();
  const summary = document.querySelector("[data-auth-summary]");
  if (summary) summary.textContent = authSummaryText();
  const body = document.getElementById("telegramAccount");
  if (body) body.innerHTML = renderAuthSettingsBody();
  const folderAccount = document.getElementById("folderAccount");
  if (folderAccount) folderAccount.innerHTML = folderAccountHtml();
}

async function loadAll() {
  // Telegram 重连和 GitHub 版本查询可能等待数十秒，面板数据先独立显示。
  void refreshTelegramStatus();
  void refreshUpdateStatus({ background: true });
  const savedNotify = state.notify.saved;
  const previousAutomation = state.automation;
  const specs = [
    ["sourceGroups", "/api/source-groups"],
    ["topics", "/api/topics"],
    ["bindings", "/api/bindings"],
    ["standby", "/api/channels/standby?include_pending=true"],
    ["automation", "/api/automation"],
    ["queue", "/api/queue/recovery"],
    ["banned", "/api/channels/banned"],
    ["folderConnection", "/api/folder-sync/service"],
    ["adminData", "/api/settings/bot-admins"],
    ["notify", "/api/settings/telegram-notify"],
  ];
  const results = await Promise.allSettled(specs.map(([, url]) => api(url)));
  let firstError = null;
  results.forEach((result, index) => {
    const key = specs[index][0];
    if (key === "automation" && state.automation !== previousAutomation) return;
    if (key === "notify") {
      // 保存开始前发出的查询可能更晚返回，避免把旧目标写回界面。
      if (state.notify.saving || state.notify.sending || state.notify.saved !== savedNotify) return;
      if (result.status === "fulfilled") {
        if (!savedNotify) state.notify.error = "";
        applyNotifyFromApi(result.value);
      } else if (!savedNotify) {
        state.notify.error = errorMessage(result.reason);
      } else if (!firstError) {
        firstError = result.reason;
      }
      return;
    }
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

function findBinding(groupId, topicId) {
  return state.bindings.find(
    (item) => Number(item.source_group_id) === Number(groupId) &&
      Number(item.topic_id) === Number(topicId)
  );
}

function getBinding(groupId, topicId) {
  const binding = findBinding(groupId, topicId);
  return Number(binding?.active) === 1 ? binding : null;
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
  if (!state.authStatus) return "Telegram 连接检查中";
  if (state.authStatus.statusError || state.authStatus.user_error || state.authStatus.bot_error) {
    return "Telegram 连接异常";
  }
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

/* ---------- 频道头像、链接与存活时间 ---------- */

function topicAvatarConfigured(topic) {
  return !!(topic && String(topic.avatar_path || "").trim());
}

function topicAvatarUrl(topic) {
  if (!topicAvatarConfigured(topic)) {
    return "";
  }
  const version = encodeURIComponent(String(topic.avatar_updated_at || ""));
  return `/api/topics/${encodeURIComponent(topic.source_group_id)}/${encodeURIComponent(
    topic.topic_id
  )}/avatar?v=${version}`;
}

function topicAvatarPicture(topic, extraClass = "") {
  const title = String((topic && topic.title) || "话题");
  const extra = extraClass ? ` ${extraClass}` : "";
  if (topicAvatarConfigured(topic)) {
    return `<img class="pic4${extra}" src="${esc(topicAvatarUrl(topic))}" alt="${esc(
      title
    )} 头像" loading="lazy" decoding="async" />`;
  }
  return `<span class="pic4 missing${extra}" role="img" aria-label="未配置头像" title="未配置头像">${icon(
    "image"
  )}</span>`;
}

function channelUrlFor(chatId, username, providedUrl = "") {
  const given = String(providedUrl || "").trim();
  if (given) {
    return given;
  }
  const rawUsername = String(username || "")
    .trim()
    .replace(/^https?:\/\/t\.me\//i, "")
    .split(/[/?#]/, 1)[0]
    .replace(/^@/, "");
  if (/^[A-Za-z][A-Za-z0-9_]*$/.test(rawUsername)) {
    return `https://t.me/${rawUsername}`;
  }
  const match = String(chatId ?? "").trim().match(/^-100(\d+)$/);
  if (match) {
    return `https://t.me/c/${match[1]}`;
  }
  return "";
}

function bindingChannelUrl(binding) {
  if (!binding) {
    return "";
  }
  return channelUrlFor(
    binding.channel_chat_id,
    binding.channel_username,
    binding.channel_url
  );
}

function previousBindingChannelUrl(binding) {
  if (!binding) {
    return "";
  }
  const previous = binding.previous && typeof binding.previous === "object"
    ? binding.previous
    : null;
  return channelUrlFor(
    (previous && previous.channel_chat_id) || binding.previous_channel_chat_id,
    (previous && previous.channel_username) || binding.previous_channel_username,
    (previous && previous.channel_url) || binding.previous_channel_url || ""
  );
}

function channelLinkHtml(url) {
  if (!url) {
    return `<small class="muted">暂无频道链接</small>`;
  }
  return `<a class="url4" href="${esc(url)}" target="_blank" rel="noopener noreferrer" title="${esc(
    url
  )}"><span>${esc(url)}</span>${icon("out")}</a>`;
}

function formatLifecycleTime(value, full = false) {
  if (!value) {
    return "暂无记录";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "暂无记录";
  }
  const shifted = new Date(date.getTime() + 8 * 3600000).toISOString();
  return `${full ? shifted.slice(0, 10) : shifted.slice(5, 10)} ${shifted.slice(11, 16)}`;
}

function durationLabel(start, end, { ongoing = false } = {}) {
  if (!start) {
    return "暂无记录";
  }
  const startMs = new Date(start).getTime();
  if (Number.isNaN(startMs)) {
    return "暂无记录";
  }
  let endMs;
  if (end) {
    endMs = new Date(end).getTime();
    if (Number.isNaN(endMs) || endMs < startMs) {
      return "暂无记录";
    }
  } else if (ongoing) {
    endMs = Date.now();
    if (endMs < startMs) {
      return "暂无记录";
    }
  } else {
    return "暂无记录";
  }
  const hours = Math.floor((endMs - startMs) / 3600000);
  if (hours < 1) {
    return "不足 1 小时";
  }
  if (hours < 24) {
    return `${hours} 小时`;
  }
  const days = Math.floor(hours / 24);
  const rest = hours % 24;
  return `${days} 天${rest ? ` ${rest} 小时` : ""}`;
}

function bindingLifecycle(binding) {
  const data = binding || {};
  const previous = data.previous && typeof data.previous === "object" ? data.previous : null;
  const previousBound =
    (previous && (previous.bound_at || previous.bound)) ||
    data.previous_bound_at ||
    data.previous_bound ||
    "";
  const previousRestored =
    (previous && (previous.restored_at || previous.restored)) ||
    data.previous_restored_at ||
    data.previous_restored ||
    "";
  const previousFailed =
    (previous && (previous.failed_at || previous.failed || previous.end)) ||
    data.previous_failed_at ||
    data.previous_failed ||
    "";
  const previousChannelId =
    (previous && (previous.channel_chat_id || previous.chat)) ||
    data.previous_channel_chat_id ||
    data.previous_chat ||
    "";
  const previousTitle =
    (previous && previous.channel_title) || data.previous_channel_title || "";
  const previousStartAlias = data.previous_start || "";
  const previousEndAlias = data.previous_end || "";
  const previousExists = !!(
    previous ||
    previousChannelId ||
    previousBound ||
    previousRestored ||
    previousFailed ||
    previousStartAlias ||
    previousEndAlias
  );
  return {
    bound: data.bound_at || data.bound || "",
    restored: data.restored_at || data.restored || "",
    failed: data.failed_at || data.failed || "",
    previousExists,
    previousBound,
    previousRestored,
    previousFailed,
    previousStart:
      previousRestored || previousBound || previousStartAlias || "",
    previousEnd: previousFailed || previousEndAlias || "",
    previousChannelId,
    previousTitle,
    previousUrl: previousExists ? previousBindingChannelUrl(data) : "",
  };
}

function renderLifeOverview(binding) {
  if (!binding) {
    return `<span class="muted">—</span>`;
  }
  const lc = bindingLifecycle(binding);
  const start = lc.restored || lc.bound;
  const stateText = lc.failed ? "已失效" : start ? "已运行" : "";
  const age = start
    ? durationLabel(start, lc.failed || null, { ongoing: !lc.failed })
    : "暂无记录";
  const from = lc.restored
    ? `恢复 ${formatLifecycleTime(lc.restored)}`
    : lc.bound
      ? `绑定 ${formatLifecycleTime(lc.bound)}`
      : "暂无恢复记录";
  const details = lc.failed
    ? `失效 ${formatLifecycleTime(lc.failed)}`
    : lc.previousExists && lc.previousEnd
      ? `上一频道失效 ${formatLifecycleTime(lc.previousEnd)}`
      : "暂无失效记录";
  const ageClass = lc.failed ? "age4 lost4" : "age4";
  const ageText = lc.failed
    ? `${stateText} · 存活 ${age}`.trim()
    : [stateText, age].filter(Boolean).join(" ");
  return `<span class="${ageClass}">${esc(ageText)}</span><small>${esc(
    from
  )}</small><small>${esc(details)}</small>`;
}

function renderLifecycleTiming(binding) {
  const lc = bindingLifecycle(binding);
  const start = lc.restored || lc.bound;
  const firstLabel = lc.restored ? "上次恢复" : lc.bound ? "首次绑定" : "上次恢复";
  const secondLabel = lc.failed ? "失效前存活" : "当前已运行";
  const thirdLabel = lc.failed ? "本频道失效" : "上一频道失效";
  const fourthLabel = lc.failed ? "当前状态" : "上一频道存活";
  const fourthValue = lc.failed
    ? "已失效"
    : lc.previousExists
      ? durationLabel(lc.previousStart, lc.previousEnd, { ongoing: false })
      : "暂无记录";
  const previousParts = [];
  if (lc.previousTitle) {
    previousParts.push(esc(lc.previousTitle));
  }
  if (lc.previousUrl) {
    previousParts.push(channelLinkHtml(lc.previousUrl));
  } else if (lc.previousExists) {
    previousParts.push(esc(lc.previousChannelId || "暂无记录"));
  }
  if (lc.previousExists) {
    if (lc.previousRestored) {
      previousParts.push(
        `恢复 ${formatLifecycleTime(lc.previousRestored, true)}`
      );
    } else if (lc.previousBound) {
      previousParts.push(
        `绑定 ${formatLifecycleTime(lc.previousBound, true)}`
      );
    } else {
      previousParts.push("上次时间 暂无记录");
    }
    if (lc.previousEnd) {
      previousParts.push(`失效 ${formatLifecycleTime(lc.previousEnd, true)}`);
    } else {
      previousParts.push("失效 暂无记录");
    }
  }
  const previousLine = lc.previousExists
    ? `<small class="zone4">上一频道：${previousParts.join(" · ") || "暂无记录"}</small>`
    : "";
  return `<div class="history4">
    <div><small>${esc(firstLabel)}</small><strong>${esc(
      formatLifecycleTime(start, true)
    )}</strong></div>
    <div><small>${esc(secondLabel)}</small><strong>${esc(
      durationLabel(start, lc.failed || null, { ongoing: !lc.failed })
    )}</strong></div>
    <div><small>${esc(thirdLabel)}</small><strong>${esc(
      formatLifecycleTime(
        lc.failed || (lc.previousExists ? lc.previousEnd : ""),
        true
      )
    )}</strong></div>
    <div><small>${esc(fourthLabel)}</small><strong>${esc(fourthValue)}</strong></div>
  </div><small class="zone4">时间按 UTC+8 显示，失效时间取首次检测到异常的时间。</small>${previousLine}`;
}

/* ---------- 自动设置用户名规则 ---------- */

function usernameRuleFromTopic(topic) {
  const data = topic || {};
  const enabled = !!(
    data.auto_username_enabled === true ||
    Number(data.auto_username_enabled) === 1 ||
    data.auto_username_enabled === "1"
  );
  const pattern = normalizeUsernamePattern(data.auto_username_pattern ?? DEFAULT_USERNAME_PATTERN);
  const rawRetries = data.auto_username_retries;
  let retries =
    rawRetries === null || rawRetries === undefined || rawRetries === ""
      ? DEFAULT_AUTO_USERNAME_RETRIES
      : Number(rawRetries);
  if (
    !Number.isInteger(retries) ||
    retries < 0 ||
    retries > MAX_AUTO_USERNAME_RETRIES
  ) {
    retries = DEFAULT_AUTO_USERNAME_RETRIES;
  }
  return { enabled, pattern, retries };
}

function usernameRulesEqual(left, right) {
  return (
    !!left &&
    !!right &&
    !!left.enabled === !!right.enabled &&
    String(left.pattern ?? "") === String(right.pattern ?? "") &&
    Number(left.retries) === Number(right.retries)
  );
}

function validateFinalUsername(name) {
  if (!FINAL_USERNAME_RE.test(name) || name.endsWith("_") || name.includes("__")) {
    throw new Error("用英文字母开头，仅用字母、数字和单个下划线，末尾不能是下划线");
  }
  if (name.length < 5 || name.length > 32) {
    throw new Error(`生成后为 ${name.length} 位，长度应为 5 到 32 位`);
  }
}

function normalizeUsernamePattern(value) {
  const pattern = String(value).trim();
  return pattern === LEGACY_DEMO_PATTERN ? DEFAULT_USERNAME_PATTERN : pattern;
}

function expandUsernamePattern(pattern) {
  return pattern === DEFAULT_USERNAME_PATTERN ? "{字母:3}{数字:4}" : pattern;
}

function validateUsernameRule(rule, seconds) {
  const pattern = normalizeUsernamePattern(rule?.pattern ?? "");
  const retries = Number(rule && rule.retries);
  if (!Number.isInteger(retries) || retries < 0 || retries > MAX_AUTO_USERNAME_RETRIES) {
    throw new Error(`重名重试次数需为 0 到 ${MAX_AUTO_USERNAME_RETRIES} 次`);
  }
  if (!pattern) {
    throw new Error("请填写用户名模板");
  }
  if (pattern.length > MAX_USERNAME_PATTERN_LENGTH) {
    throw new Error(`用户名模板不能超过 ${MAX_USERNAME_PATTERN_LENGTH} 个字符`);
  }
  let placeholders = 0;
  const sample = expandUsernamePattern(pattern).replace(USERNAME_PLACEHOLDER_RE, (token, kind, count) => {
    placeholders += 1;
    if (token === "{时间戳}") {
      return String(seconds);
    }
    return (kind === "字母" ? "a" : "0").repeat(Number(count || 1));
  });
  if (/[{}]/.test(sample)) {
    throw new Error("变量格式有误，可点击上方按钮插入变量");
  }
  if (placeholders === 0 && retries !== 0) {
    throw new Error("固定名称请将重名重试设为 0 次");
  }
  validateFinalUsername(sample);
  return { placeholders };
}

function randomUsernameCandidate(rule, seconds) {
  const pattern = normalizeUsernamePattern(rule?.pattern ?? "");
  return expandUsernamePattern(pattern).replace(USERNAME_PLACEHOLDER_RE, (token, kind, count) => {
    if (token === "{时间戳}") {
      return String(seconds);
    }
    const chars = kind === "字母" ? "abcdefghijklmnopqrstuvwxyz" : "0123456789";
    const length = Number(count || 1);
    let output = "";
    for (let index = 0; index < length; index += 1) {
      output += chars[Math.floor(Math.random() * chars.length)];
    }
    return output;
  });
}

function previewUsernameRule(rule, seconds, avoid = "") {
  try {
    validateUsernameRule(rule, seconds);
    let candidate = "";
    for (let draw = 0; draw < 40; draw += 1) {
      candidate = randomUsernameCandidate(rule, seconds);
      if (candidate !== avoid) {
        break;
      }
    }
    validateFinalUsername(candidate);
    return { candidate, error: "" };
  } catch (error) {
    return { candidate: "", error: errorMessage(error) };
  }
}

function usernameResultSuffix(result) {
  if (!result || !result.attempted) {
    return "";
  }
  const localFailed = result.ok === true && result.local_saved === false;
  if (result.ok) {
    if (result.changed && result.username) {
      if (localFailed) {
        return `，Telegram 已确认频道用户名更新为 @${result.username}（新链接），但本地记录同步失败：${
          result.storage_error || result.message || "未知原因"
        }；后续只需补写本地数据库，不会再次改名`;
      }
      return `，频道用户名已更新为 @${result.username}，已更新频道链接`;
    }
    if (localFailed) {
      return `，Telegram 已确认频道用户名为 ${
        result.username ? `@${result.username}` : "目标值"
      }，但本地记录同步失败：${
        result.storage_error || result.message || "未知原因"
      }；后续只需补写本地数据库，不会再次改名`;
    }
    return "";
  }
  if (result.reason_code === "stopped") {
    return `；${result.message || "任务已停止，未继续修改频道用户名"}`;
  }
  return `；自动设置用户名失败：${
    result.message || "未知原因"
  }（已保留原链接，备份不受影响）`;
}

function patchBindingUsernameDisplay(response) {
  const saved = response?.binding;
  const result = response?.username_result;
  if (!saved || !result?.ok || !result.username || result.local_saved !== false) {
    return;
  }
  const binding = getBinding(saved.source_group_id, saved.topic_id);
  if (!binding || binding.channel_chat_id !== saved.channel_chat_id ||
      binding.binding_revision !== saved.binding_revision) {
    return;
  }
  const username = String(result.username).replace(/^@/, "");
  binding.channel_username = username;
  binding.channel_url = `https://t.me/${username}`;
  render();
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
    body = channelAutomation.page();
  } else if (state.page === 2) {
    body = renderRecoveryPage();
  } else {
    body = renderSettingsPage();
  }
  pageEl.innerHTML = body + renderFooter();
  if (state.page === 3) {
    updatePerformanceView();
    updateNotifyView();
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

function pageHeader(note, actionHtml = "", title = PAGES[state.page]) {
  return `
    <div class="between head">
      <div>
        <h1>${esc(title)}</h1>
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
  const avatarFilter = TOPIC_AVATAR_FILTERS.includes(state.avatarFilter)
    ? state.avatarFilter
    : "all";
  const avatarOptions = [
    ["all", "全部头像"],
    ["yes", "已配置头像"],
    ["no", "未配置头像"],
  ]
    .map(
      ([value, label]) =>
        `<option value="${value}" ${avatarFilter === value ? "selected" : ""}>${esc(label)}</option>`
    )
    .join("");
  return (
    pageHeader(
      `${groups.length} 个任务组　${boundCount} 个频道绑定`,
      `<button type="button" class="primary" data-action="wizard-open">${icon("plus")}新建任务组</button>`
    ) +
    `<div class="quick">
      <div class="filter4">
        <div class="filters" role="group" aria-label="任务组筛选">${filters}</div>
        <select id="avatarFilterSelect" data-change="topic-avatar-filter" aria-label="筛选话题头像">${avatarOptions}</select>
      </div>
      <label class="search">${icon("search")}<input id="searchInput" data-input="search" aria-label="搜索任务组或话题" placeholder="搜索任务组或话题" value="${esc(state.query)}" autocomplete="off"></label>
    </div>
    <div id="groups">${renderGroupCards()}</div>`
  );
}

function topicMatchesQuery(topic, binding, query) {
  if (!query) {
    return true;
  }
  const haystack = `${topic.title || ""} ${bindingLabel(binding)} ${
    binding && binding.channel_chat_id ? binding.channel_chat_id : ""
  } ${binding && binding.channel_username ? `@${binding.channel_username}` : ""} ${
    bindingChannelUrl(binding)
  }`.toLowerCase();
  return haystack.includes(query);
}

function renderGroupCards() {
  const groups = state.sourceGroups || [];
  const query = state.query.trim().toLowerCase();
  const avatarFilter = TOPIC_AVATAR_FILTERS.includes(state.avatarFilter)
    ? state.avatarFilter
    : "all";
  const filteringAvatar = avatarFilter !== "all";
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
      const avatarMatches =
        !filteringAvatar ||
        (avatarFilter === "yes") === topicAvatarConfigured(topic);
      if (!avatarMatches) {
        return false;
      }
      if (!query || groupMatches) {
        return true;
      }
      return topicMatchesQuery(topic, getBinding(group.id, topic.topic_id), query);
    });
    if (filteringAvatar && visibleTopics.length === 0) {
      return;
    }
    if (query && !groupMatches && visibleTopics.length === 0) {
      return;
    }
    const expanded = query || filteringAvatar
      ? true
      : Number(state.openedGroupId) === Number(group.id);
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
        <div class="mapping labels"><span>源话题</span><i></i><span>目标频道</span><span>存活时间</span><span>启用</span><i></i></div>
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
  const groupUrl = channelUrlFor(group.chat_id, group.username);
  const sourceLink = groupUrl && Number(topic.topic_id) > 0
    ? channelLinkHtml(`${groupUrl}/${topic.topic_id}`)
    : "";
  const enabled = Number(topic.enabled) === 1;
  const title = String(topic.title || `话题 ${topic.topic_id}`);
  const avatarConfigured = topicAvatarConfigured(topic);
  const target = binding
    ? `<button type="button" class="chan4" data-action="topic-open" data-group-id="${esc(group.id)}" data-topic-id="${esc(topic.topic_id)}">${esc(bindingLabel(binding))}</button>${channelLinkHtml(bindingChannelUrl(binding))}`
    : `<button type="button" class="chan4 link" data-action="topic-open" data-group-id="${esc(group.id)}" data-topic-id="${esc(topic.topic_id)}">${icon("plus")}绑定频道</button>`;
  const dest = `
    <div class="dest4">
      <button type="button" class="picbtn4" data-action="topic-open" data-section="avatar" data-group-id="${esc(group.id)}" data-topic-id="${esc(topic.topic_id)}" aria-label="${avatarConfigured ? "查看头像" : "设置头像"} · ${esc(title)}">${topicAvatarPicture(topic)}</button>
      <div>${target}${avatarConfigured ? "" : `<small class="nop4">未配置头像</small>`}</div>
    </div>
  `;
  return `
    <div class="mapping entry4">
      <div class="source-topic">
        <button type="button" class="name" data-action="topic-open" data-group-id="${esc(group.id)}" data-topic-id="${esc(topic.topic_id)}">
          <b class="hash">#</b><span>${esc(title)}</span>
        </button>
        ${sourceLink}
      </div>
      <span class="arrow">${icon("arrow")}</span>
      ${dest}
      <button type="button" class="life4" data-action="topic-open" data-group-id="${esc(group.id)}" data-topic-id="${esc(topic.topic_id)}" title="查看频道时间 · ${esc(title)}">${renderLifeOverview(binding)}</button>
      <button type="button" class="switch${enabled ? " active" : ""}" role="switch" aria-checked="${enabled}" aria-label="启用 ${esc(title)}" data-action="toggle-topic" data-group-id="${esc(group.id)}" data-topic-id="${esc(topic.topic_id)}"></button>
      <button type="button" class="icon" data-action="topic-open" data-group-id="${esc(group.id)}" data-topic-id="${esc(topic.topic_id)}" aria-label="管理 ${esc(title)}">${icon("right")}</button>
    </div>
  `;
}

/* ---------- 备用频道页 ---------- */

function renderStandbyPage() {
  const list = state.standby || [];
  const ready = list.filter(item => item.is_standby === 1);
  const pending = list.filter(item => item.is_standby !== 1);
  const rows = channels => channels
    .map((item, index) => {
      const title = String(item.title || `频道 ${item.chat_id}`);
      const username = item.username ? ` · @${item.username}` : "";
      const issue = item.standby_issue;
      const status = item.is_standby ? "权限通过" : issue ? "待核对" : "待检查";
      return `
        <div class="row auto-row">
          <span class="avatar sky">${icon("plane")}</span>
          <div class="grow">
            <strong>${esc(title)}</strong>
            <small>${item.is_standby ? `取用顺序 ${index + 1}` : `频道 ID ${esc(item.chat_id)}`}${esc(username)}</small>
            ${item.receiver_id ? `<small>${esc(channelAutomation.channelLabel(item))} · ${esc(item.chat_id)}</small>` : ""}
            ${issue ? `<small>${esc(issue)}</small>` : ""}
          </div>
          <span class="${item.is_standby ? "status" : "tag"}">${status}</span>
          <div class="actions">
            ${channelAutomation.standbyActions(item)}
            <button type="button" class="icon" data-action="standby-remove" data-chat-id="${esc(item.chat_id)}" aria-label="移除 ${esc(title)}">${icon("trash")}</button>
          </div>
        </div>
      `;
    })
    .join("");
  return (
    pageHeader(
      `可用备用频道 ${ready.length} 个，按顺序取用`,
      `<button type="button" class="primary" data-action="standby-add">${icon("plus")}添加频道</button>`,
      "备用频道"
    ) +
    channelAutomation.pendingHandovers() +
    `<div class="box">${rows(ready) || `<div class="empty">暂无可用频道，请确认发布号和 Bot 均已加入并具备发布消息权限。</div>`}</div>
    ${pending.length ? `<div class="box"><strong>等待权限核对 · ${pending.length}</strong>
      <small>补齐权限后会自动复查，也可以点击「检查可用性」。</small>${rows(pending)}</div>` : ""}
    <div class="between">
      <button type="button" class="link" data-action="standby-check">${icon("refresh")}检查可用性</button>
      <button type="button" class="muted" data-action="standby-organize">批量整理</button>
    </div>` + channelAutomation.boundChannels()
  );
}

/* ---------- 恢复队列页 ---------- */

function renderRecoveryPage() {
  const jobs = state.queue || [];
  const banned = state.banned || [];
  const permissions = banned.filter(item => item.permission_issue).length;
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
              <span class="tag">${item.permission_issue ? "权限待核对" : "频道失效"}</span>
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
          <span class="grow"><strong>封禁记录</strong><span class="muted">${banned.length ? `${banned.length - permissions} 个失效频道` : "暂无失效频道"}${permissions ? ` · ${permissions} 条权限待核对` : ""}</span></span>
          ${icon("right", "fold")}
        </summary>
        <div class="body"><button type="button" class="link" data-action="automation" data-command="tab" data-value="cleanup">检查接收号名下的失效频道</button>${bannedRows}${bannedClear}</div>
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
  if (auth.statusError || auth.user_error || auth.bot_error) return "Telegram 连接异常";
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
  if (auth.statusError) {
    return `<p class="error">${esc(auth.statusError)}</p>
      <div class="between">
        <button type="button" class="link" data-action="refresh-telegram">重新读取状态</button>
        <button type="button" class="link" data-action="open-login">选择登录方式</button>
      </div>`;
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
    <div class="between">
      <button type="button" class="link" data-action="open-login">${userOk ? "重新登录" : "选择登录方式"}</button>
      <button type="button" class="link" data-action="automation" data-command="tab" data-value="accounts">管理多个账号</button>
    </div>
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

function notifyFromApi(data) {
  const chatId = String((data && data.chat_id) || "").trim();
  const threadId = String((data && data.message_thread_id) || "").trim();
  return {
    chatId,
    topicEnabled: !!(data && data.topic_enabled) && !!chatId,
    threadId: chatId ? threadId : "",
    enabled: !!(data && data.enabled) && !!chatId,
    source: String((data && data.source) || "none"),
  };
}

function cloneNotifyDraft(saved) {
  return {
    chatId: saved ? saved.chatId : "",
    topicEnabled: saved ? !!saved.topicEnabled : false,
    threadId: saved ? saved.threadId : "",
  };
}

function notifyDraftDirty(draft, saved) {
  if (!draft || !saved) {
    return false;
  }
  const chat = String(draft.chatId ?? "").trim();
  if (chat !== saved.chatId) {
    return true;
  }
  if (!!draft.topicEnabled !== !!saved.topicEnabled) {
    return true;
  }
  if (chat && draft.topicEnabled && String(draft.threadId ?? "").trim() !== saved.threadId) {
    return true;
  }
  return false;
}

function notifyDirty() {
  return notifyDraftDirty(state.notify.draft, state.notify.saved);
}

function applyNotifyFromApi(data, force = false) {
  const notify = state.notify;
  if (data.examples) {
    notify.examples = data.examples;
    if (!notify.examples[notify.template]) {
      notify.template = Object.keys(notify.examples)[0];
    }
  }
  const incoming = notifyFromApi(data);
  const previousSaved = state.notify.saved;
  const previousDraft = state.notify.draft;
  state.notify.saved = incoming;
  if (force || !previousSaved || !previousDraft) {
    state.notify.draft = cloneNotifyDraft(incoming);
    return;
  }
  if (!notifyDraftDirty(previousDraft, previousSaved)) {
    if (notifyDraftDirty(previousDraft, incoming)) {
      notify.feedback = "";
      notify.error = "";
    }
    state.notify.draft = cloneNotifyDraft(incoming);
  }
}

function validateNotifyChatId(raw) {
  const text = String(raw ?? "").trim();
  if (!text) {
    return { ok: true, value: "", message: "" };
  }
  if (!/^-?[1-9]\d*$/.test(text)) {
    return {
      ok: false,
      value: "",
      message: "请填写有效的数字 ID，保留开头的负号；留空可关闭通知。",
    };
  }
  if (Math.abs(Number(text)) > NOTIFY_MAX_CHAT_ABS) {
    return {
      ok: false,
      value: "",
      message: "群或频道 ID 超出有效范围，请检查是否填写正确。",
    };
  }
  return { ok: true, value: text, message: "" };
}

function validateNotifyThreadId(raw) {
  const text = String(raw ?? "").trim();
  if (!/^[1-9]\d*$/.test(text)) {
    return { ok: false, value: "", message: "请填写有效的正整数话题 ID。" };
  }
  if (Number(text) > NOTIFY_MAX_THREAD_ID) {
    return {
      ok: false,
      value: "",
      message: "接收话题 ID 不能超过 2147483647。",
    };
  }
  return { ok: true, value: text, message: "" };
}

function notifyValidation(draft) {
  const chat = validateNotifyChatId(draft ? draft.chatId : "");
  const topicEnabled = !!(draft && draft.topicEnabled);
  const thread = topicEnabled
    ? validateNotifyThreadId(draft ? draft.threadId : "")
    : { ok: true, value: "", message: "" };
  const disabled = chat.ok && !chat.value;
  const ok = chat.ok && (disabled || !topicEnabled || thread.ok);
  return { ok, disabled, chat, topicEnabled, thread };
}

function notifyTargetText(validation) {
  if (!validation.ok) {
    return "等待填写接收位置";
  }
  if (validation.disabled) {
    return "通知已关闭 · 不会发送消息";
  }
  const chat = validation.chat.value;
  if (validation.topicEnabled) {
    return `${chat}  /  话题 #${validation.thread.value}`;
  }
  return `${chat}  /  普通会话`;
}

function notifySavedLabel() {
  const saved = state.notify.saved;
  if (!saved) {
    return state.notify.error ? "读取失败" : "加载中...";
  }
  if (!saved.enabled || !saved.chatId) {
    return saved.source === "none" ? "未配置 · 已关闭" : "已关闭";
  }
  const route = saved.topicEnabled
    ? `文章模式 · 话题 #${saved.threadId}`
    : "文章模式 · 普通会话";
  return saved.source === "env" ? `来自 NOTIFY_CHAT_ID · ${route}` : `已开启 · ${route}`;
}

function notifyStateText() {
  const notify = state.notify;
  if (!notify.saved || !notify.draft) {
    return "正在读取通知设置...";
  }
  if (notify.saving) {
    return "保存中...";
  }
  if (notifyDirty()) {
    return "有待保存的更改";
  }
  const saved = notify.saved;
  if (!saved.enabled || !saved.chatId) {
    return saved.source === "none" ? "尚未配置 · 通知保持关闭" : "已保存 · 通知已关闭";
  }
  if (saved.source === "env") {
    return "当前来自环境变量 NOTIFY_CHAT_ID · 保存后以面板设置为准";
  }
  return "已保存 · 即时生效";
}

function renderNotifyPreviewHtml() {
  const example = state.notify.examples[state.notify.template];
  if (!example) return "通知模板加载失败，请刷新页面。";
  const links = example.links
    .map(
      ([label, url]) =>
        `<button type="button" data-action="notify-example-link" data-label="${esc(label)}" data-url="${esc(url)}" title="${esc(url)}">${esc(label)}${icon("out")}</button>`
    )
    .join("");
  const rows = example.rows
    .map(([key, value]) => `<dt>${esc(key)}</dt><dd>${esc(value)}</dd>`)
    .join("");
  return `<h3>【测试通知】${esc(example.event)} · ${esc(example.topic)}</h3><p>${esc(example.summary)}</p><div class="notify-links">${links}</div><details><summary>${icon("book")}<span class="when-shut">展开详情</span><span class="when-open">收起详情</span>${icon("right", "fold")}</summary><dl>${rows}</dl></details>`;
}

function renderNotifyPanelBody() {
  const notify = state.notify;
  if (!notify.saved || !notify.draft) {
    if (notify.error) {
      return `<p class="error" role="alert">读取通知设置失败，${esc(notify.error)}</p><button type="button" class="outline sm" data-action="notify-reload">重新读取</button>`;
    }
    return `<section class="notify-grid"><div class="notify-form"><p class="empty">正在读取通知设置...</p></div></section>`;
  }
  const draft = notify.draft;
  const validation = notifyValidation(draft);
  const threadErrorText =
    validation.topicEnabled && !validation.disabled && !validation.thread.ok
      ? validation.thread.message
      : "";
  const options = Object.entries(notify.examples).map(
    ([key, item]) =>
      `<option value="${esc(key)}" ${key === notify.template ? "selected" : ""}>${esc(item.event)}</option>`
  ).join("");
  return `
    <section class="notify-grid" id="notifyPanel">
      <div class="notify-form">
        <label for="noticeChat">接收通知的群或频道 ID</label>
        <input id="noticeChat" data-input="notify-chat" value="${esc(draft.chatId)}" autocomplete="off" inputmode="text" placeholder="例如 -1001234567890" aria-describedby="noticeChatHint noticeChatError" aria-invalid="${validation.chat.ok ? "false" : "true"}" />
        <p class="error" id="noticeChatError" role="alert">${esc(validation.chat.message)}</p>
        <small id="noticeChatHint">群或频道 ID 请保留负号。留空保存可关闭通知。</small>
        <button type="button" id="topicMode" role="switch" aria-checked="${draft.topicEnabled ? "true" : "false"}" aria-controls="threadFields" class="topic-mode" data-action="notify-topic-toggle">话题模式<span aria-hidden="true" class="switch${draft.topicEnabled ? " active" : ""}"></span></button>
        <div id="threadFields" ${draft.topicEnabled ? "" : "hidden"}>
          <label for="noticeThread">接收话题 ID</label>
          <input id="noticeThread" data-input="notify-thread" inputmode="numeric" placeholder="例如 128" autocomplete="off" value="${esc(draft.threadId)}" aria-describedby="noticeThreadError threadHint" aria-invalid="${threadErrorText ? "true" : "false"}" />
          <p class="error" id="noticeThreadError" role="alert">${esc(threadErrorText)}</p>
          <small id="threadHint">填写通知群里的话题 ID。话题不可用时，发送失败原因会记入日志。</small>
        </div>
        <div class="notify-actions">
          <button type="button" id="noticeTest" class="outline sm" data-action="notify-test">${icon("plane")}<span>发送测试消息</span></button>
          <button type="button" id="noticeSave" class="primary sm" data-action="notify-save" ${notify.saving || !notifyDirty() ? "disabled" : ""}>${notify.saving ? "保存中..." : "保存设置"}</button>
        </div>
        <p class="error${notify.error ? "" : " is-hidden"}" id="noticeSaveError" role="alert">${esc(notify.error)}</p>
        <small id="noticeState" role="status">${esc(notifyStateText())}</small>
        <small class="notify-demo-note">测试消息会发送到当前填写的 Telegram 会话，正式通知目标以保存的设置为准。</small>
      </div>
      <div class="notify-sample">
        <div class="between"><strong>文章预览</strong><select id="noticeKind" data-change="notify-example" aria-label="通知示例">${options}</select></div>
        <p class="notify-destination" id="noticeTarget">${esc(notifyTargetText(validation))}</p>
        <article class="notify-story" id="noticeStory">${renderNotifyPreviewHtml()}</article>
        <p id="noticeFeedback" class="notify-feedback" role="status">${esc(notify.feedback)}</p>
      </div>
    </section>
  `;
}

function updateNotifyView() {
  const root = document.getElementById("notifyPanel");
  const notify = state.notify;
  if (!root || !notify.saved || !notify.draft) {
    return;
  }
  const busy = notify.saving || notify.sending;
  const draft = notify.draft;
  const validation = notifyValidation(draft);
  const threadErrorText =
    validation.topicEnabled && !validation.disabled && !validation.thread.ok
      ? validation.thread.message
      : "";
  const summaryLabel = document.querySelector("[data-notify-saved-label]");
  if (summaryLabel) {
    summaryLabel.textContent = notifySavedLabel();
  }
  const chatInput = root.querySelector("#noticeChat");
  if (chatInput) {
    chatInput.disabled = busy;
    chatInput.setAttribute("aria-invalid", validation.chat.ok ? "false" : "true");
  }
  const threadInput = root.querySelector("#noticeThread");
  if (threadInput) {
    threadInput.disabled = busy;
    threadInput.setAttribute("aria-invalid", threadErrorText ? "true" : "false");
  }
  const chatError = root.querySelector("#noticeChatError");
  if (chatError) {
    chatError.textContent = validation.chat.message || "";
  }
  const threadError = root.querySelector("#noticeThreadError");
  if (threadError) {
    threadError.textContent = threadErrorText;
  }
  const threadFields = root.querySelector("#threadFields");
  if (threadFields) {
    threadFields.hidden = !draft.topicEnabled;
  }
  const topicMode = root.querySelector("#topicMode");
  if (topicMode) {
    topicMode.disabled = busy;
    topicMode.setAttribute("aria-checked", draft.topicEnabled ? "true" : "false");
    const sw = topicMode.querySelector(".switch");
    if (sw) {
      sw.classList.toggle("active", draft.topicEnabled);
    }
  }
  const stateEl = root.querySelector("#noticeState");
  if (stateEl) {
    stateEl.textContent = notifyStateText();
  }
  const saveError = root.querySelector("#noticeSaveError");
  if (saveError) {
    saveError.textContent = notify.error || "";
    saveError.classList.toggle("is-hidden", !notify.error);
  }
  const testBtn = root.querySelector("#noticeTest");
  testBtn.disabled = busy || !notify.template || !validation.ok || validation.disabled;
  testBtn.querySelector("span").textContent = notify.sending ? "发送中..." : "发送测试消息";
  root.querySelector("#noticeKind").disabled = busy;
  const saveBtn = root.querySelector("#noticeSave");
  if (saveBtn) {
    saveBtn.disabled = busy || !notifyDirty();
    saveBtn.textContent = notify.saving ? "保存中..." : "保存设置";
  }
  const target = root.querySelector("#noticeTarget");
  if (target) {
    target.textContent = notifyTargetText(validation);
  }
  const feedback = root.querySelector("#noticeFeedback");
  if (feedback) {
    feedback.textContent = notify.feedback || "";
  }
}

function updateNotifyStory() {
  const root = document.getElementById("notifyPanel");
  if (!root) {
    return;
  }
  const story = root.querySelector("#noticeStory");
  if (story) {
    story.innerHTML = renderNotifyPreviewHtml();
  }
  updateNotifyView();
}

function toggleNotifyTopic() {
  const notify = state.notify;
  if (!notify.draft || notify.saving || notify.sending) {
    return;
  }
  notify.draft.topicEnabled = !notify.draft.topicEnabled;
  notify.feedback = "";
  notify.error = "";
  updateNotifyView();
  if (notify.draft.topicEnabled) {
    const input = document.getElementById("noticeThread");
    if (input) {
      input.focus();
    }
  }
}

function notifyTargetPayload(validation) {
  const topicEnabled = !validation.disabled && validation.topicEnabled;
  return {
    chat_id: validation.chat.value,
    topic_enabled: topicEnabled,
    message_thread_id: topicEnabled ? validation.thread.value : "",
  };
}

async function sendNotifyTest() {
  const notify = state.notify;
  if (!notify.draft || notify.saving || notify.sending) return;
  const validation = notifyValidation(notify.draft);
  const example = notify.examples[notify.template];
  if (!example || !validation.ok || validation.disabled) return;

  notify.sending = true;
  notify.error = "";
  notify.feedback = "";
  updateNotifyView();
  try {
    const result = await api("/api/settings/telegram-notify/test", {
      method: "POST",
      body: JSON.stringify({ ...notifyTargetPayload(validation), template: notify.template }),
    });
    if (!result.ok) throw new Error("未收到发送确认，请检查目标会话。");
    notify.feedback = `「${example.event}」测试消息已发送至 ${notifyTargetText(validation)}`;
    toast(notify.feedback, "success");
  } catch (error) {
    notify.error = errorMessage(error);
  } finally {
    notify.sending = false;
    updateNotifyView();
  }
}

async function saveNotifySettings() {
  const notify = state.notify;
  if (!notify.draft || !notify.saved || notify.saving || notify.sending) {
    return;
  }
  const validation = notifyValidation(notify.draft);
  if (!validation.ok) {
    const root = document.getElementById("notifyPanel");
    const invalid = root && root.querySelector('.notify-form [aria-invalid="true"]');
    if (invalid) {
      invalid.focus();
    }
    return;
  }
  if (!notifyDirty()) {
    toast("当前设置已保存", "info");
    return;
  }
  const payload = notifyTargetPayload(validation);
  notify.saving = true;
  notify.error = "";
  notify.feedback = "";
  updateNotifyView();
  try {
    const result = await api("/api/settings/telegram-notify", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
    notify.saving = false;
    applyNotifyFromApi(result, true);
    notify.feedback = "";
    notify.error = "";
    updateNotifyView();
    const chatInput = document.getElementById("noticeChat");
    const threadInput = document.getElementById("noticeThread");
    if (chatInput) chatInput.value = notify.draft.chatId;
    if (threadInput) threadInput.value = notify.draft.threadId;
    const saved = notify.saved || {};
    const label =
      !saved.enabled || !saved.chatId
        ? "通知已关闭"
        : saved.topicEnabled
          ? `话题 #${saved.threadId}`
          : "普通会话";
    toast(`已保存 Telegram 通知设置 · ${label}`, "success");
  } catch (error) {
    notify.saving = false;
    notify.error = errorMessage(error);
    updateNotifyView();
    showError(error, "保存 Telegram 通知设置失败");
  }
}

function renderSettingsPage() {
  const admins = (state.adminData && state.adminData.admins) || [];
  const version = normalizeVersionText((state.updateStatus && state.updateStatus.current_version) || "") || "-";
  const rows = [
    {
      iconKey: "bell",
      title: "Telegram 通知",
      subtitle: `<span class="muted" data-notify-saved-label>${esc(notifySavedLabel())}</span>`,
      body: renderNotifyPanelBody(),
    },
    {
      iconKey: "user",
      title: "Telegram 账号",
      subtitle: `<span class="muted" data-auth-summary>${esc(authSummaryText())}</span>`,
      body: `<div id="telegramAccount">${renderAuthSettingsBody()}</div>`,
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
    {
      iconKey: "folder",
      title: "文件夹同步服务",
      subtitle: `<span class="muted">${state.folderConnection?.mode === "builtin" ? "内置 · 当前账号" : "远程 · 多账号"}</span>`,
      body: folderServiceFields(state.folderConnection),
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
    ["user", "Telegram 登录状态", 1],
    ["users", "Bot 管理员", 2],
    ["setting", "性能设置", 3],
    ["up", "版本更新", 4],
  ]
    .map(
      ([iconKey, label, section]) =>
        `<button type="button" class="option" data-action="profile-go" data-section="${section}">${icon(iconKey)}${esc(label)}${icon("right", "fold")}</button>`
    )
    .join("");
  const body = `${options}<div class="under" style="margin-top:8px;padding-top:10px"><button type="button" class="option red" data-action="logout">${icon("close")}退出登录</button></div>`;
  setModal({ title: "管理账号", body });
}

function clearLogin() {
  const login = state.login;
  if (!login) return;
  clearTimeout(login.pollTimer);
  // 创建请求返回后才有流程编号，关闭时让迟到的响应负责释放自己的流程。
  if (login.flowId) login.request?.abort();
  state.login = null;
  if (!login.completed) cancelLoginFlow(login.flowId, login.accountId);
}

function loginPath(path, accountId) {
  return `/api/auth/${path}${accountId > 1 ? `?account_id=${accountId}` : ""}`;
}

function cancelLoginFlow(flowId, accountId) {
  if (!flowId) return;
  fetch(loginPath("login/cancel", accountId), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "same-origin",
    body: JSON.stringify({ flow_id: flowId }),
    keepalive: true,
  }).catch(() => {});
}

function openLoginDialog(step = "choose", accountId = state.login?.accountId || 1, accountName = state.login?.accountName || "") {
  clearLogin();
  state.login = { step, accountId, accountName, phone: "", qrSessionId: null, qrImage: "" };
  renderLoginDialog();
}

function renderLoginDialog() {
  const login = state.login;
  const back = `<button type="button" class="outline" data-action="login-back">切换方式</button>`;
  if (login.step === "choose") {
    const body = `
      <p class="muted">选择登录方式</p>
      <button type="button" class="option" data-action="login-phone">${icon("user")}手机号登录${icon("right", "fold")}</button>
      <button type="button" class="option" data-action="login-qr">${icon("box")}扫码登录${icon("right", "fold")}</button>`;
    const footer = `<button type="button" class="outline" data-action="modal-close">取消</button>`;
    setModal({ login, title: "登录 Telegram", body, footer });
    return;
  }
  // 账号与二步验证分开渲染，避免密码管理器将面板账号配对填入。
  const manual = 'readonly data-tg-manual data-1p-ignore data-lpignore="true" data-bwignore="true" spellcheck="false" autocapitalize="off"';
  if (login.step === "phone") {
    const body = `<label class="field">手机号<input id="tgNumber" type="tel" inputmode="tel" autocomplete="off" ${manual} placeholder="含国家区号，例如 +8613800000000" /></label>`;
    const footer = `${back}<button type="button" class="primary" data-action="login-send-code">发送验证码</button>`;
    setModal({ login, title: "手机号登录", body, footer });
    return;
  }
  if (login.step === "code") {
    const body = `
      <p class="muted">验证码已发送至尾号 ${esc(login.phone.slice(-4))} 的账号，请查看 Telegram 消息。</p>
      <label class="field">验证码<input id="tgCode" inputmode="numeric" autocomplete="one-time-code" placeholder="请输入验证码" /></label>
      <button type="button" class="link" data-action="login-phone">修改号码或重新发送</button>`;
    const footer = `${back}<button type="button" class="primary" data-action="login-submit">验证并登录</button>`;
    setModal({ login, title: "手机号登录", body, footer });
    return;
  }
  if (login.step === "two-factor") {
    const body = `<label class="field">Telegram 二步验证密码<input id="tgSecondFactor" type="password" autocomplete="new-password" ${manual} placeholder="请输入二步验证密码" /></label>`;
    const footer = `${back}<button type="button" class="primary" data-action="login-submit">确认登录</button>`;
    setModal({ login, title: "二步验证", body, footer });
    return;
  }
  const check = login.qrSessionId ? '<button type="button" class="link" data-action="login-qr-poll">检查扫码状态</button>' : "";
  const body = login.qrImage ? `
    <div class="qr-wrap"><img src="${esc(login.qrImage)}" alt="Telegram 登录二维码" /></div>
    <p class="note">请在 Telegram 的「设置 → 设备」中扫码确认，页面会自动检查状态。 ${check}</p>`
    : `<p class="note" style="margin-top:0">${esc(login.qrStatus)} ${check}</p>`;
  const footer = `${back}<button type="button" class="primary" data-action="login-qr-create" ${login.generating ? "disabled" : ""}>${login.generating ? "生成中…" : "重新生成二维码"}</button>`;
  setModal({ login, title: "扫码登录", body, footer });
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
    <button type="button" class="option" data-action="folder-group" data-group-id="${esc(group.id)}">${icon("folder")}文件夹同步${icon("right", "fold")}</button>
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

function ensureUsernameRuleState(target) {
  if (!target) {
    return null;
  }
  if (typeof target.ruleEnabled !== "boolean") {
    target.ruleEnabled = false;
  }
  if (typeof target.rulePattern !== "string") {
    target.rulePattern = DEFAULT_USERNAME_PATTERN;
  }
  const rawRetries = target.ruleRetries;
  let retries =
    rawRetries === null || rawRetries === undefined || rawRetries === ""
      ? DEFAULT_AUTO_USERNAME_RETRIES
      : Number(rawRetries);
  if (
    !Number.isInteger(retries) ||
    retries < 0 ||
    retries > MAX_AUTO_USERNAME_RETRIES
  ) {
    retries = DEFAULT_AUTO_USERNAME_RETRIES;
  }
  target.ruleRetries = retries;
  if (
    !Number.isInteger(target.previewNonce) ||
    target.previewNonce < 0
  ) {
    target.previewNonce = 0;
  }
  if (typeof target.lastRulePreview !== "string") {
    target.lastRulePreview = "";
  }
  return target;
}

function usernameRuleScopeState(scope) {
  return ensureUsernameRuleState(scope === "wizard" ? state.wizard : state.topicModal);
}

function currentUsernameRule(scope) {
  const ruleState = usernameRuleScopeState(scope);
  if (!ruleState) {
    return {
      enabled: false,
      pattern: DEFAULT_USERNAME_PATTERN,
      retries: DEFAULT_AUTO_USERNAME_RETRIES,
    };
  }
  return {
    enabled: !!ruleState.ruleEnabled,
    pattern: String(ruleState.rulePattern ?? ""),
    retries: Number(ruleState.ruleRetries),
  };
}

function channelInputMatchesBinding(binding, channelInput) {
  if (!binding) {
    return false;
  }
  const input = String(channelInput ?? "").trim();
  if (!input) {
    return false;
  }
  const candidates = [
    binding.channel_chat_id === null || binding.channel_chat_id === undefined
      ? ""
      : String(binding.channel_chat_id),
    binding.channel_username ? `@${binding.channel_username}` : "",
    binding.channel_username ? String(binding.channel_username) : "",
    binding.channel_url ? String(binding.channel_url) : "",
    bindingChannelUrl(binding),
  ];
  return candidates.some((item) => item && item === input);
}

function updateUsernameRuleUi(scope, { reroll = false, skipPreview = false } = {}) {
  const ruleState = usernameRuleScopeState(scope);
  if (!ruleState) {
    return;
  }
  if (reroll) {
    ruleState.previewNonce = Number(ruleState.previewNonce || 0) + 1;
  }
  const enabled = !!ruleState.ruleEnabled;
  const publishNow = ruleState.standbyVisibility === "public";
  const visibility = document.getElementById(`${scope}-visibility`);
  if (visibility) {
    visibility.hidden = !ruleState.standbyVisibility;
    const select = visibility.querySelector("select");
    select.value = ruleState.standbyVisibility || "private";
    select.disabled = Boolean(ruleState.saving || ruleState.quotaFull);
  }
  const canRename = scope === "topic" && channelInputMatchesBinding(
    getBinding(ruleState.groupId, ruleState.topicId), ruleState.channelValue
  );
  const rename = document.getElementById(`${scope}-rename-now`);
  if (rename) rename.hidden = !canRename;
  const feedback = document.getElementById(`${scope}-rename-feedback`);
  if (feedback) feedback.hidden = true;
  const fields = document.getElementById(`${scope}-rule-fields`);
  const stateLabel = document.getElementById(`${scope}-rule-state`);
  if (fields) {
    fields.hidden = !enabled && !canRename && !publishNow;
  }
  if (stateLabel) {
    stateLabel.textContent = enabled ? "自动设置已开启" : publishNow ? "仅本次公开" : "自动设置已关闭";
  }
  const previewEl = document.getElementById(`${scope}-candidate`);
  if (!previewEl) {
    return;
  }
  if (!enabled && !canRename && !publishNow) {
    previewEl.textContent = "";
    previewEl.className = "";
    return;
  }
  if (skipPreview) {
    if (ruleState.lastRulePreview) previewEl.textContent = `@${ruleState.lastRulePreview}`;
    return;
  }
  const seconds =
    Math.floor(Date.now() / 1000) + Number(ruleState.previewNonce || 0);
  const preview = previewUsernameRule(
    currentUsernameRule(scope),
    seconds,
    ruleState.lastRulePreview
  );
  if (preview.error) {
    previewEl.textContent = preview.error;
    previewEl.className = "bad";
    ruleState.lastRulePreview = "";
    return;
  }
  previewEl.textContent = `@${preview.candidate}`;
  previewEl.className = "";
  ruleState.lastRulePreview = preview.candidate;
}

function renderUsernameRuleSection(scope, ruleState, { disabled = false, open = false } = {}) {
  const disabledAttr = disabled ? " disabled" : "";
  const rule = {
    enabled: !!ruleState.ruleEnabled,
    pattern: String(ruleState.rulePattern ?? ""),
    retries: Number(ruleState.ruleRetries),
  };
  const tokens = [
    ["字母", "+ 字母"],
    ["数字", "+ 数字"],
    ["时间戳", "+ 时间戳"],
  ]
    .map(
      ([token, label]) =>
        `<button type="button" data-action="username-rule-insert" data-scope="${scope}" data-token="${esc(token)}"${disabledAttr}>${esc(label)}</button>`
    )
    .join("");
  const retriesOptions = Array.from(
    { length: MAX_AUTO_USERNAME_RETRIES + 1 },
    (_, count) =>
      `<option value="${count}" ${rule.retries === count ? "selected" : ""}>${count} 次</option>`
  ).join("");
  return `
    <details class="box fold4" id="${scope}-rule-fold" ${open ? "open" : ""}>
      <summary>频道用户名<span class="muted right" id="${scope}-rule-state">${rule.enabled ? "自动设置已开启" : "自动设置已关闭"}</span>${icon("right", "fold")}</summary>
      <div class="body">
        <label class="optrow"><input id="${scope}-auto-name" type="checkbox" data-change="${scope}-username-enabled" ${rule.enabled ? "checked" : ""}${disabledAttr}>绑定新频道或自动恢复换绑时设置</label>
        <div id="${scope}-rule-fields"${rule.enabled ? "" : " hidden"}>
          <label class="field">用户名模板<input id="${scope}-pattern" maxlength="${MAX_USERNAME_PATTERN_LENGTH}" autocomplete="off" spellcheck="false" data-input="${scope}-username-pattern" value="${esc(rule.pattern)}"${disabledAttr} /></label>
          <div class="chips4">${tokens}<button type="button" class="link" data-action="username-rule-example" data-scope="${scope}"${disabledAttr}>示例</button></div>
          <small>默认组合生成 3 个随机字母和 4 个随机数字。自定义时，字母和数字各默认 1 位，可用 {字母:5} 指定位数。</small>
          <div class="out4">
            <small>生成预览</small>
            <strong id="${scope}-candidate"></strong>
            <button type="button" class="icon" data-action="username-rule-reroll" data-scope="${scope}" aria-label="换一个候选名"${disabledAttr}>${icon("refresh")}</button>
          </div>
          <label class="optrow"><span class="grow">被占用后最多重试</span><select id="${scope}-retries" data-change="${scope}-username-retries"${disabledAttr}>${retriesOptions}</select></label>
          <small>仅重名时换一个候选名。权限不足、公开频道达到上限或遇到限流时停止。</small>
          ${scope === "topic" ? `<div class="line" id="topic-rename-now" hidden>
            <button type="button" class="primary sm" data-action="topic-rename-now"${disabledAttr}>${ruleState.renaming ? "修改中…" : "立即修改用户名"}</button>
          </div><p id="topic-rename-feedback" role="status" hidden></p>` : ""}
          <small>设置用户名会让私有频道公开。</small>
        </div>
      </div>
    </details>
  `;
}

function insertUsernameToken(scope, token) {
  const ruleState = usernameRuleScopeState(scope);
  if (!ruleState) {
    return;
  }
  const field = document.getElementById(`${scope}-pattern`);
  let value = String(ruleState.rulePattern ?? "");
  let start = value.length;
  let end = value.length;
  if (field && typeof field.selectionStart === "number") {
    start = field.selectionStart;
    end = typeof field.selectionEnd === "number" ? field.selectionEnd : start;
  }
  const inserted = `{${token}}`;
  ruleState.rulePattern = `${value.slice(0, start)}${inserted}${value.slice(end)}`;
  ruleState.previewNonce = 0;
  if (field) {
    field.value = ruleState.rulePattern;
    field.focus();
    const cursor = start + inserted.length;
    if (typeof field.setSelectionRange === "function") {
      field.setSelectionRange(cursor, cursor);
    }
  }
  updateUsernameRuleUi(scope);
}

function setUsernamePatternExample(scope) {
  const ruleState = usernameRuleScopeState(scope);
  if (!ruleState) {
    return;
  }
  ruleState.rulePattern = DEFAULT_USERNAME_PATTERN;
  ruleState.previewNonce = 0;
  const field = document.getElementById(`${scope}-pattern`);
  if (field) {
    field.value = DEFAULT_USERNAME_PATTERN;
  }
  updateUsernameRuleUi(scope);
}

function renderChannelTarget(scope, value, form) {
  const disabled = form.saving ? " disabled" : "";
  return `
    <div class="field">
      <div class="between">
        <label for="${scope}-channel">目标频道</label>
        <button type="button" class="link" data-action="pick-standby" aria-expanded="false" aria-controls="${scope}-standby"${disabled}>从备用频道中选择</button>
      </div>
      <select id="${scope}-standby" data-change="standby-target" aria-label="可用备用频道" hidden></select>
      <input id="${scope}-channel" data-input="${scope}-channel" value="${esc(value)}" placeholder="频道 ID、@用户名或 t.me 链接" autocomplete="off"${disabled} />
      <small class="standby-hint">${esc(form.standbyLabel || "")}</small>
      <small class="standby-hint" role="status"></small>
      <label id="${scope}-visibility" class="optrow" hidden>
        <span class="grow">本次取用</span>
        <select data-change="standby-visibility" data-scope="${scope}">
          <option value="private">保持私密</option><option value="public">按话题规则公开</option>
        </select>
      </label>
    </div>`;
}

async function toggleStandbyPicker(button) {
  const field = button.closest(".field");
  const select = field.querySelector("select");
  const hint = field.querySelector('[role="status"]');
  if (!select.hidden) {
    select.hidden = true;
    button.setAttribute("aria-expanded", "false");
    button.textContent = "从备用频道中选择";
    return;
  }
  setBusy(button, true, "读取中…");
  try {
    const channels = await api("/api/channels/standby");
    if (!button.closest("dialog[open]")) return;
    if (!channels.length) {
      hint.textContent = "暂无可用备用频道，请到备用频道池添加频道或检查权限。";
      return;
    }
    hint.textContent = "";
    const placeholder = new Option("请选择备用频道", "");
    placeholder.disabled = true;
    placeholder.selected = true;
    select.replaceChildren(placeholder);
    for (const item of channels) {
      const username = item.username ? ` · @${item.username}` : "";
      const assignment = item.receiver_id ? ` · ${channelAutomation.channelLabel(item)}` : "";
      const title = `${item.title || "未命名频道"}${username}${assignment}`;
      const option = new Option(`${title} · ${item.chat_id}`, item.chat_id);
      option.dataset.title = title;
      if (item.receiver_id && !item.username) option.dataset.receiver = item.receiver_id;
      select.add(option);
    }
    select.hidden = false;
    button.setAttribute("aria-expanded", "true");
    select.focus();
  } catch (error) {
    hint.textContent = `读取备用频道失败：${errorMessage(error)}`;
  } finally {
    setBusy(button, false);
    if (!select.hidden) button.textContent = "收起备用频道";
  }
}

function updateChannelTarget(input, standbyLabel = "", receiverId = null) {
  const wizard = input.dataset.input === "wizard-channel";
  const form = wizard ? state.wizard : state.topicModal;
  if (!form) return;
  if (wizard) form.channelRef = input.value;
  else form.channelValue = input.value;
  form.standbyLabel = standbyLabel;
  form.standbyVisibility = receiverId ? "private" : null;
  form.quotaFull = receiverId && channelAutomation.isFull(Number(receiverId));
  const field = input.closest(".field");
  field.querySelector("small").textContent = standbyLabel;
  field.querySelector('[role="status"]').textContent = "";
  updateUsernameRuleUi(wizard ? "wizard" : "topic");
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
  ensureUsernameRuleState(tm);
  const binding = getBinding(tm.groupId, tm.topicId);
  const hasBinding = !!binding;
  const topicTitle = String(topic.title || `话题 ${topic.topic_id}`);
  const saving = !!tm.saving;
  const disabled = saving ? " disabled" : "";
  const avatarConfigured = topicAvatarConfigured(topic);
  const avatarThumb = topicAvatarPicture(topic, "topic-avatar-preview");
  const targetCard = binding
    ? `<div class="target4">
        <div class="dest4">
          <button type="button" class="picbtn4" data-action="topic-focus-avatar" aria-label="查看话题头像 · ${esc(topicTitle)}">${topicAvatarPicture(topic)}</button>
          <div>
            <strong class="chan4">${esc(bindingLabel(binding))}</strong>
            ${channelLinkHtml(bindingChannelUrl(binding))}
            ${avatarConfigured ? "" : `<small class="nop4">未配置头像</small>`}
          </div>
        </div>
        ${renderLifecycleTiming(binding)}
      </div>`
    : "";
  const avatarBox = `
    <details class="box fold4" id="topic-avatar-fold" ${tm.openSection === "avatar" ? "open" : ""}>
      <summary>话题头像<span class="muted right">${avatarConfigured ? "已配置" : "未配置"}</span>${icon("right", "fold")}</summary>
      <div class="body">
        <div class="flex avatar-pick">
          <span id="topicPhotoPreview" class="topic-photo-preview">${avatarThumb}</span>
          <label class="outline sm pick4">选择图片<input id="topic-photo" type="file" accept="image/jpeg,image/png,image/webp"${disabled} /></label>
          ${avatarConfigured ? `<button type="button" class="red sm" data-action="topic-clear-avatar"${disabled}>清除头像</button>` : ""}
        </div>
        <small>JPG、PNG 或 WebP，最大 15 MB。${avatarConfigured ? "已配置头像，绑定或恢复频道时会同步。" : "当前话题未配置头像。"}</small>
        <div class="line" style="margin-top:12px">
          <button type="button" class="outline sm" data-action="topic-upload-avatar"${disabled}>${avatarConfigured ? "更新头像" : "上传头像"}</button>
        </div>
      </div>
    </details>
  `;
  const usernameBox = renderUsernameRuleSection("topic", tm, {
    disabled: saving,
    open: tm.openSection === "name",
  });
  const ops = hasBinding
    ? `
      <button type="button" class="option" data-action="topic-backfill"${disabled}>${icon("timer")}回补历史消息${icon("right", "fold")}</button>
      <button type="button" class="option red" data-action="topic-unbind"${disabled}>${icon("close")}解除绑定${icon("right", "fold")}</button>
    `
    : "";
  const body = `
    <p class="muted">${esc(group.title || "未命名任务组")}　/　# ${esc(topicTitle)}</p>
    ${targetCard}
    ${renderChannelTarget("topic", tm.channelValue, tm)}
    <div class="note">绑定后会将频道标题同步为「${esc(topicTitle)}」。配置了话题头像时也会同步头像。</div>
    ${avatarBox}
    ${usernameBox}
    ${ops}
  `;
  const saveLabel = saving && !tm.renaming ? "保存中..." : hasBinding ? "保存设置" : "绑定并启用";
  const footer = `<button type="button" class="outline" data-action="modal-close">取消</button><button type="button" class="primary" data-action="topic-save"${disabled}>${saveLabel}</button>`;
  setModal({ title: hasBinding ? "管理话题" : "绑定频道", body, footer });
  document.getElementById("modal")?.classList?.add("channel4");
  updateUsernameRuleUi("topic", { skipPreview: !!tm.lastRulePreview });
  tm.modalToken = modalRenderSeq;
}

function openTopicModal(groupId, topicId, openSection = "") {
  const group = findGroup(groupId);
  const topic = findTopic(groupId, topicId);
  if (!group || !topic) {
    return;
  }
  const binding = getBinding(groupId, topicId);
  const rule = usernameRuleFromTopic(topic);
  state.topicModal = {
    groupId: Number(groupId),
    topicId: Number(topicId),
    bindingRevision: findBinding(groupId, topicId)?.binding_revision || "",
    channelValue: binding ? String(binding.channel_chat_id) : "",
    ruleEnabled: rule.enabled,
    rulePattern: rule.pattern,
    ruleRetries: rule.retries,
    previewNonce: 0,
    lastRulePreview: "",
    openSection: openSection || "",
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
    ruleEnabled: false,
    rulePattern: DEFAULT_USERNAME_PATTERN,
    ruleRetries: DEFAULT_AUTO_USERNAME_RETRIES,
    ruleOpen: false,
    ruleTopicKey: null,
    previewNonce: 0,
    lastRulePreview: "",
  };
  renderWizardDialog();
}

function syncWizardRuleFromTopic(force = false) {
  const wizard = state.wizard;
  if (!wizard) {
    return;
  }
  const groupId = wizard.groupId ?? wizard.existingGroupId;
  const key = `${groupId ?? ""}:${wizard.selectedTopicId ?? ""}`;
  if (!force && wizard.ruleTopicKey === key) {
    return;
  }
  wizard.ruleTopicKey = key;
  wizard.bindingRevision = findBinding(groupId, wizard.selectedTopicId)?.binding_revision || "";
  const topic =
    groupId !== null &&
    groupId !== undefined &&
    groupId !== "" &&
    wizard.selectedTopicId
      ? findTopic(groupId, wizard.selectedTopicId)
      : null;
  const rule = usernameRuleFromTopic(topic);
  wizard.ruleEnabled = rule.enabled;
  wizard.rulePattern = rule.pattern;
  wizard.ruleRetries = rule.retries;
  wizard.previewNonce = 0;
  wizard.lastRulePreview = "";
  wizard.ruleOpen = false;
}

function renderWizardDialog() {
  const wizard = state.wizard;
  if (!wizard) {
    return;
  }
  ensureUsernameRuleState(wizard);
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
    const usernameBox = renderUsernameRuleSection("wizard", wizard, {
      disabled: saving,
      open: !!wizard.ruleOpen,
    });
    content = `
      <p class="muted">${esc(wizard.sourceTitle)}　/　# ${esc(wizard.selectedTopicTitle)}</p>
      ${renderChannelTarget("wizard", wizard.channelRef, wizard)}
      <p class="note">确认后开始备份新消息。频道标题将同步为「${esc(wizard.selectedTopicTitle)}」，历史消息可在话题详情中回补。</p>
      ${usernameBox}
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
  if (wizard.step === 2) {
    updateUsernameRuleUi("wizard");
  }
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

let loadingUpdateStatus = false;

async function refreshUpdateStatus({ background = false } = {}) {
  if (background && (loadingUpdateStatus || state.updateBusy)) return;
  if (background) loadingUpdateStatus = true;
  const previous = state.updateStatus;
  try {
    const status = await api("/api/update/status");
    // 手动检查或更新的结果优先。
    if (background && (state.updateStatus !== previous || state.updateBusy ||
        document.querySelector('[data-action="update-check"][data-busy="1"]'))) return;
    state.updateStatus = status;
    if (status?.progress && !state.updateBusy) state.updateProgress = status.progress;
    if (background) refreshUpdatePanelDom();
    return status;
  } catch (error) {
    if (!background) throw error;
    if (!state.updateStatus) {
      state.updateStatus = { ok: false, error: errorMessage(error) };
      refreshUpdatePanelDom();
    }
  } finally {
    if (background) loadingUpdateStatus = false;
  }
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
  if (state.query.trim() || state.avatarFilter !== "all") {
    state.query = "";
    state.avatarFilter = "all";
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

async function renameCurrentChannel() {
  const tm = state.topicModal;
  if (!tm || tm.saving) return;
  const binding = getBinding(tm.groupId, tm.topicId);
  if (!channelInputMatchesBinding(binding, tm.channelValue) ||
      (binding.binding_revision || "") !== tm.bindingRevision) {
    setModalError("当前绑定已变化，请重新打开话题核对频道");
    return;
  }
  const rule = currentUsernameRule("topic");
  const candidate = tm.lastRulePreview;
  if (!candidate) {
    document.getElementById("topic-pattern")?.focus();
    return;
  }
  tm.openSection = "name";
  const details = [
    `${bindingLabel(binding)} · ${binding.channel_chat_id}`,
    "私有频道会变为公开频道，原用户名链接可能失效。",
  ];
  if (rule.retries) details.push(`若被占用，按当前模板最多再尝试 ${rule.retries} 次。`);
  const confirmed = await askConfirm({
    title: "立即修改频道用户名",
    message: `本次使用 @${candidate}。自动设置和模板需另行保存。`,
    details, confirmText: "确认修改",
  });
  if (!topicModalActive(tm)) return;
  if (!confirmed) {
    renderTopicModal();
    return;
  }
  tm.saving = true;
  tm.renaming = true;
  renderTopicModal();
  let feedback;
  let warning = true;
  try {
    const { username_result: result } = await api("/api/bindings/username", {
      method: "POST",
      body: JSON.stringify({
        source_group_id: tm.groupId, topic_id: tm.topicId,
        expected_binding_revision: tm.bindingRevision, expected_channel_chat_id: binding.channel_chat_id,
        pattern: rule.pattern, retries: rule.retries, candidate,
      }),
    });
    if (!result.ok) throw new Error(result.message || "修改频道用户名失败");
    tm.channelValue = String(binding.channel_chat_id);
    tm.lastRulePreview = result.username;
    const current = getBinding(tm.groupId, tm.topicId);
    if (current && current.channel_chat_id === binding.channel_chat_id &&
        (current.binding_revision || "") === tm.bindingRevision) {
      for (const row of state.bindings) {
        if (row.channel_chat_id !== binding.channel_chat_id) continue;
        row.channel_username = result.username;
        row.channel_url = `https://t.me/${result.username}`;
      }
      render();
    }
    feedback = result.message;
    warning = result.local_saved === false;
  } catch (error) {
    feedback = errorMessage(error);
  } finally {
    tm.saving = false;
    tm.renaming = false;
    if (topicModalOwns(tm)) {
      renderTopicModal();
      const message = document.getElementById("topic-rename-feedback");
      message.className = warning ? "error" : "note";
      message.textContent = feedback;
      message.hidden = false;
      message.scrollIntoView({ block: "center" });
    } else {
      toast(feedback, warning ? "warning" : "success");
    }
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
  ensureUsernameRuleState(tm);
  const channelRef = String(tm.channelValue || "").trim();
  if (!channelRef) {
    setModalError("请填写目标频道");
    const input = document.querySelector('#modal [data-input="topic-channel"]');
    if (input) {
      input.focus();
    }
    return;
  }
  const rule = currentUsernameRule("topic");
  if (rule.enabled || tm.standbyVisibility === "public") {
    try {
      validateUsernameRule(rule, Math.floor(Date.now() / 1000));
    } catch (error) {
      tm.openSection = "name";
      const fold = document.getElementById("topic-rule-fold");
      if (fold) {
        fold.open = true;
      }
      setModalError(errorMessage(error));
      const patternInput = document.getElementById("topic-pattern");
      if (patternInput) {
        patternInput.focus();
      }
      return;
    }
  }
  const topic = findTopic(tm.groupId, tm.topicId);
  const storedRule = usernameRuleFromTopic(topic);
  const ruleChanged = !usernameRulesEqual(rule, storedRule);
  tm.saving = true;
  setModalError("");
  renderTopicModal();
  let preview;
  try {
    preview = await api("/api/bindings/preview", {
      method: "POST",
      body: JSON.stringify({
        source_group_id: tm.groupId,
        topic_id: tm.topicId,
        channel_ref: channelRef,
        expected_binding_revision: tm.bindingRevision,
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
    renderTopicModal();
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
  if (preview.same_target && preview.binding_active && !ruleChanged) {
    tm.saving = false;
    state.topicModal = null;
    closeModal();
    toast("话题设置未变更", "info");
    return;
  }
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
  try {
    const result = await api("/api/bindings", {
      method: "POST",
      body: JSON.stringify({
        source_group_id: tm.groupId,
        topic_id: tm.topicId,
        channel_ref: channelRef,
        from_standby: !!tm.standbyLabel,
        standby_visibility: tm.standbyVisibility,
        auto_username_enabled: rule.enabled,
        auto_username_pattern: rule.pattern,
        auto_username_retries: rule.retries,
        expected_binding_revision: tm.bindingRevision,
        expected_channel_chat_id: preview.channel_chat_id ?? null,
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
    patchBindingUsernameDisplay(result);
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
    const baseMessage = `${reactivated ? "已重新绑定并启用" : preview.binding_active ? "已保存话题绑定" : "已绑定并启用"}${extras.length ? `（${extras.join("，")}）` : ""}`;
    const usernameResult = result && result.username_result;
    const suffix = usernameResultSuffix(usernameResult);
    toast(
      `${baseMessage}${suffix}`,
      usernameResult &&
        usernameResult.attempted &&
        (!usernameResult.ok || usernameResult.local_saved === false)
        ? "warning"
        : "success"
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
      wizard.ruleTopicKey = null;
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
    syncWizardRuleFromTopic();
    wizard.step = 2;
    renderWizardDialog();
    return;
  }
  if (wizard.saving) {
    return;
  }
  ensureUsernameRuleState(wizard);
  const rule = currentUsernameRule("wizard");
  if (rule.enabled || wizard.standbyVisibility === "public") {
    try {
      validateUsernameRule(rule, Math.floor(Date.now() / 1000));
    } catch (error) {
      wizard.ruleOpen = true;
      renderWizardDialog();
      setModalError(errorMessage(error));
      const patternInput = document.getElementById("wizard-pattern");
      if (patternInput) {
        patternInput.focus();
      }
      return;
    }
  }
  const submission = {
    sourceRef: String(wizard.sourceRef || "").trim(),
    existingGroupId: wizard.existingGroupId ?? null,
    selectedTopicId: Number(wizard.selectedTopicId),
    selectedTopicTitle: String(wizard.selectedTopicTitle || ""),
    channelRef: String(wizard.channelRef || "").trim(),
  };
  const channelRef = submission.channelRef;
  if (!channelRef) {
    setModalError("请填写目标频道");
    return;
  }
  wizard.saving = true;
  setModalError("");
  renderWizardDialog();
  const expectedBindingRevision = wizard.bindingRevision || "";
  let expectedChannelChatId = null;
  try {
    if (submission.existingGroupId) {
      const preview = await api("/api/bindings/preview", {
        method: "POST",
        body: JSON.stringify({
          source_group_id: submission.existingGroupId,
          topic_id: submission.selectedTopicId,
          channel_ref: submission.channelRef,
          expected_binding_revision: expectedBindingRevision,
        }),
      });
      expectedChannelChatId =
        preview && preview.channel_chat_id !== undefined
          ? preview.channel_chat_id
          : null;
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
    const bindResult = await api("/api/bindings", {
      method: "POST",
      body: JSON.stringify({
        source_group_id: wizard.groupId,
        topic_id: submission.selectedTopicId,
        channel_ref: submission.channelRef,
        from_standby: !!wizard.standbyLabel,
        standby_visibility: wizard.standbyVisibility,
        auto_username_enabled: rule.enabled,
        auto_username_pattern: rule.pattern,
        auto_username_retries: rule.retries,
        expected_binding_revision: expectedBindingRevision,
        expected_channel_chat_id: expectedChannelChatId,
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
    const usernameResult = bindResult && bindResult.username_result;
    await reloadAndRender();
    patchBindingUsernameDisplay(bindResult);
    toast(
      `已启用「${topicTitle}」备份${usernameResultSuffix(usernameResult)}`,
      usernameResult &&
        usernameResult.attempted &&
        (!usernameResult.ok || usernameResult.local_saved === false)
        ? "warning"
        : "success"
    );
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
    message: `将频道 ${chatId} 移出备用池，Telegram 中的频道会保留。`,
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
      const blocked = Number(result.blocked || 0);
      toast(
        `备用频道 ${Number(result.standby_count ?? result.discovered ?? 0)} 个，待核对 ${blocked} 个`,
        blocked ? "warning" : "success"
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
    message: `将从备用池移除 ${ids.length} 个频道，Telegram 中的频道会保留。`,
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
    details: ["仅清理备用池，保留 Telegram 频道及现有绑定。"],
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
      `权限待核对 ${result.permission_errors ?? 0} 个，临时错误 ${result.transient_errors ?? 0} 个，跳过停用任务组 ${result.skipped_source_disabled ?? 0} 个`;
    toast(`巡检完成（${elapsedSeconds.toFixed(1)} 秒）：${summary}`, result.permission_errors ? "warning" : "success");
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

async function loginRequest(login, path, payload, timeoutMs = 25000) {
  const controller = new AbortController();
  login.request = controller;
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const options = { signal: controller.signal };
    if (payload !== undefined) {
      options.method = "POST";
      options.body = JSON.stringify(payload);
    }
    const result = await api(loginPath(path, login.accountId), options);
    if (result.flow_id) {
      if (state.login === login) login.flowId = result.flow_id;
      else cancelLoginFlow(result.flow_id, login.accountId);
    }
    return result;
  } catch (error) {
    if (controller.signal.aborted) {
      throw new Error("连接 Telegram 超时，请稍后重试");
    }
    throw error;
  } finally {
    clearTimeout(timer);
    login.request = null;
  }
}

async function sendLoginCode(button) {
  const login = state.login;
  const input = document.getElementById("tgNumber");
  const phone = input.readOnly ? "" : input.value.replace(/[\s()-]/g, "");
  if (!/^\+?[1-9]\d{5,14}$/.test(phone)) {
    setModalError("请输入含国家区号的手机号，例如 +8613800000000");
    input.focus();
    return;
  }
  setBusy(button, true, "发送中…");
  input.disabled = true;
  setModalError("");
  try {
    await loginRequest(login, "phone/send", { phone });
    if (state.login !== login) return;
    login.phone = phone;
    login.step = "code";
    renderLoginDialog();
  } catch (error) {
    if (state.login !== login) return;
    input.disabled = false;
    setBusy(button, false);
    setModalError(errorMessage(error));
  }
}

async function finishLogin() {
  const accountId = state.login?.accountId || 1;
  if (state.login) {
    state.login.completed = true;
  }
  closeModal();
  toast("Telegram 登录成功", "success");
  if (accountId === 1) void refreshTelegramStatus(true);
  await channelAutomation.afterLogin(accountId);
}

async function submitLogin(button) {
  const login = state.login;
  const twoFactor = login.step === "two-factor";
  const input = document.getElementById(twoFactor ? "tgSecondFactor" : "tgCode");
  const value = twoFactor ? input.value : input.value.replace(/\s/g, "");
  if (twoFactor && (input.readOnly || input.matches(":is(:autofill, :-webkit-autofill)"))) {
    input.value = "";
    setModalError("请手动输入 Telegram 二步验证密码");
    input.focus();
    return;
  }
  if (!value || (!twoFactor && !/^\d+$/.test(value))) {
    setModalError(twoFactor ? "请输入二步验证密码" : "请输入数字验证码");
    input.focus();
    return;
  }
  const payload = login.qrSessionId ? { session_id: login.qrSessionId } : { phone: login.phone };
  payload.flow_id = login.flowId;
  if (twoFactor) {
    payload.password = value;
  } else {
    payload.code = value;
  }
  input.value = "";
  input.disabled = true;
  setModalError("");
  setBusy(button, true, "验证中…");
  try {
    const path = login.qrSessionId ? "password/login" : "phone/login";
    const result = await loginRequest(login, path, payload);
    if (state.login !== login) return;
    if (result.ok) {
      login.completed = true;
      await finishLogin();
      return;
    }
    if (result.need_password && !twoFactor) {
      login.step = "two-factor";
      renderLoginDialog();
      return;
    }
    if (result.relogin_required || (twoFactor && !result.need_password)) {
      openLoginDialog();
    }
    setModalError(result.error || "登录失败，请重新登录");
  } catch (error) {
    if (state.login === login) setModalError(errorMessage(error));
  } finally {
    input.disabled = false;
    setBusy(button, false);
  }
}

async function createQrLogin() {
  const { accountId, accountName } = state.login;
  clearLogin();
  const login = { step: "qr", accountId, accountName, generating: true, qrStatus: "正在连接 Telegram，生成二维码最多需要 20 秒。" };
  state.login = login;
  renderLoginDialog();
  try {
    const result = await loginRequest(login, "qr/create", {});
    if (state.login !== login) return;
    login.qrSessionId = result.session_id;
    login.qrImage = `data:image/png;base64,${result.qr_image_base64}`;
    login.pollTimer = setTimeout(() => pollQrLogin(login), 1000);
  } catch (error) {
    if (state.login !== login) return;
    login.qrStatus = errorMessage(error);
  }
  login.generating = false;
  renderLoginDialog();
}

async function pollQrLogin(login) {
  if (state.login !== login || login.request) return;
  clearTimeout(login.pollTimer);
  try {
    const result = await loginRequest(login, `qr/poll/${encodeURIComponent(login.qrSessionId)}`, undefined, 8000);
    if (state.login !== login) return;
    if (result.status === "pending") {
      login.pollTimer = setTimeout(() => pollQrLogin(login), 1000);
      return;
    }
    if (result.status === "authorized") {
      login.completed = true;
      await finishLogin();
      return;
    }
    if (result.status === "need_password") {
      login.step = "two-factor";
    } else {
      login.qrSessionId = null;
      login.qrStatus = result.error || "二维码已失效，请重新生成";
    }
  } catch (error) {
    if (state.login !== login) return;
    login.qrStatus = errorMessage(error);
  }
  login.qrImage = "";
  renderLoginDialog();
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
    case "automation":
      await channelAutomation.handle(el);
      return;
    case "folder-mode":
      selectFolderMode(el);
      return;
    case "folder-test":
    case "folder-save":
    case "folder-target":
      await configureFolderService(action, el);
      return;
    case "folder-group":
      await openFolderGroup(Number(el.dataset.groupId));
      return;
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
    case "refresh-telegram":
      await refreshTelegramStatus();
      return;
    case "footer-telegram":
      await navTo(3, 1);
      return;
    case "footer-version":
      await navTo(3, 4);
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
      openTopicModal(
        Number(el.dataset.groupId),
        Number(el.dataset.topicId),
        String(el.dataset.section || "")
      );
      return;
    case "topic-focus-avatar": {
      const fold = document.getElementById("topic-avatar-fold");
      if (fold) {
        fold.open = true;
        fold.scrollIntoView?.({ block: "start" });
      }
      return;
    }
    case "username-rule-insert":
      insertUsernameToken(String(el.dataset.scope || "topic"), String(el.dataset.token || ""));
      return;
    case "username-rule-example":
      setUsernamePatternExample(String(el.dataset.scope || "topic"));
      return;
    case "username-rule-reroll":
      updateUsernameRuleUi(String(el.dataset.scope || "topic"), { reroll: true });
      return;
    case "topic-rename-now":
      await renameCurrentChannel();
      return;
    case "pick-standby":
      await toggleStandbyPicker(el);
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
    case "login-back":
      openLoginDialog();
      return;
    case "login-phone":
      openLoginDialog("phone");
      return;
    case "login-qr":
    case "login-qr-create":
      await createQrLogin();
      return;
    case "login-qr-poll":
      await pollQrLogin(state.login);
      return;
    case "login-send-code":
      await sendLoginCode(el);
      return;
    case "login-submit":
      await submitLogin(el);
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
    case "notify-reload":
      await reloadAndRender();
      return;
    case "notify-topic-toggle":
      toggleNotifyTopic();
      return;
    case "notify-test":
      await sendNotifyTest();
      return;
    case "notify-save":
      await saveNotifySettings();
      return;
    case "notify-example-link": {
      const label = String(el.dataset.label || "");
      const url = String(el.dataset.url || "");
      state.notify.feedback = `${label} 示例链接（仅预览，不会打开） · ${url}`;
      updateNotifyView();
      return;
    }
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
  if (type === "folder-root") {
    el.closest("#folder-service").querySelector('[type="password"]').value = "";
    return;
  }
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
  if (type === "notify-chat") {
    if (state.notify.draft) {
      state.notify.draft.chatId = el.value;
      state.notify.feedback = "";
      state.notify.error = "";
      updateNotifyView();
    }
    return;
  }
  if (type === "notify-thread") {
    if (state.notify.draft) {
      state.notify.draft.threadId = el.value;
      state.notify.feedback = "";
      state.notify.error = "";
      updateNotifyView();
    }
    return;
  }
  if (type === "topic-channel" || type === "wizard-channel") {
    updateChannelTarget(el);
    return;
  }
  if (type === "wizard-source") {
    if (state.wizard) {
      state.wizard.sourceRef = el.value;
    }
    return;
  }
  if (type === "topic-username-pattern") {
    if (state.topicModal) {
      state.topicModal.rulePattern = el.value;
      state.topicModal.previewNonce = 0;
      updateUsernameRuleUi("topic");
    }
    return;
  }
  if (type === "wizard-username-pattern") {
    if (state.wizard) {
      state.wizard.rulePattern = el.value;
      state.wizard.previewNonce = 0;
      updateUsernameRuleUi("wizard");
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
  if (type === "automation") {
    channelAutomation.change(el);
    return;
  }
  if (type === "standby-target") {
    const field = el.closest(".field");
    const input = field.querySelector("input");
    input.value = el.value;
    const option = el.selectedOptions[0];
    updateChannelTarget(input, option.dataset.title, option.dataset.receiver);
    await toggleStandbyPicker(field.querySelector("button"));
    input.focus();
    return;
  }
  if (type === "standby-visibility") {
    const scope = el.dataset.scope;
    const form = usernameRuleScopeState(scope);
    form.standbyVisibility = el.value;
    if (el.value === "public") {
      document.getElementById(`${scope}-rule-fold`).open = true;
    }
    updateUsernameRuleUi(scope);
    return;
  }
  if (type === "topic-avatar-filter") {
    state.avatarFilter = TOPIC_AVATAR_FILTERS.includes(el.value)
      ? el.value
      : "all";
    const container = document.getElementById("groups");
    if (container) {
      container.innerHTML = renderGroupCards();
    }
    return;
  }
  if (type === "topic-username-enabled") {
    const ruleState = usernameRuleScopeState("topic");
    if (ruleState) {
      ruleState.ruleEnabled = !!el.checked;
      if (!ruleState.ruleEnabled) {
        ruleState.previewNonce = 0;
        ruleState.lastRulePreview = "";
      }
      updateUsernameRuleUi("topic");
    }
    return;
  }
  if (type === "topic-username-retries") {
    const ruleState = usernameRuleScopeState("topic");
    const retries = Number(el.value);
    if (
      ruleState &&
      Number.isInteger(retries) &&
      retries >= 0 &&
      retries <= MAX_AUTO_USERNAME_RETRIES
    ) {
      ruleState.ruleRetries = retries;
      updateUsernameRuleUi("topic");
    }
    return;
  }
  if (type === "wizard-username-enabled") {
    const ruleState = usernameRuleScopeState("wizard");
    if (ruleState) {
      ruleState.ruleEnabled = !!el.checked;
      if (!ruleState.ruleEnabled) {
        ruleState.previewNonce = 0;
        ruleState.lastRulePreview = "";
      }
      updateUsernameRuleUi("wizard");
    }
    return;
  }
  if (type === "wizard-username-retries") {
    const ruleState = usernameRuleScopeState("wizard");
    const retries = Number(el.value);
    if (
      ruleState &&
      Number.isInteger(retries) &&
      retries >= 0 &&
      retries <= MAX_AUTO_USERNAME_RETRIES
    ) {
      ruleState.ruleRetries = retries;
      updateUsernameRuleUi("wizard");
    }
    return;
  }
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
      if (state.wizard.standbyLabel) {
        state.wizard.channelRef = "";
        state.wizard.standbyLabel = "";
        state.wizard.standbyVisibility = null;
      }
      state.wizard.selectedTopicId = Number(el.value);
      const topic = state.wizard.topics.find(
        (item) => Number(item.topic_id) === Number(el.value)
      );
      state.wizard.selectedTopicTitle = String(
        (topic && topic.title) || `话题 ${el.value}`
      );
      state.wizard.ruleTopicKey = null;
      syncWizardRuleFromTopic();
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
    return;
  }
  if (type === "notify-example") {
    if (state.notify.examples[el.value]) {
      state.notify.template = el.value;
      state.notify.feedback = "";
      state.notify.error = "";
      updateNotifyStory();
    }
  }
}

function initModal() {
  const modal = document.getElementById("modal");
  if (!modal) {
    return;
  }
  function enableManualInput(event) {
    const field = event.target;
    if (field.matches("input[data-tg-manual][readonly]")) {
      field.value = "";
      field.readOnly = false;
    }
  }
  modal.addEventListener("pointerdown", enableManualInput);
  modal.addEventListener("focusin", enableManualInput);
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
