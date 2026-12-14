const SCOPES = ["ue", "comfy", "blender"];
const SCOPE_LABEL = { ue: "UnrealEngine", comfy: "ComfyUI", blender: "Blender" };
const state = {
  scope: localStorage.getItem("aiue_scope") || "ue",
  sessionId: null,
  sending: false,
  modelSelectBusy: false,
  modelDeleteBusy: false,
  ollamaPullBusy: false,
  shellBusy: false,
  shellEnabled: true,
  activeModel: "",
  lastOllamaSnapshot: null,
  rightSidebarVisible: true,
  rightSidebarExpanded: false,
  toolLogExpanded: false,
  toolLogDismissed: false,
};

function scopeSessionKey(scope) {
  return "aiue_session_id_" + (scope || "ue");
}
function loadScopeSessionId(scope) {
  return localStorage.getItem(scopeSessionKey(scope)) || null;
}
function setScopeSessionId(scope, sessionId) {
  if (sessionId) localStorage.setItem(scopeSessionKey(scope), sessionId);
  else localStorage.removeItem(scopeSessionKey(scope));
}
state.sessionId = loadScopeSessionId(state.scope);

const RIGHT_SIDEBAR_DOUBLE_MIDDLE_MS = 450;
const PULL_STATES_KEY = "aiue_pull_states";

// LAN 访问令牌：配置 WEB_AUTH_TOKEN 后，写一次 localStorage 即可
function authToken() {
  return localStorage.getItem("aiue_auth_token") || "";
}

async function aiueFetch(url, options = {}) {
  const withToken = (opts) => {
    const headers = { ...(opts.headers || {}) };
    const token = authToken();
    if (token) headers["X-Auth-Token"] = token;
    return { ...opts, headers };
  };

  let resp = await fetch(url, withToken(options));
  if (resp.status === 401 && !options.__authRetried) {
    const username = window.prompt("请输入用户名。如果使用的是共享访问令牌，点取消。");
    if (username && username.trim()) {
      const password = window.prompt("密码：");
      if (password) {
        const login = await fetch("/api/v1/auth/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ username: username.trim(), password }),
        });
        if (login.ok) {
          const data = await login.json();
          if (data.token) localStorage.setItem("aiue_auth_token", data.token);
          resp = await fetch(url, withToken({ ...options, __authRetried: true }));
        }
      }
    } else {
      const token = window.prompt("请输入 WEB_AUTH_TOKEN：");
      if (token && token.trim()) {
        localStorage.setItem("aiue_auth_token", token.trim());
        resp = await fetch(url, withToken({ ...options, __authRetried: true }));
      } else {
        localStorage.removeItem("aiue_auth_token");
      }
    }
  }
  return resp;
}
window.aiueFetch = aiueFetch;
const SHELL_OUTPUT_KEY = "aiue_shell_output";

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

function ollamaLibraryUrl(modelName) {
  const base = (modelName || "").split(":")[0];
  return `https://ollama.com/library/${encodeURIComponent(base)}`;
}

function setStatus(id, ok, text, tone) {
  const el = $(id);
  if (!el) return;
  const state = tone || (ok ? "ok" : "err");
  el.classList.toggle("ok", state === "ok");
  el.classList.toggle("warn", state === "warn");
  el.classList.toggle("err", state === "err");
  el.querySelector(".value").textContent = text;
}

function setRailState(id, tone, text) {
  const el = $(id);
  if (!el) return;
  el.classList.remove("ok", "warn", "err");
  el.classList.add(tone);
  const label = el.querySelector("em");
  if (label) label.textContent = text;
}

async function fetchJSON(url, options = {}) {
  const resp = await aiueFetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const detail = data.detail || resp.statusText;
    if (resp.status === 404 && url.includes("/api/shell")) {
      throw new Error("Shell API 不存在 — 请重启 web_app.py 后 Ctrl+F5 刷新");
    }
    if (resp.status === 404 && url.includes("/api/ollama/delete")) {
      throw new Error("Delete API 不存在 — 请重启 web_app.py 后 Ctrl+F5 刷新");
    }
    if (resp.status === 404 && url.includes("/api/ollama/unload")) {
      throw new Error("Unload API 不存在 — 请重启 web_app.py 后 Ctrl+F5 刷新");
    }
    if (resp.status === 404 && url.includes("/api/tool/execute")) {
      throw new Error("Tool API 不存在 — 请重启 web_app.py 后 Ctrl+F5 刷新");
    }
    if (resp.status === 404 && url.includes("/api/project/")) {
      const detailStr = String(data.detail || "");
      if (detailStr.includes("尚未打开")) {
        throw new Error("项目未加载 — 请点击「打开」或重新输入项目路径");
      }
      throw new Error("项目浏览器 API 不存在 — 请重启 web_app.py 后 Ctrl+F5 刷新");
    }
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return data;
}

/* ── Right sidebar layout (中键) ── */
function applyRightSidebarLayout() {
  const app = $(".app");
  if (!app) return;
  app.classList.toggle("right-sidebar-hidden", !state.rightSidebarVisible);
  app.classList.toggle(
    "right-sidebar-expanded",
    state.rightSidebarVisible && state.rightSidebarExpanded
  );
}

function toggleRightSidebarExpand() {
  if (!state.rightSidebarVisible) return;
  state.rightSidebarExpanded = !state.rightSidebarExpanded;
  applyRightSidebarLayout();
}

function toggleRightSidebarVisibility() {
  state.rightSidebarVisible = !state.rightSidebarVisible;
  if (state.rightSidebarVisible) {
    state.rightSidebarExpanded = false;
  }
  applyRightSidebarLayout();
}

function preventMiddleMouseDefault(el) {
  el.addEventListener("mousedown", (e) => {
    if (e.button === 1) e.preventDefault();
  });
  el.addEventListener("auxclick", (e) => {
    if (e.button === 1) e.preventDefault();
  });
}

function initRightSidebarMouseControls() {
  const sidebarRight = $(".sidebar-right");
  const chatArea = $(".chat-area");
  if (!sidebarRight || !chatArea) return;

  chatArea.classList.add("middle-toggle-zone");
  preventMiddleMouseDefault(sidebarRight);
  preventMiddleMouseDefault(chatArea);

  sidebarRight.addEventListener("auxclick", (e) => {
    if (e.button !== 1) return;
    e.preventDefault();
    toggleRightSidebarExpand();
  });

  let chatMiddleClickTimes = [];
  chatArea.addEventListener("auxclick", (e) => {
    if (e.button !== 1) return;
    if (e.target.closest("textarea, button, a, input, select, .tool-log")) return;
    e.preventDefault();

    const now = Date.now();
    chatMiddleClickTimes = chatMiddleClickTimes.filter((t) => now - t < RIGHT_SIDEBAR_DOUBLE_MIDDLE_MS);
    chatMiddleClickTimes.push(now);

    if (chatMiddleClickTimes.length >= 2) {
      chatMiddleClickTimes = [];
      toggleRightSidebarVisibility();
    }
  });

  applyRightSidebarLayout();
}

/* ── Tool log layout (中键) ── */
function applyToolLogLayout() {
  const chatArea = $(".chat-area");
  const toolLog = $("#tool-log");
  if (!chatArea || !toolLog) return;
  chatArea.classList.toggle("tool-log-expanded", state.toolLogExpanded && !toolLog.hidden);
  toolLog.classList.toggle("tool-log-expanded", state.toolLogExpanded && !toolLog.hidden);
}

function toggleToolLogExpand() {
  const toolLog = $("#tool-log");
  if (!toolLog || toolLog.hidden) return;
  state.toolLogExpanded = !state.toolLogExpanded;
  applyToolLogLayout();
}

function initToolLogMouseControls() {
  const toolLog = $("#tool-log");
  if (!toolLog) return;

  preventMiddleMouseDefault(toolLog);

  toolLog.addEventListener("auxclick", (e) => {
    if (e.button !== 1) return;
    if (e.target.closest("#btn-close-log")) return;
    e.preventDefault();
    e.stopPropagation();
    toggleToolLogExpand();
  });
}

/* ── 服务对应的右边栏工作区 tab（切换服务时整体联动） ── */
const SCOPE_WORKSPACE_TABS = {
  ue: [
    { key: "project", label: "项目" },
    { key: "shell", label: "命令行" },
    { key: "assets", label: "资产库" },
  ],
  comfy: [
    { key: "generate", label: "AI 生成" },
    { key: "workflows", label: "工作流" },
    { key: "models", label: "AI 模型" },
    { key: "assets", label: "资产库" },
  ],
  blender: [
    { key: "shell", label: "命令行" },
    { key: "project", label: "项目" },
    { key: "assets", label: "资产库" },
  ],
};
const SCOPE_DEFAULT_TAB = { ue: "project", comfy: "generate", blender: "shell" };
const MAIN_TAB_TITLES = {
  project: "项目", models: "AI 模型", shell: "命令行", tasks: "任务", batch: "批量",
  generate: "AI 生成", workflows: "工作流", assets: "资产库", ops: "运维", monitor: "监控",
};
const MAIN_PANELS = () => ({
  project: $("#right-panel-project"), models: $("#right-panel-models"),
  shell: $("#right-panel-shell"), tasks: $("#right-panel-tasks"), batch: $("#right-panel-batch"),
  generate: $("#right-panel-generate"), workflows: $("#right-panel-workflows"),
  assets: $("#right-panel-assets"), ops: $("#right-panel-ops"), monitor: $("#right-panel-monitor"),
});

/** 选中主工作区某个面板（供 tab 点击与服务切换共用） */
function selectMainTab(name) {
  const title = $("#tool-title");
  if (title) title.textContent = MAIN_TAB_TITLES[name] || name;
  const panels = MAIN_PANELS();
  for (const [key, panel] of Object.entries(panels)) {
    const show = key === name;
    panel?.classList.toggle("active", show);
    if (panel) panel.hidden = !show;
  }
}

