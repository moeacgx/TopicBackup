const folderBase = "/api/folder-sync";

function folderServiceFields(saved) {
  if (!saved) return '<p class="error">服务配置加载失败，请刷新页面。</p>';
  const builtin = saved.mode === "builtin";
  const modes = [["builtin", "内置"], ["remote", "远程"]].map(([mode, label]) =>
    `<button type="button" class="${mode === saved.mode ? "selected" : ""}" data-action="folder-mode"
      data-mode="${mode}" aria-pressed="${mode === saved.mode}">${label}</button>`
  ).join("");
  return `<div id="folder-service" data-mode="${saved.mode}" data-service-id="${esc(saved.service_id)}">
    <div class="modes" role="group" aria-label="同步模式">${modes}</div>
    <div data-folder-mode="builtin" ${builtin ? "" : "hidden"}>
      <div id="folderAccount">${folderAccountHtml()}</div>
    </div>
    <div data-folder-mode="remote" ${builtin ? "hidden" : ""}>
    <label class="field">服务根地址<input data-input="folder-root" type="url" value="${esc(saved.root)}" autocomplete="off"></label>
    <label class="field">Token<input type="password" autocomplete="new-password" placeholder="${saved.remote_configured ? "已设置，留空保留" : "输入服务 Token"}"></label>
    <p class="muted">更换服务地址需重新输入 Token，并在任务组中重新选择同步目标。</p>
    </div>
    <div class="line">
      <button class="outline" type="button" data-action="folder-test">测试连接</button>
      <button class="primary" type="button" data-action="folder-save">保存设置</button>
    </div>
    <div class="line under folder-target">
      ${folderGroupEntry()}
    </div>
  </div>`;
}

function folderGroupEntry() {
  const groups = state.sourceGroups.map(group => [group.id, `${group.title || "未命名任务组"} · #${group.id}`]);
  if (!groups.length) {
    return `<p class="muted">先新建任务组，再选择要维护的文件夹和分享链接。</p>
      <button type="button" class="outline" data-action="wizard-open">新建任务组</button>`;
  }
  const selected = groups.length === 1 ? groups[0][0] : "";
  return `${folderSelect("任务组", "group_id", selected, groups)}
    <button type="button" class="primary" data-action="folder-target">选择文件夹和分享链接</button>`;
}

function folderAccountHtml() {
  const auth = state.authStatus;
  if (!auth) return '<p class="muted">正在读取登录状态...</p>';
  if (auth.statusError || auth.user_error) return '<p class="error">请在 Telegram 账号中核对连接状态。</p>';
  return auth.user ? `<p>当前登录账号 · ${esc(accountText(auth.user))}</p>` : folderLoginPrompt();
}

function folderLoginPrompt() {
  return `<p class="note">请先登录 Telegram 用户账号。</p>
    <button type="button" class="link" data-action="open-login">登录 Telegram</button>`;
}

function selectFolderMode(button) {
  const panel = button.closest("#folder-service");
  const mode = button.dataset.mode;
  panel.dataset.mode = mode;
  panel.querySelectorAll('[data-action="folder-mode"]').forEach(item => {
    item.classList.toggle("selected", item === button);
    item.setAttribute("aria-pressed", String(item === button));
  });
  panel.querySelectorAll("[data-folder-mode]").forEach(section => {
    section.hidden = section.dataset.folderMode !== mode;
  });
}

