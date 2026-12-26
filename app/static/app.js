let currentSourceId = null;
let currentQrSessionId = null;
let autoRefreshTimer = null;
let refreshBusy = false;
let updateBusy = false;
let botAdminCount = 0;
const botAdminUserIds = new Set();
const selectedStandbyIds = new Set();
const AUTO_REFRESH_KEY = "auto_refresh_enabled";
const POLL_INTERVAL_MS = 10000;
const MAX_TELEGRAM_USER_ID = 4503599627370495n;

const QUEUE_STATUS_META = {
  pending: { label: "待执行", tone: "info" },
  running: { label: "执行中", tone: "warn" },
  stopping: { label: "停止中", tone: "warn" },
  waiting_standby: { label: "等待备用频道", tone: "muted" },
  failed: { label: "失败", tone: "error" },
  stopped: { label: "已停止", tone: "muted" },
  done: { label: "已完成", tone: "ok" },
};

const modalState = {
  resolve: null,
  previousFocus: null,
};

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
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

function statusChip(label, tone = "muted") {
  return `<span class="status-chip is-${escapeHtml(tone)}">${escapeHtml(label)}</span>`;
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

function setText(id, text) {
  const el = document.getElementById(id);
  if (el) {
    el.textContent = text;
  }
}

function updateOverviewCount(id, count) {
  setText(id, String(count || 0));
}

function updateStandbySelectedCount() {
  setText("standby-selected-count", String(selectedStandbyIds.size));
}

function setRecoveryActionStatus(message, level = "info") {
  const el = document.getElementById("recovery-action-status");
  if (!el) {
    return;
  }
  el.textContent = `操作状态：${message}`;
  el.classList.remove("is-busy", "is-ok", "is-error");
  if (level === "busy") {
    el.classList.add("is-busy");
  } else if (level === "ok") {
    el.classList.add("is-ok");
  } else if (level === "error") {
    el.classList.add("is-error");
  }
}

function showToast(message, type = "info", title = "") {
  const container = document.getElementById("toast-container");
  if (!container) {
    return;
  }
  while (container.children.length >= 4) {
    container.firstElementChild.remove();
  }

  const icons = {
    success: "✅",
    error: "❌",
    warning: "⚠️",
    info: "ℹ️",
  };
  const toast = document.createElement("div");
  toast.className = `toast is-${type}`;
  toast.setAttribute("role", type === "error" ? "alert" : "status");

  const icon = document.createElement("span");
  icon.className = "toast-icon";
  icon.textContent = icons[type] || icons.info;

  const body = document.createElement("div");
  body.className = "toast-body";
  if (title) {
    const strong = document.createElement("strong");
    strong.textContent = title;
    body.appendChild(strong);
  }
  const text = document.createElement("p");
  text.textContent = message;
  body.appendChild(text);

  const close = document.createElement("button");
  close.type = "button";
  close.className = "toast-close";
  close.setAttribute("aria-label", "关闭提示");
  close.textContent = "×";

  let timer = null;
  const remove = () => {
    if (timer) {
      clearTimeout(timer);
    }
    toast.remove();
  };
  close.addEventListener("click", remove);

  toast.appendChild(icon);
  toast.appendChild(body);
  toast.appendChild(close);
  container.appendChild(toast);

  const duration = type === "error" ? 7000 : 4200;
  timer = setTimeout(remove, duration);
  toast.addEventListener("mouseenter", () => clearTimeout(timer));
  toast.addEventListener("mouseleave", () => {
    timer = setTimeout(remove, 2000);
  });
}

function showError(error, prefix = "操作失败") {
  const message = error && error.message ? error.message : String(error || "未知错误");
  showToast(prefix ? `${prefix}：${message}` : message, "error");
}

function setButtonBusy(button, busy, busyText = "处理中...") {
  if (!button) {
    return;
  }
  if (busy) {
    if (button.dataset.busy === "1") {
      return;
    }
    button.dataset.busy = "1";
    button.dataset.previousDisabled = button.disabled ? "1" : "0";
    button.dataset.originalText = button.textContent;
    button.disabled = true;
    button.textContent = busyText;
    return;
  }
  if (button.dataset.busy !== "1") {
    return;
  }
  button.disabled = button.dataset.previousDisabled === "1";
  button.textContent = button.dataset.originalText || button.textContent;
  delete button.dataset.busy;
}

function initDialog() {
  const backdrop = document.getElementById("app-modal");
  const closeBtn = document.getElementById("app-modal-close");
  const cancelBtn = document.getElementById("app-modal-cancel");
  const confirmBtn = document.getElementById("app-modal-confirm");
  if (!backdrop || !closeBtn || !cancelBtn || !confirmBtn) {
    return;
  }
  closeBtn.addEventListener("click", () => closeDialog(false));
  cancelBtn.addEventListener("click", () => closeDialog(false));
  confirmBtn.addEventListener("click", () => closeDialog(true));
  backdrop.addEventListener("click", (event) => {
    if (event.target === backdrop) {
      closeDialog(false);
    }
  });
  document.addEventListener("keydown", (event) => {
    if (backdrop.classList.contains("is-hidden")) {
      return;
    }
    if (event.key === "Escape") {
      event.preventDefault();
      closeDialog(false);
    }
  });
}

function openDialog(options = {}) {
  const {
    title = "提示",
    message = "",
    details = [],
    confirmText = "确定",
    cancelText = "取消",
    tone = "primary",
    kicker = "操作确认",
    showCancel = true,
  } = options;
  const backdrop = document.getElementById("app-modal");
  const titleEl = document.getElementById("app-modal-title");
  const kickerEl = document.getElementById("app-modal-kicker");
  const bodyEl = document.getElementById("app-modal-body");
  const confirmBtn = document.getElementById("app-modal-confirm");
  const cancelBtn = document.getElementById("app-modal-cancel");
  if (!backdrop || !titleEl || !kickerEl || !bodyEl || !confirmBtn || !cancelBtn) {
    return Promise.resolve(false);
  }

  if (modalState.resolve) {
    modalState.resolve(false);
    modalState.resolve = null;
  }

  titleEl.textContent = title;
  kickerEl.textContent = kicker;
  bodyEl.innerHTML = "";
  if (message) {
    const p = document.createElement("p");
    p.className = "modal-message";
    p.textContent = message;
    bodyEl.appendChild(p);
  }
  if (details && details.length > 0) {
    const ul = document.createElement("ul");
    ul.className = "modal-details";
    for (const item of details) {
      const li = document.createElement("li");
      li.textContent = String(item);
      ul.appendChild(li);
    }
    bodyEl.appendChild(ul);
  }

  confirmBtn.textContent = confirmText;
  confirmBtn.className = tone === "danger" ? "btn-danger" : "";
  cancelBtn.textContent = cancelText;
  cancelBtn.classList.toggle("is-hidden", !showCancel);

  modalState.previousFocus = document.activeElement;
  backdrop.classList.remove("is-hidden");
  document.body.classList.add("modal-open");
  if (showCancel && tone === "danger") {
    cancelBtn.focus();
  } else {
    confirmBtn.focus();
  }

  return new Promise((resolve) => {
    modalState.resolve = resolve;
  });
}

function closeDialog(result) {
  const backdrop = document.getElementById("app-modal");
  if (!backdrop || backdrop.classList.contains("is-hidden")) {
    return;
  }
  backdrop.classList.add("is-hidden");
  document.body.classList.remove("modal-open");
  const resolve = modalState.resolve;
  modalState.resolve = null;
  if (modalState.previousFocus && typeof modalState.previousFocus.focus === "function") {
    modalState.previousFocus.focus();
  }
  modalState.previousFocus = null;
  if (resolve) {
    resolve(Boolean(result));
  }
}

function askConfirm(title, message, details = [], confirmText = "确认", tone = "danger") {
  return openDialog({
    title,
    message,
    details,
    confirmText,
    cancelText: "取消",
    tone,
    kicker: "操作确认",
    showCancel: true,
  });
}

function showInfo(title, message, details = [], confirmText = "知道了") {
  return openDialog({
    title,
    message,
    details,
    confirmText,
    tone: "primary",
    kicker: "处理结果",
    showCancel: false,
  });
}

function requireText(value, message, input) {
  if (String(value || "").trim()) {
    return true;
  }
  showToast(message, "warning");
  if (input && typeof input.focus === "function") {
    input.focus();
  }
  return false;
}

function renderAuthCard(label, authorized, account, error) {
  let tone = "muted";
  let statusText = "未登录";
  if (authorized) {
    tone = "ok";
    statusText = "已登录";
  } else if (error) {
    tone = "error";
    statusText = "异常";
  }
  const accountParts = [];
  if (account && account.first_name) {
    accountParts.push(account.first_name);
  }
  if (account && account.username) {
    accountParts.push(`@${account.username}`);
  }
  if (account && account.id) {
    accountParts.push(`ID ${account.id}`);
  }
  const meta = accountParts.length > 0 ? accountParts.map(escapeHtml).join(" · ") : "暂无账号信息";
  const errorHtml = error ? `<p class="status-card-error">${escapeHtml(error)}</p>` : "";
  return `
    <article class="status-card is-${tone}">
      <div class="status-card-head">
        <span class="status-card-title">${escapeHtml(label)}</span>
        ${statusChip(statusText, tone)}
      </div>
      <p class="status-card-meta">${meta}</p>
      ${errorHtml}
    </article>
  `;
}

async function refreshAuthStatus() {
  const status = await api("/api/auth/status");
  const container = document.getElementById("auth-status");
  if (!container) {
    return;
  }
  container.innerHTML =
    renderAuthCard("用户账号", !!status.user_authorized, status.user, status.user_error) +
    renderAuthCard("Bot 账号", !!status.bot_authorized, status.bot, status.bot_error);
}

function renderUpdateStatus(status) {
  setText("app-version", `版本 ${status.current_version || "-"}`);
  setText("update-current", status.current_version || "-");
  setText("update-latest", status.latest_tag || "-");
  setText("update-repository", status.repository || "-");
  setText("update-asset", status.asset_name || "-");
  setText("update-published", status.published_at ? formatDateTime(status.published_at) : "-");

  const notesEl = document.getElementById("update-notes");
  if (notesEl) {
    notesEl.textContent = (status.notes || "").trim() || "暂无更新日志";
  }

  const chipEl = document.getElementById("update-status-chip");
  let chip = { label: "状态未知", tone: "muted" };
  if (!status.ok) {
    chip = { label: "检查失败", tone: "error" };
  } else if (!status.enabled) {
    chip = { label: "自动更新已关闭", tone: "muted" };
  } else if (status.restart_requested) {
    chip = { label: "等待重启", tone: "warn" };
  } else if (status.has_update && status.can_apply) {
    chip = { label: "发现新版本", tone: "warn" };
  } else if (status.has_update) {
    chip = { label: "有新版本但暂不可更新", tone: "error" };
  } else {
    chip = { label: "已是最新版本", tone: "ok" };
  }
  if (chipEl) {
    chipEl.textContent = chip.label;
    chipEl.className = `status-chip is-${chip.tone}`;
  }

  const messageEl = document.getElementById("update-message");
  if (messageEl) {
    const message = status.message || status.blocked_reason || status.error || "";
    if (message) {
      messageEl.textContent = message;
      messageEl.classList.toggle("is-error", !!status.error && !status.ok);
    } else if (status.has_update) {
      messageEl.textContent = `当前版本 ${status.current_version || "-"}，可更新到 ${status.latest_tag || "-"}。`;
      messageEl.classList.remove("is-error");
    } else {
      messageEl.textContent = "当前已是最新版本。";
      messageEl.classList.remove("is-error");
    }
  }

  const applyErrorEl = document.getElementById("update-apply-error");
  if (applyErrorEl) {
    const applyError = String(status.last_apply_error || "").trim();
    if (applyError) {
      applyErrorEl.textContent = `上次更新失败：${applyError}`;
      applyErrorEl.classList.remove("is-hidden");
    } else {
      applyErrorEl.textContent = "";
      applyErrorEl.classList.add("is-hidden");
    }
  }

  renderUpdateProgress(status.progress);

  const confirmBtn = document.getElementById("confirm-update-btn");
  if (confirmBtn && confirmBtn.dataset.busy !== "1") {
    confirmBtn.disabled = !status.can_apply || updateBusy || !!status.restart_requested;
  }
  const rollbackBtn = document.getElementById("rollback-update-btn");
  if (rollbackBtn && rollbackBtn.dataset.busy !== "1") {
    rollbackBtn.disabled = !status.can_rollback || updateBusy || !!status.restart_requested;
    rollbackBtn.textContent =
      status.can_rollback && status.rollback_version
        ? `回退到 ${status.rollback_version}`
        : "回退到上一版本";
  }
}

function renderUpdateProgress(progress) {
  const box = document.getElementById("update-progress");
  if (!box || !progress) {
    return;
  }
  const stage = String(progress.stage || "idle");
  const active = !!progress.active;
  const visible = active || stage === "failed" || stage === "restarting";
  box.classList.toggle("is-hidden", !visible);
  box.classList.toggle("is-error", stage === "failed");
  if (!visible) {
    return;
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
  setText("update-progress-stage", stageLabels[stage] || "更新状态");
  const downloaded = Number(progress.downloaded_bytes || 0);
  const total = Number(progress.total_bytes || 0);
  const percentText =
    stage === "downloading" && total > 0
      ? `${percent}%（${formatBytes(downloaded)} / ${formatBytes(total)}）`
      : `${percent}%`;
  setText("update-progress-percent", percentText);
  const fill = document.getElementById("update-progress-fill");
  if (fill) {
    fill.style.width = `${percent}%`;
  }
  const detail = String(progress.message || "").trim();
  const detailEl = document.getElementById("update-progress-detail");
  if (detailEl) {
    detailEl.textContent = detail || "正在处理，请稍候...";
  }
}

function normalizeVersionText(value) {
  return String(value || "").trim().replace(/^v/i, "");
}

async function waitForRestartAndReload(expectedVersion, maxWaitMs = 90000) {
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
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
          showToast("应用已重启并运行目标版本，正在刷新页面", "success", "更新完成");
          setTimeout(() => window.location.reload(), 800);
          return;
        }
      }
    } catch (error) {
      // 服务重启期间连接失败属于预期情况，继续等待。
    }
    await sleep(2000);
  }
  showToast("应用重启时间较长，请稍后手动刷新页面", "warning");
}