/** 按当前服务重建右边栏 tab 并切到该服务默认面板 */
function applyScopeWorkspace(scope) {
  const bar = document.querySelector('.tab-bar-workspace[data-tab-scope="main"]');
  if (!bar) return;
  const tabs = SCOPE_WORKSPACE_TABS[scope] || SCOPE_WORKSPACE_TABS.ue;
  bar.innerHTML = tabs.map(function (t, i) {
    return '<button class="tab' + (i === 0 ? " active" : "") + '" type="button" data-tab="' +
      t.key + '" role="tab">' + t.label + "</button>";
  }).join("");
  bar.querySelectorAll(".tab").forEach(function (tab) {
    tab.addEventListener("click", function () {
      bar.querySelectorAll(".tab").forEach(function (t) { t.classList.toggle("active", t === tab); });
      selectMainTab(tab.dataset.tab);
    });
  });
  const kicker = $("#workspace-kicker");
  if (kicker) kicker.textContent = (SCOPE_LABEL[scope] || "工作区") + " · 工作区";
  selectMainTab(SCOPE_DEFAULT_TAB[scope] || tabs[0].key);
}

/* ── Tabs ── */
function initTabs() {
  $$(".tab-bar").forEach((bar) => {
    const scope = bar.dataset.tabScope || "model";
    bar.querySelectorAll(".tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        const name = tab.dataset.tab;
        bar.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t === tab));

        if (scope === "main") {
          selectMainTab(name);
          return;
        }

        if (scope === "model") {
          const root = $("#right-panel-models");
          root?.querySelectorAll(".tab-panel").forEach((panel) => {
            const show = panel.id === `tab-${name}`;
            panel.classList.toggle("active", show);
            panel.hidden = !show;
          });
        }
      });
    });
  });
}

/* 直接切换右侧面板（不依赖顶部页签 DOM，供创作对话框调用） */
function showRightPanel(name) {
  const panels = {
    project: $("#right-panel-project"),
    models: $("#right-panel-models"),
    shell: $("#right-panel-shell"),
    tasks: $("#right-panel-tasks"),
    batch: $("#right-panel-batch"),
    generate: $("#right-panel-generate"),
    workflows: $("#right-panel-workflows"),
    assets: $("#right-panel-assets"),
    ops: $("#right-panel-ops"),
    monitor: $("#right-panel-monitor"),
  };
  if (!(name in panels)) return false;
  Object.entries(panels).forEach(([key, panel]) => {
    const show = key === name;
    panel?.classList.toggle("active", show);
    if (panel) panel.hidden = !show;
  });
  const titles = {
    project: "项目",
    models: "AI 模型",
    shell: "命令行",
    tasks: "任务",
    batch: "批量",
    generate: "生成",
    workflows: "工作流",
    assets: "资产库",
    ops: "运维",
    monitor: "监控",
  };
  const title = $("#tool-title");
  if (title) title.textContent = titles[name] || name;
  return true;
}
window.showRightPanel = showRightPanel;

function switchMainTab(name) {
  const tab = $(`.tab-bar[data-tab-scope="main"] .tab[data-tab="${name}"]`);
  if (tab) tab.click();
  else showRightPanel(name);
}

function switchModelTab(name) {
  switchMainTab("models");
  const tab = $(`.tab-bar[data-tab-scope="model"] .tab[data-tab="${name}"]`);
  if (tab) tab.click();
}

/* ── Ollama 模型 ── */
const MODEL_PLAY_SVG =
  '<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor">' +
  '<path d="M8 5v14l11-7z"/></svg>';
const MODEL_STOP_SVG =
  '<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor">' +
  '<rect x="6" y="6" width="12" height="12" rx="1.5"/></svg>';

function setModelActionButtonsDisabled(disabled) {
  $$(".model-load-btn, .model-stop-btn").forEach((btn) => {
    btn.disabled = disabled;
  });
}

function updateModelHint(ollama) {
  const hint = $("#model-hint");
  if (!hint) return;
  if (!ollama?.ok) {
    hint.textContent = "Ollama 未连接";
    return;
  }
  const running = ollama.running_models || [];
  if (ollama.pinned) {
    hint.textContent = running.length ? `锁定 · 运行: ${running.join(", ")}` : "已锁定";
    return;
  }
  if (running.length) {
    hint.textContent = `跟随: ${running.join(", ")}`;
    return;
  }
  hint.textContent = `默认 ${ollama.configured_model || "-"}`;
}

function applyOllamaModels(ollama) {
  if (ollama?.ok) {
    state.activeModel = ollama.active_model || "";
    state.lastOllamaSnapshot = { ...ollama };
  }
  renderCurrentModels(ollama);
  renderInstalledModels(ollama);
}

function patchCurrentModelRows(runningModels, activeModel) {
  const snap = state.lastOllamaSnapshot;
  if (!snap?.ok) return;
  renderCurrentModels({
    ...snap,
    running_models: runningModels,
    active_model: activeModel ?? snap.active_model,
  });
}

async function unloadRunningModelsExcept(keepModel) {
  const data = await fetchJSON("/api/status");
  const running = data.ollama?.running_models || [];
  for (const name of running) {
    if (name !== keepModel) {
      await fetchJSON("/api/ollama/unload", {
        method: "POST",
        body: JSON.stringify({ model: name }),
      });
    }
  }
}

function renderCurrentModels(ollama) {
  const list = $("#current-model-list");
  if (!list) return;
  list.innerHTML = "";

  if (!ollama?.ok) {
    list.innerHTML = '<li class="empty-hint">Ollama 未连接</li>';
    updateModelHint(ollama);
    return;
  }

  const models = ollama.models || [];
  const running = new Set(ollama.running_models || []);

  if (!models.length) {
    list.innerHTML = '<li class="empty-hint">暂无可用模型</li>';
    updateModelHint(ollama);
    return;
  }

  for (const name of models) {
    const li = document.createElement("li");
    const isRunning = running.has(name);
    li.className = "model-card model-card-current" + (isRunning ? " active" : "");

    const main = document.createElement("div");
    main.className = "model-card-main";
    const nameEl = document.createElement("span");
    nameEl.className = "model-name";
    nameEl.textContent = name;
    nameEl.title = name;
    main.appendChild(nameEl);

    const runWrap = document.createElement("div");
    runWrap.className = "model-card-run";

    const actionBtn = document.createElement("button");
    actionBtn.type = "button";
    actionBtn.disabled = state.modelSelectBusy;

    if (isRunning) {
      actionBtn.className = "model-stop-btn";
      actionBtn.title = `停止模型 ${name}`;
      actionBtn.setAttribute("aria-label", `停止 ${name}`);
      actionBtn.innerHTML = `<span class="load-icon" aria-hidden="true">${MODEL_STOP_SVG}</span>`;
      actionBtn.addEventListener("click", () => stopModelByName(name));
    } else {
      actionBtn.className = "model-load-btn";
      actionBtn.title = `运行模型 ${name}`;
      actionBtn.setAttribute("aria-label", `运行 ${name}`);
      actionBtn.innerHTML = `<span class="load-icon" aria-hidden="true">${MODEL_PLAY_SVG}</span>`;
      actionBtn.addEventListener("click", () => loadModelByName(name));
    }

    const runLabel = document.createElement("span");
    runLabel.className = "model-run-label";
    runLabel.textContent = isRunning ? "运行中" : "使用模型";
    runLabel.classList.toggle("is-running", isRunning);

    runWrap.appendChild(runLabel);
    runWrap.appendChild(actionBtn);

    li.appendChild(main);
    li.appendChild(runWrap);
    list.appendChild(li);
  }

  updateModelHint(ollama);
}

function renderInstalledModels(ollama) {
  const list = $("#installed-model-links");
  if (!list) return;
  list.innerHTML = "";

  if (!ollama?.ok) {
    list.innerHTML = '<li class="empty-hint">Ollama 未连接</li>';
    return;
  }

  const models = ollama.models || [];
  if (!models.length) {
    list.innerHTML =
      '<li class="empty-hint">暂无模型 · <a href="https://ollama.com/library" target="_blank" rel="noopener">去 Library ↗</a></li>';
    return;
  }

  const running = new Set(ollama.running_models || []);
  const active = ollama.active_model || "";

  for (const name of models) {
    const li = document.createElement("li");
    li.className = "model-card" + (name === active ? " active" : "");

    const main = document.createElement("div");
    main.className = "model-card-main";
    const nameEl = document.createElement("span");
    nameEl.className = "model-name";
    nameEl.textContent = name;
    nameEl.title = name;
    main.appendChild(nameEl);
    if (running.has(name)) {
      const tag = document.createElement("span");
      tag.className = "tag-running";
      tag.textContent = "运行中";
      main.appendChild(tag);
    }

    const actions = document.createElement("div");
    actions.className = "model-card-actions";

    const loadBtn = document.createElement("button");
    loadBtn.type = "button";
    loadBtn.className = "btn-xs primary-xs";
    loadBtn.textContent = "加载";
    loadBtn.title = `ollama run ${name}`;
    loadBtn.addEventListener("click", () => loadModelByName(name));

    const linkBtn = document.createElement("a");
    linkBtn.className = "btn-xs";
    linkBtn.href = ollamaLibraryUrl(name);
    linkBtn.target = "_blank";
    linkBtn.rel = "noopener noreferrer";
    linkBtn.textContent = "↗";
    linkBtn.title = "Ollama Library";

    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "btn-xs danger-xs";
    delBtn.textContent = "删除";
    delBtn.title = `ollama rm ${name}`;
    delBtn.addEventListener("click", () => deleteModelByName(name));

    actions.appendChild(loadBtn);
    actions.appendChild(delBtn);
    actions.appendChild(linkBtn);
    li.appendChild(main);
    li.appendChild(actions);
    list.appendChild(li);
  }
}

const DEFAULT_PULL_TAGS = {
  "qwen2.5": "qwen2.5:7b",
  "llama3.1": "llama3.1:8b",
  "mistral": "mistral:latest",
  "deepseek-r1": "deepseek-r1:latest",
  "codellama": "codellama:latest",
  "gemma2": "gemma2:latest",
  "phi3": "phi3:latest",
  "llava": "llava:latest",
};

function resolvePullTag(item) {
  if (item?.pull_tag) return item.pull_tag;
  if (item?.name && DEFAULT_PULL_TAGS[item.name]) return DEFAULT_PULL_TAGS[item.name];
  return item?.name ? `${item.name}:latest` : "";
}

function getPullStates() {
  try {
    return JSON.parse(localStorage.getItem(PULL_STATES_KEY) || "{}");
  } catch {
    return {};
  }
}