async function configureFolderService(action, button) {
  const panel = button.closest("#folder-service");
  const mode = panel.dataset.mode;
  const root = panel.querySelector('[type="url"]').value.trim().replace(/\/+$/, "");
  const secret = panel.querySelector('[type="password"]');
  const saved = state.folderConnection;
  if (panel.dataset.serviceId !== saved.service_id) throw new Error("同步配置已改变，请刷新后核对。");
  const newAddress = mode === "remote" && root !== saved.root;
  if (action === "folder-target") {
    if (mode !== saved.mode || newAddress || (mode === "remote" && secret.value.trim()) || !saved.configured) {
      throw new Error("请先保存文件夹同步服务设置，再选择文件夹和分享链接。");
    }
    const group = panel.querySelector('[name="group_id"]');
    if (!group.value) {
      group.focus();
      throw new Error("请先选择任务组");
    }
    return openFolderGroup(Number(group.value), saved.service_id);
  }
  const test = action === "folder-test";
  if (newAddress && !secret.value.trim()) throw new Error("请为新服务地址重新输入 Token");
  if (!test && (mode !== saved.mode || newAddress)) {
    const ok = await askConfirm({
      title: "更换文件夹同步服务？", message: mode === "builtin" ? "切换到内置模式，使用当前登录账号" : `远程服务 · ${root}`,
      details: ["各任务组需要重新选择账号、文件夹和固定链接。原配置的待处理任务将失效。"],
      confirmText: "确认更换",
    });
    if (!ok) return;
  }
  const fields = panel.querySelectorAll("button, input, select");
  fields.forEach(field => { field.disabled = true; });
  try {
    const result = await api(folderBase + (test ? "/test" : "/service"), {
      method: test ? "POST" : "PUT",
      body: JSON.stringify({ service_id: saved.service_id, mode,
        ...(mode === "remote" ? { root, token: secret.value } : {}) }),
    });
    if (!test) {
      secret.value = "";
      state.folderConnection = result;
      if (panel.isConnected) render();
    }
    toast(test ? "服务连接成功" : "文件夹服务设置已保存", "success");
  } finally {
    fields.forEach(field => { field.disabled = false; });
  }
}

const folderSwitches = {
  enabled: "自动同步",
  remove_invalid: "频道失效后自动移除",
  add_completed: "新绑定或克隆完成后添加",
  archive_after_add: "加入文件夹后自动归档",
  sync_link: "同步到固定分享链接",
  notify_failure: "失败时发送 Telegram 通知",
};
const folderActions = {
  folder: "新建文件夹", link: "新建分享链接", initialize: "初始化现有频道",
  completed: "克隆完成", invalid: "失效移除", bind: "新增绑定", collect: "转存失效频道", archive: "自动归档",
};
const folderStatuses = {
  pending: "等待同步", retry: "等待重试", done: "已完成", failed: "同步失败",
  partial: "部分跳过", deferred: "延迟移除", obsolete: "已失效", skipped: "已跳过自动同步",
};