function startUpdateProgressPolling() {
  const timer = setInterval(async () => {
    try {
      const progress = await api("/api/update/progress");
      renderUpdateProgress(progress);
    } catch (error) {
      // 应用重启期间接口不可用属于预期情况。
    }
  }, 600);
  return () => clearInterval(timer);
}

async function refreshUpdateStatus() {
  const status = await api("/api/update/status");
  renderUpdateStatus(status);
  return status;
}

async function refreshCloneSettings() {
  const settings = await api("/api/settings/clone");
  const md5Toggle = document.getElementById("md5-mutation-enabled");
  const concurrencyInput = document.getElementById("download-group-concurrency");
  const tempDirEl = document.getElementById("download-temp-dir");
  if (md5Toggle) {
    md5Toggle.checked = !!settings.md5_mutation_enabled;
  }
  if (concurrencyInput) {
    concurrencyInput.value = String(settings.download_group_concurrency ?? 2);
  }
  if (tempDirEl) {
    const raw = (settings.download_temp_dir || "").trim();
    tempDirEl.textContent = raw || "系统默认临时目录";
  }
}

function setBotAdminInputError(message = "") {
  const el = document.getElementById("bot-admin-input-error");
  const input = document.getElementById("bot-admin-user-id");
  if (el) {
    el.textContent = message;
    el.classList.toggle("is-hidden", !message);
  }
  if (input) {
    input.setAttribute("aria-invalid", message ? "true" : "false");
  }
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

function renderBotAdmins(payload) {
  const admins = Array.isArray(payload && payload.admins) ? payload.admins : [];
  const parsedCount = Number(payload && payload.count);
  botAdminCount = Number.isFinite(parsedCount) ? parsedCount : admins.length;
  setText("bot-admin-count", String(botAdminCount));

  const container = document.getElementById("bot-admin-list");
  if (!container) {
    return;
  }
  container.innerHTML = "";
  botAdminUserIds.clear();
  if (admins.length === 0) {
    renderEmptyState(container, "暂无 Bot 管理员，可在环境变量 ADMIN_IDS 中配置或在上方添加。");
    return;
  }

  for (const item of admins) {
    const userId = String(item && item.user_id ? item.user_id : "");
    if (userId) {
      botAdminUserIds.add(userId);
    }
    const fromEnv = !!(item && (item.from_env || item.source === "env"));
    const sourceLabel = fromEnv ? "环境变量" : "面板添加";
    const sourceTone = fromEnv ? "info" : "ok";

    const li = document.createElement("li");
    li.className = "entity-card";

    const main = document.createElement("div");
    main.className = "entity-main";
    const heading = document.createElement("div");
    heading.className = "entity-heading";
    const title = document.createElement("strong");
    title.className = "entity-title";
    title.textContent = userId;
    heading.appendChild(title);
    heading.insertAdjacentHTML("beforeend", statusChip(sourceLabel, sourceTone));
    main.appendChild(heading);

    const actions = document.createElement("div");
    actions.className = "entity-actions";
    const deleteBtn = document.createElement("button");
    deleteBtn.type = "button";
    deleteBtn.className = "btn-danger btn-sm";
    deleteBtn.textContent = "删除";
    deleteBtn.addEventListener("click", async () => {
      const isLastAdmin = botAdminCount <= 1;
      const details = [
        "删除后该用户将立即失去 Bot 管理权限，正在进行的登录或扫码流程会被取消。",
      ];
      if (isLastAdmin) {
        details.push("这是最后一位 Bot 管理员；仍可从 Web 面板重新添加恢复。");
      }
      if (fromEnv) {
        details.push("该管理员来源为环境变量 ADMIN_IDS；重启后仍保持移除，重新添加可恢复。");
      }
      const confirmed = await askConfirm(
        "删除 Bot 管理员",
        `确认删除 Bot 管理员 ${userId} 吗？`,
        details,
        "确认删除",
        "danger"
      );
      if (!confirmed) {
        return;
      }
      try {
        setButtonBusy(deleteBtn, true, "删除中...");
        const result = await api(`/api/settings/bot-admins/${encodeURIComponent(userId)}`, {
          method: "DELETE",
        });
        if (result && Array.isArray(result.admins)) {
          renderBotAdmins(result);
        } else {
          await refreshBotAdmins();
        }
        if (result && result.removed === false) {
          showToast("该用户已不是 Bot 管理员", "info");
        } else {
          showToast(`已删除 Bot 管理员 ${userId}`, "success");
        }
      } catch (error) {
        showError(error, "删除 Bot 管理员失败");
        try {
          await refreshBotAdmins();
        } catch (refreshError) {
          // 保留原始错误提示。
        }
      } finally {
        setButtonBusy(deleteBtn, false);
      }
    });
    actions.appendChild(deleteBtn);

    li.appendChild(main);
    li.appendChild(actions);
    container.appendChild(li);
  }
}

async function refreshBotAdmins() {
  const payload = await api("/api/settings/bot-admins");
  renderBotAdmins(payload);
}

async function addBotAdmin() {
  const input = document.getElementById("bot-admin-user-id");
  const button = document.getElementById("add-bot-admin-btn");
  if (!input || !button || button.disabled) {
    return;
  }
  const normalized = normalizeBotAdminUserId(input.value);
  if (!normalized.ok) {
    setBotAdminInputError(normalized.message);
    input.focus();
    return;
  }
  setBotAdminInputError("");
  const userId = normalized.userId;
  if (botAdminUserIds.has(userId)) {
    setBotAdminInputError("该 Telegram 用户 ID 已是 Bot 管理员");
    input.focus();
    return;
  }
  const confirmed = await askConfirm(
    "添加 Bot 管理员",
    `确认将 Telegram 用户 ${userId} 添加为 Bot 管理员吗？`,
    ["添加后该用户可在 Telegram 私聊 Bot 登录并管理任务、更新。"],
    "确认添加",
    "primary"
  );
  if (!confirmed) {
    return;
  }
  try {
    setButtonBusy(button, true, "添加中...");
    const result = await api("/api/settings/bot-admins", {
      method: "POST",
      body: JSON.stringify({ user_id: userId }),
    });
    input.value = "";
    setBotAdminInputError("");
    if (result && Array.isArray(result.admins)) {
      renderBotAdmins(result);
    } else {
      await refreshBotAdmins();
    }
    showToast(`已添加 Bot 管理员 ${userId}`, "success");
  } catch (error) {
    const errorMessage = error && error.message ? error.message : String(error || "未知错误");
    if (errorMessage.includes("Telegram 用户 ID") || errorMessage.includes("已是 Bot 管理员")) {
      setBotAdminInputError(errorMessage);
      input.focus();
    } else {
      showError(error, "添加 Bot 管理员失败");
    }
    try {
      await refreshBotAdmins();
    } catch (refreshError) {
      // 保留原始错误提示。
    }
  } finally {
    setButtonBusy(button, false);
  }
}

function renderEmptyState(container, text, tagName = "li") {
  const item = document.createElement(tagName);
  item.className = "empty-state";
  item.textContent = text;
  container.appendChild(item);
}

async function refreshSourceGroups() {
  const [list, settings] = await Promise.all([
    api("/api/source-groups"),
    api("/api/settings/clone"),
  ]);
  const globalMd5 = !!settings.md5_mutation_enabled;
  updateOverviewCount("overview-source-count", list.length);

  const container = document.getElementById("source-group-list");
  if (!container) {
    return;
  }
  container.innerHTML = "";
  if (list.length === 0) {
    renderEmptyState(container, "暂无任务组，请在上方输入超级群并添加。");
  }

  const existingIds = new Set();
  for (const item of list) {
    existingIds.add(Number(item.id));
    const override = item.md5_mutation_override;
    let md5Text = `跟随全局（${globalMd5 ? "开" : "关"}）`;
    let md5Tone = "muted";
    let md5Next = "on";
    if (override === null || typeof override === "undefined") {
      md5Text = `跟随全局（${globalMd5 ? "开" : "关"}）`;
      md5Tone = "muted";
      md5Next = "on";
    } else if (Number(override) === 1 || override === true) {
      md5Text = "强制开启";
      md5Tone = "warn";
      md5Next = "off";
    } else {
      md5Text = "强制关闭";
      md5Tone = "info";
      md5Next = "inherit";
    }

    const isSelected = Number(currentSourceId) === Number(item.id);
    const li = document.createElement("li");
    li.className = `entity-card${isSelected ? " is-active" : ""}`;
    li.innerHTML = `
      <div class="entity-main">
        <div class="entity-heading">
          <strong class="entity-title">${escapeHtml(item.title || "未命名任务组")}</strong>
          ${statusChip(item.enabled ? "启用中" : "已停用", item.enabled ? "ok" : "muted")}
          ${statusChip(`MD5：${md5Text}`, md5Tone)}
        </div>
        <p class="entity-meta">群组 ID：${escapeHtml(item.chat_id)} · 记录 ID：${escapeHtml(item.id)}</p>
      </div>
      <div class="entity-actions">
        <button type="button" class="btn-secondary btn-sm" data-action="select" data-id="${escapeHtml(item.id)}">${isSelected ? "已选择" : "选择"}</button>
        <button type="button" class="btn-secondary btn-sm" data-action="sync" data-id="${escapeHtml(item.id)}">同步话题</button>
        <button type="button" class="btn-secondary btn-sm" data-action="toggle" data-id="${escapeHtml(item.id)}" data-enabled="${item.enabled ? 0 : 1}">
          ${item.enabled ? "停用" : "启用"}
        </button>
        <button type="button" class="btn-secondary btn-sm" data-action="md5" data-id="${escapeHtml(item.id)}" data-mode="${md5Next}">切换 MD5 策略</button>
        <button type="button" class="btn-danger btn-sm" data-action="delete" data-id="${escapeHtml(item.id)}">删除</button>
      </div>
    `;
    container.appendChild(li);
  }

  if (currentSourceId && !existingIds.has(Number(currentSourceId))) {
    currentSourceId = null;
    setText("current-source-id", "未选择");
    const topicsBody = document.getElementById("topics-body");
    if (topicsBody) {
      topicsBody.innerHTML = "";
    }
    updateOverviewCount("overview-topic-count", 0);
  }

  container.querySelectorAll("button[data-action]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = Number(btn.dataset.id);
      const action = btn.dataset.action;
      try {
        if (action === "select") {
          currentSourceId = id;
          setText("current-source-id", String(id));
          await refreshTopics();
          document.getElementById("section-topics-bindings")?.scrollIntoView({
            behavior: "smooth",
            block: "start",
          });
        } else if (action === "sync") {
          setButtonBusy(btn, true, "同步中...");
          const result = await api(`/api/source-groups/${id}/sync-topics`, { method: "POST" });
          if (Number(currentSourceId) === id) {
            await refreshTopics();
          }
          await refreshSourceGroups();
          const summary = `共发现 ${result.total ?? 0} 个话题，标题变更 ${result.changed ?? 0} 个。`;
          const samples = result.changed_samples || [];
          if (samples.length > 0) {
            const details = samples
              .slice(0, 5)
              .map((x) => `话题 #${x.topic_id}：${x.old_title || "（空）"} → ${x.new_title || "（空）"}`);
            await showInfo("话题同步完成", summary, details);
          } else {
            showToast(summary, "success", "话题同步完成");
          }
        } else if (action === "toggle") {
          const enabled = Number(btn.dataset.enabled) === 1;
          setButtonBusy(btn, true, enabled ? "启用中..." : "停用中...");
          await api(`/api/source-groups/${id}/enabled`, {
            method: "POST",
            body: JSON.stringify({ enabled }),
          });
          await refreshSourceGroups();
          showToast(enabled ? "任务组已启用" : "任务组已停用", "success");
        } else if (action === "md5") {
          const mode = String(btn.dataset.mode || "inherit");
          setButtonBusy(btn, true, "切换中...");
          await api(`/api/source-groups/${id}/md5-override`, {
            method: "POST",
            body: JSON.stringify({ mode }),
          });
          await refreshSourceGroups();
          const modeLabel = mode === "on" ? "强制开启" : mode === "off" ? "强制关闭" : "跟随全局";
          showToast(`MD5 策略已切换为：${modeLabel}`, "success");
        } else if (action === "delete") {
          const confirmed = await askConfirm(
            "删除任务组",
            `确认删除任务组 #${id} 吗？该操作不可撤销。`,
            ["将同时删除该任务组下的话题、频道绑定、封禁记录与恢复队列。"],
            "确认删除",
            "danger"
          );
          if (!confirmed) {
            return;
          }
          setButtonBusy(btn, true, "删除中...");
          const result = await api(`/api/source-groups/${id}`, { method: "DELETE" });
          if (Number(currentSourceId) === id) {
            currentSourceId = null;
            setText("current-source-id", "未选择");
            const topicsBody = document.getElementById("topics-body");
            if (topicsBody) {
              topicsBody.innerHTML = "";
            }
            updateOverviewCount("overview-topic-count", 0);
          }
          await Promise.all([
            refreshSourceGroups(),
            refreshBindings(),
            refreshBanned(),
            refreshQueue(),
          ]);
          await showInfo("任务组已删除", `任务组 #${id} 已删除。`, [
            `已删除话题：${result.topics || 0} 个`,
            `已删除绑定：${result.topic_bindings || 0} 个`,
            `已删除封禁记录：${result.banned_channels || 0} 条`,
            `已删除恢复任务：${result.recovery_queue || 0} 个`,
          ]);
        }
      } catch (error) {
        showError(error, "任务组操作失败");
      } finally {
        setButtonBusy(btn, false);
      }
    });
  });
}

