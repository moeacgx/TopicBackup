/* 频道管理：沿用面板的登录流程、弹窗和绑定入口。 */
const channelAutomation = (() => {
  const roles = { publish: "克隆发布号", create: "创建号", receive: "接收号" };
  const factors = { empty: "未配置", saved: "已配置", wrong: "验证失败", off: "未开启" };
  const stages = {
    queued: "等待创建", creating: "创建私密频道", invite: "邀请账号", authorize: "授予管理权限",
    transfer: "转让所有权", verify: "核实频道主", leave: "创建号退出", pool: "核对入池权限",
    done: "交接完成", skipped: "已跳过",
  };
  const tabs = [
    ["daily", "自动创建", "timer"], ["accounts", "账号管理", "users"],
    ["standby", "备用频道", "pool"], ["cleanup", "失效清理", "search"],
  ];
  const modalCancel = '<button type="button" class="outline" data-action="modal-close">取消</button>';
  const byId = id => document.getElementById(id);
  const account = id => state.automation?.accounts.find(item => item.id === id);
  const name = id => account(id)?.name || (id ? `账号 ${id}` : "待分配");
  const list = role => state.automation.accounts.filter(item => item.role === role);
  const today = () => state.automation.jobs.filter(item => item.day === state.automation.day);
  const jobById = id => state.automation.jobs.find(item => item.id === id);
  let tab = "daily";
  let refreshTimer;
  let refreshSeq = 0;
  let scan = null;
  let report = [];
  let scope = "all";
  let filter = "issues";
  let operation = "";
  const selected = new Set();

  function button(label, command, value = "", style = "link", symbol = "", disabled = false) {
    return `<button type="button" class="${style}" data-action="automation" data-command="${command}"
      data-value="${esc(value)}" ${disabled ? "disabled" : ""}>${symbol ? icon(symbol) : ""}${esc(label)}</button>`;
  }

  function tag(label, tone = "") {
    return `<span class="tag ${tone}">${esc(label)}</span>`;
  }

  function block(title, contents, tools = "") {
    return `<section class="box auto-block"><div class="between auto-heading"><h2>${esc(title)}</h2>${tools}</div>${contents}</section>`;
  }

  function empty(message) {
    return `<div class="empty">${esc(message)}</div>`;
  }

  function isFull(receiverId) {
    const owner = account(receiverId);
    return owner?.public_count != null && owner.public_count >= owner.public_limit;
  }

  function channelLabel(item) {
    const owner = account(item.receiver_id);
    let quota = "";
    if (owner?.public_count != null) {
      const full = isFull(item.receiver_id);
      quota = ` · 公开 ${owner.public_count}/${owner.public_limit}${full && !item.username ? "，仅可私密取用" : ""}`;
    }
    return `频道主 ${name(item.receiver_id)} · 发布号 ${name(item.publisher_id)}${quota}`;
  }

  function navigation() {
    return `<nav class="auto-tabs" aria-label="频道管理">${tabs.map(([key, title, symbol]) =>
      `<button type="button" data-action="automation" data-command="tab" data-value="${key}"
       ${tab === key ? 'aria-current="page"' : ""}>${icon(symbol)}${title}</button>`).join("")}</nav>`;
  }

  function page() {
    clearTimeout(refreshTimer);
    const data = state.automation;
    if (!data) {
      return `<div class="box empty">暂时无法读取频道管理数据。${button("重新加载", "reload")}</div>`;
    }
    const sections = { daily: dailyPage, accounts: accountPage, standby: renderStandbyPage, cleanup: cleanupPage };
    if (tab !== "cleanup") refreshTimer = setTimeout(poll, data.running_id ? 3000 : 15000);
    return `<div class="auto-page">${navigation()}${sections[tab]()}</div>`;
  }

  async function request(path, method = "POST", payload) {
    return api(`/api/automation${path}`, { method, body: JSON.stringify(payload) });
  }

  async function refresh(background = false) {
    const seq = ++refreshSeq;
    const [data, standby, bindings] = await Promise.all([
      api("/api/automation"), api("/api/channels/standby?include_pending=true"),
      tab === "standby" && state.page === 1 ? api("/api/bindings") : null,
    ]);
    if (seq !== refreshSeq) return;
    if (background && (byId("modal").open || operation || isEditingField())) return;
    const changed = JSON.stringify(data) !== JSON.stringify(state.automation)
      || JSON.stringify(standby) !== JSON.stringify(state.standby)
      || (bindings && JSON.stringify(bindings) !== JSON.stringify(state.bindings));
    state.automation = data;
    state.standby = standby;
    if (bindings) state.bindings = bindings;
    if (state.page === 1 && (!background || changed)) render();
  }

  async function poll() {
    if (state.page !== 1 || tab === "cleanup") return;
    try {
      if (!document.hidden && !operation && !byId("modal").open && !isEditingField()) await refresh(true);
    } catch (error) {
      showError(error, "频道状态刷新失败");
    } finally {
      clearTimeout(refreshTimer);
      if (state.page === 1 && tab !== "cleanup") {
        refreshTimer = setTimeout(poll, state.automation?.running_id ? 3000 : 15000);
      }
    }
  }

  async function afterLogin(id) {
    try {
      if (account(id)?.role === "receive") await request(`/accounts/${id}/check`);
    } catch (error) {
      showError(error, "已登录，名额核对失败");
    } finally {
      await refresh();
    }
  }

  function dailyPage() {
    const { day, schedule, jobs } = state.automation;
    const creators = list("create").filter(row => row.enabled);
    const planned = today();
    const count = planned.filter(row => row.chat_id).length;
    const older = jobs.filter(row => row.day !== day);
    const enabled = Boolean(schedule.enabled);
    const manual = button("执行今日安排", "run", "", "primary", "play", !enabled || !creators.length || !!planned.length);
    const summary = pageHeader(`每个启用的创建号每天各建 1 个私密频道，按 UTC+8 计日。`,
      button("定时设置", "schedule", "", "outline", "setting"), "自动创建");
    const card = `<section class="box"><div class="row auto-row">
      <span class="avatar sky">${icon("timer")}</span>
      <div class="grow"><strong>每日 ${esc(schedule.daily_time)}　${tag(enabled ? "已启用" : "已暂停", enabled ? "ok" : "paused")}</strong>
      <small>启用 ${creators.length} 个创建号 · 默认发布号 ${esc(name(schedule.publisher_id))}</small></div>
      <div class="actions">${manual}</div></div></section>`;
    const plannedRows = planned.length ? planned.map(jobRow).join("") : creators.map(row => `
      <div class="row auto-row"><div class="grow"><strong>${esc(row.name)}</strong>
        <small>${esc(name(schedule.publisher_id))} 发布 · 转让用二级密码${esc(factors[row.factor_state])}</small></div>
        ${tag(!enabled ? "计划已暂停" : row.online ? "等待创建" : "待登录", !enabled ? "paused" : row.online ? "info" : "")}
        ${!row.online ? button("登录", "login", row.id) : row.factor_state !== "saved" ? button("设置二级密码", "factor", row.id) : ""}
      </div>`).join("");
    const arrangements = block(`今日安排 · ${day}`, plannedRows || empty("请先在账号管理中添加并启用创建号。"),
      planned.length ? tag(`已创建 ${count} / ${planned.length}`, "info") : button("管理账号", "tab", "accounts"));
    const history = older.length ? block("往日交接", older.map(jobRow).join("")) : "";
    return summary + card + arrangements + receiverList(false) + history;
  }

  function jobStatus(job) {
    if (job.deleted_at) return tag("已解散", "paused");
    if (job.step === "done") return tag(job.in_use ? "已取用" : job.is_standby === 1 ? "已入池" : "交接完成", "ok");
    if (job.step === "skipped") return tag("已跳过", "paused");
    if (job.id === state.automation.running_id) return tag(stages[job.step], "info");
    if (job.problem) return tag(job.problem === "wait" ? "等待 Telegram" : "待处理");
    if (job.step === "queued" && (!state.automation.schedule.enabled || !account(job.creator_id)?.enabled)) return tag("已暂停", "paused");
    return tag(stages[job.step], "info");
  }

  function jobAction(job) {
    if (!job.problem || job.id === state.automation.running_id) return "";
    if (job.problem === "wait" && job.retry_at * 1000 > Date.now()) return "";
    if (job.problem === "factor") {
      const configure = button("设置二级密码", "job-factor", job.id);
      if (account(job.creator_id)?.factor_state !== "saved") return configure;
      return configure + button("继续交接", "resume", job.id);
    }
    return button(job.step === "creating" ? "核对创建结果" : job.chat_id ? "继续交接" : "重试创建", "resume", job.id);
  }

  function jobRow(job) {
    const title = job.current_title || job.title;
    const channel = job.chat_id || job.step === "creating" ? `<small>${esc(title)} ${esc(job.chat_id || "")}</small>` : "";
    const wait = job.retry_at ? ` · ${new Date(job.retry_at * 1000).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai", hour12: false })}（UTC+8）自动重试` : "";
    return `<div class="row auto-row">
      <div class="grow"><strong>${esc(name(job.creator_id))} ${icon("arrow")} ${esc(name(job.receiver_id))}</strong>
      <small>${esc(job.day)} · ${esc(name(job.publisher_id))} 发布</small>${channel}
      ${job.detail ? `<small class="auto-reason">${esc(job.detail + wait)}</small>` : ""}</div>
      ${jobStatus(job)}<div class="actions">${jobAction(job)}${button("交接记录", "job", job.id, "muted")}</div></div>`;
  }

  function standbyActions(item) {
    const take = item.is_standby ? button("取用", "take", item.chat_id) : "";
    const record = item.job_id ? button("交接记录", "job", item.job_id, "muted") : "";
    return record + take;
  }

  function boundChannels() {
    const rows = state.bindings.filter(row => row.job_id);
    if (!rows.length) return "";
    const items = rows.map(row => {
      const title = row.channel_title || row.channel_chat_id;
      const topic = row.topic_title || row.topic_id;
      const visibility = row.channel_username ? `@${row.channel_username}` : "私密";
      return `<div class="row auto-row"><div class="grow">
        <strong>${esc(title)}　${tag(visibility, row.active ? "ok" : "paused")}</strong>
        <small>${esc(row.source_title)} / ${esc(topic)} · ${esc(row.channel_chat_id)}</small>
        <small>频道主 ${esc(name(row.receiver_id))} · 发布号 ${esc(name(row.publisher_id))}</small></div>
        <div class="actions">${button("交接记录", "job", row.job_id, "muted")}
          <button type="button" class="link" data-action="topic-open" data-group-id="${row.source_group_id}" data-topic-id="${row.topic_id}">管理话题</button>
        </div></div>`;
    }).join("");
    return `<div class="auto-bound">${block("已绑定话题", items)}</div>`;
  }

  function takeDialog(chatId) {
    const item = state.standby.find(row => row.chat_id === chatId);
    const groups = state.sourceGroups.map(group => {
      const topics = topicsForGroup(group.id).map(topic => {
        const bound = getBinding(group.id, topic.topic_id);
        return `<option value="${group.id}:${topic.topic_id}">${esc(topic.title || topic.topic_id)}${bound ? " · 已有绑定" : ""}</option>`;
      }).join("");
      return topics ? `<optgroup label="${esc(group.title)}">${topics}</optgroup>` : "";
    }).join("");
    const info = `<div class="auto-summary">${esc(item.title)} · ${chatId}
      ${item.receiver_id ? `<br>${esc(channelLabel(item))}` : ""}</div>`;
    const body = groups ? `<label class="field">选择要绑定的话题<select id="takeTopic">
      <option value="">请选择任务组下的话题</option>${groups}</select></label>` :
      '<p class="muted">请先新建任务组并同步话题，在绑定时选择该备用频道。</p>';
    const next = groups ? button("下一步", "bind", chatId, "primary") :
      '<button type="button" class="primary" data-action="wizard-open">新建任务组</button>';
    setModal({ title: "取用备用频道", body: info + body, footer: modalCancel + next });
  }

  function bindStandby(chatId) {
    if (!byId("takeTopic").value) return setModalError("请选择要绑定的话题");
    const [groupId, topicId] = byId("takeTopic").value.split(":").map(Number);
    const item = state.standby.find(row => row.chat_id === chatId && row.is_standby);
    if (!item || !findTopic(groupId, topicId)) return setModalError("频道或话题已变化，请刷新后重试");
    openTopicModal(groupId, topicId);
    const input = byId("topic-channel");
    input.value = chatId;
    const label = item.receiver_id ? `${item.title} · ${channelLabel(item)}` : item.title;
    updateChannelTarget(input, label || String(chatId), item.username ? null : item.receiver_id);
  }

  function pendingHandovers() {
    const waiting = state.automation.jobs.filter(job => job.chat_id && job.step !== "done");
    return waiting.length ? block("等待交接 · 暂不可取用", waiting.map(jobRow).join("")) : "";
  }

  function jobDialog(job) {
    const current = Object.keys(stages).indexOf(job.step);
    const rows = [
      ["creating", "创建私密频道", name(job.creator_id)],
      ["invite", "邀请发布号和接收号", `${name(job.publisher_id)}、${name(job.receiver_id)}`],
      ["authorize", "邀请 Bot 并授予三方最高管理权限", "使用系统设置中的频道 Bot"],
      ["transfer", "使用创建号二级密码转让", `${name(job.creator_id)} → ${name(job.receiver_id)}`],
      ["verify", "复核频道主与管理员", "确认接收号持有频道，发布号和 Bot 可管理"],
      ["leave", "创建号退出", name(job.creator_id)], ["pool", "核对发帖权限并放入备用池", "供话题绑定或自动恢复取用"],
    ].map(([key, label, note]) => {
      const index = Object.keys(stages).indexOf(key);
      const done = current > index && job.step !== "skipped";
      const active = job.step === key;
      return `<div class="row"><div class="grow"><strong>${label}</strong><small>${esc(note)}</small></div>
        ${done ? tag("已完成", "ok") : active ? tag(job.problem ? "待处理" : "当前步骤", "info") : tag("未执行", "paused")}</div>`;
    }).join("");
    setModal({ title: "交接记录", body: `<div class="auto-summary">${esc(job.current_title || job.title)}<br>
      ${esc(job.day)} · ${esc(job.chat_id || "尚未获取频道 ID")}　${jobStatus(job)}</div>
      ${job.detail ? `<p class="notice">${esc(job.detail)}</p>` : ""}${rows}`,
      footer: `${jobAction(job)}<button type="button" class="outline" data-action="modal-close">关闭</button>` });
  }

  function scheduleDialog(publisher = state.automation.schedule.publisher_id) {
    const schedule = state.automation.schedule;
    const options = list("publish").map(row => `<option value="${row.id}" ${row.id === publisher ? "selected" : ""}>${esc(row.name)}${row.online ? "" : " · 未登录"}</option>`).join("");
    const body = `${today().length ? '<p class="notice">今日安排已生成。新时间、发布号和新增的创建号从次日生效，暂停立即生效。</p>' : ""}
      <label class="choice"><input type="checkbox" id="autoEnabled" ${schedule.enabled ? "checked" : ""}>启用每日自动创建</label>
      <label class="field">每日执行时间（UTC+8）<input type="time" id="autoTime" value="${esc(schedule.daily_time)}"></label>
      <label class="field">默认克隆发布号<select id="autoPublisher">${options}</select></label>
      <p class="note">每个启用的创建号每天各创建 1 个私密频道。当天到点后启用会立即执行。暂停后，已有频道可继续交接。</p>`;
    setModal({ title: "定时设置", body, footer: modalCancel + button("保存设置", "save-schedule", "", "primary") });
  }

  function accountPage() {
    const header = pageHeader("每个账号独立登录。转让时只使用创建号的 Telegram 二级密码。",
      button("查看今日安排", "tab", "daily", "outline", "timer"), "账号管理");
    function group(role, label) {
      const rows = list(role).map(row => accountRow(row, true)).join("");
      return block(label, rows || empty(`暂无${roles[role]}`), button(`添加${roles[role]}`, "add", role, "link", "plus"));
    }
    return header + group("publish", "克隆发布号 · 发布频道内容") + group("create", "创建号 · 每天各建 1 个私密频道") + receiverList(true);
  }

  function receiverList(manage) {
    const rows = list("receive").map(row => accountRow(row, manage)).join("");
    const action = manage ? button("添加接收号", "add", "receive", "link", "plus") : button("管理账号", "tab", "accounts");
    return block(manage ? "接收号 · 担任频道主" : "接收号的公开名额",
      (rows || empty("请添加接收号，以便转让频道。")) +
      '<p class="auto-strip">按顺序选择有名额的接收号。仅统计自己持有的公开频道，私密频道和交接中的频道不占名额。</p>', action);
  }

  function accountRow(row, manage) {
    const isReceiver = row.role === "receive";
    const isDefault = row.role === "publish" && row.id === state.automation.schedule.publisher_id;
    const full = isReceiver && isFull(row.id);
    const status = !row.enabled ? tag("已暂停", "paused") : full ? tag("公开已满") : isDefault ? tag("默认发布", "ok") : "";
    const quota = isReceiver ? `<div class="auto-quota"><strong>公开 ${row.public_count ?? "—"} / ${row.public_limit}</strong>
      <progress max="${row.public_limit}" value="${row.public_count ?? 0}" aria-label="已占用公开名额"></progress>
      <small>私密 ${row.private_count ?? "—"} 个</small></div>` : "";
    const controls = manage ? `${button("设置", "edit", row.id)}${!row.online ? button("登录", "login", row.id) : ""}
      ${row.role === "publish" ? "" : button(row.enabled ? "暂停" : "启用", "toggle", row.id, "muted")}` : "";
    const online = row.online ? "已登录" : row.error || (row.user_id ? "待核对登录" : "未登录");
    const checked = isReceiver && row.checked_at ? `<small>最近核对 ${esc(formatDateTime(row.checked_at))}</small>` : "";
    return `<div class="row auto-row"><span class="avatar ${isReceiver ? "sky" : ""}">${icon(row.role === "create" ? "timer" : isReceiver ? "user" : "plane")}</span>
      <div class="grow"><strong>${esc(row.name)} ${status}</strong>
      <small>${esc(online)}${row.user_id ? ` · ID ${esc(row.user_id)}` : ""}</small>
      ${manage ? `<small>二级密码 · ${esc(factors[row.factor_state])}</small>` : ""}${checked}</div>
      ${quota}<div class="actions">${row.user_id ? button(isReceiver ? "核对名额" : "检查", "check", row.id) : ""}${controls}</div></div>`;
  }

  function accountDialog(role, row = null) {
    const receiver = role === "receive";
    const primary = row && state.automation.schedule.publisher_id === row.id;
    const notes = {
      publish: "新频道按定时设置指定发布号。原发布号继续读取源群，既有频道使用各自的发布号。",
      create: "只负责创建、授权和转让。暂停后仍可继续交接已有频道。",
      receive: "接收私密频道并担任频道主。暂停后仍参与名额核对和失效检查。",
    };
    const limit = receiver ? `<label class="field">公开频道上限<input id="accountLimit" type="number" min="1" step="1" value="${row?.public_limit ?? 10}"></label>` : "";
    const enabled = role === "publish" ? "" : `<label class="choice"><input type="checkbox" id="accountEnabled" ${!row || row.enabled ? "checked" : ""}>
      ${receiver ? "接收新频道" : "参加每日创建"}</label>`;
    const publisher = role === "publish" && row && !primary ? button("设为默认发布号", "schedule", row.id) : "";
    const security = row ? `<div class="auto-security"><div class="between"><strong>Telegram 二级密码</strong>
      ${tag(factors[row.factor_state], row.factor_state === "saved" ? "ok" : "paused")}</div>
      <div class="line">${button(row.factor_state === "saved" ? "更新密码配置" : "设置二级密码", "factor", row.id, "link", "", !row.online)}
      ${row.factor_state === "saved" ? button("移除配置", "clear-factor", row.id, "red") : ""}</div>
      ${row.online ? "" : '<small class="muted">登录后可配置两步验证。</small>'}</div>` : "";
    const body = `<p class="muted">${notes[role]}</p>
      <label class="field">账号备注<input id="accountName" maxlength="48" value="${esc(row?.name || "")}" placeholder="例如 ${roles[role]} 01" autocomplete="off"></label>
      ${limit}${enabled}${publisher}${security}`;
    const save = row ? button("保存设置", "save-account", row.id, "primary") : button("添加并登录", "create-account", role, "primary");
    setModal({ title: `${row ? "设置" : "添加"}${roles[role]}`, body, footer: modalCancel + save });
  }

  function accountFields() {
    const name = byId("accountName").value.trim();
    const limit = Number(byId("accountLimit")?.value ?? 10);
    if (!name) throw new Error("请填写账号备注");
    if (!Number.isInteger(limit) || limit < 1 || limit > 2147483647) throw new Error("公开频道上限请填写正整数");
    return { name, public_limit: limit, enabled: byId("accountEnabled")?.checked ?? true };
  }

  function factorDialog(row, jobId = "") {
    const manual = 'type="password" autocomplete="new-password" readonly data-tg-manual data-1p-ignore data-lpignore="true" data-bwignore="true" spellcheck="false"';
    const body = `<p class="muted">${esc(roles[row.role])} · ${esc(row.name)} · ID ${esc(row.user_id)}</p>
      <label class="field">操作<select id="factorMode" data-change="automation" data-field="mode">
        <option value="save">验证并保存已有二级密码</option><option value="enable">首次开启 Telegram 两步验证</option>
      </select></label>
      <label class="field">Telegram 二级密码<input ${manual} id="factorSecret" placeholder="请输入该账号的二级密码"></label>
      <div id="factorEnable" hidden>
        <label class="field">重复新密码<input ${manual} id="factorRepeat"></label>
        <label class="choice"><input id="factorConsent" type="checkbox">确认在这个 Telegram 账号上开启两步验证</label>
        <p class="notice">新开启的两步验证可能需要等待 Telegram 允许转让。请妥善保存新密码。</p>
      </div>
      <p class="note">验证后加密保存在服务器，面板只显示配置状态。转让频道时使用创建号的二级密码。</p>`;
    const action = button(jobId ? "保存并继续转让" : "验证并保存", "save-factor", row.id, "primary");
    setModal({ title: "设置二级密码", body, footer: modalCancel + action });
    byId("factorMode").dataset.job = jobId;
  }

  async function saveFactor(id) {
    const mode = byId("factorMode").value;
    const jobId = byId("factorMode").dataset.job;
    const field = byId("factorSecret");
    const repeat = byId("factorRepeat");
    if (field.readOnly || !field.value) throw new Error("请填写该账号的 Telegram 二级密码");
    if (mode === "enable") {
      if (repeat.readOnly || field.value !== repeat.value) throw new Error("两次输入的密码不一致");
      if (!byId("factorConsent").checked) throw new Error("请确认在 Telegram 上开启两步验证");
    }
    const pending = request(`/accounts/${id}/factor`, "PUT", { mode, secret: field.value });
    field.value = "";
    repeat.value = "";
    await pending;
    if (jobId) await request(`/jobs/${jobId}/resume`);
    return jobId ? "二级密码已保存，已恢复原频道交接" : "二级密码已验证并加密保存";
  }

  const verdicts = {
    invalid: ["可解散", "error"], normal: ["正常", "ok"], bound: ["使用中", "ok"], ready: ["备用中", "ok"],
    rights: ["权限待核对", ""], unknown: ["待复查", ""], busy: ["任务占用", ""], finishing: ["交接中", "info"],
    other: ["非频道主", "paused"], gone: ["已不存在", "paused"], deleted: ["已解散", "paused"],
  };

  function visibleRows() {
    if (!scan) return [];
    return scan.rows.filter(item => {
      if (scope !== "all" && item.receiver_id !== Number(scope)) return false;
      if (filter === "can") return item.status === "invalid";
      return filter === "all" || !["normal", "bound", "ready", "deleted"].includes(item.status);
    }).sort((a, b) => Number(b.status === "invalid") - Number(a.status === "invalid"));
  }

  function scanRow(row) {
    const [label, tone] = verdicts[row.status];
    const visibility = row.public == null ? "待核实" : row.public ? "公开" : "私密";
    return `<label class="row auto-row auto-scan">
      <input type="checkbox" data-change="automation" data-field="channel" value="${row.chat_id}"
       ${row.status !== "invalid" || operation ? "disabled" : ""} ${selected.has(row.chat_id) ? "checked" : ""}>
      <span class="grow"><strong>${esc(row.title)}</strong>
        <small>${esc(row.receiver_id ? name(row.receiver_id) : "历史记录")} · ${visibility} · ${esc(row.chat_id)}</small>
        <small>${esc(row.reason)}</small>${row.history ? `<small>历史记录 · ${esc(row.history)}</small>` : ""}
      </span>${tag(label, tone)}</label>`;
  }

  function reportBlock() {
    if (!report.length) return "";
    const success = report.filter(row => row.ok).length;
    const released = report.reduce((total, item) => total + item.released, 0);
    const rows = report.map(item => `<div class="row"><div class="grow"><strong>${esc(item.title)}</strong>
      <small>${esc(item.chat_id)} · ${esc(item.detail)}</small></div>
      ${item.ok ? tag(item.released ? "释放 1 个公开名额" : "私密频道已解散", "ok") : tag("请复查", "error")}</div>`).join("");
    return block(`已解散 ${success} 个 · 待复查 ${report.length - success} 个 · 释放 ${released} 个公开名额`, rows);
  }

  function cleanupPage() {
    const receivers = list("receive");
    const header = pageHeader(`检查全部 ${receivers.length} 个接收号，包括暂停接收和公开名额已满的账号。`,
      button(operation === "scan" ? "正在检查…" : "批量检查", "scan", "", "primary", "search", !receivers.length || !!operation), "失效清理");
    const intro = '<p class="auto-strip">只可永久解散仍由接收号持有、Telegram 已确认失效并且没有绑定和任务占用的频道。历史记录和权限问题单独标记。</p>';
    if (!scan) {
      const rows = receivers.map(row => accountRow(row, false)).join("");
      return header + reportBlock() + block("检查范围", (rows || empty("请先添加接收号。")) + intro, button("管理账号", "tab", "accounts"));
    }
    const options = receivers.map(row => `<option value="${row.id}" ${Number(scope) === row.id ? "selected" : ""}>${esc(row.name)}</option>`).join("");
    const filters = [["issues", "需处理"], ["can", "可解散"], ["all", "全部频道"]].map(([key, title]) =>
      `<option value="${key}" ${key === filter ? "selected" : ""}>${title}</option>`).join("");
    const failures = scan.failures.map(row => `<p class="notice">${esc(name(row.receiver_id))} · ${esc(row.detail)}</p>`).join("");
    const rows = visibleRows();
    const available = rows.filter(row => row.status === "invalid");
    const allSelected = selected.size && selected.size === available.length;
    const controls = `<div class="between auto-heading auto-controls">
      <div class="line"><select data-change="automation" data-field="scope" aria-label="筛选接收号" ${operation ? "disabled" : ""}>
        <option value="all">全部接收号</option>${options}</select>
        <select data-change="automation" data-field="filter" aria-label="筛选频道状态" ${operation ? "disabled" : ""}>${filters}</select></div>
      <span class="muted">共 ${rows.length} 个 · 可解散 ${available.length} 个</span></div>`;
    const bar = `<div class="between auto-heading auto-controls">
      <label class="flex"><input type="checkbox" data-change="automation" data-field="all" ${allSelected ? "checked" : ""}
        ${!available.length || operation ? "disabled" : ""}>全选可解散项</label>
      ${button(operation === "dissolve" ? "逐项解散中…" : `解散所选（${selected.size}）`, "dissolve", "", "danger", "trash", !selected.size || !!operation)}</div>`;
    return header + reportBlock() + failures + `<section class="box auto-block">${controls}${bar}
      ${rows.map(scanRow).join("") || empty("当前筛选下没有频道。")}${intro}</section>`;
  }

  function clearScan() {
    scan = null;
    selected.clear();
    scope = "all";
    filter = "issues";
  }

  async function scanAccounts() {
    operation = "scan";
    clearScan();
    report = [];
    render();
    try {
      scan = await request("/scan");
    } finally {
      operation = "";
      if (state.page === 1) render();
    }
  }

  async function dissolve() {
    const rows = visibleRows().filter(row => row.status === "invalid" && selected.has(row.chat_id));
    if (!rows.length) return;
    const scanId = scan.scan_id;
    const answer = await askConfirm({
      title: `永久解散 ${rows.length} 个 Telegram 频道？`,
      message: "这会从 Telegram 删除频道及其中的消息，操作无法撤销。提交前会逐项复查归属、失效状态和占用情况。",
      details: rows.map(row => `${row.title}（${row.chat_id}） · ${name(row.receiver_id)} · ${row.public ? "公开" : "私密"}`),
      tone: "danger", confirmText: `确认解散 ${rows.length} 个`,
    });
    if (!answer) return;
    operation = "dissolve";
    render();
    try {
      const result = await request("/dissolve", "POST", {
        scan_id: scanId, chat_ids: rows.map(item => item.chat_id), confirmed: true,
      });
      report = result.results;
      const results = new Map(report.map(item => [item.chat_id, item]));
      for (const row of scan.rows) {
        const item = results.get(row.chat_id);
        if (!item) continue;
        row.status = item.ok ? "deleted" : "unknown";
        row.reason = item.detail;
      }
    } catch (error) {
      clearScan();
      throw error;
    } finally {
      operation = "";
      selected.clear();
      if (state.page === 1) render();
    }
  }

  function change(el) {
    const field = el.dataset.field;
    if (field === "mode") {
      byId("factorEnable").hidden = el.value !== "enable";
      byId("factorConsent").checked = false;
      byId("factorSecret").value = "";
      byId("factorRepeat").value = "";
      setModalError("");
      return;
    }
    if (field === "channel") {
      if (el.checked) selected.add(Number(el.value));
      else selected.delete(Number(el.value));
    } else {
      selected.clear();
      if (field === "scope") scope = el.value;
      if (field === "filter") filter = el.value;
      if (field === "all" && el.checked) {
        for (const row of visibleRows()) if (row.status === "invalid") selected.add(row.chat_id);
      }
    }
    render();
    const control = document.querySelector(`.auto-page [data-field="${field}"]${field === "channel" ? `[value="${el.value}"]` : ""}`);
    control?.focus({ preventScroll: true });
  }

  async function update(command, id) {
    switch (command) {
      case "save-schedule": {
        const daily_time = byId("autoTime").value;
        if (!daily_time) throw new Error("请选择执行时间");
        const enabled = byId("autoEnabled").checked;
        const publisher_id = Number(byId("autoPublisher").value);
        await request("/schedule", "PUT", { enabled, daily_time, publisher_id });
        return enabled ? "已保存每日创建设置" : "已暂停每日创建";
      }
      case "run": {
        const confirmed = await askConfirm({
          title: "现在执行今日安排？", message: "每个启用的创建号将创建 1 个私密频道，并自动邀请、授权和转让。同日再次执行只沿用已有任务。",
          confirmText: "立即执行",
        });
        if (!confirmed) return;
        await request("/run");
        return "今日安排已提交";
      }
      case "resume":
        await request(`/jobs/${id}/resume`);
        return "已提交续办";
      case "save-account":
        await request(`/accounts/${id}`, "PUT", accountFields());
        return "账号设置已保存";
      case "toggle": {
        const row = account(id);
        await request(`/accounts/${id}`, "PUT", { name: row.name, enabled: !row.enabled, public_limit: row.public_limit });
        return row.enabled ? "账号已暂停参与新任务" : "账号已启用";
      }
      case "check":
        await request(`/accounts/${id}/check`);
        return account(id).role === "receive" ? "接收号名额已核对" : "账号登录状态已核对";
      case "clear-factor": {
        const confirmed = await askConfirm({
          title: `移除 ${name(id)} 的二级密码配置？`, message: "仅清除面板保存的密码，Telegram 账号仍开启两步验证。", confirmText: "移除配置", tone: "danger",
        });
        if (!confirmed) return;
        await request(`/accounts/${id}/factor`, "PUT", { mode: "clear" });
        return "已移除面板中的二级密码配置";
      }
      case "save-factor":
        return saveFactor(id);
      case "scan":
        return scanAccounts();
      case "dissolve":
        return dissolve();
    }
  }

  async function handle(el) {
    const { command, value } = el.dataset;
    const id = Number(value);
    switch (command) {
      case "tab":
        tab = value;
        if (state.page !== 1) return navTo(1);
        render();
        return refresh();
      case "reload":
        return refresh();
      case "schedule":
        return scheduleDialog(id || undefined);
      case "add":
        return accountDialog(value);
      case "edit":
        return accountDialog(account(id).role, account(id));
      case "login":
        return openLoginDialog("choose", id, name(id));
      case "factor":
        return factorDialog(account(id));
      case "job-factor":
        return factorDialog(account(jobById(id).creator_id), id);
      case "take":
        return takeDialog(id);
      case "bind":
        return bindStandby(id);
      case "job": {
        const job = jobById(id) || await api(`/api/automation/jobs/${id}`);
        if (el.isConnected) jobDialog(job);
        return;
      }
    }
    const dialog = el.closest("dialog");
    const token = modalRenderSeq;
    const sameDialog = () => dialog?.open && token === modalRenderSeq;
    if (dialog) setModalError("");
    setBusy(el, true, "处理中…");
    try {
      if (command === "create-account") {
        const fields = accountFields();
        const result = await request("/accounts", "POST", { ...fields, role: value });
        if (sameDialog()) openLoginDialog("choose", result.id, fields.name);
      } else {
        const message = await update(command, id);
        if (sameDialog()) closeModal();
        if (message) toast(message, "success");
      }
      await refresh();
    } catch (error) {
      if (sameDialog()) setModalError(errorMessage(error));
      else showError(error);
      if (command === "check" || command === "save-factor") await refresh();
    } finally {
      setBusy(el, false);
    }
  }

  return { page, handle, change, afterLogin, channelLabel, isFull, pendingHandovers, standbyActions, boundChannels };
})();