function sanitizePullStates() {
  const all = getPullStates();
  let changed = false;
  for (const [tag, saved] of Object.entries(all)) {
    if (saved?.status === "pulling") {
      delete all[tag];
      changed = true;
    }
  }
  if (changed) localStorage.setItem(PULL_STATES_KEY, JSON.stringify(all));
}

function persistPullState(tag, patch) {
  if (!tag) return;
  const all = getPullStates();
  all[tag] = { ...(all[tag] || {}), ...patch, updatedAt: Date.now() };
  localStorage.setItem(PULL_STATES_KEY, JSON.stringify(all));
}

function clearPullState(tag) {
  if (!tag) return;
  const all = getPullStates();
  if (!all[tag]) return;
  delete all[tag];
  localStorage.setItem(PULL_STATES_KEY, JSON.stringify(all));
}

function persistShellOutput(text, tone) {
  localStorage.setItem(
    SHELL_OUTPUT_KEY,
    JSON.stringify({ text, tone: tone || null, updatedAt: Date.now() })
  );
}

function restoreShellOutput() {
  const output = $("#shell-output");
  if (!output) return;
  try {
    const saved = JSON.parse(localStorage.getItem(SHELL_OUTPUT_KEY) || "null");
    if (!saved?.text) return;
    output.textContent = saved.text;
    output.classList.remove("ok", "err");
    if (saved.tone === "ok") output.classList.add("ok");
    if (saved.tone === "err") output.classList.add("err");
  } catch (_) {}
}

function createTilePullUi(tile, pullBtn, pullTag, delBtn) {
  const status = document.createElement("div");
  status.className = "tile-pull-status";
  status.hidden = true;
  status.innerHTML =
    '<div class="tile-pull-track"><div class="tile-pull-fill"></div></div>' +
    '<span class="tile-pull-label">准备中…</span>';

  const fill = status.querySelector(".tile-pull-fill");
  const label = status.querySelector(".tile-pull-label");
  tile.appendChild(status);

  const toggleDeleteBtn = (show) => {
    if (delBtn) delBtn.hidden = !show;
  };

  const applyVisual = (kind, pct, text, disablePull) => {
    status.hidden = false;
    tile.classList.remove("tile-pulling", "tile-pull-ok", "tile-pull-err");
    if (kind === "pulling") tile.classList.add("tile-pulling");
    if (kind === "success") tile.classList.add("tile-pull-ok");
    if (kind === "error") tile.classList.add("tile-pull-err");
    if (pct != null) fill.style.width = `${pct}%`;
    label.textContent = text;
    pullBtn.disabled = !!disablePull;
    toggleDeleteBtn(kind === "success");
  };

  return {
    start() {
      toggleDeleteBtn(false);
      applyVisual("pulling", 0, "准备中…", true);
      persistPullState(pullTag, { status: "pulling", label: "准备中…", pct: 0 });
    },
    setProgress(pct, text) {
      toggleDeleteBtn(false);
      applyVisual("pulling", pct ?? null, text, true);
      persistPullState(pullTag, { status: "pulling", label: text, pct: pct ?? null });
    },
    setSuccess() {
      applyVisual("success", 100, "✓ 成功", false);
      persistPullState(pullTag, { status: "success", label: "✓ 成功", pct: 100 });
    },
    setError(message) {
      toggleDeleteBtn(false);
      const text = `✗ 失败 · ${message}`;
      applyVisual("error", 0, text, false);
      persistPullState(pullTag, { status: "error", label: text, pct: 0 });
    },
    reset() {
      status.hidden = true;
      toggleDeleteBtn(false);
      tile.classList.remove("tile-pulling", "tile-pull-ok", "tile-pull-err");
      fill.style.width = "0%";
      label.textContent = "准备中…";
      pullBtn.disabled = false;
      clearPullState(pullTag);
    },
    restore(saved) {
      if (!saved?.status || saved.status === "pulling") return;
      if (saved.status === "success") {
        applyVisual("success", saved.pct ?? 100, saved.label || "✓ 成功", false);
        return;
      }
      if (saved.status === "error") {
        applyVisual("error", 0, saved.label || "✗ 失败", false);
      }
    },
  };
}

function parsePullProgress(data) {
  if (data.error) return { error: String(data.error) };
  if (data.status === "success") return { success: true };
  if (data.status === "pulling manifest") return { label: "获取 manifest…" };
  if (data.total != null && data.completed != null) {
    const pct = Math.min(100, Math.round((data.completed / data.total) * 100));
    return {
      pct,
      label: `${pct}% · ${formatBytes(data.completed)} / ${formatBytes(data.total)}`,
    };
  }
  if (data.status) return { label: data.status };
  return null;
}

async function loadOllamaLibraryLinks() {
  const grid = $("#popular-model-links");
  if (!grid) return;
  try {
    const data = await fetchJSON("/api/ollama/library");
    grid.innerHTML = "";
    for (const item of data.popular || []) {
      const tile = document.createElement("div");
      tile.className = "model-tile";

      const head = document.createElement("div");
      head.className = "tile-head";
      const a = document.createElement("a");
      a.href = item.url;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.textContent = item.label;
      a.title = item.url;
      const desc = document.createElement("span");
      desc.className = "tile-desc";
      desc.textContent = item.desc;
      head.appendChild(a);
      head.appendChild(desc);

      const actions = document.createElement("div");
      actions.className = "tile-actions";

      const pullTag = resolvePullTag(item);
      const pullBtn = document.createElement("button");
      pullBtn.type = "button";
      pullBtn.className = "btn-xs";
      pullBtn.textContent = "pull";
      pullBtn.title = `ollama pull ${pullTag}`;

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "btn-xs danger-xs tile-del-btn";
      delBtn.textContent = "删除";
      delBtn.hidden = true;
      delBtn.title = `ollama rm ${pullTag}`;

      const tileUi = createTilePullUi(tile, pullBtn, pullTag, delBtn);
      const savedPull = getPullStates()[pullTag];
      if (savedPull) tileUi.restore(savedPull);

      pullBtn.addEventListener("click", () => runOllamaPull(pullTag, tileUi));
      delBtn.addEventListener("click", async () => {
        if (await deleteModelByName(pullTag)) tileUi.reset();
      });

      const infoBtn = document.createElement("a");
      infoBtn.className = "btn-xs";
      infoBtn.href = item.url;
      infoBtn.target = "_blank";
      infoBtn.rel = "noopener noreferrer";
      infoBtn.textContent = "↗";

      actions.appendChild(pullBtn);
      actions.appendChild(delBtn);
      actions.appendChild(infoBtn);
      tile.appendChild(head);
      tile.appendChild(actions);
      grid.appendChild(tile);
    }
  } catch (_) {
    grid.innerHTML =
      '<div class="empty-hint" style="grid-column:1/-1"><a href="https://ollama.com/library" target="_blank" rel="noopener">打开 Ollama Library ↗</a></div>';
  }
}

async function loadModelByName(model) {
  if (!model || state.modelSelectBusy) return;

  state.modelSelectBusy = true;
  setModelActionButtonsDisabled(true);
  const hint = $("#model-hint");
  const prevHint = hint?.textContent || "";
  if (hint) hint.textContent = `加载 ${model}…`;

  try {
    // 先停掉其它运行中的模型（截图2），再加载目标模型（截图3）
    await unloadRunningModelsExcept(model);
    patchCurrentModelRows([model], model);

    const data = await fetchJSON("/api/ollama/model", {
      method: "POST",
      body: JSON.stringify({ model }),
    });
    state.sessionId = null;
    setScopeSessionId(state.scope, null);
    $("#session-label").textContent = "";
    if (data.message) appendMessage("assistant", data.message);
    await refreshStatus();
  } catch (e) {
    if (hint) hint.textContent = prevHint;
    appendMessage("assistant", `切换模型失败: ${e.message}`);
    await refreshStatus();
  } finally {
    state.modelSelectBusy = false;
    setModelActionButtonsDisabled(false);
  }
}

async function stopModelByName(model) {
  if (!model || state.modelSelectBusy) return;

  state.modelSelectBusy = true;
  setModelActionButtonsDisabled(true);
  const hint = $("#model-hint");
  const prevHint = hint?.textContent || "";
  if (hint) hint.textContent = `停止 ${model}…`;

  try {
    const running = state.lastOllamaSnapshot?.running_models || [];
    patchCurrentModelRows(
      running.filter((name) => name !== model),
      state.lastOllamaSnapshot?.active_model
    );

    await fetchJSON("/api/ollama/unload", {
      method: "POST",
      body: JSON.stringify({ model }),
    });
    await refreshStatus();
    if (hint) hint.textContent = `已停止 ${model}`;
  } catch (e) {
    if (hint) hint.textContent = prevHint;
    appendMessage("assistant", `停止模型失败: ${e.message}`);
    await refreshStatus();
  } finally {
    state.modelSelectBusy = false;
    setModelActionButtonsDisabled(false);
  }
}

async function deleteModelByName(model) {
  if (!model || state.modelDeleteBusy || state.modelSelectBusy) return false;
  if (!confirm(`确定删除模型 ${model}？\n\n将从磁盘移除，不可恢复。`)) return false;

  state.modelDeleteBusy = true;
  try {
    await fetchJSON("/api/ollama/delete", {
      method: "POST",
      body: JSON.stringify({ model }),
    });
    await refreshStatus();
    return true;
  } catch (e) {
    alert(`删除失败: ${e.message}`);
    return false;
  } finally {
    state.modelDeleteBusy = false;
  }
}