async function refreshTopics() {
  const body = document.getElementById("topics-body");
  if (!body) {
    return;
  }
  body.innerHTML = "";
  if (!currentSourceId) {
    updateOverviewCount("overview-topic-count", 0);
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 5;
    td.className = "empty-cell";
    td.textContent = "请先在“超级群任务组”中选择一个任务组。";
    tr.appendChild(td);
    body.appendChild(tr);
    return;
  }

  const [topics, bindings] = await Promise.all([
    api(`/api/topics?source_group_id=${currentSourceId}`),
    api(`/api/bindings?source_group_id=${currentSourceId}`),
  ]);
  updateOverviewCount("overview-topic-count", topics.length);

  if (topics.length === 0) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 5;
    td.className = "empty-cell";
    td.textContent = "当前任务组暂无话题，请点击“同步当前任务组话题”。";
    tr.appendChild(td);
    body.appendChild(tr);
    return;
  }

  const bindingMap = new Map();
  for (const b of bindings) {
    bindingMap.set(String(b.topic_id), b);
  }

  for (const topic of topics) {
    const tr = document.createElement("tr");
    const binding = bindingMap.get(String(topic.topic_id));
    const avatarConfigured = !!(topic.avatar_path && String(topic.avatar_path).trim());
    const avatarUrl = avatarConfigured
      ? `/api/topics/${currentSourceId}/${topic.topic_id}/avatar?v=${encodeURIComponent(
          topic.avatar_updated_at || topic.updated_at || ""
        )}`
      : "";
    const channelValue = binding ? binding.channel_chat_id : "";
    const bindingMeta = binding
      ? `<small class="binding-meta">${statusChip(binding.active ? "生效中" : "已停用", binding.active ? "ok" : "muted")} ${escapeHtml(binding.channel_title || "")}</small>`
      : "";

    tr.innerHTML = `
      <td class="cell-id">#${escapeHtml(topic.topic_id)}</td>
      <td>${escapeHtml(topic.title)}</td>
      <td>
        <label class="switch-inline">
          <input type="checkbox" ${topic.enabled ? "checked" : ""} data-topic-id="${escapeHtml(topic.topic_id)}" data-type="enabled" />
          <span>${topic.enabled ? "启用" : "停用"}</span>
        </label>
      </td>
      <td>
        <div class="cell-form">
          <input placeholder="频道 ID / @用户名 / 链接" data-topic-id="${escapeHtml(topic.topic_id)}" data-type="channel" value="${escapeHtml(channelValue)}" />
          <div class="table-actions">
            <button type="button" class="btn-sm" data-topic-id="${escapeHtml(topic.topic_id)}" data-type="bind">绑定</button>
            <button type="button" class="btn-secondary btn-sm" data-topic-id="${escapeHtml(topic.topic_id)}" data-type="unbind" ${binding ? "" : "disabled"}>解除绑定</button>
            <button type="button" class="btn-secondary btn-sm" data-topic-id="${escapeHtml(topic.topic_id)}" data-type="start-recovery">开始恢复</button>
          </div>
          ${bindingMeta}
        </div>
      </td>
      <td>
        <div class="cell-avatar">
          <small>${avatarConfigured ? "已配置头像" : "未配置头像"}</small>
          ${avatarConfigured ? `<img class="topic-avatar-preview" src="${escapeHtml(avatarUrl)}" alt="话题头像预览" />` : ""}
          <input type="file" accept="image/*" data-topic-id="${escapeHtml(topic.topic_id)}" data-type="avatar-file" aria-label="选择话题头像" />
          <div class="table-actions">
            <button type="button" class="btn-sm" data-topic-id="${escapeHtml(topic.topic_id)}" data-type="upload-avatar">上传头像</button>
            <button type="button" class="btn-secondary btn-sm" data-topic-id="${escapeHtml(topic.topic_id)}" data-type="clear-avatar" ${avatarConfigured ? "" : "disabled"}>清空头像</button>
          </div>
        </div>
      </td>
    `;

    body.appendChild(tr);
  }

  body.querySelectorAll("input[data-type='enabled']").forEach((checkbox) => {
    checkbox.addEventListener("change", async () => {
      const topicId = Number(checkbox.dataset.topicId);
      const enabled = checkbox.checked;
      checkbox.disabled = true;
      try {
        await api(`/api/topics/${currentSourceId}/${topicId}/enabled`, {
          method: "POST",
          body: JSON.stringify({ enabled }),
        });
        const label = checkbox.parentElement?.querySelector("span");
        if (label) {
          label.textContent = enabled ? "启用" : "停用";
        }
        showToast(`话题 #${topicId} 已${enabled ? "启用" : "停用"}`, "success");
      } catch (error) {
        checkbox.checked = !enabled;
        showError(error, "切换话题启用状态失败");
      } finally {
        checkbox.disabled = false;
      }
    });
  });

  body.querySelectorAll("button[data-type='bind']").forEach((button) => {
    button.addEventListener("click", async () => {
      const topicId = Number(button.dataset.topicId);
      const input = body.querySelector(`input[data-type='channel'][data-topic-id='${topicId}']`);
      const channelRef = ((input && input.value) || "").trim();
      if (!requireText(channelRef, "请输入频道 ID、@用户名或链接", input)) {
        return;
      }
      try {
        setButtonBusy(button, true, "绑定中...");
        const result = await api("/api/bindings", {
          method: "POST",
          body: JSON.stringify({
            source_group_id: currentSourceId,
            topic_id: topicId,
            channel_ref: channelRef,
          }),
        });
        await refreshBindings();
        await refreshTopics();
        const cleanup = result.cleanup || {};
        const queueDeleted = Number(cleanup.queue_deleted || 0);
        const runningStopped = Number(cleanup.running_marked_stopping || 0);
        if (queueDeleted > 0 || runningStopped > 0) {
          await showInfo("绑定成功", `话题 #${topicId} 已绑定到目标频道。`, [
            `已清理旧恢复任务：${queueDeleted} 个`,
            `已标记停止的运行中任务：${runningStopped} 个`,
          ]);
        } else {
          showToast(`话题 #${topicId} 绑定成功`, "success");
        }
      } catch (error) {
        showError(error, "绑定频道失败");
      } finally {
        setButtonBusy(button, false);
      }
    });
  });

  body.querySelectorAll("button[data-type='start-recovery']").forEach((button) => {
    button.addEventListener("click", async () => {
      const topicId = Number(button.dataset.topicId);
      const input = body.querySelector(`input[data-type='channel'][data-topic-id='${topicId}']`);
      const channelRef = ((input && input.value) || "").trim();
      if (!requireText(channelRef, "请先输入并绑定频道 ID、@用户名或链接", input)) {
        return;
      }
      const confirmed = await askConfirm(
        "开始恢复任务",
        `确认为话题 #${topicId} 创建恢复任务吗？`,
        [`目标频道：${channelRef}`, "任务创建后将由后台自动执行。"],
        "开始恢复",
        "primary"
      );
      if (!confirmed) {
        return;
      }
      try {
        setButtonBusy(button, true, "创建中...");
        await api("/api/queue/recovery/manual-start", {
          method: "POST",
          body: JSON.stringify({
            source_group_id: currentSourceId,
            topic_id: topicId,
            channel_ref: channelRef,
            run_now: false,
          }),
        });
        await refreshQueue();
        await refreshBindings();
        await refreshStandby();
        await refreshTopics();
        showToast(`已为话题 #${topicId} 创建恢复任务，后台将自动执行`, "success");
      } catch (error) {
        showError(error, "创建恢复任务失败");
      } finally {
        setButtonBusy(button, false);
      }
    });
  });

  body.querySelectorAll("button[data-type='unbind']").forEach((button) => {
    button.addEventListener("click", async () => {
      const topicId = Number(button.dataset.topicId);
      const confirmed = await askConfirm(
        "解除绑定",
        `确认解除话题 #${topicId} 的频道绑定吗？`,
        ["解除后会同时清理该话题相关的封禁记录与未执行恢复任务。"],
        "解除绑定",
        "danger"
      );
      if (!confirmed) {
        return;
      }
      try {
        setButtonBusy(button, true, "解除中...");
        const result = await api(`/api/bindings/${currentSourceId}/${topicId}`, {
          method: "DELETE",
        });
        await refreshQueue();
        await refreshBanned();
        await refreshBindings();
        await refreshTopics();

        const removed = result.removed || {};
        const cleanup = result.cleanup || {};
        await showInfo("解除绑定成功", `话题 #${topicId} 已解除频道绑定。`, [
          `原频道：${removed.channel_chat_id || "-"}`,
          `清理封禁记录：${Number(cleanup.banned_deleted || 0)} 条`,
          `删除恢复任务：${Number(cleanup.queue_deleted || 0)} 个`,
          `停止运行中任务：${Number(cleanup.running_marked_stopping || 0)} 个`,
        ]);
      } catch (error) {
        showError(error, "解除绑定失败");
      } finally {
        setButtonBusy(button, false);
      }
    });
  });

  body.querySelectorAll("button[data-type='upload-avatar']").forEach((button) => {
    button.addEventListener("click", async () => {
      const topicId = Number(button.dataset.topicId);
      const input = body.querySelector(`input[data-type='avatar-file'][data-topic-id='${topicId}']`);
      const file = input && input.files && input.files.length > 0 ? input.files[0] : null;
      if (!file) {
        showToast("请先选择头像图片", "warning");
        if (input) {
          input.focus();
        }
        return;
      }
      if (file.type && !file.type.startsWith("image/")) {
        showToast("请选择图片格式的文件作为头像", "warning");
        input.focus();
        return;
      }
      if (file.size > 15 * 1024 * 1024) {
        showToast("头像文件过大，请控制在 15MB 内", "warning");
        input.focus();
        return;
      }

      try {
        setButtonBusy(button, true, "上传中...");
        const formData = new FormData();
        formData.append("avatar", file);
        await api(`/api/topics/${currentSourceId}/${topicId}/avatar`, {
          method: "POST",
          body: formData,
        });
        showToast("头像已保存，绑定或恢复频道时自动应用", "success");
        await refreshTopics();
      } catch (error) {
        showError(error, "上传头像失败");
      } finally {
        setButtonBusy(button, false);
      }
    });
  });

  body.querySelectorAll("button[data-type='clear-avatar']").forEach((button) => {
    button.addEventListener("click", async () => {
      const topicId = Number(button.dataset.topicId);
      const confirmed = await askConfirm(
        "清空头像",
        `确认清空话题 #${topicId} 的头像配置吗？`,
        ["已上传的头像文件会被删除，频道现有头像不会被立即修改。"],
        "清空头像",
        "danger"
      );
      if (!confirmed) {
        return;
      }
      try {
        setButtonBusy(button, true, "清空中...");
        await api(`/api/topics/${currentSourceId}/${topicId}/avatar`, { method: "DELETE" });
        await refreshTopics();
        showToast(`话题 #${topicId} 的头像配置已清空`, "success");
      } catch (error) {
        showError(error, "清空头像失败");
      } finally {
        setButtonBusy(button, false);
      }
    });
  });
}