function folderJobList({ jobs, cloning }) {
  if (!jobs.length && !cloning.length) return '<p class="muted">暂无同步记录</p>';
  const waiting = cloning.map(task => {
    const status = task.status === "running" ? "克隆中" : queueStatusMeta(task.status).label;
    let next = task.same_config ? "克隆完成后自动同步" : "入队时未启用当前配置，完成后请预览初始化";
    if (["failed", "stopped", "stopping"].includes(task.status)) {
      next = "克隆未完成，请先在恢复队列中核对任务。";
    }
    return `<div class="optrow under"><div class="grow">
      <strong>${esc(task.title || `话题 ${task.topic_id}`)} · ${status}</strong>
      <div class="muted">恢复任务 #${task.id} · 频道 ${esc(task.channel_id)}</div>
      <div>${next}</div>
    </div></div>`;
  }).join("");
  return waiting + jobs.map(job => {
    const result = job.result;
    const retry = ["retry", "partial", "failed", "deferred"].includes(job.status);
    const next = job.status === "retry" ? ` · ${formatDateTime(job.due * 1000)} 重试` : "";
    const folderId = result.folder_id || job.folder_id;
    const target = result.url || (folderId ? `文件夹 #${folderId}` : "");
    const changes = [];
    if (job.add?.length) changes.push(`${job.kind === "archive" ? "归档" : "添加"} ${job.add.join("，")}`);
    if (job.remove?.length) changes.push(`移除 ${job.remove.join("，")}`);
    const applied = ["done", "partial", "deferred"].includes(job.status) ? [
      [job.kind === "collect" ? "已加入失效频道文件夹" : "已加入文件夹", result.added],
      ["已归档", result.archived], ["已加入固定链接", result.link_added],
      ["已从文件夹移除", result.removed], ["已从固定链接移除", result.link_removed],
    ].filter(([, ids]) => Array.isArray(ids) && ids.length).map(([label, ids]) => `${label} · ${ids.join("，")}`) : [];
    const showTarget = changes.length && (job.status !== "done" || !applied.length);
    return `<div class="optrow under">
      <div class="grow">
        <strong>${esc(folderActions[job.kind])} · ${esc(folderStatuses[job.status])}</strong>
        <div class="muted">#${job.id} · ${esc(job.account)} · ${esc(formatDateTime(job.updated_at.replace(" ", "T") + "Z"))}${esc(next)}</div>
        ${target ? `<div>${esc(target)}${job.sync_link ? " · 固定分享链接" : ""}</div>` : ""}
        ${showTarget ? `<div class="muted">同步目标 · ${esc(changes.join(" · "))}</div>` : ""}
        ${applied.map(line => `<div>${esc(line)}</div>`).join("")}
        ${job.detail ? `<div class="${retry ? "error" : "muted"}">${esc(job.detail)}</div>` : ""}
      </div>
      ${retry ? `<button type="button" class="outline sm" data-folder="retry" data-id="${job.id}">重试</button>` : ""}
    </div>`;
  }).join("");
}

function folderSelect(label, name, selected, options, placeholder = `请选择${label}`) {
  const content = options.map(([value, text, disabled]) =>
    `<option value="${esc(value)}" ${value === selected ? "selected" : ""} ${disabled ? "disabled" : ""}>${esc(text)}</option>`
  ).join("");
  const missing = selected && !options.some(([value]) => value === selected);
  return `<label class="field">${label}<select name="${name}">
    <option value="">${esc(placeholder)}</option>
    ${missing ? `<option disabled selected>${esc(selected)} · 待核对</option>` : ""}${content}
  </select></label>`;
}