async function refreshStatus() {
  try {
    const [data, comfy] = await Promise.all([
      fetchJSON("/api/status"),
      fetchJSON("/api/v1/health/comfyui").catch(() => null),
    ]);
    setStatus("#status-ue", data.ue.ok, data.ue.ok ? "在线" : "离线");
    setStatus("#status-ollama", data.ollama.ok, data.ollama.ok ? "在线" : "离线");
    const model = data.ollama.active_model || data.ollama.configured_model || "";
    setStatus("#status-model", Boolean(data.ollama.ok && model), model || "未配置");
    $("#status-model").title = model ? "当前使用的 LLM 模型：" + model : "未配置 LLM 模型";
    const comfyOk = Boolean(comfy && comfy.status === "ok");
    setStatus("#status-comfy", comfyOk, comfyOk ? "在线" : "离线");
    const blender = data.blender || {};
    const blenderLive = blender.live || null;
    const liveOk = Boolean(blenderLive && blenderLive.ok);
    const blenderTone = liveOk ? "ok" : blender.running ? "ok" : blender.installed ? "warn" : "err";
    setStatus(
      "#status-blender",
      blenderTone === "ok",
      liveOk ? "实时在线" : blender.running ? "运行中" : blender.installed ? "已安装" : "未安装",
      blenderTone,
    );
    const blenderTitle = blender.path
      ? `Blender：${blender.running ? "进程运行中" : "已安装未运行"}\n${blender.path}`
      : "未探测到 Blender 可执行文件（可在 .env 配置 BLENDER_PATH）";
    $("#status-blender").title = blenderLive
      ? `${blenderTitle}\n实时桥 ${blenderLive.address || ""}：${
          liveOk
            ? `已连接（Blender ${blenderLive.blender || "?"}）`
            : blenderLive.message || blenderLive.error_code || "未连接"
        }`
      : blenderTitle;
    setRailState(
      "#rail-state-comfy",
      comfyOk ? "ok" : "err",
      comfyOk ? (comfy.queue_depth ? "队列 " + comfy.queue_depth : "在线") : "离线",
    );
    setRailState(
      "#rail-state-ue",
      data.ue.ok ? "ok" : "err",
      data.ue.ok ? "在线" : "离线",
    );
    setRailState(
      "#rail-state-blender",
      blenderTone === "ok" ? "ok" : blenderTone === "warn" ? "warn" : "err",
      liveOk ? "实时在线" : blender.running ? "运行中" : blender.installed ? "已安装" : "未安装",
    );
    if (!state.modelSelectBusy) {
      applyOllamaModels(data.ollama);
    }
  } catch (_) {
    setStatus("#status-ue", false, "异常");
    setStatus("#status-ollama", false, "异常");
    setStatus("#status-model", false, "异常");
    setStatus("#status-comfy", false, "异常");
    setStatus("#status-blender", false, "异常");
    setRailState("#rail-state-comfy", "err", "异常");
    setRailState("#rail-state-ue", "err", "异常");
    setRailState("#rail-state-blender", "err", "异常");
  }
}

async function loadConfig() {
  try {
    const cfg = await fetchJSON("/api/config");
    applyConfig(cfg);
    await refreshStatus();
  } catch (_) {}
}

function applyConfig(cfg) {
  const ueEl = $("#cfg-ue");
  const ollamaEl = $("#cfg-ollama");
  if (ueEl) {
    ueEl.textContent = cfg.ue_bridge_url?.replace("http://", "") || "-";
    ueEl.title = cfg.ue_bridge_url || "";
  }
  if (ollamaEl) {
    ollamaEl.textContent = cfg.ollama_url?.replace("http://", "") || "-";
    ollamaEl.title = cfg.ollama_url || "";
  }

  const projectInput = $("#project-path-input");
  if (projectInput && cfg.ue_project_path && !projectInput.value.trim()) {
    projectInput.value = cfg.ue_project_path;
  }

  state.shellEnabled = cfg.shell_enabled !== false;
  const shellPanel = $("#shell-panel");
  const shellHint = $("#shell-hint");
  if (!state.shellEnabled) {
    shellPanel?.classList.add("disabled");
    if (shellHint) shellHint.textContent = "Shell 已禁用 (ENABLE_SHELL=true)";
    $("#shell-input")?.setAttribute("disabled", "true");
    $("#btn-shell-run")?.setAttribute("disabled", "true");
  } else if (shellHint && cfg.shell_cwd) {
    shellHint.textContent = cfg.shell_cwd;
  }

  updateUeShellChips(cfg.ue_bridge_url);
}

function updateUeShellChips(ueUrl) {
  const container = $("#ue-shell-chips");
  if (!container || !ueUrl) return;
  container.innerHTML = "";
  const healthCmd = `curl.exe ${ueUrl}/api/health`;
  const toolsCmd = `curl.exe ${ueUrl}/api/tools`;
  for (const [label, cmd] of [
    ["health", healthCmd],
    ["tools", toolsCmd],
  ]) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "chip chip-sm chip-shell";
    btn.dataset.shell = cmd;
    btn.textContent = label;
    btn.addEventListener("click", () => {
      $("#shell-input").value = cmd;
      runShellCommand(cmd);
    });
    container.appendChild(btn);
  }
}

/* ── Shell ── */
function formatBytes(n) {
  if (!n || n <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let v = n;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i += 1;
  }
  return `${v.toFixed(i > 0 ? 1 : 0)} ${units[i]}`;
}

function formatOllamaPullLine(data) {
  if (data.error) return `错误: ${data.error}`;
  if (data.status === "success") return "✓ success — 下载完成";
  if (data.status === "pulling manifest") return "pulling manifest…";
  if (data.total != null && data.completed != null) {
    const pct = Math.min(100, Math.round((data.completed / data.total) * 100));
    const digest = data.digest ? ` ${String(data.digest).slice(7, 19)}` : "";
    return `pulling${digest}: ${formatBytes(data.completed)} / ${formatBytes(data.total)} (${pct}%)`;
  }
  return data.status || JSON.stringify(data);
}

function setShellBusy(busy) {
  state.shellBusy = busy;
  const input = $("#shell-input");
  const btn = $("#btn-shell-run");
  if (input) input.disabled = busy || !state.shellEnabled;
  if (btn) btn.disabled = busy || !state.shellEnabled;
}

async function runOllamaPull(model, tileUi) {
  const tag = (model || "").trim();
  if (!tag || tag === "undefined" || state.ollamaPullBusy) return;

  state.ollamaPullBusy = true;
  switchMainTab("shell");
  tileUi?.start();

  const output = $("#shell-output");
  const header = `> ollama pull ${tag}\n`;
  const lines = [];
  let success = false;
  let shellTone = null;

  const syncShell = (tone) => {
    if (tone) shellTone = tone;
    if (!output) return;
    const text = header + lines.join("\n");
    output.textContent = text;
    output.classList.remove("ok", "err");
    if (shellTone === "ok") output.classList.add("ok");
    if (shellTone === "err") output.classList.add("err");
    output.scrollTop = output.scrollHeight;
    persistShellOutput(text, shellTone);
  };

  syncShell(null);

  try {
    const resp = await aiueFetch("/api/ollama/pull", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model: tag }),
    });

    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}));
      if (resp.status === 404) {
        throw new Error("Pull API 不存在 — 请重启 web_app.py 后 Ctrl+F5 刷新");
      }
      const detail = err.detail;
      throw new Error(typeof detail === "string" ? detail : resp.statusText);
    }

    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split("\n");
      buffer = parts.pop() || "";

      for (const raw of parts) {
        if (!raw.trim()) continue;
        let data;
        try {
          data = JSON.parse(raw);
        } catch {
          continue;
        }

        const progress = parsePullProgress(data);
        if (data.status === "success") success = true;

        if (progress?.error) {
          tileUi?.setError(progress.error);
          lines.push(`错误: ${progress.error}`);
          syncShell();
          throw new Error(progress.error);
        }

        if (progress?.success) {
          tileUi?.setSuccess();
          lines.push("✓ success — 下载完成");
          syncShell();
          continue;
        }

        if (progress) {
          tileUi?.setProgress(progress.pct ?? null, progress.label);
          const line = formatOllamaPullLine(data);
          if (line.includes("%)") && lines.length && lines[lines.length - 1].includes("%)")) {
            lines[lines.length - 1] = line;
          } else if (!lines.length || lines[lines.length - 1] !== line) {
            lines.push(line);
          }
          syncShell();
        }
      }
    }

    if (success) {
      syncShell("ok");
      await refreshStatus();
    } else {
      const msg = "未收到 Ollama 响应";
      tileUi?.setError(msg);
      lines.push(`错误: ${msg}`);
      syncShell("err");
    }
  } catch (e) {
    tileUi?.setError(e.message);
    if (!lines.some((l) => l.includes(e.message))) lines.push(`错误: ${e.message}`);
    syncShell("err");
  } finally {
    state.ollamaPullBusy = false;
  }
}

function formatShellOutput(result) {
  const parts = [`> ${result.command}`, `exit: ${result.exit_code ?? "?"}`];
  if (result.stdout) parts.push(result.stdout.trimEnd());
  if (result.stderr) parts.push("[stderr]\n" + result.stderr.trimEnd());
  return parts.join("\n");
}

async function runShellCommand(command) {
  if (!command.trim() || state.shellBusy || !state.shellEnabled) return;

  const output = $("#shell-output");
  const input = $("#shell-input");

  setShellBusy(true);
  const pending = `> ${command}\n执行中…`;
  output.textContent = pending;
  output.classList.remove("ok", "err");
  output.scrollTop = output.scrollHeight;
  persistShellOutput(pending, null);

  try {
    const result = await fetchJSON("/api/shell/run", {
      method: "POST",
      body: JSON.stringify({ command: command.trim() }),
    });
    const text = formatShellOutput(result);
    output.textContent = text;
    output.classList.toggle("ok", result.ok);
    output.classList.toggle("err", !result.ok);
    persistShellOutput(text, result.ok ? "ok" : "err");
    if (/^ollama\b/i.test(command.trim())) {
      await refreshStatus();
    }
  } catch (e) {
    const text = `> ${command}\n错误: ${e.message}`;
    output.textContent = text;
    output.classList.add("err");
    persistShellOutput(text, "err");
  } finally {
    setShellBusy(false);
    output.scrollTop = output.scrollHeight;
    input?.focus();
  }
}

async function reloadEnvConfig() {
  if (!confirm("从 mcp_server/.env 重新加载配置？\n\n将清空当前对话会话。")) return;
  const btn = $("#btn-reload-config");
  btn.disabled = true;
  try {
    const data = await fetchJSON("/api/reload", { method: "POST" });
    if (data.config) applyConfig(data.config);
    state.sessionId = null;
    setScopeSessionId(state.scope, null);
    $("#session-label").textContent = "";
    await refreshStatus();
    appendMessage("assistant", data.message || "配置已重新加载。");
  } catch (e) {
    appendMessage("assistant", `重新加载失败: ${e.message}`);
  } finally {
    btn.disabled = false;
  }
}

