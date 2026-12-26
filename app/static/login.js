async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    credentials: "same-origin",
    ...options,
  });

  const text = await response.text();
  let data = {};
  if (text) {
    try {
      data = JSON.parse(text);
    } catch (error) {
      if (response.ok) {
        throw new Error("接口返回格式异常，请稍后重试");
      }
      data = { detail: text.slice(0, 160) };
    }
  }

  if (!response.ok) {
    const detail = data.detail || data.error || `请求失败（HTTP ${response.status}）`;
    throw new Error(detail);
  }
  return data;
}

function setStatus(text, tone = "info") {
  const el = document.getElementById("login-status");
  if (!el) {
    return;
  }
  el.textContent = text;
  el.classList.remove("is-info", "is-ok", "is-error");
  el.classList.add(`is-${tone}`);
}

async function checkAuthorized() {
  const status = await api("/api/panel-auth/status");
  if (status.authorized) {
    window.location.href = "/";
    return true;
  }
  return false;
}

function wireLoginForm() {
  const form = document.getElementById("panel-login-form");
  const input = document.getElementById("panel-password");
  const btn = document.getElementById("panel-login-btn");
  if (!form || !input || !btn) {
    return;
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const password = input.value.trim();
    if (!password) {
      setStatus("请输入后台密码", "error");
      input.focus();
      return;
    }

    try {
      btn.disabled = true;
      btn.textContent = "正在验证...";
      setStatus("正在验证后台密码...", "info");
      await api("/api/panel-auth/login", {
        method: "POST",
        body: JSON.stringify({ password }),
      });
      setStatus("验证通过，正在进入后台...", "ok");
      window.location.href = "/";
    } catch (error) {
      setStatus(error.message || "验证失败，请重试", "error");
      input.focus();
    } finally {
      btn.disabled = false;
      btn.textContent = "进入后台";
    }
  });
}

(async function bootstrap() {
  try {
    const redirected = await checkAuthorized();
    if (redirected) {
      return;
    }
    wireLoginForm();
  } catch (error) {
    setStatus(error.message || "初始化失败，请刷新页面重试", "error");
  }
})();
