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
  innerHTML: "",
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
    return id === "modal" ? modal : null;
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
      return makeResponse({ ok: true, cleanup: {} });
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

function resetWizard() {
  context.__button = {
    dataset: {},
    disabled: false,
    innerHTML: "",
    textContent: "",
  };
  modal.open = true;
  resolvePreview = null;
  requests.length = 0;
  vm.runInContext(
    `state.page = 0;
     state.topicModal = null;
     state.wizard = {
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
     };`,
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
}

(async () => {
  await new Promise((resolve) => setTimeout(resolve, 0));
  resetWizard();
  const firstAdvance = vm.runInContext("wizardAdvance(__button)", context);
  await waitForPreview("snapshot scenario");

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

  resolvePreview(bindPreview());
  await firstAdvance;

  const previewRequest = requests.find((item) => item.url === "/api/bindings/preview");
  const sourceGroupRequest = requests.find(
    (item) => item.url === "/api/source-groups" && item.method === "POST"
  );
  const bindRequest = requests.find(
    (item) => item.url === "/api/bindings" && item.method === "POST"
  );
  const enabledRequest = requests.find((item) => item.url.includes("/enabled"));
  if (
    !previewRequest ||
    previewRequest.body.source_group_id !== 55 ||
    previewRequest.body.topic_id !== 1 ||
    previewRequest.body.channel_ref !== "@chan"
  ) {
    throw new Error("preview used wrong snapshot: " + JSON.stringify(requests));
  }
  if (!sourceGroupRequest || sourceGroupRequest.body.chat_ref !== "src") {
    throw new Error("source group used mutated ref: " + JSON.stringify(requests));
  }
  if (
    !bindRequest ||
    bindRequest.body.topic_id !== 1 ||
    bindRequest.body.source_group_id !== 77 ||
    bindRequest.body.channel_ref !== "@chan"
  ) {
    throw new Error("bind used wrong snapshot: " + JSON.stringify(requests));
  }
  if (!enabledRequest || !enabledRequest.url.includes("/topics/77/1/enabled")) {
    throw new Error("enable used wrong snapshot: " + JSON.stringify(requests));
  }
  if (vm.runInContext("state.wizard", context) !== null) {
    throw new Error("wizard was not cleared after success");
  }

  // 预览尚未返回时关闭向导并打开其他弹窗，成功结果应被丢弃且不覆盖新弹窗。
  resetWizard();
  let pending = vm.runInContext("wizardAdvance(__button)", context);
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

  // 通过关闭按钮取消向导后预览失败，不应重新打开向导或覆盖新弹窗。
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
  resetWizard();
  vm.runInContext(
    'state.topicModal = { groupId: 55, topicId: 1, channelValue: "@chan" };',
    context
  );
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

  // 话题设置预览失败时，已关闭的弹窗不应被重新打开。
  resetWizard();
  vm.runInContext(
    'state.topicModal = { groupId: 55, topicId: 1, channelValue: "@chan" };',
    context
  );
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