async function waitForServer(maxAttempts = 45) {
  // 先等旧进程退出，再等新进程起来（约 2s 延迟 + 启动时间）
  for (let i = 0; i < maxAttempts; i++) {
    await new Promise((r) => setTimeout(r, 1000));
    try {
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), 1500);
      const resp = await aiueFetch("/api/status", { signal: ctrl.signal, cache: "no-store" });
      clearTimeout(timer);
      if (resp.ok) return true;
    } catch (_) {}
  }
  return false;
}

async function restartWebService() {
  if (!confirm("将停止当前 Web 服务，并重新执行 python web_app.py。\n\n页面会短暂断开，继续？")) return;
  const btn = $("#btn-restart-web");
  btn.disabled = true;
  appendMessage("assistant", "正在停止并重启 Web（将执行 python web_app.py）…");
  try {
    await fetchJSON("/api/restart", { method: "POST" });
  } catch (_) {
    // 旧进程退出时请求可能中断，属正常
  }
  if (await waitForServer()) {
    location.reload();
  } else {
    appendMessage(
      "assistant",
      "重启超时：服务可能未自动拉起。请在终端手动执行：\ncd mcp_server\npython web_app.py"
    );
    btn.disabled = false;
  }
}

/* ── Chat ── */
/* 右侧「当前会话 · 问题节点」列表 */
function resetOutline() {
  const list = $("#outline-list");
  if (list) list.innerHTML = '<li class="empty-hint">暂无提问</li>';
  const counter = $("#outline-count");
  if (counter) counter.textContent = "0";
}

function addOutlineNode(messageEl, text) {
  const list = $("#outline-list");
  if (!list) return;
  const empty = list.querySelector(".empty-hint");
  if (empty) empty.remove();
  const index = list.children.length + 1;
  const item = document.createElement("li");
  const btn = document.createElement("button");
  btn.type = "button";
  const plain = String(text || "").replace(/\s+/g, " ").trim();
  btn.title = plain ? `问题 ${index}：${plain}` : "定位到该问题";
  btn.setAttribute("aria-label", plain ? `问题 ${index}：${plain}` : `问题 ${index}`);
  btn.innerHTML = `<span class="outline-index">${index}</span><span class="outline-text"></span>`;
  btn.querySelector(".outline-text").textContent = plain;
  btn.addEventListener("click", () => {
    messageEl.scrollIntoView({ behavior: "smooth", block: "center" });
    messageEl.classList.add("flash-highlight");
    setTimeout(() => messageEl.classList.remove("flash-highlight"), 1200);
  });
  item.appendChild(btn);
  list.appendChild(item);
  list.scrollTop = list.scrollHeight;
  const counter = $("#outline-count");
  if (counter) counter.textContent = String(index);
}

function renderMessageBody(role, content) {
  const isPlainStatus = role === "assistant" && /^(思考中\.\.\.|（无回复）)$/.test(content.trim());

  if (role === "user" || isPlainStatus) {
    const p = document.createElement("p");
    p.textContent = content;
    return p;
  }

  const body = document.createElement("div");
  body.className = "md-body";
  body.innerHTML = MarkdownLite.render(content);
  return body;
}

let messagesPinToBottom = true;

function isAtMessagesBottom(container) {
  if (!container) return true;
  return container.scrollHeight - container.scrollTop - container.clientHeight < 48;
}

function initMessagesScrollTracking() {
  const container = $("#messages");
  if (!container || container.dataset.scrollTrackingReady) return;
  container.dataset.scrollTrackingReady = "1";
  container.addEventListener(
    "scroll",
    () => {
      messagesPinToBottom = isAtMessagesBottom(container);
    },
    { passive: true }
  );
}

function applyMessagesScroll() {
  const container = $("#messages");
  if (container && messagesPinToBottom) container.scrollTop = container.scrollHeight;
}

/** 历史会话加载后置底：异步图片与生成卡片会撑高内容，分几次补滚。 */
function scrollMessagesToBottom(force = true) {
  initMessagesScrollTracking();
  if (force) messagesPinToBottom = true;
  applyMessagesScroll();
  requestAnimationFrame(applyMessagesScroll);
  [60, 260, 800].forEach((ms) => setTimeout(applyMessagesScroll, ms));
}

function appendMessage(role, content, toolExecutions = [], opts = {}) {
  const container = $("#messages");
  const div = document.createElement("div");
  div.className = `message ${role}`;

  const avatar = document.createElement("div");
  avatar.className = "avatar";
  avatar.textContent = role === "user" ? "你" : "AI";

  const bubble = document.createElement("div");
  bubble.className = "bubble";
  const bodyEl = renderMessageBody(role, content);
  bubble.appendChild(bodyEl);
  if (role === "assistant" && bodyEl.classList?.contains("md-body")) {
    UeAssetsUI?.enhance(bodyEl, content, toolExecutions);
  }

  if (toolExecutions.length > 0) {
    const badge = document.createElement("span");
    badge.className = "tool-badge";
    badge.textContent = `⚙ ${toolExecutions.length} 个工具（点击查看）`;
    badge.onclick = () => showToolLog(toolExecutions, true);
    bubble.appendChild(badge);
  }

  // 历史消息支持一键取回原文到输入框，改完再发
  if (role === "user" && opts.history) {
    const edit = document.createElement("button");
    edit.type = "button";
    edit.className = "msg-edit";
    edit.textContent = "编辑重发";
    edit.title = "把这条消息填回输入框，修改后可重新发送";
    edit.onclick = () => reusePrompt(content);
    bubble.appendChild(edit);
  }

  div.appendChild(avatar);
  div.appendChild(bubble);
  container.appendChild(div);
  if (role === "user") addOutlineNode(div, content);
  container.scrollTop = container.scrollHeight;

  extractTaskIds(toolExecutions).forEach((taskId) => attachTaskProgress(bubble, taskId));
  return div;
}

/** 把历史消息回填到输入框，供再次编辑发送。 */
function reusePrompt(text) {
  const input = $("#chat-input");
  if (!input) return;
  input.value = text || "";
  input.style.height = "";
  input.dispatchEvent(new Event("input", { bubbles: true }));
  input.focus();
  input.setSelectionRange(input.value.length, input.value.length);
}

/* ── 异步任务进度（ComfyUI / Blender） ── */
const CHAT_STAGE_LABELS = {
  starting: "准备中",
  imported: "已导入",
  rendering: "渲染中",
  exporting: "导出中",
  finalizing: "收尾",
  completed: "完成",
};
const CHAT_TERMINAL_STATUSES = new Set([
  "SUCCEEDED",
  "FAILED",
  "CANCELLED",
  "NEEDS_RECONCILIATION",
]);

function extractTaskIds(toolExecutions) {
  const ids = new Set();
  (toolExecutions || []).forEach((exec) => {
    const candidates = [
      exec?.result,
      exec?.result?.data,
      exec?.result?.task,
      exec?.result?.result,
    ];
    candidates.forEach((value) => {
      if (!value || typeof value !== "object") return;
      const taskId = value.task_id;
      if (typeof taskId === "string" && taskId.startsWith("T-")) ids.add(taskId);
    });
  });
  return Array.from(ids);
}

function chatBackendLabel(progress) {
  const detail = progress.backend_progress || {};
  if (progress.backend === "comfyui") {
    if (detail.state === "queued") {
      return detail.queue_position != null
        ? `ComfyUI · 队列第 ${detail.queue_position + 1} 位`
        : "ComfyUI · 排队中";
    }
    const labels = { running: "执行中", completed: "已完成", failed: "失败", unknown: "查询中" };
    return `ComfyUI · ${labels[detail.state] || detail.state || "查询中"}`;
  }
  if (progress.backend === "blender") {
    const stage = CHAT_STAGE_LABELS[detail.stage] || detail.stage || "";
    return ["Blender", stage].filter(Boolean).join(" · ");
  }
  return progress.current_step ? progress.current_step.step_type : "";
}

function renderChatProgress(card, progress) {
  const fill = card.querySelector(".task-progress-track > i");
  const status = card.querySelector(".chat-task-progress-status");
  const label = card.querySelector(".task-progress-label");
  const percent =
    typeof progress.percent === "number" ? Math.max(0, Math.min(100, progress.percent)) : 0;
  card.classList.toggle("is-indeterminate", Boolean(progress.indeterminate));
  card.classList.toggle("is-done", progress.status === "SUCCEEDED");
  card.classList.toggle(
    "is-failed",
    ["FAILED", "CANCELLED", "NEEDS_RECONCILIATION"].includes(progress.status)
  );
  if (fill) fill.style.width = (progress.indeterminate ? 35 : percent) + "%";
  if (status) {
    const head = progress.indeterminate ? "执行中" : `${percent.toFixed(1)}%`;
    const backend = chatBackendLabel(progress);
    status.textContent = backend ? `${head} · ${backend}` : head;
  }
  if (label) {
    label.textContent = [
      progress.task_id,
      progress.elapsed_seconds != null ? `${progress.elapsed_seconds.toFixed(1)}s` : "",
    ]
      .filter(Boolean)
      .join(" · ");
  }
}

function attachTaskProgress(bubble, taskId) {
  if (!bubble || !taskId) return;
  if (bubble.querySelector(`.chat-task-progress[data-task-id="${taskId}"]`)) return;

  const card = document.createElement("div");
  card.className = "chat-task-progress task-progress";
  card.dataset.taskId = taskId;
  card.title = "点击在任务面板中查看";

  const head = document.createElement("div");
  head.className = "chat-task-progress-head";
  const title = document.createElement("span");
  title.className = "chat-task-progress-title";
  title.textContent = "任务进度";
  const status = document.createElement("span");
  status.className = "chat-task-progress-status";
  status.textContent = "查询中…";
  head.append(title, status);

  const track = document.createElement("div");
  track.className = "task-progress-track";
  track.appendChild(document.createElement("i"));
  const label = document.createElement("div");
  label.className = "task-progress-label";
  label.textContent = taskId;

  card.append(head, track, label);
  card.addEventListener("click", () => {
    const tab = document.querySelector('.tab-bar-main [data-tab="tasks"]');
    if (tab) tab.click();
    window.TasksUI?.select?.(taskId);
  });
  bubble.appendChild(card);

  pollChatProgress(taskId, card);
}

