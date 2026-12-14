/* 剧本创作页 · ComfyUI 生成模块
 * 参考主页 generation-ui.js 的 API 模式，聚焦短剧生产链路：
 *   概念图（分镜图/角色/场景）→ text2img
 *   片段预览 8s → text2vid
 *   图生视频 → img2vid（上传参考图）
 * 依赖 project-data.js 的 window.WJ（剧本数据源）。
 */
(function () {
  "use strict";
  if (!window.WJ || !window.WJ.project) return;

  var P = window.WJ.project;
  var $ = function (s) { return document.querySelector(s); };
  var esc = function (s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  };

  /* ---------- 请求层（与主页 aiueFetch 兼容） ---------- */
  function authHeaders(extra) {
    var headers = Object.assign({}, extra || {});
    var token = "";
    try { token = localStorage.getItem("aiue_auth_token") || ""; } catch (e) {}
    if (token) headers["X-Auth-Token"] = token;
    return headers;
  }

  function unwrap(body) {
    if (!body) return {};
    return body.data !== undefined ? body.data : body;
  }

  async function request(path, options) {
    options = options || {};
    options.headers = authHeaders(options.headers);
    var resp = await fetch(path, options);
    var body = await resp.json().catch(function () { return {}; });
    if (!resp.ok) {
      var msg = (body && (body.message || body.detail)) || resp.status;
      throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
    }
    return unwrap(body);
  }

  var TERMINAL = { SUCCEEDED: 1, FAILED: 1, CANCELLED: 1, NEEDS_RECONCILIATION: 1 };
  var STATUS_LABELS = {
    PENDING: "待处理", QUEUED: "排队中", RUNNING: "生成中",
    SUCCEEDED: "已完成", FAILED: "失败", CANCELLED: "已取消",
    NEEDS_RECONCILIATION: "需核对",
  };

  var state = {
    tab: "concept",           // concept | preview | i2v
    kind: "shot",             // shot | character | scene | custom
    workflow: "text2img_zimage",
    refFile: null,            // 图生视频参考图
    tasks: [],                // { task_id, label, status, progress, assetIds }
    results: [],              // { assetId, label, type }
    modes: null,
  };

  var TASK_LIMIT = 6;
  var RESULT_LIMIT = 12;

  /* ---------- 数据源 ---------- */
  function sourceList() {
    if (state.kind === "shot") {
      return (P.shots || []).map(function (s) {
        return { id: s.id, label: "镜头 " + s.no + " · " + (s.desc || "").slice(0, 18), prompt: s.promptPos, negative: s.promptNeg };
      });
    }
    if (state.kind === "character") {
      return (P.characters || []).map(function (c) {
        return { id: c.id, label: c.name + " · " + (c.role || ""), prompt: c.promptPos, negative: c.promptNeg };
      });
    }
    if (state.kind === "scene") {
      return (P.scenes || []).map(function (s) {
        return { id: s.id, label: s.name, prompt: s.promptPos, negative: s.promptNeg };
      });
    }
    return [{ id: "custom", label: "自定义提示词", prompt: "", negative: "" }];
  }

  function segmentList() {
    return (P.segments || []).map(function (s) {
      return { id: s.id, label: s.name + "（" + s.t0 + "–" + s.t1 + "s）", prompt: s.plot };
    });
  }

  /* ---------- 渲染 ---------- */
  function render() {
    renderPanel();
    renderTasks();
    renderResults();
  }

  function renderPanel() {
    var box = $("#cg-panel");
    if (!box) return;
    if (state.tab === "concept") {
      box.innerHTML = conceptForm();
    } else if (state.tab === "preview") {
      box.innerHTML = previewForm();
    } else {
      box.innerHTML = i2vForm();
    }
    bindPanel();
  }

  function conceptForm() {
    var list = sourceList();
    var cur = list[0] || {};
    var wfOptions = [
      ["text2img_zimage", "Z-Image Turbo（快速概念图）"],
      ["text2img_sdxl_realvis", "RealVisXL V5（写实人像）"],
    ];
    return (
      '<label>生成来源</label>' +
      '<div class="cg-kinds">' +
      ["shot:分镜图", "character:角色概念图", "scene:场景概念图", "custom:自定义"].map(function (t) {
        var p = t.split(":"), on = state.kind === p[0];
        return '<button class="filter' + (on ? " active" : "") + '" data-kind="' + p[0] + '">' + p[1] + "</button>";
      }).join("") +
      "</div>" +
      '<label>' + (state.kind === "custom" ? "提示词" : "选择对象（自动带出剧本提示词）") + "</label>" +
      (state.kind === "custom"
        ? ""
        : '<select id="cg-source">' + list.map(function (o) {
            return '<option value="' + esc(o.id) + '">' + esc(o.label) + "</option>";
          }).join("") + "</select>") +
      '<label>正向提示词</label><textarea id="cg-prompt" class="tall">' + esc(cur.prompt || "") + "</textarea>" +
      '<label>负向提示词</label><textarea id="cg-negative">' + esc(cur.negative || "") + "</textarea>" +
      '<div class="form-grid">' +
      "<div><label>工作流</label><select id=\"cg-workflow\">" +
      wfOptions.map(function (o) {
        return '<option value="' + o[0] + '"' + (state.workflow === o[0] ? " selected" : "") + ">" + o[1] + "</option>";
      }).join("") +
      "</select></div>" +
      '<div><label>画幅</label><select id="cg-ratio">' +
      '<option value="768x1344">9:16 竖屏（短剧）</option>' +
      '<option value="1344x768">16:9 横屏</option>' +
      '<option value="1024x1024">1:1 方形</option>' +
      "</select></div>" +
      "<div><label>步数 steps</label><input id=\"cg-steps\" type=\"number\" value=\"9\" min=\"1\" max=\"50\"></div>" +
      "<div><label>引导 cfg</label><input id=\"cg-cfg\" type=\"number\" value=\"1.0\" step=\"0.5\" min=\"1\" max=\"10\"></div>" +
      "<div><label>种子 seed</label><input id=\"cg-seed\" type=\"number\" value=\"42\" min=\"0\"></div>" +
      "</div>" +
      '<div class="actions" style="margin-top:16px">' +
      '<button class="primary" id="cg-submit">✦ 生成概念图</button>' +
      (state.kind === "shot" ? '<button class="secondary" id="cg-batch">批量生成全部分镜图</button>' : "") +
      "</div>"
    );
  }

  function previewForm() {
    var segs = segmentList();
    var cur = segs[0] || {};
    return (
      "<p class=\"muted\" style=\"margin:0 0 12px;font-size:11px\">" +
      "用 MiniMax H3 文生视频为剧本片段生成 8 秒动态预览（480×864，约 2–5 分钟/段）。</p>" +
      "<label>选择片段</label>" +
      '<select id="cg-source">' + segs.map(function (o) {
        return '<option value="' + esc(o.id) + '">' + esc(o.label) + "</option>";
      }).join("") + "</select>" +
      '<label>片段画面描述（视频提示词）</label><textarea id="cg-prompt" class="tall">' + esc(cur.prompt || "") + "</textarea>" +
      '<div class="form-grid">' +
      '<div><label>时长（秒）</label><select id="cg-duration"><option value="8">8s</option></select></div>' +
      "<div><label>步数 steps</label><input id=\"cg-steps\" type=\"number\" value=\"8\" min=\"1\" max=\"30\"></div>" +
      "<div><label>种子 seed</label><input id=\"cg-seed\" type=\"number\" value=\"42\" min=\"0\"></div>" +
      "</div>" +
      '<div class="actions" style="margin-top:16px"><button class="primary" id="cg-submit">▶ 生成片段预览</button></div>'
    );
  }

  function i2vForm() {
    return (
      "<p class=\"muted\" style=\"margin:0 0 12px;font-size:11px\">" +
      "上传一张参考图（角色/场景/分镜概念图），MiniMax H3 图生视频生成 8 秒动态镜头。</p>" +
      '<div class="upload-box" id="cg-drop">' +
      "<span>" + (state.refFile ? "📎 " + esc(state.refFile.name) : "⇧ 点击或拖拽上传参考图") + "</span>" +
      '<small>支持 PNG / JPG / WEBP，≤20MB</small></div>' +
      '<input type="file" id="cg-file" accept="image/*" style="display:none">' +
      "<label>运动与画面描述</label><textarea id=\"cg-prompt\" class=\"tall\" placeholder=\"镜头运动、人物动作、场景氛围…\"></textarea>" +
      '<div class="form-grid">' +
      '<div><label>时长（秒）</label><select id="cg-duration"><option value="8">8s</option></select></div>' +
      "<div><label>步数 steps</label><input id=\"cg-steps\" type=\"number\" value=\"8\" min=\"1\" max=\"30\"></div>" +
      "<div><label>种子 seed</label><input id=\"cg-seed\" type=\"number\" value=\"42\" min=\"0\"></div>" +
      "</div>" +
      '<div class="actions" style="margin-top:16px"><button class="primary" id="cg-submit">▶ 生成视频</button></div>'
    );
  }

  function renderTasks() {
    var box = $("#cg-tasks");
    if (!box) return;
    if (!state.tasks.length) {
      box.innerHTML = '<p class="muted" style="font-size:11px;margin:6px 0">暂无进行中的任务。生成结果会自动登记到资产库。</p>';
      return;
    }
    box.innerHTML = state.tasks.map(function (t) {
      var pct = Math.round((t.progress || 0) * 100);
      var cls = t.status === "FAILED" ? " error" : "";
      return (
        '<div class="queue-line"><b>' + esc(t.label) + "</b>" +
        '<span class="pill ' + (t.status === "SUCCEEDED" ? "green" : t.status === "FAILED" ? "red" : "blue") + '">' +
        esc(STATUS_LABELS[t.status] || t.status) + "</span></div>" +
        '<div class="progress' + cls + '"><i style="width:' + pct + '%"></i></div>'
      );
    }).join("");
  }

  function renderResults() {
    var box = $("#cg-results");
    if (!box) return;
    if (!state.results.length) {
      box.innerHTML = '<p class="muted" style="font-size:11px;margin:6px 0">生成结果将显示在这里，并自动保存到素材资产库。</p>';
      return;
    }
    box.innerHTML = state.results.map(function (r) {
      var src = "/api/v1/assets/" + encodeURIComponent(r.assetId) + "/preview";
      var media = r.type === "VIDEO"
        ? '<video class="cg-thumb" src="' + src + '" controls muted></video>'
        : '<img class="cg-thumb" src="' + src + '" alt="' + esc(r.label) + '">';
      return (
        '<div class="history-card" data-asset-id="' + esc(r.assetId) + '">' +
        media +
        "<b>" + esc(r.label) + "</b>" +
        '<small>' + esc(r.assetId) + ' · ' + esc(r.type || "IMAGE") + "</small>" +
        '<a class="wj-tag" style="margin-top:6px;display:inline-block" href="' + src + '" target="_blank">查看大图</a>' +
        "</div>"
      );
    }).join("");
  }

  /* ---------- 交互绑定 ---------- */
  function bindPanel() {
    var panel = $("#cg-panel");
    if (!panel) return;

    panel.querySelectorAll("[data-kind]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        state.kind = btn.dataset.kind;
        renderPanel();
      });
    });

    var sel = $("#cg-source");
    if (sel) {
      sel.addEventListener("change", function () {
        var list = sourceList();
        var item = list.filter(function (o) { return o.id === sel.value; })[0] || {};
        var p = $("#cg-prompt"), n = $("#cg-negative");
        if (p) p.value = item.prompt || "";
        if (n) n.value = item.negative || "";
      });
    }

    var wf = $("#cg-workflow");
    if (wf) wf.addEventListener("change", function () { state.workflow = wf.value; });

    var drop = $("#cg-drop"), file = $("#cg-file");
    if (drop && file) {
      drop.addEventListener("click", function () { file.click(); });
      file.addEventListener("change", function () {
        if (file.files && file.files[0]) {
          state.refFile = file.files[0];
          renderPanel();
        }
      });
    }

    var submit = $("#cg-submit");
    if (submit) submit.addEventListener("click", function () { submitOne(submit); });

    var batch = $("#cg-batch");
    if (batch) batch.addEventListener("click", function () { submitBatch(batch); });
  }

  function bindTabs() {
    document.querySelectorAll("#cg-tabs button").forEach(function (btn) {
      btn.addEventListener("click", function () {
        document.querySelectorAll("#cg-tabs button").forEach(function (b) { b.classList.remove("active"); });
        btn.classList.add("active");
        state.tab = btn.dataset.tab;
        renderPanel();
      });
    });
  }

  /* ---------- 提交与轮询 ---------- */
  function formParams() {
    var num = function (id, dft) {
      var el = $(id);
      var v = el && el.value !== "" ? Number(el.value) : dft;
      return isNaN(v) ? dft : v;
    };
    return {
      steps: num("#cg-steps", 9),
      cfg: num("#cg-cfg", 1.0),
      seed: num("#cg-seed", 42),
    };
  }

  function pushTask(task, label) {
    state.tasks.unshift({
      task_id: task.task_id, label: label,
      status: task.status || "QUEUED", progress: 0, assetIds: [],
    });
    if (state.tasks.length > TASK_LIMIT) state.tasks.length = TASK_LIMIT;
    renderTasks();
  }

  async function submitOne(button) {
    var prompt = (($("#cg-prompt") || {}).value || "").trim();
    if (!prompt) { alert("请填写提示词"); return; }
    if (button) button.disabled = true;
    try {
      if (state.tab === "concept") {
        await submitConcept(prompt, $("#cg-source") ? $("#cg-source").value : "custom");
      } else if (state.tab === "preview") {
        await submitPreview(prompt, $("#cg-source") ? $("#cg-source").value : "");
      } else {
        await submitI2V(prompt);
      }
    } catch (err) {
      alert("提交失败：" + err.message);
    } finally {
      if (button) button.disabled = false;
    }
  }

  async function submitConcept(prompt, sourceId) {
    var ratio = (($("#cg-ratio") || {}).value || "768x1344").split("x");
    var f = formParams();
    var negative = (($("#cg-negative") || {}).value || "").trim();
    var label = "概念图 · " + (sourceId || "自定义");
    var body = {
      mode: "text2img",
      workflow_id: state.workflow,
      parameters: {
        prompt: prompt,
        width: Number(ratio[0]),
        height: Number(ratio[1]),
        steps: f.steps,
        cfg: f.cfg,
        seed: f.seed,
      },
    };
    if (negative) body.parameters.negative_prompt = negative;
    var task = await request("/api/v1/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    pushTask(task, label);
    pollTask(task.task_id);
  }

  async function submitBatch(button) {
    var list = sourceList();
    if (!list.length) return;
    if (button) button.disabled = true;
    try {
      for (var i = 0; i < list.length; i++) {
        var item = list[i];
        if (!item.prompt) continue;
        var ratio = (($("#cg-ratio") || {}).value || "768x1344").split("x");
        var f = formParams();
        var body = {
          mode: "text2img",
          workflow_id: state.workflow,
          parameters: {
            prompt: item.prompt,
            width: Number(ratio[0]),
            height: Number(ratio[1]),
            steps: f.steps,
            cfg: f.cfg,
            seed: f.seed + i,
          },
        };
        if (item.negative) body.parameters.negative_prompt = item.negative;
        var task = await request("/api/v1/generate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        pushTask(task, "分镜 " + item.label);
        pollTask(task.task_id);
      }
    } catch (err) {
      alert("批量提交失败：" + err.message);
    } finally {
      if (button) button.disabled = false;
    }
  }

  async function submitPreview(prompt, segId) {
    var f = formParams();
    var body = {
      mode: "text2vid",
      parameters: {
        prompt: prompt,
        width: 480, height: 864,
        duration: 8,
        steps: f.steps,
        seed: f.seed,
      },
    };
    var task = await request("/api/v1/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    pushTask(task, "片段预览 · " + (segId || ""));
    pollTask(task.task_id);
  }

  async function submitI2V(prompt) {
    if (!state.refFile) { alert("请先上传参考图"); return; }
    // 上传参考图到 ComfyUI input，拿到工作流应引用的文件名
    var form = new FormData();
    form.append("file", state.refFile);
    var uploadResp = await fetch("/api/v1/comfyui/input-images", {
      method: "POST",
      headers: authHeaders(),
      body: form,
    });
    var uploadBody = await uploadResp.json().catch(function () { return {}; });
    if (!uploadResp.ok) {
      throw new Error((uploadBody && uploadBody.message) || ("上传失败 " + uploadResp.status));
    }
    var imageName = (unwrap(uploadBody).filename || unwrap(uploadBody).name || "").toString();
    if (!imageName) throw new Error("上传成功但未返回文件名");

    var f = formParams();
    var body = {
      mode: "img2vid",
      parameters: {
        prompt: prompt,
        image: imageName,
        width: 480, height: 864,
        duration: 8,
        steps: f.steps,
        seed: f.seed,
      },
    };
    var task = await request("/api/v1/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    pushTask(task, "图生视频 · " + state.refFile.name.slice(0, 16));
    pollTask(task.task_id);
  }

  async function pollTask(taskId) {
    var deadline = Date.now() + 30 * 60 * 1000;
    var sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
    while (Date.now() < deadline) {
      try {
        var task = await request("/api/v1/tasks/" + encodeURIComponent(taskId));
        var entry = state.tasks.filter(function (t) { return t.task_id === taskId; })[0];
        if (entry) {
          entry.status = task.status || entry.status;
          var steps = task.steps || [];
          var done = steps.filter(function (s) { return s.status === "SUCCEEDED"; }).length;
          entry.progress = steps.length ? done / steps.length : (task.progress || 0);
          renderTasks();
        }
        if (TERMINAL[task.status]) {
          await handleTerminal(task, entry);
          return;
        }
      } catch (e) { /* 网络抖动继续轮询 */ }
      await sleep(2000);
    }
    var stale = state.tasks.filter(function (t) { return t.task_id === taskId; })[0];
    if (stale) stale.status = "FAILED";
    renderTasks();
  }

  async function handleTerminal(task, entry) {
    if (task.status !== "SUCCEEDED") {
      if (entry) {
        entry.status = task.status;
        renderTasks();
      }
      return;
    }
    var reg = (task.steps || []).filter(function (s) { return s.step_type === "asset_register"; })[0];
    var assets = (reg && reg.output && reg.output.assets) || [];
    for (var i = 0; i < assets.length; i++) {
      var a = assets[i];
      if (!a.asset_id) continue;
      state.results.unshift({
        assetId: a.asset_id,
        label: (entry && entry.label) || "生成结果",
        type: (a.asset_type || "IMAGE").toUpperCase(),
      });
    }
    if (state.results.length > RESULT_LIMIT) state.results.length = RESULT_LIMIT;
    if (entry) { entry.status = "SUCCEEDED"; entry.progress = 1; entry.assetIds = assets.map(function (x) { return x.asset_id; }); }
    renderTasks();
    renderResults();
  }

  /* ---------- 剧本弹窗联动：分镜表「生成概念图」快捷入口 ---------- */
  window.CgGen = {
    /* 由分镜表按钮调用：跳到概念图页签并选中该镜头 */
    focusShot: function (shotId) {
      state.tab = "concept";
      state.kind = "shot";
      document.querySelectorAll("#cg-tabs button").forEach(function (b) {
        b.classList.toggle("active", b.dataset.tab === "concept");
      });
      renderPanel();
      var sel = $("#cg-source");
      if (sel) {
        sel.value = shotId;
        sel.dispatchEvent(new Event("change"));
      }
      var wrap = $("#cg-wrap");
      if (wrap) wrap.scrollIntoView({ behavior: "smooth", block: "start" });
    },
  };

  /* ---------- 初始化 ---------- */
  function init() {
    render();
    bindTabs();
    // 在线状态探测
    request("/api/v1/generate/modes").then(function (d) {
      var items = d.items || d.modes || [];
      state.modes = items;
      var chip = $("#cg-status");
      if (chip) {
        var t2i = items.filter(function (m) { return m.mode === "text2img" && m.available; }).length;
        chip.textContent = t2i ? "ComfyUI 在线" : "ComfyUI 不可用";
        chip.className = "pill " + (t2i ? "green" : "red");
      }
    }).catch(function () {
      var chip = $("#cg-status");
      if (chip) { chip.textContent = "ComfyUI 离线"; chip.className = "pill red"; }
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