async function refreshStandby() {
  const list = await api("/api/channels/standby");
  updateOverviewCount("overview-standby-count", list.length);

  const container = document.getElementById("standby-list");
  if (!container) {
    return;
  }
  container.innerHTML = "";
  const validIds = new Set(list.map((item) => Number(item.chat_id)));

  for (const chatId of Array.from(selectedStandbyIds)) {
    if (!validIds.has(chatId)) {
      selectedStandbyIds.delete(chatId);
    }
  }

  if (list.length === 0) {
    renderEmptyState(container, "备用频道池为空，可在上方批量添加频道。");
  }

  for (const item of list) {
    const chatId = Number(item.chat_id);
    const li = document.createElement("li");
    li.className = "entity-card";

    const label = document.createElement("label");
    label.className = "check-inline standby-check";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.checked = selectedStandbyIds.has(chatId);
    checkbox.setAttribute("aria-label", `选择备用频道 ${chatId}`);
    checkbox.addEventListener("change", () => {
      if (checkbox.checked) {
        selectedStandbyIds.add(chatId);
      } else {
        selectedStandbyIds.delete(chatId);
      }
      updateStandbySelectedCount();
    });
    const titleSpan = document.createElement("strong");
    titleSpan.className = "entity-title";
    titleSpan.textContent = item.title || `频道 ${chatId}`;
    label.appendChild(checkbox);
    label.appendChild(titleSpan);

    const main = document.createElement("div");
    main.className = "entity-main";
    main.appendChild(label);
    const meta = document.createElement("p");
    meta.className = "entity-meta";
    meta.textContent = `频道 ID：${chatId}`;
    main.appendChild(meta);

    const actions = document.createElement("div");
    actions.className = "entity-actions";
    const deleteBtn = document.createElement("button");
    deleteBtn.type = "button";
    deleteBtn.className = "btn-danger btn-sm";
    deleteBtn.textContent = "删除";
    deleteBtn.addEventListener("click", async () => {
      const confirmed = await askConfirm(
        "删除备用频道",
        `确认删除备用频道 ${chatId} 吗？`,
        [],
        "确认删除",
        "danger"
      );
      if (!confirmed) {
        return;
      }
      try {
        setButtonBusy(deleteBtn, true, "删除中...");
        await api(`/api/channels/standby/${chatId}`, { method: "DELETE" });
        selectedStandbyIds.delete(chatId);
        await refreshStandby();
        showToast("备用频道已删除", "success");
      } catch (error) {
        showError(error, "删除备用频道失败");
      } finally {
        setButtonBusy(deleteBtn, false);
      }
    });
    actions.appendChild(deleteBtn);

    li.appendChild(main);
    li.appendChild(actions);
    container.appendChild(li);
  }

  updateStandbySelectedCount();
}