async function pollChatProgress(taskId, card) {
  let attempts = 0;
  const tick = async () => {
    if (!document.body.contains(card)) return;
    attempts += 1;
    try {
      const progress = await fetchJSON(
        `/api/v1/tasks/${encodeURIComponent(taskId)}/progress`
      );
      renderChatProgress(card, progress);
      if (CHAT_TERMINAL_STATUSES.has(progress.status)) return;
    } catch (err) {
      const status = card.querySelector(".chat-task-progress-status");
      if (status) status.textContent = "进度查询失败";
      return;
    }
    if (attempts < 120) window.setTimeout(tick, 3000);
  };
  tick();
}

function closeToolLog() {
  const log = $("#tool-log");
  if (log) log.hidden = true;
  state.toolLogExpanded = false;
  state.toolLogDismissed = true;
  applyToolLogLayout();
}

function showToolLog(executions, force = false) {
  if (!force && state.toolLogDismissed) return;
  const log = $("#tool-log");
  if (!log) return;
  $("#tool-log-content").textContent = executions
    .map((ex) => {
      const s = ex.success ? "✓" : "✗";
      return `${s} ${ex.tool}\n  参数: ${JSON.stringify(ex.params)}\n  结果: ${JSON.stringify(ex.result, null, 2)}`;
    })
    .join("\n\n");
  log.hidden = false;
  state.toolLogDismissed = false;
  applyToolLogLayout();
}

/* 对话 → 任务桥接：识别蓝图/Widget 搭建意图，给出创建编排任务入口 */
function detectTaskIntent(text) {
  const nameMatch = text.match(/\b(BP|WBP)_[A-Za-z0-9_]+/) || text.match(/名为\s*([A-Za-z][A-Za-z0-9_]*)/);
  const name = nameMatch ? (nameMatch[0].startsWith("BP") || nameMatch[0].startsWith("WBP") ? nameMatch[0] : nameMatch[1]) : null;
  const pathMatch = text.match(/\/Game[\/A-Za-z0-9_]*/);
  const path = pathMatch ? pathMatch[0] : null;
  if (/蓝图/.test(text) && /(创建|新建|搭建|添加)/.test(text)) {
    const parameters = { name: name || "BP_NewBlueprint" };
    if (path) parameters.path = path;
    return { template: "blueprint_setup_v1", label: "蓝图搭建", parameters };
  }
  if (/(widget|界面|UI)/i.test(text) && /(创建|新建|搭建)/.test(text)) {
    const parameters = { name: name || "WBP_NewWidget" };
    if (path) parameters.path = path;
    return { template: "widget_setup_v1", label: "Widget 搭建", parameters };
  }
  return detectGameplayIntent(text, path);
}

/* Gameplay 配置意图：GameplayTag / DataTable / InputAction / InputMapping */
function detectGameplayIntent(text, path) {
  const hasKeyword = /(GameplayTag|数据表|DataTable|输入动作|InputAction|输入映射|InputMapping|映射上下文|按键绑定)/i.test(text);
  if (!hasKeyword || !/(创建|新建|配置|搭建|添加)/.test(text)) return null;

  const collect = (patterns) => {
    const found = [];
    for (const re of patterns) {
      for (const m of text.matchAll(re)) {
        const value = m[1] || m[0];
        if (value && !found.includes(value)) found.push(value);
      }
    }
    return found;
  };

  const tags = collect([
    /(?:GameplayTag|标签)\s*[:：]?\s*([A-Za-z][A-Za-z0-9_.]*)/gi,
    /\b([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+)\b/g,
  ]).map((v) => ({ name: v }));
  const datatables = collect([
    /(?:DataTable|数据表)\s*[:：]?\s*([A-Za-z][A-Za-z0-9_]*)/gi,
    /\b(DT_[A-Za-z0-9_]+)\b/g,
  ]).map((v) => ({ name: v }));
  const actions = collect([
    /(?:InputAction|输入动作)\s*[:：]?\s*([A-Za-z][A-Za-z0-9_]*)/gi,
    /\b(IA_[A-Za-z0-9_]+)\b/g,
  ]).map((v) => ({ name: v }));
  const mappings = collect([
    /(?:InputMapping|输入映射|映射上下文)\s*[:：]?\s*([A-Za-z][A-Za-z0-9_]*)/gi,
    /\b(IMC_[A-Za-z0-9_]+)\b/g,
  ]).map((v) => ({ name: v }));

  const actionNames = new Set(actions.map((a) => a.name));
  const bindings = [];
  for (const m of text.matchAll(/([A-Za-z][A-Za-z0-9_]*)\s*(?:绑定|=)\s*([A-Za-z][A-Za-z0-9 ]*?)(?=[，,;；\n]|$)/g)) {
    if (actionNames.has(m[1])) bindings.push({ action: m[1], key: m[2].trim() });
  }
  if (bindings.length && mappings.length) mappings[0].bindings = bindings;

  if (!tags.length && !datatables.length && !actions.length && !mappings.length) return null;
  const parameters = {};
  if (path) parameters.tag_path = path;
  if (tags.length) parameters.tags = tags;
  if (datatables.length) parameters.datatables = datatables;
  if (actions.length) parameters.input_actions = actions;
  if (mappings.length) parameters.input_mappings = mappings;
  return { template: "gameplay_setup_v1", label: "Gameplay 配置", parameters };
}

function appendTaskSuggestion(intent, sourceText) {
  const div = appendMessage("assistant", `识别到「${intent.label}」意图，可创建编排任务（参数：${JSON.stringify(intent.parameters)}）。`);
  const bubble = div.querySelector(".bubble");
  if (!bubble) return;
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "btn primary btn-sm";
  btn.textContent = "创建编排任务";
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    try {
      const created = await fetchJSON("/api/v1/tasks", {
        method: "POST",
        body: JSON.stringify({
          request_text: sourceText.slice(0, 200),
          plan_template: intent.template,
          parameters: intent.parameters,
          session_id: state.sessionId,
        }),
      });
      btn.textContent = "已创建";
      const taskId = created?.data?.task_id || created?.task_id;
      if (taskId) attachTaskProgress(bubble, taskId);
      const tab = document.querySelector('.tab-bar-main [data-tab="tasks"]');
      if (tab) tab.click();
      window.TasksUI?.reload();
    } catch (e) {
      btn.disabled = false;
      btn.textContent = "创建编排任务";
      window.alert(`创建失败：${e.message}`);
    }
  });
  bubble.appendChild(btn);
}

function setSending(sending) {
  state.sending = sending;
  const btn = $("#btn-send");
  btn.disabled = sending;
  btn.querySelector(".send-text").hidden = sending;
  btn.querySelector(".spinner").hidden = !sending;
  $("#chat-input").disabled = sending;
}

async function sendMessage(text) {
  if (!text.trim() || state.sending) return;
  appendMessage("user", text.trim());
  setSending(true);
  const typing = appendMessage("assistant", "思考中...");
  typing.classList.add("typing");

  try {
    const data = await fetchJSON("/api/chat", {
      method: "POST",
      body: JSON.stringify({ message: text.trim(), session_id: state.sessionId, scope: state.scope }),
    });
    state.sessionId = data.session_id;
    setScopeSessionId(state.scope, state.sessionId);
    $("#session-label").textContent = `Session: ${state.sessionId.slice(0, 8)}…`;
    typing.remove();
    appendMessage("assistant", data.reply, data.tool_executions || []);
    loadSessionList();
    markActiveSession(state.sessionId);
    if (data.tool_executions?.length) showToolLog(data.tool_executions);
    const intent = detectTaskIntent(text);
    if (intent) appendTaskSuggestion(intent, text.trim());
  } catch (e) {
    typing.remove();
    appendMessage("assistant", `请求失败: ${e.message}`).classList.add("error");
  } finally {
    setSending(false);
    refreshStatus();
    loadSessionList();
  }
}

/* ── 独立模块页（工作流 / AI 模型 / 运维 / 监控） ── */
const MODULE_ROUTES = {
  "/studio/workflows": "workflows",
  "/studio/models": "models",
  "/studio/ops": "ops",
  "/studio/monitor": "monitor",
};

/* ── 运维页：命令行 / 任务 / 批量 / 生成 模块 ── */
const OPS_MODULES = [
  { key: "shell", label: "命令行", panel: "right-panel-shell" },
  { key: "tasks", label: "任务", panel: "right-panel-tasks" },
  { key: "batch", label: "批量", panel: "right-panel-batch" },
  { key: "generate", label: "生成", panel: "right-panel-generate" },
  { key: "service", label: "服务与备份", panel: "right-panel-ops" },
];

function initOpsModules() {
  const nav = document.getElementById("ops-modules");
  if (!nav) return;

  const select = (key) => {
    const target = OPS_MODULES.find((item) => item.key === key) || OPS_MODULES[0];
    nav.querySelectorAll("[data-ops]").forEach((btn) => {
      btn.setAttribute("aria-current", String(btn.dataset.ops === target.key));
    });
    document.querySelectorAll(".right-section").forEach((section) => {
      const show = section.id === target.panel;
      section.classList.toggle("active", show);
      section.hidden = !show;
    });
    const titleEl = $("#tool-title");
    if (titleEl) titleEl.textContent = target.label;
    document.title = `${target.label} · 运维 — AIXForge`;
    if (history.replaceState) history.replaceState(null, "", `#${target.key}`);
  };

  nav.innerHTML = OPS_MODULES.map(
    (item) => `<button type="button" data-ops="${item.key}">${item.label}</button>`
  ).join("");
  nav.addEventListener("click", (event) => {
    const btn = event.target.closest("[data-ops]");
    if (btn) select(btn.dataset.ops);
  });
  select(location.hash.slice(1));
}