async function openFolderGroup(groupId, expectedServiceId) {
  const path = `${folderBase}/groups/${groupId}`;
  const modal = document.getElementById("modal");
  const title = `文件夹同步 · ${findGroup(groupId)?.title || groupId}`;
  setModal({ title, body: '<p class="muted" role="status">正在读取同步配置、账号和文件夹…</p>' });
  let sequence = modalRenderSeq;
  const active = () => modal.open && sequence === modalRenderSeq;
  let data;
  try {
    data = await api(path);
  } catch (error) {
    if (active()) setModal({ title, body: `<p class="error">${esc(errorMessage(error))}</p>` });
    return;
  }
  if (!active()) return;
  if (expectedServiceId && data.service_id !== expectedServiceId) {
    setModal({ title, body: '<p class="error">同步服务已变更，请刷新页面后重新选择。</p>' });
    return;
  }
  const builtin = data.mode === "builtin";
  let needsLogin = false;
  const draft = {
    account: "", user_id: 0, folder_id: 0, invite_slug: "", enabled: false,
    remove_invalid: true, add_completed: true, sync_link: false, notify_failure: true,
    invalid_folder_id: 0, archive_after_add: false,
  };
  if (data.config) {
    for (const key of Object.keys(draft)) {
      draft[key] = key in folderSwitches ? Boolean(data.config[key]) : data.config[key];
    }
  }
  let accounts = [];
  let folders = null;
  let links = null;
  let review = null;
  let busy = false;
  let feedback = "";
  let watchedId = null;
  let creationTitle = "";
  let creationOpen = false;
  const syncChanged = () => !data.config || Object.keys(draft).some(key =>
    key !== "notify_failure" && draft[key] !== (key in folderSwitches ? Boolean(data.config[key]) : data.config[key])
  );
  const query = () => new URLSearchParams({ service_id: data.service_id, account: draft.account, user_id: draft.user_id });
  const target = () => ({ service_id: data.service_id, revision: data.revision,
    account: draft.account, user_id: draft.user_id, folder_id: draft.folder_id });

  async function loadLinks() {
    links = null;
    if (!draft.folder_id) return;
    links = await api(`${folderBase}/folders/${draft.folder_id}/links?${query()}`);
    if (draft.invite_slug && !links.some(link => link.slug === draft.invite_slug)) {
      throw new Error("原分享链接已失效，请核对后手动选择。");
    }
  }

  async function loadFolders() {
    folders = null;
    links = null;
    if (!draft.account) return;
    const info = await api(`${folderBase}/folders?${query()}`);
    if (draft.user_id && draft.user_id !== info.user_id) {
      throw new Error("账号标签对应的用户已改变，请清空账号后重新选择。");
    }
    draft.user_id = info.user_id;
    folders = info.folders;
    if (draft.folder_id && !folders.some(folder => folder.id === draft.folder_id)) {
      throw new Error("原文件夹已失效，请重新选择。");
    }
    await loadLinks();
  }

  function fields() {
    const oldAccount = builtin && data.config?.enabled && (needsLogin || (accounts.length && accounts[0].user_id !== data.config.user_id));
    const stop = oldAccount ? `<p class="note">账号 ${esc(data.config.user_id)} 的自动同步仍在运行。停用后，待处理任务将失效。</p>
      <button type="button" class="outline sm" data-folder="stop">停用原账号同步</button>` : "";
    if (needsLogin) return folderLoginPrompt() + stop;
    const accountOptions = accounts.map(row => {
      const label = builtin ? `当前登录 · ${accountText({ ...row, id: row.user_id })}`
        : `${row.account} · ${row.unavailable ? "不可用" : row.username || row.user_id || "待核对"}`;
      return [row.account, label, row.unavailable];
    });
    const folderOptions = (folders || []).map(row => [row.id, `${row.title} · ${row.chat_count} 个会话 (#${row.id})`]);
    const linkOptions = (links || []).map(row => [row.slug, `${row.title || "分享链接"} · ${row.url}`]);
    const link = links?.find(row => row.slug === draft.invite_slug);
    const folderHint = !draft.account ? "请先选择账号" : folders?.length === 0 ? "暂无文件夹，可在下方新建" : "请选择文件夹";
    const linkHint = !draft.folder_id ? "请先选择文件夹" : links?.length === 0 ? "暂无分享链接，可在下方新建" : "请选择固定分享链接";
    const invalidFolders = (folders || []).filter(row => row.id !== draft.folder_id && !row.shared)
      .map(row => [row.id, `${row.title} (#${row.id})`]);
    const switches = Object.entries(folderSwitches).map(([key, label]) => {
      if (key === "archive_after_add" && !builtin) return "";
      let extra = "";
      if (key === "remove_invalid" && draft.remove_invalid) {
        const source = draft.sync_link ? "原文件夹和固定链接" : "原文件夹";
        const hint = draft.invalid_folder_id
          ? `从${source}移除后，自动转存到所选文件夹。`
          : `自动从${source}移除。可选择另一个未分享的文件夹集中存放失效频道。`;
        extra = folderSelect("失效频道文件夹（可选）", "invalid_folder_id", draft.invalid_folder_id, invalidFolders, "仅移除，不转存")
          + `<small class="muted">${hint}</small>`;
      }
      if (key === "archive_after_add" && draft.archive_after_add) {
        extra = '<small class="muted">仅归档本次新加入的会话，包含确认初始化时新增的频道。可在 Telegram「已归档聊天」中查看。</small>';
      }
      return `<div class="between optrow under"><span>${label}</span>
        <button type="button" role="switch" class="switch${draft[key] ? " active" : ""}" aria-label="${label}" aria-checked="${draft[key]}" data-folder="switch" data-key="${key}"></button></div>${extra}`;
    }).join("");
    return `<p class="muted">${builtin ? "内置 · 当前登录账号" : "远程 · 多账号"}</p>
      ${stop}
      ${data.stale ? '<p class="error">同步模式或服务地址已变化，请重新选择同步目标。</p>' : ""}
      ${folderSelect("账号", "account", draft.account, accountOptions)}
      ${!builtin && draft.user_id ? `<small>用户 ID　${esc(draft.user_id)}</small>` : ""}
      ${folderSelect("文件夹", "folder_id", draft.folder_id, folderOptions, folderHint)}
      ${folderSelect("固定分享链接", "invite_slug", draft.invite_slug, linkOptions, linkHint)}
      ${link ? `<div class="note">${esc(link.url)}</div>` : ""}
      <details class="box" ${creationOpen ? "open" : ""}><summary>新建文件夹或分享链接</summary><div class="body">
        <label class="field">名称<input name="title" value="${esc(creationTitle)}" placeholder="文件夹名称或分享链接标题"></label>
        <div class="line">
          <button type="button" class="outline sm" data-folder="folder" ${draft.user_id ? "" : "disabled"}>新建文件夹</button>
          <button type="button" class="outline sm" data-folder="link" ${draft.folder_id ? "" : "disabled"}>新建分享链接</button>
        </div>
      </div></details>
      ${switches}
      <p class="muted">只增减任务频道，保留手动内容。保存后可预览并初始化现有频道。</p>
      <button type="button" class="outline" data-folder="initialize" ${!syncChanged() && draft.enabled ? "" : "disabled"}>预览初始化</button>
      ${syncChanged() && data.config ? '<p class="note">更改配置后，旧配置的待处理任务将失效。</p>' : ""}`;
  }
  function reviewBody() {
    const { kind, title, preview } = review;
    const folder = folders?.find(item => item.id === draft.folder_id);
    const targetName = kind === "folder" ? title : `${folder?.title || "文件夹"} #${draft.folder_id}`;
    const link = kind === "initialize" && draft.sync_link ? draft.invite_slug : "";
    const channelList = ids => ids.map(id => {
      const topic = preview.titles?.[id];
      return esc(topic ? `${topic} · ${id}` : String(id));
    }).join("<br>") || "无";
    return `<p>${esc(draft.account)}（${esc(draft.user_id)}） · ${esc(targetName)}</p>
      ${kind === "link" ? `<p>将分享以下可分享的会话，包含手动添加的内容。${esc(title)}</p>` : ""}
      ${link ? `<p>固定链接 · ${esc(link)}</p>` : ""}
      <details class="note"><summary>${kind === "link" ? "可分享" : "任务组有效频道"} · ${preview.ids.length} 个</summary>${channelList(preview.ids)}</details>
      ${[["added", kind === "link" ? "加入链接" : "加入文件夹"], ["link_added", "加入固定链接"], ["skipped_ids", "跳过"]].map(([key, label]) =>
        `<p>${label} · ${preview[key].length} 个${preview[key].length ? `<br>${channelList(preview[key])}` : ""}</p>`).join("")}
      ${preview.link_skipped_ids?.length ? `<p class="note">以下频道可加入文件夹，暂时无法加入固定链接。请核对主账号的邀请用户权限，补齐后重新预览。<br>${channelList(preview.link_skipped_ids)}</p>` : ""}
      ${preview.archive_ids?.length ? `<p class="note">将自动归档「加入文件夹」中的 ${preview.archive_ids.length} 个新增频道。</p>` : ""}
      ${!preview.can_write ? '<p class="muted">当前没有需要写入的频道</p>' : ""}`;
  }

  function bindButtons(root) {
    root.querySelectorAll("[data-folder]").forEach(button => {
      button.onclick = () => run(() => act(button));
    });
  }

  function draw() {
    if (!active()) return;
    const position = modal.scrollTop;
    const body = review ? reviewBody() : `${data.configured ? fields() : '<p class="note">请先在系统设置中配置文件夹同步服务。</p>'}
      <div class="between optrow"><strong>同步记录</strong><button type="button" class="link" data-folder="refresh">刷新状态</button></div>
      <div id="folder-jobs">${folderJobList(data)}</div>`;
    const footer = review ? `<button class="outline" data-folder="back">返回</button>
      <button class="primary" data-folder="confirm" ${review.preview.can_write ? "" : "disabled"}>确认${folderActions[review.kind]}</button>`
      : `<button class="outline" data-action="modal-close">关闭</button>
         ${data.configured && !needsLogin ? '<button class="primary" data-folder="save">保存设置</button>' : ""}`;
    setModal({ title: review ? folderActions[review.kind] : title,
      body: `<div class="folder-panel">${feedback ? `<p class="note" role="status">${esc(feedback)}</p>` : ""}${body}</div>`,
      footer });
    sequence = modalRenderSeq;
    if (!review) modal.scrollTop = position;
    bindButtons(modal);
    const name = modal.querySelector('.folder-panel [name="title"]');
    if (name) {
      name.oninput = () => { creationTitle = name.value; };
      const details = name.closest("details");
      details.ontoggle = () => { if (details.isConnected) creationOpen = details.open; };
    }
    modal.querySelectorAll(".folder-panel select").forEach(select => {
      select.onchange = () => run(() => selectTarget(select));
    });
  }

  function disableControls() {
    modal.querySelectorAll("[data-folder], .folder-panel select, .folder-panel input").forEach(el => { el.disabled = true; });
  }

  async function run(operation) {
    if (busy || !active()) return;
    busy = true;
    feedback = "";
    setModalError("");
    disableControls();
    try {
      await operation();
    } catch (error) {
      feedback = errorMessage(error);
    } finally {
      busy = false;
      draw();
    }
  }

  function selectFolder(id) {
    Object.assign(draft, { folder_id: id, invite_slug: "", sync_link: false, invalid_folder_id: 0, archive_after_add: false });
    links = null;
  }

  async function selectTarget(select) {
    watchedId = null;
    if (select.name === "account") {
      draft.account = select.value;
      draft.user_id = 0;
      selectFolder(0);
      await loadFolders();
    } else if (select.name === "folder_id") {
      selectFolder(Number(select.value));
      await loadLinks();
    } else if (select.name === "invalid_folder_id") {
      draft.invalid_folder_id = Number(select.value);
    } else {
      draft.invite_slug = select.value;
      draft.sync_link = Boolean(select.value);
    }
  }

  async function refresh(pollSequence = null) {
    const latest = await api(path);
    if (pollSequence !== null && (!active() || busy || pollSequence !== sequence)) return;
    if (latest.revision !== data.revision || latest.service_id !== data.service_id) {
      throw new Error("同步配置已改变，请关闭后重新打开。");
    }
    data.jobs = latest.jobs;
    data.cloning = latest.cloning;
    const job = data.jobs.find(row => row.id === watchedId);
    const created = job?.status === "done" && ["folder", "link"].includes(job.kind)
      && job.account === draft.account && job.user_id === draft.user_id;
    if (!created) {
      if (!job || !["pending", "retry"].includes(job.status)) watchedId = null;
      if (pollSequence !== null) {
        const jobs = modal.querySelector("#folder-jobs");
        jobs.innerHTML = folderJobList(data);
        bindButtons(jobs);
      }
      return;
    }
    if (pollSequence !== null) {
      // 新建成功时才需要更新下拉选项，等名称输入结束后再重绘。
      if (isEditingField()) return;
      return run(() => applyResult(job));
    }
    await applyResult(job);
  }

  async function applyResult(job) {
    watchedId = null;
    if (job.kind === "folder") {
      selectFolder(job.result.folder_id);
      await loadFolders();
      feedback = "已创建并选中文件夹，请保存设置。";
    } else if (job.kind === "link" && draft.folder_id === job.folder_id) {
      draft.invite_slug = job.result.slug;
      draft.sync_link = true;
      await loadLinks();
      feedback = "已创建并选中分享链接，请保存设置。";
    }
  }

  async function act(button) {
    const action = button.dataset.folder;
    if (action === "switch") {
      const key = button.dataset.key;
      draft[key] = !draft[key];
      if (key === "remove_invalid" && !draft.remove_invalid) draft.invalid_folder_id = 0;
    } else if (action === "stop") {
      data = await api(path, { method: "PUT", body: JSON.stringify({ ...data.config, enabled: false }) });
      draft.enabled = false;
      feedback = "原账号的自动同步已停用";
    } else if (action === "save") {
      if (!draft.user_id || !draft.folder_id) throw new Error("请先选择账号和文件夹");
      if (draft.enabled && draft.sync_link && !draft.invite_slug) throw new Error("请选择要同步的固定分享链接");
      data = await api(path, { method: "PUT", body: JSON.stringify({ ...draft, ...target() }) });
      feedback = "同步设置已保存";
    } else if (["initialize", "folder", "link"].includes(action)) {
      const name = creationTitle.trim();
      if (action === "folder" && !name) throw new Error("请填写文件夹名称");
      const preview = await api(path + "/preview", { method: "POST", body: JSON.stringify({
        ...target(), kind: action, title: name,
      }) });
      review = { kind: action, title: name, preview };
    } else if (action === "back") {
      review = null;
    } else if (action === "confirm") {
      const job = await api(path + "/confirm", { method: "POST",
        body: JSON.stringify({ request_id: review.preview.request_id }) });
      watchedId = job.id;
      if (review.kind !== "initialize") {
        creationTitle = "";
        creationOpen = false;
      }
      review = null;
      await refresh();
    } else if (action === "retry") {
      watchedId = Number(button.dataset.id);
      await api(`${path}/jobs/${watchedId}/retry`, { method: "POST" });
      await refresh();
    } else if (action === "refresh") {
      await refresh();
    }
  }

  async function poll() {
    if (!active()) return;
    const pending = watchedId || data.cloning.some(task => ACTIVE_QUEUE_STATUSES.has(task.status))
      || data.jobs.some(row => ["pending", "retry"].includes(row.status));
    if (!busy && !review && (pending || data.config?.enabled)) {
      const pollSequence = sequence;
      try {
        await refresh(pollSequence);
      } catch (error) {
        if (active() && sequence === pollSequence) setModalError(errorMessage(error));
      }
    }
    if (active()) setTimeout(poll, pending ? 3000 : 10000);
  }

  if (data.configured) {
    await run(async () => {
      accounts = await api(`${folderBase}/accounts?service_id=${encodeURIComponent(data.service_id)}`);
      if (!active()) return;
      if (builtin) {
        needsLogin = accounts.length === 0;
        if (needsLogin) return;
        if (draft.user_id && draft.user_id !== accounts[0].user_id) {
          draft.account = "";
          draft.user_id = 0;
          selectFolder(0);
          feedback = "登录账号已切换，请重新选择账号、文件夹和固定链接后保存。";
          return;
        }
        // 首次配置只读取当前账号的文件夹，绑定目标仍由用户选择并保存。
        if (!data.config && !data.stale) {
          draft.account = accounts[0].account;
          draft.user_id = accounts[0].user_id;
        }
      }
      await loadFolders();
    });
  } else {
    draw();
  }
  if (active()) setTimeout(poll, 3000);
}