async function refreshBindings() {
  const list = await api("/api/bindings");
  updateOverviewCount("overview-binding-count", list.length);

  const container = document.getElementById("binding-list");
  if (!container) {
    return;
  }
  container.innerHTML = "";
  if (list.length === 0) {
    renderEmptyState(container, "暂无频道绑定。");
    return;
  }
  for (const item of list) {
    const li = document.createElement("li");
    li.className = "entity-card";
    li.innerHTML = `
      <div class="entity-main">
        <div class="entity-heading">
          <strong class="entity-title">${escapeHtml(item.topic_title || `话题 #${item.topic_id}`)}</strong>
          ${statusChip(item.active ? "生效中" : "已停用", item.active ? "ok" : "muted")}
        </div>
        <p class="entity-meta">任务组：${escapeHtml(item.source_title || item.source_group_id)} · 频道：${escapeHtml(item.channel_title || "未知频道")}（${escapeHtml(item.channel_chat_id)}）</p>
      </div>
    `;
    container.appendChild(li);
  }
}

async function refreshBanned() {
  const list = await api("/api/channels/banned");
  updateOverviewCount("overview-banned-count", list.length);

  const container = document.getElementById("banned-list");
  if (!container) {
    return;
  }
  container.innerHTML = "";
  if (list.length === 0) {
    renderEmptyState(container, "暂无封禁频道记录。");
    return;
  }
  for (const item of list) {
    const li = document.createElement("li");
    li.className = "entity-card";
    const sourceLabel = item.source_title || `任务组 #${item.source_group_id}`;
    const topicLabel = item.topic_title || `话题 #${item.topic_id}`;
    const channelLabel = item.channel_title || "未知频道";
    li.innerHTML = `
      <div class="entity-main">
        <div class="entity-heading">
          <strong class="entity-title">${escapeHtml(channelLabel)}</strong>
          ${statusChip("已封禁", "error")}
        </div>
        <p class="entity-meta">任务组：${escapeHtml(sourceLabel)} · 话题：${escapeHtml(topicLabel)} · 频道 ID：${escapeHtml(item.channel_chat_id)}</p>
        <p class="entity-meta">检测时间：${escapeHtml(formatDateTime(item.detected_at))}</p>
        <p class="entity-error">原因：${escapeHtml(item.reason || "频道不可访问")}</p>
      </div>
    `;
    container.appendChild(li);
  }
}

async function runQueueAction(item, action, button) {
  const id = Number(item.id);
  if (!id) {
    return;
  }

  let path = "";
  let options = { method: "POST" };
  let successMessage = "";
  if (action === "run") {
    path = `/api/queue/recovery/${id}/run-once`;
    successMessage = `任务 #${id} 已执行`;
  } else if (action === "continue") {
    path = `/api/queue/recovery/${id}/continue`;
    options.body = JSON.stringify({ run_now: true });
    successMessage = `任务 #${id} 已从断点继续执行`;
  } else if (action === "restart") {
    const confirmed = await askConfirm(
      "从头重新执行任务",
      `确认从头重新执行恢复任务 #${id} 吗？`,
      ["该操作会忽略已有断点，可能产生重复克隆。"],
      "从头重跑",
      "danger"
    );
    if (!confirmed) {
      return;
    }
    path = `/api/queue/recovery/${id}/restart`;
    options.body = JSON.stringify({ run_now: true });
    successMessage = `任务 #${id} 已从头开始执行`;
  } else if (action === "stop") {
    const confirmed = await askConfirm(
      "停止恢复任务",
      `确认停止恢复任务 #${id} 吗？`,
      ["停止后会保留当前断点，可稍后继续执行。"],
      "停止任务",
      "danger"
    );
    if (!confirmed) {
      return;
    }
    path = `/api/queue/recovery/${id}/stop`;
    successMessage = `已请求停止任务 #${id}`;
  } else if (action === "delete") {
    const confirmed = await askConfirm(
      "删除恢复任务",
      `确认删除恢复任务 #${id} 吗？`,
      ["删除后无法恢复该任务的执行进度。"],
      "确认删除",
      "danger"
    );
    if (!confirmed) {
      return;
    }
    path = `/api/queue/recovery/${id}`;
    options = { method: "DELETE" };
    successMessage = `任务 #${id} 已删除`;
  } else {
    return;
  }

  try {
    setButtonBusy(button, true, "处理中...");
    const result = await api(path, options);
    await refreshQueue();
    await refreshBindings();
    await refreshStandby();
    if (currentSourceId) {
      await refreshTopics();
    }
    const outcome = result && result.outcome ? String(result.outcome) : "";
    if (outcome) {
      const toastTypeMap = {
        done: "success",
        stopped: "warning",
        failed_retry: "error",
        failed_final: "error",
        waiting_standby: "warning",
        none: "warning",
        not_run: "info",
      };
      showToast(result.message || successMessage, toastTypeMap[outcome] || "success");
    } else {
      showToast((result && result.message) || successMessage, "success");
    }
  } catch (error) {
    showError(error, "恢复任务操作失败");
  } finally {
    setButtonBusy(button, false);
  }
}