function initModulePage() {
  const path = location.pathname.replace(/\/+$/, "") || "/";
  const name = MODULE_ROUTES[path];
  if (!name) return;
  const panel = document.getElementById(`right-panel-${name}`);
  if (!panel) return;

  document.body.classList.add("module-view", `module-${name}`);
  document.querySelectorAll(".right-section").forEach((section) => {
    section.classList.toggle("active", section === panel);
    section.hidden = section !== panel;
  });

  const titles = { workflows: "工作流", models: "AI 模型", ops: "运维", monitor: "监控" };
  const title = titles[name] || name;
  const titleEl = $("#tool-title");
  if (titleEl) titleEl.textContent = title;
  const kicker = $("#workspace-kicker");
  if (kicker) kicker.textContent = "系统模块";
  document.title = `${title} — AIXForge`;

  if (name === "ops") initOpsModules();
}

/* ── Init ── */
initTabs();
initModulePage();
if (!document.body.classList.contains("module-view")) {
  initRightSidebarMouseControls();
}
initToolLogMouseControls();

$("#chat-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const input = $("#chat-input");
  let text = input.value;
  input.value = "";
  input.style.height = "auto";
  // 智能体模式下创作框参考图只在 ComfyUI input/ 里，Agent 看不到文件名。
  // 把按 Picture 编号排序后的文件名附加到消息末尾，供串联编排识别与提交工具作参数。
  const imageNames = window.ComposerUI?.getImageNames?.() || [];
  if (imageNames.length) {
    text = text.trim() + "\n[已上传参考图: " + imageNames.join(", ") + "]";
  }
  sendMessage(text);
  if (imageNames.length && window.ComposerUI?.resetForSubmit) {
    window.ComposerUI.resetForSubmit();
  }
});

$("#chat-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    $("#chat-form").dispatchEvent(new Event("submit"));
  }
});

$("#chat-input").addEventListener("input", function () {
  this.style.height = "auto";
  this.style.height = Math.min(this.scrollHeight, 120) + "px";
});

$("#btn-refresh-status").addEventListener("click", refreshStatus);
$("#btn-reload-config").addEventListener("click", reloadEnvConfig);
$("#btn-restart-web").addEventListener("click", restartWebService);

$("#shell-form").addEventListener("submit", (e) => {
  e.preventDefault();
  runShellCommand($("#shell-input").value);
});

$$(".chip-shell").forEach((btn) => {
  btn.addEventListener("click", () => {
    const cmd = btn.dataset.shell;
    $("#shell-input").value = cmd;
    runShellCommand(cmd);
  });
});

$("#btn-clear-shell").addEventListener("click", () => {
  const out = $("#shell-output");
  out.textContent = "# 已清屏";
  out.classList.remove("ok", "err");
  localStorage.removeItem(SHELL_OUTPUT_KEY);
});

/* 历史会话：左侧栏列表载入历史记录并切换 session */
function markActiveSession(sessionId) {
  $$("#session-list button").forEach((btn) => {
    btn.setAttribute("aria-current", String(btn.dataset.session === sessionId));
  });
}

const SESSION_GROUPS = [
  { key: "today", label: "今天" },
  { key: "week", label: "近一周" },
  { key: "month", label: "近一月" },
  { key: "older", label: "更早" },
];

function sessionBucket(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "older";
  const now = new Date();
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const day = 86400000;
  const time = date.getTime();
  if (time >= startOfToday) return "today";
  if (time >= startOfToday - 6 * day) return "week";
  if (time >= startOfToday - 29 * day) return "month";
  return "older";
}

function sessionScope(item) {
  return SCOPES.includes(item && item.scope) ? item.scope : "ue";
}

async function loadSessionList() {
  const list = $("#session-list");
  if (!list) return;
  try {
    // 按当前服务过滤历史会话；早期未标记 scope 的会话按 UE 归组，避免丢失
    const data = await fetchJSON("/api/chat/sessions?limit=100");
    const items = (data.items || []).filter((item) => sessionScope(item) === state.scope);
    if (!items.length) {
      list.innerHTML = '<li class="empty-hint">当前服务暂无历史会话</li>';
      return;
    }
    const buckets = new Map(SESSION_GROUPS.map((group) => [group.key, []]));
    items.forEach((item) => buckets.get(sessionBucket(item.updated_at)).push(item));
    list.innerHTML = "";
    SESSION_GROUPS.forEach((group) => {
      const rows = buckets.get(group.key);
      if (!rows.length) return;
      const head = document.createElement("li");
      head.className = "session-group";
      head.textContent = group.label;
      list.appendChild(head);
      rows.forEach((item) => {
        const scope = sessionScope(item);
        const li = document.createElement("li");
        const btn = document.createElement("button");
        btn.type = "button";
        btn.dataset.session = item.session_id;
        btn.dataset.scope = scope;
        btn.setAttribute("aria-current", String(item.session_id === state.sessionId));
        btn.title = item.preview || item.session_id;
        btn.innerHTML = '<span class="session-preview"></span>';
        btn.querySelector(".session-preview").textContent = item.preview || item.session_id.slice(0, 8);
        btn.addEventListener("click", () => openSession(item.session_id, scope));
        li.appendChild(btn);
        list.appendChild(li);
      });
    });
    list.scrollTop = 0;
  } catch (e) {
    list.innerHTML = '<li class="empty-hint">历史会话不可用</li>';
  }
}

/** 打开一个历史会话：会话所属 scope 与当前不同时先切换 scope，保证后续指令用对工具。 */
function openSession(sessionId, scope) {
  const target = scope && SCOPES.includes(scope) ? scope : state.scope;
  if (target !== state.scope) {
    state.scope = target;
    localStorage.setItem("aiue_scope", target);
    applyScopeFilter();
  }
  return loadSession(sessionId);
}

async function loadSession(sessionId) {
  if (!sessionId) return false;
  try {
    // session_id 本身唯一，不再带 scope 过滤，避免跨 scope 会话点开是空白
    const data = await fetchJSON(`/api/chat/history?session_id=${encodeURIComponent(sessionId)}`);
    const items = data.items || [];
    $("#messages").innerHTML = "";
    resetOutline();
    state.sessionId = sessionId;
    setScopeSessionId(state.scope, sessionId);
    $("#session-label").textContent = `Session: ${sessionId.slice(0, 8)}…`;
    markActiveSession(sessionId);
    if (window.GenerationUI && window.GenerationUI.resetChat) window.GenerationUI.resetChat();
    items.forEach((item) => {
      const isGeneration = item && item.kind && item.kind !== "text";
      if (isGeneration && window.GenerationUI && window.GenerationUI.renderArchivedMessage) {
        window.GenerationUI.renderArchivedMessage(item);
      } else if (item) {
        appendMessage(item.role, item.content, [], { history: true });
      }
    });
    if (!items.length) {
      appendMessage("assistant", "该会话暂无消息记录。");
    }
    scrollMessagesToBottom(true);
    return items.length > 0;
  } catch (e) {
    window.alert(`载入历史失败：${e.message}`);
    return false;
  }
}

/** 启动时回显：优先上次会话，取不到就回落到最近一个会话，绝不留白屏；并按会话自身 scope 对齐。 */
async function restoreLastSession() {
  try {
    const data = await fetchJSON("/api/chat/sessions?limit=60");
    const items = data.items || [];
    const saved = state.sessionId ? items.find((item) => item.session_id === state.sessionId) : null;
    const pick = saved || items[0];
    if (pick) {
      await openSession(pick.session_id, pick.scope);
      return;
    }
  } catch (e) {
    /* 列表不可用时走下面的兜底 */
  }
  if (state.sessionId) await loadSession(state.sessionId);
}

$("#btn-session-refresh")?.addEventListener("click", loadSessionList);

/** 创建新会话：清空当前聊天窗口与生成区，旧会话仍保留在历史存档中。 */
async function createNewSession() {
  if (state.sessionId) {
    await fetchJSON("/api/chat/reset", {
      method: "POST",
      body: JSON.stringify({ session_id: state.sessionId }),
    }).catch(() => {});
  }
  // 只清空当前视图并开启新会话，旧会话仍保留在存档中
  state.sessionId = null;
  setScopeSessionId(state.scope, null);
  const label = $("#session-label");
  if (label) label.textContent = "";
  $("#messages").innerHTML = "";
  resetOutline();
  if (window.GenerationUI && window.GenerationUI.resetChat) window.GenerationUI.resetChat();
  appendMessage("assistant", "新的对话已开始，之前的消息已存档，可在会话列表里回看。");
  closeToolLog();
  loadSessionList();
}

$("#btn-clear")?.addEventListener("click", createNewSession);
$("#btn-new-session")?.addEventListener("click", createNewSession);

$("#btn-close-log")?.addEventListener("click", (e) => {
  e.preventDefault();
  e.stopPropagation();
  closeToolLog();
});

$$(".chip-prompt").forEach((btn) => {
  btn.addEventListener("click", () => sendMessage(btn.dataset.prompt));
});

function applyScopeFilter() {
  document.querySelectorAll(".rail-entry[data-scope]").forEach((btn) => {
    btn.setAttribute("aria-current", String(btn.dataset.scope === state.scope));
  });
  document.querySelectorAll(".chip-prompt[data-scope]").forEach((chip) => {
    chip.hidden = chip.dataset.scope !== state.scope;
  });
}

const PLAIN_COMPOSER = {
  ue: {
    name: "Unreal",
    hint: "关卡 · 蓝图 · 资产",
    placeholder: "用自然语言操作 Unreal，例如：在 /Game/Test 下创建一个名为 BP_Demo 的 Actor 蓝图",
  },
  blender: {
    name: "Blender",
    hint: "实时场景 · 材质 · 渲染",
    placeholder: "用自然语言操作 Blender，例如：在当前场景建一个红色金属立方体，打一盏面光，相机对准后渲染预览",
  },
};

/* 对话框形态：ComfyUI 用创作对话框；Unreal / Blender 用指令对话框 */
function applyScopeComposer(scope) {
  const form = document.getElementById("chat-form");
  if (!form) return;
  const comfy = scope === "comfy";
  const plain = PLAIN_COMPOSER[scope] || PLAIN_COMPOSER.ue;
  form.classList.toggle("comfy-composer", comfy);
  form.classList.toggle("plain-composer", !comfy);
  form.dataset.scope = scope;
  const input = document.getElementById("chat-input");
  if (input) {
    input.placeholder = comfy
      ? "使用 @ 快速调用参考内容，例如：@图片1 模仿 @视频1 的动作，音色参考 @音频1；也可直接粘贴或拖入图片"
      : plain.placeholder;
  }
  const scopeChip = document.getElementById("composer-scope");
  if (scopeChip) scopeChip.hidden = comfy;
  const scopeName = document.getElementById("composer-scope-name");
  const scopeHint = document.getElementById("composer-scope-hint");
  if (scopeName) scopeName.textContent = plain.name;
  if (scopeHint) scopeHint.textContent = plain.hint;
}

