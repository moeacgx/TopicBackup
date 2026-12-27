import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parent.parent


WIZARD_RACE_SCRIPT = r"""
const fs = require("fs");
const vm = require("vm");
const code = fs.readFileSync(process.argv[2], "utf8");
const requests = [];
let resolvePreview = null;
let bindCleanup = {};
let modalMarkup = "";
let requestHold = null;
const modalError = { textContent: "" };
const toastEl = { textContent: "", className: "" };

function makeResponse(data) {
  return {
    ok: true,
    status: 200,
    url: "",
    redirected: false,
    headers: { get: () => "application/json" },
    text: async () => JSON.stringify(data),
  };
}

function bindPreview(overrides = {}) {
  return makeResponse({
    ok: true,
    channel_chat_id: -100777,
    channel_title: "目标频道",
    channel_username: null,
    current_channel_chat_id: null,
    existing_binding: false,
    binding_active: false,
    same_target: false,
    reactivated: false,
    requires_cleanup: true,
    impact: {
      queued_tasks: 0,
      running_tasks: 0,
      stopping_tasks: 0,
      banned_records: 0,
    },
    ...overrides,
  });
}

const modal = {
  open: true,
  get innerHTML() {
    return modalMarkup;
  },
  set innerHTML(value) {
    modalMarkup = String(value);
    modalError.textContent = "";
  },
  scrollTop: 0,
  close() {
    this.open = false;
  },
  showModal() {
    this.open = true;
  },
  addEventListener() {},
  getBoundingClientRect() {
    return { left: 0, right: 0, top: 0, bottom: 0 };
  },
};

const documentStub = {
  getElementById(id) {
    if (id === "modal") {
      return modal;
    }
    if (id === "modal-error") {
      return modalError;
    }
    if (id === "toast") {
      return toastEl;
    }
    return null;
  },
  querySelector() {
    return null;
  },
  querySelectorAll() {
    return [];
  },
  addEventListener() {},
};

const context = {
  console,
  document: documentStub,
  window: { scrollTo() {}, location: { href: "" } },
  localStorage: { getItem: () => null, setItem() {} },
  fetch: async (url, options = {}) => {
    const method = String(options.method || "GET").toUpperCase();
    let body = null;
    if (options.body && typeof options.body === "string") {
      try {
        body = JSON.parse(options.body);
      } catch (error) {
        body = options.body;
      }
    }
    requests.push({ url, method, body });
    if (requestHold && requestHold.matcher(url, method) && !requestHold.resolve) {
      return await new Promise((resolve, reject) => {
        requestHold.resolve = resolve;
        requestHold.reject = reject;
      });
    }
    if (url === "/api/bindings/preview") {
      return await new Promise((resolve) => {
        resolvePreview = resolve;
      });
    }
    if (url === "/api/source-groups" && method === "POST") {
      return makeResponse({ id: 77, title: "G" });
    }
    if (url.includes("/sync-topics")) {
      return makeResponse({ ok: true, topics: [] });
    }
    if (url === "/api/bindings" && method === "POST") {
      return makeResponse({ ok: true, cleanup: bindCleanup });
    }
    if (url.includes("/enabled")) {
      return makeResponse({ ok: true });
    }
    if (url === "/api/source-groups" && method === "GET") {
      return makeResponse([]);
    }
    if (url === "/api/settings/bot-admins") {
      return makeResponse({ admins: [], count: 0 });
    }
    if (url === "/api/settings/performance") {
      return makeResponse({
        profile: "balanced",
        base_profile: "balanced",
        values: {
          history_download: 2,
          realtime_retransfer: 2,
          md5_mutation: 1,
          upload_connections: 4,
        },
        cleanup_hours: 24,
        md5_mutation_enabled: false,
      });
    }
    return makeResponse({});
  },
  setTimeout,
  clearTimeout,
  setInterval,
  clearInterval,
  FormData: class {},
  Promise,
  JSON,
  Number,
  String,
  Boolean,
  Array,
  Object,
  Map,
  Set,
  BigInt,
  Error,
  RegExp,
  encodeURIComponent,
  decodeURIComponent,
};

vm.createContext(context);
vm.runInContext(code, context);

function resetBase() {
  context.__button = {
    dataset: {},
    disabled: false,
    innerHTML: "",
    textContent: "",
  };
  modal.open = true;
  modalMarkup = "";
  modalError.textContent = "";
  toastEl.textContent = "";
  toastEl.className = "";
  bindCleanup = {};
  requestHold = null;
  resolvePreview = null;
  requests.length = 0;
  vm.runInContext(
    `if (typeof toastTimer !== "undefined" && toastTimer) {
       clearTimeout(toastTimer);
       toastTimer = null;
     }
     state.page = 0;
     state.sourceGroups = [{ id: 55, title: "测试组", enabled: 1 }];
     state.topics = [];
     state.bindings = [];
     state.topicModal = null;
     state.wizard = null;`,
    context
  );
}

function resetWizard() {
  resetBase();
  vm.runInContext(
    `state.wizard = {
       step: 2,
       saving: false,
       groupId: null,
       sourceRef: "src",
       existingGroupId: 55,
       sourceChatId: -100,
       sourceTitle: "G",
       topics: [
         { topic_id: 1, title: "话题A" },
         { topic_id: 2, title: "话题B" }
       ],
       selectedTopicId: 1,
       selectedTopicTitle: "话题A",
       channelRef: "@chan"
     };
     renderWizardDialog();`,
    context
  );
}

function resetTopicModal() {
  resetBase();
  vm.runInContext(
    `state.topics = [{ source_group_id: 55, topic_id: 1, title: "话题A" }];
     state.topicModal = { groupId: 55, topicId: 1, channelValue: "@chan" };
     renderTopicModal();`,
    context
  );
}

async function waitForPreview(label) {
  for (let index = 0; index < 50 && !resolvePreview; index += 1) {
    await new Promise((resolve) => setTimeout(resolve, 1));
  }
  if (!resolvePreview) {
    throw new Error("preview request was not issued: " + label);
  }
}

async function waitForModalText(fragment, label) {
  for (let index = 0; index < 50; index += 1) {
    if (modal.innerHTML.includes(fragment)) {
      return;
    }
    await new Promise((resolve) => setTimeout(resolve, 1));
  }
  throw new Error(label + ": modal missing " + fragment + "; html=" + modal.innerHTML);
}

async function confirmDialog(fragment, label) {
  await waitForModalText(fragment, label);
  if (!vm.runInContext("!!modalResolver", context)) {
    throw new Error(label + ": confirm dialog has no modal resolver");
  }
  await vm.runInContext('handleAction("modal-confirm", {})', context);
}

function holdNextRequest(matcher, label) {
  requestHold = { matcher, label, resolve: null, reject: null };
}

async function waitForHeldRequest(label) {
  for (let index = 0; index < 50; index += 1) {
    if (requestHold && requestHold.resolve) {
      return;
    }
    await new Promise((resolve) => setTimeout(resolve, 1));
  }
  throw new Error(label + ": held request was not issued");
}

function resolveHeldRequest(response) {
  if (!requestHold || !requestHold.resolve) {
    throw new Error("no held request to resolve");
  }
  const hold = requestHold;
  requestHold = null;
  hold.resolve(response);
}

function rejectHeldRequest(error) {
  if (!requestHold || !requestHold.reject) {
    throw new Error("no held request to reject");
  }
  const hold = requestHold;
  requestHold = null;
  hold.reject(error);
}

function findRequest(predicate, label) {
  const request = requests.find(predicate);
  if (!request) {
    throw new Error(label + ": missing request " + JSON.stringify(requests));
  }
  return request;
}

function assertNoWriteRequests(label) {
  const writes = requests.filter(
    (item) =>
      (item.url === "/api/source-groups" && item.method === "POST") ||
      item.url.includes("/sync-topics") ||
      (item.url === "/api/bindings" && item.method === "POST") ||
      item.url.includes("/enabled")
  );
  if (writes.length) {
    throw new Error(label + ": unexpected writes " + JSON.stringify(writes));
  }
}

function assertStandbyModalIntact(html, label) {
  if (!modal.open || modal.innerHTML !== html || !modal.innerHTML.includes("添加备用频道")) {
    throw new Error(label + ": standby modal was overwritten or closed");
  }
  if (toastEl.textContent !== "") {
    throw new Error(label + ": unexpected late toast: " + toastEl.textContent);
  }
  if (modalError.textContent !== "") {
    throw new Error(label + ": unexpected late modal error: " + modalError.textContent);
  }
}

function hasDisabledInput(html, inputMarker) {
  const markerIndex = html.indexOf(inputMarker);
  if (markerIndex < 0) {
    return false;
  }
  const tagStart = html.lastIndexOf("<input", markerIndex);
  const tagEnd = html.indexOf(">", markerIndex);
  return (
    tagStart >= 0 &&
    tagEnd > markerIndex &&
    html.slice(tagStart, tagEnd).includes(" disabled")
  );
}

function assertTopicSubmitting(label) {
  const html = modal.innerHTML;
  if (
    !modal.open ||
    !hasDisabledInput(html, 'data-input="topic-channel"') ||
    !html.includes('data-action="topic-save" disabled') ||
    !html.includes("保存中...")
  ) {
    throw new Error(label + ": topic controls were not disabled during submit: " + html);
  }
}

function assertTopicEditable(label) {
  const html = modal.innerHTML;
  if (
    !modal.open ||
    hasDisabledInput(html, 'data-input="topic-channel"') ||
    html.includes('data-action="topic-save" disabled') ||
    html.includes("保存中...") ||
    !html.includes("保存设置")
  ) {
    throw new Error(label + ": topic modal did not return to editable state: " + html);
  }
}

function assertWizardSubmitting(label) {
  const html = modal.innerHTML;
  if (
    !modal.open ||
    !hasDisabledInput(html, 'data-input="wizard-channel"') ||
    !html.includes('data-action="wizard-next" disabled') ||
    !html.includes("绑定中...")
  ) {
    throw new Error(label + ": wizard controls were not disabled during submit: " + html);
  }
}

(async () => {
  await new Promise((resolve) => setTimeout(resolve, 0));

  // 预览期间旁路修改向导状态，确认与提交仍应使用原始快照（含话题名称）。
  resetWizard();
  const firstAdvance = vm.runInContext("wizardAdvance(__button)", context);
  await waitForPreview("snapshot scenario");
  assertWizardSubmitting("snapshot preview");

  vm.runInContext("wizardPrev()", context);
  await vm.runInContext(
    'handleChangeEvent({ target: { dataset: { change: "wizard-topic" }, value: "2", checked: true } })',
    context
  );
  const duringPreview = vm.runInContext(
    "({ step: state.wizard && state.wizard.step, topicId: state.wizard && state.wizard.selectedTopicId, saving: state.wizard && state.wizard.saving })",
    context
  );
  if (
    duringPreview.step !== 2 ||
    duringPreview.topicId !== 1 ||
    duringPreview.saving !== true
  ) {
    throw new Error("wizard state mutated during preview: " + JSON.stringify(duringPreview));
  }
  vm.runInContext(
    `Object.assign(state.wizard, {
       sourceRef: "mutated-src",
       existingGroupId: 99,
       selectedTopicId: 2,
       selectedTopicTitle: "话题B",
       channelRef: "@mutated"
     })`,
    context
  );

  resolvePreview(
    bindPreview({
      existing_binding: true,
      binding_active: true,
      current_channel_chat_id: -100123,
    })
  );
  await waitForModalText("更换目标频道？", "snapshot confirm");
  const snapshotConfirmHtml = modal.innerHTML;
  if (!snapshotConfirmHtml.includes("话题A") || snapshotConfirmHtml.includes("话题B")) {
    throw new Error("confirm used mutated topic title: " + snapshotConfirmHtml);
  }
  await confirmDialog("更换目标频道？", "snapshot confirm");
  await firstAdvance;

  const previewRequest = findRequest(
    (item) => item.url === "/api/bindings/preview",
    "snapshot scenario"
  );
  const sourceGroupRequest = findRequest(
    (item) => item.url === "/api/source-groups" && item.method === "POST",
    "snapshot scenario"
  );
  findRequest(
    (item) => item.url === "/api/source-groups/77/sync-topics" && item.method === "POST",
    "snapshot scenario"
  );
  const bindRequest = findRequest(
    (item) => item.url === "/api/bindings" && item.method === "POST",
    "snapshot scenario"
  );
  const enabledRequest = findRequest(
    (item) => item.url.includes("/enabled"),
    "snapshot scenario"
  );
  if (
    previewRequest.body.source_group_id !== 55 ||
    previewRequest.body.topic_id !== 1 ||
    previewRequest.body.channel_ref !== "@chan"
  ) {
    throw new Error("preview used wrong snapshot: " + JSON.stringify(requests));
  }
  if (sourceGroupRequest.body.chat_ref !== "src") {
    throw new Error("source group used mutated ref: " + JSON.stringify(requests));
  }
  if (
    bindRequest.body.topic_id !== 1 ||
    bindRequest.body.source_group_id !== 77 ||
    bindRequest.body.channel_ref !== "@chan"
  ) {
    throw new Error("bind used wrong snapshot: " + JSON.stringify(requests));
  }
  if (!enabledRequest.url.includes("/topics/77/1/enabled")) {
    throw new Error("enable used wrong snapshot: " + JSON.stringify(requests));
  }
  if (toastEl.textContent !== "已启用「话题A」备份") {
    throw new Error("success toast used wrong topic snapshot: " + toastEl.textContent);
  }
  if (vm.runInContext("state.wizard", context) !== null) {
    throw new Error("wizard was not cleared after success");
  }

  // 向导首次建组（无 existingGroupId）提交期间，目标频道输入框也应保持禁用。
  resetWizard();
  vm.runInContext("state.wizard.existingGroupId = null;", context);
  holdNextRequest(
    (url, method) => url === "/api/source-groups" && method === "POST",
    "wizard first create disabled"
  );
  const firstCreatePending = vm.runInContext("wizardAdvance(__button)", context);
  await waitForHeldRequest("wizard first create disabled");
  assertWizardSubmitting("wizard first create disabled");
  resolveHeldRequest(makeResponse({ id: 77, title: "G" }));
  await firstCreatePending;
  findRequest(
    (item) => item.url === "/api/source-groups/77/sync-topics" && item.method === "POST",
    "wizard first create disabled"
  );
  findRequest(
    (item) => item.url === "/api/bindings" && item.method === "POST",
    "wizard first create disabled"
  );
  findRequest(
    (item) => item.url === "/api/topics/77/1/enabled",
    "wizard first create disabled"
  );
  if (toastEl.textContent !== "已启用「话题A」备份") {
    throw new Error(
      "wizard first create disabled toast mismatch: " + toastEl.textContent
    );
  }

  // 向导首次绑定需清理时，正常确认后应继续创建、同步、绑定并启用。
  resetWizard();
  let pending = vm.runInContext("wizardAdvance(__button)", context);
  await waitForPreview("wizard cleanup confirm");
  resolvePreview(
    bindPreview({
      existing_binding: false,
      binding_active: false,
      impact: {
        queued_tasks: 1,
        running_tasks: 0,
        stopping_tasks: 0,
        banned_records: 2,
      },
    })
  );
  await waitForModalText("清理并绑定频道？", "wizard cleanup confirm");
  if (
    !modal.innerHTML.includes("删除 1 个非运行恢复任务") ||
    !modal.innerHTML.includes("清除 2 条封禁记录")
  ) {
    throw new Error("wizard cleanup confirm missed impact details: " + modal.innerHTML);
  }
  await confirmDialog("清理并绑定频道？", "wizard cleanup confirm");
  await pending;
  const wizardCleanupSource = findRequest(
    (item) => item.url === "/api/source-groups" && item.method === "POST",
    "wizard cleanup confirm"
  );
  findRequest(
    (item) => item.url === "/api/source-groups/77/sync-topics" && item.method === "POST",
    "wizard cleanup confirm"
  );
  const wizardCleanupBind = findRequest(
    (item) => item.url === "/api/bindings" && item.method === "POST",
    "wizard cleanup confirm"
  );
  const wizardCleanupEnabled = findRequest(
    (item) => item.url === "/api/topics/77/1/enabled",
    "wizard cleanup confirm"
  );
  if (wizardCleanupSource.body.chat_ref !== "src") {
    throw new Error("wizard cleanup created wrong source group: " + JSON.stringify(requests));
  }
  if (
    wizardCleanupBind.body.source_group_id !== 77 ||
    wizardCleanupBind.body.topic_id !== 1 ||
    wizardCleanupBind.body.channel_ref !== "@chan"
  ) {
    throw new Error("wizard cleanup bound wrong topic: " + JSON.stringify(requests));
  }
  if (!wizardCleanupEnabled.body || wizardCleanupEnabled.body.enabled !== true) {
    throw new Error("wizard cleanup did not enable topic: " + JSON.stringify(requests));
  }
  if (toastEl.textContent !== "已启用「话题A」备份") {
    throw new Error("wizard cleanup success toast mismatch: " + toastEl.textContent);
  }

  // 话题设置正常确认换绑后应完成绑定，并按接口清理结果显示提示。
  resetTopicModal();
  bindCleanup = { banned_deleted: 1, queue_deleted: 2 };
  pending = vm.runInContext("saveTopic(__button)", context);
  await waitForPreview("topic rebind confirm");
  resolvePreview(
    bindPreview({
      existing_binding: true,
      binding_active: true,
      current_channel_chat_id: -100123,
    })
  );
  await waitForModalText("更换目标频道？", "topic rebind confirm");
  if (!modal.innerHTML.includes("话题A")) {
    throw new Error("topic rebind confirm missed topic title: " + modal.innerHTML);
  }
  await confirmDialog("更换目标频道？", "topic rebind confirm");
  await pending;
  const topicRebindRequest = findRequest(
    (item) => item.url === "/api/bindings" && item.method === "POST",
    "topic rebind confirm"
  );
  if (
    topicRebindRequest.body.source_group_id !== 55 ||
    topicRebindRequest.body.topic_id !== 1 ||
    topicRebindRequest.body.channel_ref !== "@chan"
  ) {
    throw new Error("topic rebind used wrong values: " + JSON.stringify(requests));
  }
  if (requests.some((item) => item.url.includes("/enabled"))) {
    throw new Error("active topic rebind should not call enabled");
  }
  if (
    toastEl.textContent !==
    "已保存话题绑定（清理封禁记录 1 条，清理旧恢复任务 2 个）"
  ) {
    throw new Error("topic rebind success toast mismatch: " + toastEl.textContent);
  }
  if (vm.runInContext("state.topicModal", context) !== null) {
    throw new Error("topicModal was not cleared after rebind success");
  }

  // 话题设置确认清理遗留记录后应绑定并启用该话题。
  resetTopicModal();
  bindCleanup = { banned_deleted: 2, queue_deleted: 1 };
  pending = vm.runInContext("saveTopic(__button)", context);
  await waitForPreview("topic cleanup confirm");
  resolvePreview(
    bindPreview({
      existing_binding: false,
      binding_active: false,
      impact: {
        queued_tasks: 1,
        running_tasks: 0,
        stopping_tasks: 0,
        banned_records: 2,
      },
    })
  );
  await waitForModalText("清理并绑定频道？", "topic cleanup confirm");
  if (
    !modal.innerHTML.includes("删除 1 个非运行恢复任务") ||
    !modal.innerHTML.includes("清除 2 条封禁记录")
  ) {
    throw new Error("topic cleanup confirm missed impact details: " + modal.innerHTML);
  }
  await confirmDialog("清理并绑定频道？", "topic cleanup confirm");
  await pending;
  const topicCleanupBind = findRequest(
    (item) => item.url === "/api/bindings" && item.method === "POST",
    "topic cleanup confirm"
  );
  const topicCleanupEnabled = findRequest(
    (item) => item.url === "/api/topics/55/1/enabled",
    "topic cleanup confirm"
  );
  if (
    topicCleanupBind.body.source_group_id !== 55 ||
    topicCleanupBind.body.topic_id !== 1 ||
    topicCleanupBind.body.channel_ref !== "@chan"
  ) {
    throw new Error("topic cleanup bound wrong values: " + JSON.stringify(requests));
  }
  if (!topicCleanupEnabled.body || topicCleanupEnabled.body.enabled !== true) {
    throw new Error("topic cleanup did not enable topic: " + JSON.stringify(requests));
  }
  if (
    toastEl.textContent !==
    "已绑定并启用（清理封禁记录 2 条，清理旧恢复任务 1 个）"
  ) {
    throw new Error("topic cleanup success toast mismatch: " + toastEl.textContent);
  }

  // 向导确认换绑提交中打开并关闭其他弹窗，不应中断原向导后续绑定与启用。
  resetWizard();
  holdNextRequest(
    (url, method) => url === "/api/source-groups/77/sync-topics" && method === "POST",
    "wizard other modal close"
  );
  pending = vm.runInContext("wizardAdvance(__button)", context);
  await waitForPreview("wizard other modal close");
  resolvePreview(
    bindPreview({
      existing_binding: true,
      binding_active: true,
      current_channel_chat_id: -100123,
    })
  );
  await confirmDialog("更换目标频道？", "wizard other modal close");
  await waitForHeldRequest("wizard other modal close");
  if (!modal.open || !modal.innerHTML.includes("绑定中...")) {
    throw new Error(
      "wizard submitting UI was not restored after confirm: " + modal.innerHTML
    );
  }
  vm.runInContext("openGroupOptions(55)", context);
  if (!modal.innerHTML.includes("测试组")) {
    throw new Error("wizard other modal was not opened: " + modal.innerHTML);
  }
  vm.runInContext("modalDismiss()", context);
  resolveHeldRequest(makeResponse({ ok: true, topics: [] }));
  await pending;
  findRequest(
    (item) => item.url === "/api/bindings" && item.method === "POST",
    "wizard other modal close"
  );
  findRequest(
    (item) => item.url === "/api/topics/77/1/enabled",
    "wizard other modal close"
  );
  if (toastEl.textContent !== "已启用「话题A」备份") {
    throw new Error("wizard other modal close toast mismatch: " + toastEl.textContent);
  }
  if (vm.runInContext("state.wizard", context) !== null) {
    throw new Error("wizard other modal close did not clear state");
  }

  // 话题设置确认清理提交中打开并关闭其他弹窗，关闭不应取消原话题提交与启用。
  resetTopicModal();
  holdNextRequest(
    (url, method) => url === "/api/bindings" && method === "POST",
    "topic other modal close"
  );
  pending = vm.runInContext("saveTopic(__button)", context);
  await waitForPreview("topic other modal close");
  assertTopicSubmitting("topic other modal close preview");
  resolvePreview(
    bindPreview({
      existing_binding: false,
      binding_active: false,
      impact: {
        queued_tasks: 1,
        running_tasks: 0,
        stopping_tasks: 0,
        banned_records: 2,
      },
    })
  );
  await confirmDialog("清理并绑定频道？", "topic other modal close");
  await waitForHeldRequest("topic other modal close");
  if (
    !modal.open ||
    !modal.innerHTML.includes("保存中...") ||
    !modal.innerHTML.includes('data-action="topic-save" disabled')
  ) {
    throw new Error(
      "topic submitting UI was not restored after confirm: " + modal.innerHTML
    );
  }
  vm.runInContext("openGroupOptions(55)", context);
  vm.runInContext("modalDismiss()", context);
  resolveHeldRequest(makeResponse({ ok: true, cleanup: {} }));
  await pending;
  findRequest(
    (item) => item.url === "/api/topics/55/1/enabled",
    "topic other modal close"
  );
  if (toastEl.textContent !== "已绑定并启用") {
    throw new Error("topic other modal close toast mismatch: " + toastEl.textContent);
  }
  if (vm.runInContext("state.topicModal", context) !== null) {
    throw new Error("topic other modal close did not clear state");
  }

  // 预览等待期间点击解除绑定并取消，随后预览失败时应恢复可编辑界面。
  resetTopicModal();
  vm.runInContext(
    `state.bindings = [{
       source_group_id: 55,
       topic_id: 1,
       active: 1,
       channel_chat_id: -100777,
       channel_title: "频道A"
     }];
     state.topicModal.channelValue = "@bad";
     renderTopicModal();`,
    context
  );
  pending = vm.runInContext("saveTopic(__button)", context);
  await waitForPreview("topic preview failure after unbind cancel");
  assertTopicSubmitting("topic preview failure after unbind cancel");
  const unbindPending = vm.runInContext("unbindTopic()", context);
  await waitForModalText("解除绑定？", "topic preview failure after unbind cancel");
  await vm.runInContext('handleAction("modal-cancel", {})', context);
  await unbindPending;
  assertTopicSubmitting("topic preview failure after unbind cancel confirm");
  resolvePreview(Promise.reject(new Error("preview failed")));
  await pending;
  if (toastEl.textContent !== "检查目标频道失败：preview failed") {
    throw new Error(
      "unbind cancel preview failure toast mismatch: " + toastEl.textContent
    );
  }
  if (modalError.textContent !== "preview failed") {
    throw new Error(
      "unbind cancel preview failure modal error mismatch: " + modalError.textContent
    );
  }
  assertTopicEditable("unbind cancel preview failure");
  if (!modal.innerHTML.includes('value="@bad"')) {
    throw new Error("topic editable UI lost channel value: " + modal.innerHTML);
  }
  if (vm.runInContext("state.topicModal && state.topicModal.saving", context) !== false) {
    throw new Error("topic saving flag was not cleared after preview failure");
  }

  // 向导确认换绑后保持新弹窗（含删除确认）打开，原操作成功不得关闭或清理其 resolver。
  resetWizard();
  holdNextRequest(
    (url, method) => url === "/api/source-groups/77/sync-topics" && method === "POST",
    "wizard delete confirm hold"
  );
  pending = vm.runInContext("wizardAdvance(__button)", context);
  await waitForPreview("wizard delete confirm hold");
  resolvePreview(
    bindPreview({
      existing_binding: true,
      binding_active: true,
      current_channel_chat_id: -100123,
    })
  );
  await confirmDialog("更换目标频道？", "wizard delete confirm hold");
  await waitForHeldRequest("wizard delete confirm hold");
  vm.runInContext("openGroupOptions(55)", context);
  const deletePending = vm.runInContext("deleteGroup(55)", context);
  await waitForModalText("删除任务组？", "wizard delete confirm hold");
  const deleteConfirmHtml = modal.innerHTML;
  if (!vm.runInContext("!!modalResolver", context)) {
    throw new Error("delete confirm modal resolver was not created");
  }
  resolveHeldRequest(makeResponse({ ok: true, topics: [] }));
  await pending;
  findRequest(
    (item) => item.url === "/api/bindings" && item.method === "POST",
    "wizard delete confirm hold"
  );
  if (!modal.open || modal.innerHTML !== deleteConfirmHtml) {
    throw new Error("original wizard success closed or overwrote delete confirm");
  }
  if (!vm.runInContext("!!modalResolver", context)) {
    throw new Error("original wizard success cleared unrelated modalResolver");
  }
  if (toastEl.textContent !== "已启用「话题A」备份") {
    throw new Error("wizard delete confirm hold toast mismatch: " + toastEl.textContent);
  }
  await vm.runInContext('handleAction("modal-cancel", {})', context);
  await deletePending;

  // 话题设置确认换绑后保持其他弹窗打开，原操作失败不得覆盖新弹窗。
  resetTopicModal();
  holdNextRequest(
    (url, method) => url === "/api/bindings" && method === "POST",
    "topic failure other modal"
  );
  pending = vm.runInContext("saveTopic(__button)", context);
  await waitForPreview("topic failure other modal");
  resolvePreview(
    bindPreview({
      existing_binding: true,
      binding_active: true,
      current_channel_chat_id: -100123,
    })
  );
  await confirmDialog("更换目标频道？", "topic failure other modal");
  await waitForHeldRequest("topic failure other modal");
  if (!modal.open || !modal.innerHTML.includes("保存中...")) {
    throw new Error(
      "topic submitting UI was not restored for failure case: " + modal.innerHTML
    );
  }
  vm.runInContext("openGroupOptions(55)", context);
  const otherModalHtml = modal.innerHTML;
  rejectHeldRequest(new Error("bind failed"));
  await pending;
  if (!modal.open || modal.innerHTML !== otherModalHtml) {
    throw new Error("topic failure overwrote other modal");
  }
  if (modalError.textContent !== "") {
    throw new Error("topic failure wrote error into other modal: " + modalError.textContent);
  }
  if (toastEl.textContent !== "保存话题失败：bind failed") {
    throw new Error("topic failure other modal toast mismatch: " + toastEl.textContent);
  }
  if (vm.runInContext("state.topicModal", context) !== null) {
    throw new Error("topic failure other modal did not clear old topic state");
  }
  if (requests.some((item) => item.url.includes("/enabled"))) {
    throw new Error("failed topic bind should not call enabled");
  }

  // 有效向导提交中的预览失败应显示 Toast 与弹窗错误，并保留向导。
  resetWizard();
  pending = vm.runInContext("wizardAdvance(__button)", context);
  await waitForPreview("wizard valid failure");
  resolvePreview(Promise.reject(new Error("preview failed")));
  await pending;
  if (toastEl.textContent !== "绑定频道失败：preview failed") {
    throw new Error("valid wizard failure toast mismatch: " + toastEl.textContent);
  }
  if (modalError.textContent !== "preview failed") {
    throw new Error("valid wizard failure modal error mismatch: " + modalError.textContent);
  }
  if (!modal.open || vm.runInContext("state.wizard", context) === null) {
    throw new Error("valid wizard failure closed or cleared wizard");
  }
  if (vm.runInContext("state.wizard.saving", context) !== false) {
    throw new Error("valid wizard failure left saving flag set");
  }

  // 有效话题设置的预览失败应显示 Toast 与弹窗错误，并保留话题弹窗。
  resetTopicModal();
  pending = vm.runInContext("saveTopic(__button)", context);
  await waitForPreview("topic valid failure");
  resolvePreview(Promise.reject(new Error("topic preview failed")));
  await pending;
  if (toastEl.textContent !== "检查目标频道失败：topic preview failed") {
    throw new Error("valid topic failure toast mismatch: " + toastEl.textContent);
  }
  if (modalError.textContent !== "topic preview failed") {
    throw new Error("valid topic failure modal error mismatch: " + modalError.textContent);
  }
  if (!modal.open || vm.runInContext("state.topicModal", context) === null) {
    throw new Error("valid topic failure closed or cleared topic modal");
  }
  if (vm.runInContext("state.topicModal.saving", context) !== false) {
    throw new Error("valid topic failure left saving flag set");
  }

  // 预览尚未返回时关闭向导并打开其他弹窗，成功结果应被丢弃且不覆盖新弹窗。
  resetWizard();
  pending = vm.runInContext("wizardAdvance(__button)", context);
  await waitForPreview("wizard close success");
  vm.runInContext("modalDismiss()", context);
  vm.runInContext("openStandbyAdd()", context);
  let standbyHtml = modal.innerHTML;
  resolvePreview(bindPreview());
  await pending;
  assertNoWriteRequests("wizard close success");
  assertStandbyModalIntact(standbyHtml, "wizard close success");
  if (vm.runInContext("state.wizard", context) !== null) {
    throw new Error("wizard was not cleared after cancel");
  }

  // 通过关闭按钮取消向导后预览失败，不应写入提示、重新打开向导或覆盖新弹窗。
  resetWizard();
  pending = vm.runInContext("wizardAdvance(__button)", context);
  await waitForPreview("wizard close failure");
  await vm.runInContext('handleAction("modal-close", {})', context);
  vm.runInContext("openStandbyAdd()", context);
  standbyHtml = modal.innerHTML;
  resolvePreview(Promise.reject(new Error("preview failed")));
  await pending;
  assertNoWriteRequests("wizard close failure");
  assertStandbyModalIntact(standbyHtml, "wizard close failure");
  if (vm.runInContext("state.wizard", context) !== null) {
    throw new Error("cancelled wizard was restored after preview failure");
  }

  // 话题设置预览挂起时关闭弹窗并打开其他弹窗，成功结果不应继续绑定或启用。
  resetTopicModal();
  pending = vm.runInContext("saveTopic(__button)", context);
  await waitForPreview("topic close success");
  await vm.runInContext('handleAction("modal-close", {})', context);
  vm.runInContext("openStandbyAdd()", context);
  standbyHtml = modal.innerHTML;
  resolvePreview(bindPreview({ requires_cleanup: false }));
  await pending;
  assertNoWriteRequests("topic close success");
  assertStandbyModalIntact(standbyHtml, "topic close success");
  if (vm.runInContext("state.topicModal", context) !== null) {
    throw new Error("topicModal was not cleared after cancel");
  }

  // 话题设置预览失败时，已关闭的弹窗不应被重新打开或写入迟到错误。
  resetTopicModal();
  pending = vm.runInContext("saveTopic(__button)", context);
  await waitForPreview("topic close failure");
  vm.runInContext("modalDismiss()", context);
  vm.runInContext("openStandbyAdd()", context);
  standbyHtml = modal.innerHTML;
  resolvePreview(Promise.reject(new Error("preview failed")));
  await pending;
  assertNoWriteRequests("topic close failure");
  assertStandbyModalIntact(standbyHtml, "topic close failure");
  if (vm.runInContext("state.topicModal", context) !== null) {
    throw new Error("cancelled topicModal was restored after preview failure");
  }

  vm.runInContext(
    'if (typeof toastTimer !== "undefined" && toastTimer) { clearTimeout(toastTimer); toastTimer = null; }',
    context
  );
  console.log("ok");
})().catch((error) => {
  console.error(error && error.stack ? error.stack : error);
  process.exit(1);
});
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_wizard_submission_snapshot_blocks_topic_change_during_preview(tmp_path):
    script = tmp_path / "wizard_snapshot.test.js"
    script.write_text(WIZARD_RACE_SCRIPT, encoding="utf-8")
    result = subprocess.run(
        [shutil.which("node"), str(script), str(ROOT / "app" / "static" / "app.js")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    assert result.returncode == 0, f"{result.stdout}\n{result.stderr}"
    assert "ok" in result.stdout