async function refreshQueue() {
  const list = await api("/api/queue/recovery");
  updateOverviewCount("overview-queue-count", list.length);

  const container = document.getElementById("queue-list");
  if (!container) {
    return;
  }
  container.innerHTML = "";
  if (list.length === 0) {
    renderEmptyState(container, "恢复队列为空。");
    return;
  }

  for (const item of list) {
    const li = document.createElement("li");
    li.className = "entity-card queue-card";

    const status = String(item.status || "");
    const meta = QUEUE_STATUS_META[status] || { label: status || "未知状态", tone: "muted" };
    const canContinue = ["failed", "pending", "stopped", "waiting_standby"].includes(status);
    const canRun = ["pending", "waiting_standby"].includes(status);
    const canStop = ["running", "pending", "stopping", "waiting_standby"].includes(status);
    const canDelete = !["running", "stopping"].includes(status);
    const canRestart = !["done", "running", "stopping"].includes(status);

    const newChannelText = item.new_channel_chat_id
      ? `${item.new_channel_title || "未知频道"}（${item.new_channel_chat_id}）`
      : "未分配";
    const oldChannelText = `${item.old_channel_title || "未知频道"}（${item.old_channel_chat_id}）`;

    li.innerHTML = `
      <div class="entity-main">
        <div class="entity-heading">
          <strong class="entity-title">恢复任务 #${escapeHtml(item.id)}</strong>
          ${statusChip(meta.label, meta.tone)}
        </div>
        <dl class="meta-list queue-meta">
          <div><dt>任务组</dt><dd>${escapeHtml(item.source_title || `#${item.source_group_id}`)}</dd></div>
          <div><dt>话题</dt><dd>${escapeHtml(item.topic_title || `#${item.topic_id}`)}</dd></div>
          <div><dt>旧频道</dt><dd>${escapeHtml(oldChannelText)}</dd></div>
          <div><dt>新频道</dt><dd>${escapeHtml(newChannelText)}</dd></div>
          <div><dt>重试次数</dt><dd>${escapeHtml(item.retry_count ?? 0)}</dd></div>
          <div><dt>克隆断点</dt><dd>${escapeHtml(item.last_cloned_message_id || 0)}</dd></div>
        </dl>
        <p class="entity-meta">创建时间：${escapeHtml(formatDateTime(item.created_at))} · 更新时间：${escapeHtml(formatDateTime(item.updated_at))}</p>
        ${item.last_error ? `<p class="entity-error">最近信息：${escapeHtml(item.last_error)}</p>` : ""}
      </div>
    `;

    const actions = document.createElement("div");
    actions.className = "entity-actions";

    const buttonDefs = [
      { action: "run", label: "执行该任务", className: "", disabled: !canRun },
      { action: "continue", label: "继续（断点）", className: "btn-secondary btn-sm", disabled: !canContinue },
      { action: "restart", label: "重跑（从头）", className: "btn-secondary btn-sm", disabled: !canRestart },
      { action: "stop", label: "停止", className: "btn-secondary btn-sm", disabled: !canStop },
      { action: "delete", label: "删除", className: "btn-danger btn-sm", disabled: !canDelete },
    ];
    for (const def of buttonDefs) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = def.label;
      btn.className = def.className || "btn-sm";
      btn.disabled = def.disabled;
      btn.addEventListener("click", async () => {
        await runQueueAction(item, def.action, btn);
      });
      actions.appendChild(btn);
    }

    li.appendChild(actions);
    container.appendChild(li);
  }
}

async function refreshAll(options = {}) {
  const { notifyErrors = false } = options;
  const tasks = [
    refreshAuthStatus,
    refreshUpdateStatus,
    refreshCloneSettings,
    refreshBotAdmins,
    refreshSourceGroups,
    refreshStandby,
    refreshBindings,
    refreshBanned,
    refreshQueue,
  ];
  const results = await Promise.allSettled(tasks.map((task) => task()));
  if (currentSourceId) {
    try {
      await refreshTopics();
    } catch (error) {
      results.push({ status: "rejected", reason: error });
    }
  }
  if (notifyErrors) {
    const failed = results.find((result) => result.status === "rejected");
    if (failed) {
      showError(failed.reason, "刷新数据失败");
    }
  }
}

async function safeRefreshAll(notifyErrors = false) {
  if (refreshBusy) {
    return;
  }
  refreshBusy = true;
  try {
    await refreshAll({ notifyErrors });
  } finally {
    refreshBusy = false;
  }
}

async function silentPollBackend() {
  const paths = [
    "/api/auth/status",
    "/api/update/status",
    "/api/queue/recovery",
    "/api/channels/banned",
  ];
  await Promise.allSettled(paths.map((path) => api(path)));
}

function setAutoPollingEnabled(enabled) {
  if (autoRefreshTimer) {
    clearInterval(autoRefreshTimer);
    autoRefreshTimer = null;
  }
  localStorage.setItem(AUTO_REFRESH_KEY, enabled ? "1" : "0");
  if (!enabled) {
    return;
  }
  autoRefreshTimer = setInterval(async () => {
    try {
      await silentPollBackend();
    } catch (error) {
      console.error(error);
    }
  }, POLL_INTERVAL_MS);
}

function initAutoPollingToggle() {
  const toggle = document.getElementById("auto-polling-toggle");
  if (!toggle) {
    return;
  }
  const saved = localStorage.getItem(AUTO_REFRESH_KEY);
  toggle.checked = saved !== "0";
  setAutoPollingEnabled(toggle.checked);
  toggle.addEventListener("change", () => {
    setAutoPollingEnabled(toggle.checked);
  });
}

function initSectionNav() {
  const nav = document.getElementById("side-nav");
  if (!nav) {
    return;
  }

  const buttons = Array.from(nav.querySelectorAll(".nav-item"));
  const sections = buttons
    .map((button) => document.getElementById(String(button.dataset.target || "")))
    .filter((x) => x);

  for (const button of buttons) {
    button.addEventListener("click", () => {
      const targetId = button.dataset.target;
      const target = document.getElementById(String(targetId || ""));
      if (!target) {
        return;
      }
      target.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  }

  if (typeof IntersectionObserver === "undefined") {
    return;
  }

  const observer = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) {
          continue;
        }
        const id = entry.target.id;
        for (const button of buttons) {
          button.classList.toggle("active", button.dataset.target === id);
        }
      }
    },
    {
      rootMargin: "-30% 0px -50% 0px",
      threshold: 0,
    }
  );

  for (const section of sections) {
    observer.observe(section);
  }
}

function wireActions() {
  document.getElementById("panel-logout-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    try {
      setButtonBusy(button, true, "正在退出...");
      await api("/api/panel-auth/logout", { method: "POST" });
      window.location.href = "/login";
    } catch (error) {
      showError(error, "退出后台失败");
      setButtonBusy(button, false);
    }
  });

  document.getElementById("send-code-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const input = document.getElementById("phone");
    const phone = input.value.trim();
    if (!requireText(phone, "请输入手机号，例如 +8613800000000", input)) {
      return;
    }
    if (phone.replace(/\D/g, "").length < 6) {
      showToast("手机号格式不正确，请输入包含国家区号的完整号码", "warning");
      input.focus();
      return;
    }
    try {
      setButtonBusy(button, true, "发送中...");
      await api("/api/auth/phone/send", {
        method: "POST",
        body: JSON.stringify({ phone }),
      });
      showToast("验证码已发送，请查看 Telegram 消息", "success");
    } catch (error) {
      showError(error, "发送验证码失败");
    } finally {
      setButtonBusy(button, false);
    }
  });

  document.getElementById("login-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const phoneInput = document.getElementById("phone");
    const codeInput = document.getElementById("code");
    const phone = phoneInput.value.trim();
    const code = codeInput.value.trim();
    const password = document.getElementById("password").value.trim();
    if (!requireText(phone, "请输入手机号", phoneInput) || !requireText(code, "请输入验证码", codeInput)) {
      return;
    }
    try {
      setButtonBusy(button, true, "登录中...");
      const result = await api("/api/auth/phone/login", {
        method: "POST",
        body: JSON.stringify({ phone, code, password: password || null }),
      });
      if (result.ok) {
        showToast("手机号登录成功", "success");
        document.getElementById("password").value = "";
      } else if (result.error) {
        showToast(result.error, result.need_password ? "warning" : "error");
        if (result.need_password) {
          const passwordInput = document.getElementById("password");
          if (passwordInput) {
            passwordInput.focus();
          }
        }
      } else {
        showToast("登录未完成，请检查验证码或账号状态", "warning");
      }
      await refreshAuthStatus();
    } catch (error) {
      showError(error, "手机号登录失败");
    } finally {
      setButtonBusy(button, false);
    }
  });

  document.getElementById("create-qr-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const qrImage = document.getElementById("qr-image");
    try {
      setButtonBusy(button, true, "生成中...");
      setText("qr-status", "正在生成登录二维码...");
      const result = await api("/api/auth/qr/create", { method: "POST" });
      currentQrSessionId = result.session_id;
      qrImage.src = `data:image/png;base64,${result.qr_image_base64}`;
      setText(
        "qr-status",
        "二维码已生成，请使用 Telegram 扫码；扫码后可直接提交二级密码，系统会自动等待最多 20 秒确认。"
      );
    } catch (error) {
      setText("qr-status", "生成二维码失败，请重试。");
      showError(error, "生成二维码失败");
    } finally {
      setButtonBusy(button, false);
    }
  });

  document.getElementById("poll-qr-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    if (!currentQrSessionId) {
      showToast("请先生成登录二维码", "warning");
      return;
    }
    try {
      setButtonBusy(button, true, "检查中...");
      const result = await api(`/api/auth/qr/poll/${currentQrSessionId}`);
      const statusMap = {
        pending: "等待扫码确认",
        authorized: "已扫码并确认登录",
        need_password: "已扫码，需要输入二步验证密码",
        expired: "二维码已过期，请重新生成",
        failed: "扫码登录失败，请重新生成二维码",
      };
      const statusLabel = statusMap[result.status] || result.status || "未知状态";
      setText("qr-status", `扫码状态：${statusLabel}`);
      if (result.status === "authorized") {
        showToast("扫码登录成功", "success");
        await refreshAuthStatus();
      } else if (result.error && result.status !== "pending") {
        showToast(result.error, result.status === "failed" || result.status === "expired" ? "error" : "warning");
      }
    } catch (error) {
      showError(error, "检查扫码状态失败");
    } finally {
      setButtonBusy(button, false);
    }
  });

  document.getElementById("qr-password-login-btn").addEventListener("click", async (event) => {
    const btn = event.currentTarget;
    if (!currentQrSessionId) {
      showToast("请先生成二维码并完成扫码", "warning");
      return;
    }

    const password = document.getElementById("password").value.trim();
    if (!password) {
      showToast("请输入二步验证密码", "warning");
      document.getElementById("password").focus();
      return;
    }

    try {
      setButtonBusy(btn, true, "处理中...");
      setText("qr-status", "正在处理：自动等待扫码确认（最多 20 秒）...");
      const result = await api("/api/auth/password/login", {
        method: "POST",
        body: JSON.stringify({ password, session_id: currentQrSessionId }),
      });

      if (result.ok) {
        setText("qr-status", "扫码状态：已通过二步验证密码完成登录");
        currentQrSessionId = null;
        showToast("扫码登录成功", "success");
        await refreshAuthStatus();
        return;
      }
      showToast(result.error || "二步验证密码登录失败", "error");
    } catch (error) {
      showError(error, "二步验证密码登录失败");
    } finally {
      setButtonBusy(btn, false);
    }
  });

  document.getElementById("add-source-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const input = document.getElementById("source-chat-ref");
    const chatRef = input.value.trim();
    if (!requireText(chatRef, "请输入超级群 ID、@用户名或 t.me 链接", input)) {
      return;
    }
    try {
      setButtonBusy(button, true, "添加中...");
      await api("/api/source-groups", {
        method: "POST",
        body: JSON.stringify({ chat_ref: chatRef }),
      });
      input.value = "";
      await refreshSourceGroups();
      showToast("任务组已添加", "success");
    } catch (error) {
      showError(error, "添加任务组失败");
    } finally {
      setButtonBusy(button, false);
    }
  });

  document.getElementById("check-update-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    try {
      setButtonBusy(button, true, "检查中...");
      const result = await api("/api/update/check", { method: "POST" });
      renderUpdateStatus(result);
      if (!result.ok) {
        showToast(result.error || "更新检查失败", "error", "检查更新失败");
      } else if (result.has_update) {
        showToast(
          `当前版本 ${result.current_version || "-"}，最新版本 ${result.latest_tag || "-"}`,
          "warning",
          "检测到新版本"
        );
      } else {
        showToast(result.message || "当前已是最新版本", "success");
      }
    } catch (error) {
      showError(error, "检查更新失败");
    } finally {
      setButtonBusy(button, false);
    }
  });

  document.getElementById("confirm-update-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    if (updateBusy) {
      return;
    }
    const confirmed = await askConfirm(
      "下载更新并重启",
      "确认下载更新包并重启应用吗？",
      ["系统会先下载并部署到持久目录，再请求容器重启。", "部署前会保留当前版本，可在更新中心回退。"],
      "开始更新",
      "primary"
    );
    if (!confirmed) {
      return;
    }
    let stopPolling = () => {};
    try {
      updateBusy = true;
      setButtonBusy(button, true, "正在更新...");
      renderUpdateProgress({
        active: true,
        stage: "preparing",
        message: "正在准备下载更新包...",
        downloaded_bytes: 0,
        total_bytes: 0,
        percent: 0,
      });
      stopPolling = startUpdateProgressPolling();
      const result = await api("/api/update/confirm", { method: "POST" });
      if (result.triggered) {
        renderUpdateProgress({
          active: true,
          stage: "restarting",
          message: "更新已部署，正在重启应用...",
          downloaded_bytes: 100,
          total_bytes: 100,
          percent: 100,
        });
        showToast("更新包已部署，应用即将重启", "success", "更新完成");
        stopPolling();
        stopPolling = () => {};
        await waitForRestartAndReload(result.latest_tag);
      } else {
        await refreshUpdateStatus();
        showToast(result.message || "当前已是最新版本", "info");
      }
    } catch (error) {
      showError(error, "更新失败");
      try {
        await refreshUpdateStatus();
      } catch (refreshError) {
        // 忽略状态刷新失败，保留原始错误提示。
      }
    } finally {
      stopPolling();
      updateBusy = false;
      setButtonBusy(button, false);
      try {
        await refreshUpdateStatus();
      } catch (error) {
        // 重启期间允许状态接口暂时失败。
      }
    }
  });

  document.getElementById("rollback-update-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    if (updateBusy) {
      return;
    }
    const rollbackTarget = (button.textContent || "").replace(/^回退到\s*/, "") || "上一版本";
    const confirmed = await askConfirm(
      "回退到上一版本",
      `确认回退到“${rollbackTarget}”并重启应用吗？`,
      ["当前版本会被替换为上一次更新前保留的备份版本。"],
      "确认回退",
      "danger"
    );
    if (!confirmed) {
      return;
    }
    let stopPolling = () => {};
    try {
      updateBusy = true;
      setButtonBusy(button, true, "正在回退...");
      renderUpdateProgress({
        active: true,
        stage: "rollback",
        message: `正在回退到 ${rollbackTarget}...`,
        downloaded_bytes: 100,
        total_bytes: 100,
        percent: 100,
      });
      stopPolling = startUpdateProgressPolling();
      const result = await api("/api/update/rollback", { method: "POST" });
      const rolledBackTo = result.rolled_back_to || rollbackTarget;
      renderUpdateProgress({
        active: true,
        stage: "restarting",
        message: `已回退到 ${rolledBackTo}，正在重启应用...`,
        downloaded_bytes: 100,
        total_bytes: 100,
        percent: 100,
      });
      showToast(`已回退到 ${rolledBackTo}，应用即将重启`, "success", "回退完成");
      stopPolling();
      stopPolling = () => {};
      await waitForRestartAndReload(rolledBackTo);
    } catch (error) {
      showError(error, "回退失败");
      try {
        await refreshUpdateStatus();
      } catch (refreshError) {
        // 忽略状态刷新失败，保留原始错误提示。
      }
    } finally {
      stopPolling();
      updateBusy = false;
      setButtonBusy(button, false);
      try {
        await refreshUpdateStatus();
      } catch (error) {
        // 重启期间允许状态接口暂时失败。
      }
    }
  });

  document.getElementById("save-clone-settings-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const md5Toggle = document.getElementById("md5-mutation-enabled");
    const concurrencyInput = document.getElementById("download-group-concurrency");
    const downloadGroupConcurrency = Number(concurrencyInput.value);
    if (!Number.isInteger(downloadGroupConcurrency) || downloadGroupConcurrency < 1 || downloadGroupConcurrency > 5) {
      showToast("下载组并发必须是 1 到 5 之间的整数", "warning");
      concurrencyInput.focus();
      return;
    }
    try {
      setButtonBusy(button, true, "保存中...");
      await api("/api/settings/clone", {
        method: "POST",
        body: JSON.stringify({
          md5_mutation_enabled: !!md5Toggle.checked,
          download_group_concurrency: downloadGroupConcurrency,
        }),
      });
      await refreshCloneSettings();
      showToast("克隆设置已保存并立即生效", "success");
    } catch (error) {
      showError(error, "保存克隆设置失败");
    } finally {
      setButtonBusy(button, false);
    }
  });

  const addBotAdminBtn = document.getElementById("add-bot-admin-btn");
  if (addBotAdminBtn) {
    addBotAdminBtn.addEventListener("click", () => {
      addBotAdmin();
    });
  }
  const botAdminInput = document.getElementById("bot-admin-user-id");
  if (botAdminInput) {
    botAdminInput.addEventListener("input", () => {
      setBotAdminInputError("");
    });
    botAdminInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        addBotAdmin();
      }
    });
  }

  document.getElementById("sync-topics-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    if (!currentSourceId) {
      showToast("请先选择一个任务组", "warning");
      return;
    }
    try {
      setButtonBusy(button, true, "同步中...");
      const result = await api(`/api/source-groups/${currentSourceId}/sync-topics`, { method: "POST" });
      await refreshTopics();
      let message = `共发现 ${result.total ?? 0} 个话题，标题变更 ${result.changed ?? 0} 个。`;
      const details = [];
      const samples = result.changed_samples || [];
      if (samples.length > 0) {
        for (const x of samples.slice(0, 5)) {
          details.push(`话题 #${x.topic_id}：${x.old_title || "（空）"} → ${x.new_title || "（空）"}`);
        }
      }
      if (details.length > 0) {
        await showInfo("话题同步完成", message, details);
      } else {
        showToast(message, "success", "话题同步完成");
      }
    } catch (error) {
      showError(error, "同步话题失败");
    } finally {
      setButtonBusy(button, false);
    }
  });

  document.getElementById("refresh-standby-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    try {
      setButtonBusy(button, true, "刷新中...");
      await api("/api/channels/refresh-standby", { method: "POST" });
      await refreshStandby();
      await refreshBindings();
      showToast("备用频道池已刷新", "success");
    } catch (error) {
      showError(error, "刷新备用频道池失败");
    } finally {
      setButtonBusy(button, false);
    }
  });

  document.getElementById("delete-selected-standby-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const chatIds = Array.from(selectedStandbyIds);
    if (chatIds.length === 0) {
      showToast("请先勾选要删除的备用频道", "warning");
      return;
    }
    const confirmed = await askConfirm(
      "批量删除备用频道",
      `确认删除选中的 ${chatIds.length} 个备用频道吗？`,
      [],
      "确认删除",
      "danger"
    );
    if (!confirmed) {
      return;
    }
    try {
      setButtonBusy(button, true, "删除中...");
      const result = await api("/api/channels/standby/delete", {
        method: "POST",
        body: JSON.stringify({ chat_ids: chatIds }),
      });
      selectedStandbyIds.clear();
      await refreshStandby();
      const failedCount = (result.failed || []).length;
      showToast(`批量删除完成：成功 ${result.removed ?? 0} 个，失败 ${failedCount} 个`, "success");
    } catch (error) {
      showError(error, "批量删除备用频道失败");
    } finally {
      setButtonBusy(button, false);
    }
  });

  document.getElementById("clear-standby-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const confirmed = await askConfirm(
      "清空备用频道池",
      "确认清空整个备用频道池吗？",
      ["正在绑定使用的频道不会被删除。"],
      "确认清空",
      "danger"
    );
    if (!confirmed) {
      return;
    }
    try {
      setButtonBusy(button, true, "清空中...");
      const result = await api("/api/channels/standby/clear", { method: "POST" });
      selectedStandbyIds.clear();
      await refreshStandby();
      showToast(`已清空备用池，删除 ${result.cleared ?? 0} 个频道`, "success");
    } catch (error) {
      showError(error, "清空备用频道池失败");
    } finally {
      setButtonBusy(button, false);
    }
  });

  document.getElementById("add-standby-batch-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const input = document.getElementById("standby-batch-input");
    const refsText = input.value.trim();
    if (!requireText(refsText, "请输入要添加的频道，一行一个", input)) {
      return;
    }
    try {
      setButtonBusy(button, true, "添加中...");
      const result = await api("/api/channels/standby/batch", {
        method: "POST",
        body: JSON.stringify({ refs_text: refsText }),
      });

      const failed = result.failed || [];
      const summary = `新增 ${result.added ?? 0} 个，更新 ${result.updated ?? 0} 个，失败 ${failed.length} 个，备用池总数 ${result.standby_count ?? 0} 个。`;
      if (failed.length > 0) {
        const details = failed.slice(0, 8).map((x) => `${x.ref}：${x.error}`);
        await showInfo("批量添加完成（部分失败）", summary, details);
      } else {
        input.value = "";
        showToast(summary, "success", "批量添加完成");
      }
      await refreshStandby();
      await refreshBindings();
    } catch (error) {
      showError(error, "批量添加备用频道失败");
    } finally {
      setButtonBusy(button, false);
    }
  });

  document.getElementById("clear-banned-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const confirmed = await askConfirm(
      "清空封禁列表",
      "确认清空全部封禁频道记录吗？",
      [],
      "确认清空",
      "danger"
    );
    if (!confirmed) {
      return;
    }
    try {
      setButtonBusy(button, true, "清空中...");
      const result = await api("/api/channels/banned/clear", { method: "POST" });
      await refreshBanned();
      showToast(`已清空封禁列表 ${result.cleared ?? 0} 条`, "success");
    } catch (error) {
      showError(error, "清空封禁列表失败");
    } finally {
      setButtonBusy(button, false);
    }
  });

  document.getElementById("run-monitor-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    try {
      setButtonBusy(button, true, "巡检中...");
      setRecoveryActionStatus("正在执行手动巡检，请稍候...", "busy");

      const result = await api("/api/queue/monitor/run-once", { method: "POST" });
      await refreshBanned();
      await refreshQueue();

      const elapsedSeconds = Number(result.elapsed_ms || 0) / 1000;
      const summary =
        `扫描 ${result.scanned ?? 0} 个频道，不可访问 ${result.unavailable ?? 0} 个，` +
        `新增入队 ${result.enqueued ?? 0} 个，已在队列 ${result.already_queued ?? 0} 个，` +
        `临时错误 ${result.transient_errors ?? 0} 个，跳过停用任务组 ${result.skipped_source_disabled ?? 0} 个`;
      setRecoveryActionStatus(`手动巡检完成（${elapsedSeconds.toFixed(1)} 秒）：${summary}`, "ok");
      showToast(summary, "success", `手动巡检完成（${elapsedSeconds.toFixed(1)} 秒）`);
    } catch (error) {
      setRecoveryActionStatus(`手动巡检失败：${error.message}`, "error");
      showError(error, "手动巡检失败");
    } finally {
      setButtonBusy(button, false);
    }
  });

  document.getElementById("run-recovery-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    try {
      setButtonBusy(button, true, "执行中...");
      setRecoveryActionStatus("正在执行一个恢复任务...", "busy");

      const result = await api("/api/queue/recovery/run-once", { method: "POST" });
      await refreshQueue();
      await refreshBindings();
      await refreshStandby();
      if (currentSourceId) {
        await refreshTopics();
      }

      const outcome = String(result.outcome || "");
      const outcomeTextMap = {
        done: "恢复任务已完成。",
        stopped: "恢复任务已停止。",
        failed_retry: "恢复任务失败，将自动重试。",
        failed_final: "恢复任务失败，已达最大重试次数。",
        waiting_standby: "没有可用备用频道，任务等待中。",
        none: "当前没有可处理的恢复任务。",
      };
      const outcomeTypeMap = {
        done: "success",
        stopped: "warning",
        failed_retry: "error",
        failed_final: "error",
        waiting_standby: "warning",
        none: "info",
      };
      const messageText = result.message || outcomeTextMap[outcome] || "恢复任务操作完成。";
      const toastType = outcomeTypeMap[outcome] || (result.processed ? "success" : "info");
      const statusLevel = outcome === "failed_retry" || outcome === "failed_final" ? "error" : "ok";
      setRecoveryActionStatus(messageText, statusLevel);
      showToast(messageText, toastType);
    } catch (error) {
      setRecoveryActionStatus(`执行恢复任务失败：${error.message}`, "error");
      showError(error, "执行恢复任务失败");
    } finally {
      setButtonBusy(button, false);
    }
  });

  document.getElementById("reset-running-queue-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const confirmed = await askConfirm(
      "重置运行中任务",
      "确认把所有运行中的恢复任务重置为待执行吗？",
      ["仅在任务异常卡住时使用；重置后任务可能被重新领取执行。"],
      "确认重置",
      "danger"
    );
    if (!confirmed) {
      return;
    }
    try {
      setButtonBusy(button, true, "重置中...");
      const result = await api("/api/queue/recovery/reset-running", { method: "POST" });
      await refreshQueue();
      showToast(`已重置 ${result.reset_count ?? 0} 个运行中任务`, "success");
    } catch (error) {
      showError(error, "重置运行中任务失败");
    } finally {
      setButtonBusy(button, false);
    }
  });

  document.getElementById("clear-recovery-queue-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const confirmed = await askConfirm(
      "清空恢复队列",
      "确认清空恢复队列中的任务吗？",
      ["运行中和停止中的任务会被保留。"],
      "确认清空",
      "danger"
    );
    if (!confirmed) {
      return;
    }
    try {
      setButtonBusy(button, true, "清空中...");
      const result = await api("/api/queue/recovery/clear", {
        method: "POST",
        body: JSON.stringify({ include_running: false }),
      });
      await refreshQueue();
      await refreshBanned();
      showToast(`已删除 ${result.deleted ?? 0} 个任务，保留运行中任务 ${result.skipped_running ?? 0} 个`, "success");
    } catch (error) {
      showError(error, "清空恢复队列失败");
    } finally {
      setButtonBusy(button, false);
    }
  });
}

(async function bootstrap() {
  initDialog();
  wireActions();
  initAutoPollingToggle();
  initSectionNav();
  await safeRefreshAll(true);
})();