function switchScope(scope) {
  if (!SCOPES.includes(scope)) return;
  state.scope = scope;
  localStorage.setItem("aiue_scope", scope);
  state.sessionId = loadScopeSessionId(scope);
  applyScopeFilter();
  applyScopeWorkspace(scope);
  applyScopeComposer(scope);
  resetOutline();
  const label = $("#session-label");
  if (label) {
    label.textContent = state.sessionId ? `Session: ${state.sessionId.slice(0, 8)}…` : "";
  }
  if (state.sessionId) {
    loadSession(state.sessionId);
  } else {
    $("#messages").innerHTML = "";
    appendMessage("assistant", `已切换到 ${SCOPE_LABEL[scope]}。请输入指令，或点击上方快捷指令。`);
  }
  loadSessionList();
}

$$(".rail-entry[data-scope]").forEach((btn) => {
  btn.addEventListener("click", () => switchScope(btn.dataset.scope));
});

if (!document.body.classList.contains("module-view")) {
  applyScopeFilter();
  applyScopeWorkspace(state.scope);
  applyScopeComposer(state.scope);
  loadSessionList();
  // 页面打开时自动回显上次会话；上次会话查不到时回落到最近一个会话
  window.addEventListener("load", () => { void restoreLastSession(); }, { once: true });
}

if (state.sessionId) {
  $("#session-label").textContent = `Session: ${state.sessionId.slice(0, 8)}…`;
}

/* ── 图片预览查看器：点击聊天中的图片放大，支持滚轮缩放 / 拖拽平移 / 1:1 / 下载 ── */
const ImageViewer = (() => {
  const MIN_SCALE = 0.1;
  const MAX_SCALE = 8;
  let overlay = null;
  let img = null;
  let captionEl = null;
  let scale = 1;
  let tx = 0;
  let ty = 0;
  let fitScale = 1;
  let dragging = false;
  let dragMoved = false;
  let lastX = 0;
  let lastY = 0;
  let src = "";
  let title = "";

  function ensure() {
    if (overlay) return;
    overlay = document.createElement("div");
    overlay.className = "img-viewer";
    overlay.setAttribute("aria-modal", "true");
    overlay.innerHTML = `
      <div class="img-viewer-backdrop" data-act="close"></div>
      <div class="img-viewer-toolbar">
        <button type="button" data-act="zoomout" title="缩小（滚轮↓）">−</button>
        <span class="img-viewer-zoom">100%</span>
        <button type="button" data-act="zoomin" title="放大（滚轮↑）">＋</button>
        <button type="button" data-act="fit" title="适应窗口">适应</button>
        <button type="button" data-act="actual" title="原始尺寸">1:1</button>
        <button type="button" data-act="download" title="下载原图">下载</button>
        <button type="button" data-act="close" title="关闭（Esc / 点击空白）">×</button>
      </div>
      <img class="img-viewer-img" alt="预览图片" draggable="false" />
      <div class="img-viewer-caption"></div>
    `;
    document.body.appendChild(overlay);
    img = overlay.querySelector(".img-viewer-img");
    captionEl = overlay.querySelector(".img-viewer-caption");

    overlay.addEventListener("click", (e) => {
      const act = e.target.closest("[data-act]")?.dataset.act;
      if (!act) return;
      e.preventDefault();
      e.stopPropagation();
      if (act === "close") close();
      else if (act === "zoomin") zoomAt(clampScale(scale * 1.25), innerWidth / 2, innerHeight / 2);
      else if (act === "zoomout") zoomAt(clampScale(scale / 1.25), innerWidth / 2, innerHeight / 2);
      else if (act === "fit") applyFit();
      else if (act === "actual") applyScale(1);
      else if (act === "download") download();
    });

    img.addEventListener("dblclick", (e) => {
      e.preventDefault();
      if (Math.abs(scale - fitScale) < 0.02) applyScale(1);
      else applyFit();
    });

    img.addEventListener("mousedown", (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      dragging = true;
      dragMoved = false;
      lastX = e.clientX;
      lastY = e.clientY;
      img.classList.add("dragging");
    });

    window.addEventListener("mousemove", (e) => {
      if (!dragging) return;
      const dx = e.clientX - lastX;
      const dy = e.clientY - lastY;
      if (Math.abs(dx) + Math.abs(dy) > 2) dragMoved = true;
      tx += dx;
      ty += dy;
      lastX = e.clientX;
      lastY = e.clientY;
      apply();
    });

    window.addEventListener("mouseup", () => {
      dragging = false;
      img?.classList.remove("dragging");
    });

    overlay.addEventListener(
      "wheel",
      (e) => {
        e.preventDefault();
        const factor = e.deltaY < 0 ? 1.15 : 1 / 1.15;
        zoomAt(clampScale(scale * factor), e.clientX, e.clientY);
      },
      { passive: false }
    );

    document.addEventListener("keydown", (e) => {
      if (!overlay.classList.contains("open")) return;
      if (e.key === "Escape") close();
      else if (e.key === "+" || e.key === "=") zoomAt(clampScale(scale * 1.25), innerWidth / 2, innerHeight / 2);
      else if (e.key === "-") zoomAt(clampScale(scale / 1.25), innerWidth / 2, innerHeight / 2);
      else if (e.key === "0") applyFit();
    });

    window.addEventListener("resize", () => {
      if (overlay.classList.contains("open")) applyFit();
    });
  }

  function clampScale(value) {
    return Math.min(MAX_SCALE, Math.max(MIN_SCALE, value));
  }

  function apply() {
    if (!img) return;
    img.style.transform = `translate(-50%, -50%) translate(${tx}px, ${ty}px) scale(${scale})`;
    const zoomLabel = overlay?.querySelector(".img-viewer-zoom");
    if (zoomLabel) zoomLabel.textContent = Math.round(scale * 100) + "%";
  }

  function applyScale(next) {
    scale = clampScale(next);
    tx = 0;
    ty = 0;
    apply();
  }

  function applyFit() {
    if (!img || !img.naturalWidth) return;
    const pad = 72;
    const wScale = (innerWidth - pad * 2) / img.naturalWidth;
    const hScale = (innerHeight - pad * 2) / img.naturalHeight;
    fitScale = Math.min(wScale, hScale, 1) || 1;
    applyScale(fitScale);
  }

  function zoomAt(next, cx, cy) {
    const ratio = next / scale;
    const halfW = innerWidth / 2;
    const halfH = innerHeight / 2;
    tx = cx - halfW - ratio * (cx - halfW - tx);
    ty = cy - halfH - ratio * (cy - halfH - ty);
    scale = next;
    apply();
  }

  function download() {
    if (!src) return;
    const a = document.createElement("a");
    a.href = src;
    a.download = title || "image";
    a.rel = "noopener";
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  function open(imageSrc, imageTitle) {
    if (!imageSrc) return;
    ensure();
    src = imageSrc;
    title = imageTitle || "";
    img.classList.remove("dragging");
    img.style.transform = "";
    img.src = src;
    img.alt = title || "预览图片";
    captionEl.textContent = title;
    captionEl.hidden = !title;
    scale = 1;
    tx = 0;
    ty = 0;
    overlay.classList.add("open");
    apply();
    // 加载完成后按窗口自适应
    img.onload = () => applyFit();
    if (img.complete && img.naturalWidth) applyFit();
  }

  function close() {
    if (!overlay) return;
    overlay.classList.remove("open");
    img.src = "";
    src = "";
    dragging = false;
  }

  return { open, close };
})();
window.AiueImageViewer = ImageViewer;

// 事件委托：点击聊天区内的图片（参考图 / 生成结果 / 正文插图）打开查看器
document.addEventListener("click", (e) => {
  const target = e.target;
  if (!(target instanceof HTMLImageElement)) return;
  const inMessages = target.closest("#messages");
  if (!inMessages) return;
  const previewable =
    target.classList.contains("chat-gen-image") ||
    target.classList.contains("chat-gen-media") ||
    target.closest(".md-body") !== null;
  if (!previewable) return;
  e.preventDefault();
  ImageViewer.open(target.currentSrc || target.src, target.dataset.filename || target.alt || target.title || "");
});

// 加载失败的聊天图片替换为占位提示，避免只有裂图没有说明
document.addEventListener(
  "error",
  (e) => {
    const el = e.target;
    if (!(el instanceof HTMLImageElement) || !el.closest("#messages")) return;
    if (el.dataset.errHandled) return;
    el.dataset.errHandled = "1";
    const wrap = document.createElement("div");
    wrap.className = "chat-img-fallback";
    const name = el.dataset.filename || el.alt || "图片";
    wrap.textContent = "⚠ 图片加载失败：" + name + "（源文件可能已被清理）";
    wrap.title = name;
    el.replaceWith(wrap);
  },
  true
);

// 历史图片异步加载完成后，若用户仍在底部则继续保持置底
document.addEventListener(
  "load",
  (e) => {
    const el = e.target;
    if (!(el instanceof HTMLImageElement) || !el.closest("#messages")) return;
    applyMessagesScroll();
  },
  true
);

// 供其他模块（生成对话、任务面板等）存档与回显消息
window.AiueChat = {
  getSessionId: () => state.sessionId,
  getScope: () => state.scope,
  setSessionId: (sessionId) => {
    if (!sessionId) return;
    state.sessionId = sessionId;
    setScopeSessionId(state.scope, sessionId);
    const label = $("#session-label");
    if (label) label.textContent = `Session: ${sessionId.slice(0, 8)}…`;
    loadSessionList();
  },
  refreshSessions: loadSessionList,
  reloadSession: loadSession,
  appendMessage,
};

refreshStatus();
loadConfig();
restoreShellOutput();
sanitizePullStates();
loadOllamaLibraryLinks();
setInterval(refreshStatus, 15000);
