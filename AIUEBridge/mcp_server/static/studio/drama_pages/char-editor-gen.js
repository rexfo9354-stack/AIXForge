/* 人物编辑抽屉 · ComfyUI 生成模块（文生图 / 图生图）
 * 迁移自主页 generation-ui.js 的两个图像模式，保持同一套 API 契约：
 *   POST /api/v1/generate  → { mode, workflow_id, parameters }
 *   GET  /api/v1/tasks/{id} → 状态轮询；asset_register 步骤给出已登记资产
 *   POST /api/v1/comfyui/input-images → 参考图上传（图生图必需）
 * 生成结果可一键设为该角色的新风格图（写入角色 styles，卡片缩略图即时可见）。
 * 依赖：project-data.js 的 window.WJ；project-ui.js 暴露的 window.wjApplyAll。
 */
(function () {
  "use strict";
  if (!window.WJ || !window.WJ.project) return;

  var P = window.WJ.project;
  var $ = function (s, root) { return (root || document).querySelector(s); };
  var $$ = function (s, root) { return Array.prototype.slice.call((root || document).querySelectorAll(s)); };
  var esc = function (s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  };

  var WORKFLOWS = [
    ["text2img_zimage", "Z-Image Turbo（快速概念图）"],
    ["text2img_sdxl_realvis", "RealVisXL V5（写实人像）"],
  ];
  var RATIOS = [
    ["768x1344", "9:16 竖屏（短剧）"],
    ["1344x768", "16:9 横屏"],
    ["1024x1024", "1:1 方形"],
  ];
  var TERMINAL = { SUCCEEDED: 1, FAILED: 1, CANCELLED: 1, NEEDS_RECONCILIATION: 1 };
  var STATUS_LABELS = {
    PENDING: "待处理", QUEUED: "排队中", RUNNING: "生成中",
    SUCCEEDED: "已完成", FAILED: "失败", CANCELLED: "已取消", NEEDS_RECONCILIATION: "需核对",
  };
  var RESULT_LIMIT = 12;

  var state = {
    charId: "",
    mode: "edit",              // edit（人物编辑） | extend（基于描述扩展形象）
    tab: "text2img",           // text2img | img2img
    workflow: "text2img_sdxl_realvis",
    refFile: null,             // 图生图：上传的原图
    results: [],               // { assetId, label }
    polling: false,
  };

  /* ---------- 请求层（与 comfyui-gen.js 一致） ---------- */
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

  function currentChar() {
    return (P.characters || []).filter(function (c) { return c.id === state.charId; })[0] || null;
  }

  /* ---------- 右侧抽屉骨架 ---------- */
  function ensureDrawer() {
    var m = $("#wj-char-editor");
    if (m) return m;
    m = document.createElement("div");
    m.id = "wj-char-editor";
    m.className = "wj-char-editor";
    m.innerHTML =
      '<div class="wj-ce-backdrop" data-wj-ce-close></div>' +
      '<aside class="wj-ce-drawer" role="dialog" aria-labelledby="wj-ce-title">' +
      '<div class="wj-ce-head"><div><div class="eyebrow">CHARACTER / AI 生成</div>' +
      '<h2 id="wj-ce-title">人物编辑</h2><p id="wj-ce-sub" class="muted"></p></div>' +
      '<button class="wj-close" id="wj-ce-close" type="button">关闭 ✕</button></div>' +
      '<div class="wj-ce-body">' +
      '<div class="wj-ce-col wj-ce-info" id="wj-ce-info"></div>' +
      '<div class="wj-ce-col wj-ce-gen">' +
      '<div class="wj-ce-tabs" id="wj-ce-tabs">' +
      '<button type="button" class="active" data-tab="text2img">✦ 文生图</button>' +
      '<button type="button" data-tab="img2img">▧ 图生图</button></div>' +
      '<div id="wj-ce-form"></div>' +
      '<div class="wj-ce-status" id="wj-ce-status">准备就绪 · 生成结果自动登记到资产库</div>' +
      '<div class="wj-ce-progress" id="wj-ce-progress"></div>' +
      '<div class="wj-ce-results" id="wj-ce-results"></div>' +
      '</div></div></aside>';
    document.body.appendChild(m);
    $("#wj-ce-close", m).addEventListener("click", close);
    $(".wj-ce-backdrop", m).addEventListener("click", close);
    $$("#wj-ce-tabs button", m).forEach(function (btn) {
      btn.addEventListener("click", function () {
        state.tab = btn.dataset.tab;
        $$("#wj-ce-tabs button", m).forEach(function (b) { b.classList.toggle("active", b === btn); });
        renderForm();
      });
    });
    return m;
  }

  function renderInfo() {
    var box = $("#wj-ce-info");
    var c = currentChar();
    if (!box || !c) return;
    var styles = c.styles || [];
    var hint = state.mode === "extend"
      ? '<div class="wj-note" style="margin:0 0 14px">基于当前角色档案与提示词生成新的形象 / 造型，生成结果会<b>自动加入该角色风格图</b>，无需再点「设为形象」。</div>'
      : "";
    box.innerHTML = hint +
      '<div class="wj-ce-section"><h3>角色档案</h3>' +
      '<div class="wj-ce-kv"><b>姓名</b><span>' + esc(c.name) + "</span>" +
      "<b>定位</b><span>" + esc(c.role) + "</span>" +
      "<b>年龄 / 性别</b><span>" + esc(c.age) + " · " + esc(c.gender) + "</span>" +
      "<b>服装</b><span>" + esc(c.costume) + "</span>" +
      "<b>LoRA</b><span>" + esc(c.lora) + "（权重 " + esc(c.loraW) + " · seed " + esc(c.seed) + "）</span></div>" +
      '<label>人物设定</label><textarea id="wj-ce-appearance" rows="5">' + esc(c.appearance) + "</textarea>" +
      '<label>正向提示词</label><textarea id="wj-ce-prompt" rows="4">' + esc(c.promptPos) + "</textarea>" +
      '<label>负面提示词</label><textarea id="wj-ce-negative" rows="3">' + esc(c.promptNeg) + "</textarea>" +
      "</div>" +
      '<div class="wj-ce-section"><h3>已有风格图 <small>' + styles.length + " 张</small></h3>" +
      '<div class="wj-ce-stylelist">' + (styles.length
        ? styles.map(function (st, i) {
            return '<div class="wj-ce-style"><img src="' + esc(st.src) + '" alt="' + esc(st.label) + '" data-zoom="1" data-zoom-src="' + esc(st.src) + '" data-zoom-label="' + esc(st.label) + '" data-zoom-group="char:' + esc(c.id) + '" title="点击查看大图">' +
              '<button type="button" class="wj-ce-del" data-del-style="' + i + '" title="删除该风格图">✕</button>' +
              '<span>' + esc(st.label) + "</span></div>";
          }).join("")
        : '<p class="muted">暂无</p>') + "</div></div>";
    $$("[data-del-style]", box).forEach(function (btn) {
      btn.addEventListener("click", function () { deleteStyle(Number(btn.dataset.delStyle), btn); });
    });
  }

  function renderForm() {
    var box = $("#wj-ce-form");
    if (!box) return;
    var c = currentChar() || {};
    if (state.tab === "text2img") {
      box.innerHTML =
        '<p class="muted wj-ce-note">' + (state.mode === "extend"
          ? "已带入当前角色的正向 / 负面提示词，可直接在上方档案区调整；生成结果将自动加入该角色风格图，扩展出更多造型。"
          : "用文字描述生成角色形象。默认带入该角色的正向 / 负面提示词，可直接在上方档案区修改。") + "</p>" +
        '<label>工作流</label><select id="wj-ce-workflow">' +
        WORKFLOWS.map(function (o) {
          return '<option value="' + o[0] + '"' + (state.workflow === o[0] ? " selected" : "") + ">" + o[1] + "</option>";
        }).join("") + "</select>" +
        '<label>画幅</label><select id="wj-ce-ratio">' +
        RATIOS.map(function (o, i) { return '<option value="' + o[0] + '"' + (i === 0 ? " selected" : "") + ">" + o[1] + "</option>"; }).join("") +
        "</select>" +
        '<div class="wj-ce-grid">' +
        '<label>步数 steps<input id="wj-ce-steps" type="number" value="9" min="1" max="50"></label>' +
        '<label>引导 cfg<input id="wj-ce-cfg" type="number" value="1.0" step="0.5" min="1" max="10"></label>' +
        '<label>种子 seed<input id="wj-ce-seed" type="number" value="' + (state.mode === "extend" ? (Math.floor(Math.random() * 900000) + 100000) : 42) + '" min="0"></label>' +
        "</div>" +
        '<button class="primary full" id="wj-ce-submit">' + (state.mode === "extend" ? "✦ 生成并扩展当前形象" : "✦ 生成角色形象") + "</button>";
    } else {
      box.innerHTML =
        '<p class="muted wj-ce-note">以一张现有形象图为条件做图生图（Qwen-Image-Edit）。可上传本地图，或直接使用角色已有风格图作为原图。</p>' +
        '<div class="wj-ce-upload" id="wj-ce-drop"><span>' +
        (state.refFile ? "📎 " + esc(state.refFile.name) : "⇧ 点击上传原图（PNG / JPG / WEBP，≤20MB）") +
        "</span></div>" +
        '<input type="file" id="wj-ce-file" accept="image/*" style="display:none">' +
        '<div class="wj-ce-quick" id="wj-ce-quick">' +
        ((c.styles || []).slice(0, 4).map(function (st, i) {
          return '<button type="button" data-src="' + esc(st.src) + '" data-label="' + esc(st.label) + '" title="用作原图">' +
            '<img src="' + esc(st.src) + '">' + esc(st.label) + "</button>";
        }).join("") || '<span class="muted">角色暂无风格图，请先上传原图</span>') +
        "</div>" +
        '<label>编辑指令（说明保留主体、替换什么）</label>' +
        '<textarea id="wj-ce-instruction" rows="3" placeholder="例：保留人物的五官、发型与服装不变，将背景替换为冬日街巷，保持原有光线与质感">保留人物主体、五官与服装不变，替换背景为片场氛围，保持原有光线与质感</textarea>' +
        '<div class="wj-ce-grid">' +
        '<label>步数 steps<input id="wj-ce-steps" type="number" value="4" min="1" max="50"></label>' +
        '<label>引导 cfg<input id="wj-ce-cfg" type="number" value="1.0" step="0.1" min="0" max="10"></label>' +
        '<label>种子 seed<input id="wj-ce-seed" type="number" value="' + (state.mode === "extend" ? (Math.floor(Math.random() * 900000) + 100000) : 42) + '" min="0"></label>' +
        "</div>" +
        '<button class="primary full" id="wj-ce-submit">' + (state.mode === "extend" ? "▧ 生成并扩展当前形象" : "▧ 生成图生图") + "</button>";
    }
    bindForm();
  }

  function bindForm() {
    var box = $("#wj-ce-form");
    var wf = $("#wj-ce-workflow", box);
    if (wf) wf.addEventListener("change", function () { state.workflow = wf.value; });
    var drop = $("#wj-ce-drop", box), file = $("#wj-ce-file", box);
    if (drop && file) {
      drop.addEventListener("click", function () { file.click(); });
      file.addEventListener("change", function () {
        if (file.files && file.files[0]) { state.refFile = file.files[0]; renderForm(); }
      });
    }
    $$("#wj-ce-quick button", box).forEach(function (btn) {
      btn.addEventListener("click", function () {
        var src = btn.dataset.src;
        fetch(src).then(function (r) { return r.blob(); }).then(function (blob) {
          state.refFile = new File([blob], (btn.dataset.label || "ref") + ".png", { type: blob.type || "image/png" });
          renderForm();
          setStatus("已选用风格图作为原图：" + btn.dataset.label);
        }).catch(function (e) { setStatus("读取该风格图失败：" + e.message); });
      });
    });
    var submit = $("#wj-ce-submit", box);
    if (submit) submit.addEventListener("click", function () { submitOne(submit); });
  }

  function setStatus(text) { var el = $("#wj-ce-status"); if (el) el.textContent = text; }
  function num(id, dft) {
    var el = $(id), v = el && el.value !== "" ? Number(el.value) : dft;
    return isNaN(v) ? dft : v;
  }
  function promptFromForm() {
    var p = ($("#wj-ce-prompt") || {}).value || "";
    var n = ($("#wj-ce-negative") || {}).value || "";
    return { prompt: String(p).trim(), negative: String(n).trim() };
  }

  /* ---------- 提交与轮询 ---------- */
  async function uploadRef(file) {
    var form = new FormData();
    form.append("file", file);
    var resp = await fetch("/api/v1/comfyui/input-images", { method: "POST", headers: authHeaders(), body: form });
    var body = await resp.json().catch(function () { return {}; });
    if (!resp.ok) throw new Error((body && body.message) || ("上传失败 " + resp.status));
    var name = (unwrap(body).filename || unwrap(body).name || "").toString();
    if (!name) throw new Error("上传成功但未返回文件名");
    return name;
  }

  async function submitOne(button) {
    if (state.polling) { setStatus("已有生成任务在执行，请等待完成"); return; }
    var c = currentChar();
    if (!c) { setStatus("未找到角色"); return; }
    var pr = promptFromForm();
    if (button) button.disabled = true;
    state.polling = true;
    try {
      var body;
      if (state.tab === "text2img") {
        if (!pr.prompt) { setStatus("请先填写正向提示词"); return; }
        var ratio = (($("#wj-ce-ratio") || {}).value || "768x1344").split("x");
        body = {
          mode: "text2img",
          workflow_id: state.workflow,
          parameters: {
            prompt: pr.prompt,
            width: Number(ratio[0]), height: Number(ratio[1]),
            steps: num("#wj-ce-steps", 9), cfg: num("#wj-ce-cfg", 1.0), seed: num("#wj-ce-seed", 42),
          },
        };
        if (pr.negative) body.parameters.negative_prompt = pr.negative;
      } else {
        var instruction = (($("#wj-ce-instruction") || {}).value || "").trim();
        if (!state.refFile) { setStatus("请先上传原图或选择角色已有风格图"); return; }
        if (!instruction) { setStatus("请填写编辑指令"); return; }
        setStatus("正在上传原图…");
        var imageName = await uploadRef(state.refFile);
        body = {
          mode: "img2img_bg_replace",
          parameters: {
            image: imageName,
            prompt: instruction,
            negative_prompt: pr.negative || "blurry, low quality, watermark, distorted face, extra limbs",
            steps: num("#wj-ce-steps", 4), cfg: num("#wj-ce-cfg", 1.0), seed: num("#wj-ce-seed", 42),
          },
        };
      }
      setStatus("正在提交生成任务…");
      var task = await request("/api/v1/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      setStatus("任务 " + task.task_id + " 已提交，生成中…");
      await pollTask(task.task_id);
    } catch (err) {
      setStatus("提交失败：" + err.message);
    } finally {
      state.polling = false;
      if (button) button.disabled = false;
    }
  }

  async function pollTask(taskId) {
    var deadline = Date.now() + 30 * 60 * 1000;
    var sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
    while (Date.now() < deadline) {
      try {
        var task = await request("/api/v1/tasks/" + encodeURIComponent(taskId));
        var steps = task.steps || [];
        var done = steps.filter(function (s) { return s.status === "SUCCEEDED"; }).length;
        var pct = steps.length ? Math.round(done / steps.length * 100) : 0;
        var bar = $("#wj-ce-progress");
        if (bar) bar.innerHTML = '<div class="progress"><i style="width:' + pct + '%"></i></div>' +
          '<small>' + esc(STATUS_LABELS[task.status] || task.status) + " · " + pct + "%</small>";
        if (TERMINAL[task.status]) { await handleTerminal(task); return; }
      } catch (e) { /* 网络抖动继续轮询 */ }
      await sleep(2000);
    }
    setStatus("任务超时，请到任务中心查看 " + taskId);
  }

  async function handleTerminal(task) {
    if (task.status !== "SUCCEEDED") {
      setStatus("生成失败：" + (STATUS_LABELS[task.status] || task.status) + (task.error_message ? "：" + task.error_message : ""));
      return;
    }
    var reg = (task.steps || []).filter(function (s) { return s.step_type === "asset_register"; })[0];
    var assets = (reg && reg.output && reg.output.assets) || [];
    assets.forEach(function (a) {
      if (!a.asset_id) return;
      state.results.unshift({ assetId: a.asset_id, label: (state.mode === "extend" ? "AI 扩展" : (state.tab === "text2img" ? "文生图" : "图生图")) + " · " + (state.charId) });
    });
    if (state.results.length > RESULT_LIMIT) state.results.length = RESULT_LIMIT;
    renderResults();
    /* 扩展模式：基于当前角色描述生成的结果自动加入该角色 styles，无需再点「设为形象」 */
    var autoAdded = 0;
    if (state.mode === "extend") {
      var c = currentChar();
      if (c) {
        var styles = (c.styles || []).slice();
        assets.forEach(function (a) {
          if (!a.asset_id) return;
          var src = "/api/v1/assets/" + encodeURIComponent(a.asset_id) + "/preview";
          if (styles.some(function (s) { return s.src === src; })) return;
          styles.push({ label: "AI 扩展 · " + a.asset_id.slice(-6), src: src });
          autoAdded += 1;
        });
        if (autoAdded) {
          c.styles = styles;
          persistStyles(styles);
          renderInfo();
          if (window.wjApplyAll) window.wjApplyAll();
          if (window.wjSyncCharCard) window.wjSyncCharCard(state.charId);
        }
      }
    }
    setStatus(state.mode === "extend"
      ? "扩展完成，共 " + assets.length + " 张，其中 " + autoAdded + " 张已自动加入当前角色风格图。"
      : "生成完成，共 " + assets.length + " 张，已登记资产库。可点击“设为角色形象”加入角色风格图。");
  }

  function renderResults() {
    var box = $("#wj-ce-results");
    if (!box) return;
    if (!state.results.length) { box.innerHTML = ""; return; }
    box.innerHTML = '<div class="wj-ce-section"><h3>生成结果 <small>最近 ' + state.results.length + " 张</small></h3>" +
      '<div class="wj-ce-results-grid">' + state.results.map(function (r) {
        var src = "/api/v1/assets/" + encodeURIComponent(r.assetId) + "/preview";
        return '<div class="wj-ce-result" data-asset="' + esc(r.assetId) + '">' +
          '<img src="' + src + '" alt="' + esc(r.label) + '" data-zoom="1" data-zoom-src="' + src + '" data-zoom-label="' + esc(r.label) + '" data-zoom-group="wj-ce-results:' + esc(state.charId) + '" title="点击查看大图">' +
          '<div class="wj-ce-result-actions"><button type="button" data-zoom="1" data-zoom-src="' + src + '" data-zoom-label="' + esc(r.label) + '" data-zoom-group="wj-ce-results:' + esc(state.charId) + '">大图</button>' +
          '<button type="button" data-set-style="' + esc(r.assetId) + '"' + (state.mode === "extend" ? " disabled" : "") + '>' +
          (state.mode === "extend" ? "已自动加入 ✓" : "设为角色形象") + "</button>" +
          '<button type="button" class="wj-ce-del" data-del-result="' + esc(r.assetId) + '">删除</button></div></div>';
      }).join("") + "</div></div>";
    $$("[data-set-style]", box).forEach(function (btn) {
      btn.addEventListener("click", function () { setAsStyle(btn.dataset.setStyle, btn); });
    });
    $$("[data-del-result]", box).forEach(function (btn) {
      btn.addEventListener("click", function () { deleteResult(btn.dataset.delResult, btn); });
    });
  }

  function setAsStyle(assetId, btn) {
    var c = currentChar();
    if (!c) return;
    var src = "/api/v1/assets/" + encodeURIComponent(assetId) + "/preview";
    var list = (c.styles || []).slice();
    list.push({ label: "AI 生成 · " + assetId.slice(-6), src: src });
    c.styles = list;
    persistStyles(list);
    renderInfo();
    if (window.wjApplyAll) window.wjApplyAll();
    // 「设为形象」后立即把该图设为「全部角色」里这个角色当前显示的主图
    if (window.wjSyncCharCard) window.wjSyncCharCard(state.charId, src);
    btn.textContent = "已设为形象 ✓";
    btn.disabled = true;
    if (window.toast) window.toast("已设为《" + c.name + "》当前形象，并显示在全部角色中");
  }

  /* ---------- 大图预览（同组图片左右切换 + 键盘 ← / →） ---------- */
  var zoom = { list: [], index: 0 };

  function zoomSrcOf(el) {
    return el.getAttribute("data-zoom-src") || el.getAttribute("src") || el.src || "";
  }
  function zoomLabelOf(el) {
    return el.getAttribute("data-zoom-label") || el.getAttribute("alt") || "";
  }
  function zoomDedup(list) {
    var seen = {}, out = [];
    list.forEach(function (it) {
      if (!it || !it.src || seen[it.src]) return;
      seen[it.src] = 1;
      out.push(it);
    });
    return out;
  }
  /* 切换分组：
   *   char:<id>          → 该角色全部风格图（卡片主图 / 抽屉已有风格图共用一组）
   *   asset:<kind>:<id>  → 该场景 / 道具的全部风格图
   *   其它自定义 group    → DOM 中所有同组 data-zoom 图片（如抽屉生成结果）
   *   兜底                → 抽屉内（或页面内）全部可缩放图片
   */
  function zoomGallery(el, src, label) {
    var group = (el && el.getAttribute("data-zoom-group")) || "";
    var list = [];
    if (group.indexOf("char:") === 0) {
      var cid = group.slice(5);
      var c = (P.characters || []).filter(function (x) { return x.id === cid; })[0];
      if (c) {
        var cs = (Array.isArray(c.styles) && c.styles.length) ? c.styles
          : (c.image ? [{ label: "默认造型", src: c.image }] : []);
        list = cs.map(function (s) {
          return { src: s.src, label: c.name + " · " + (s.label || "风格图") };
        });
      }
    } else if (group.indexOf("asset:") === 0) {
      var parts = group.split(":");
      var pool = parts[1] === "scene" ? (P.scenes || []) : (P.props || []);
      var it = pool.filter(function (x) { return x.id === parts[2]; })[0];
      if (it) {
        var as = (Array.isArray(it.styles) && it.styles.length) ? it.styles
          : (it.image ? [{ label: "默认参考图", src: it.image }] : []);
        list = as.map(function (s) {
          return { src: s.src, label: (it.name || it.title || "参考图") + " · " + (s.label || "风格图") };
        });
      }
    } else if (group) {
      list = $$("[data-zoom]").filter(function (n) {
        return n.getAttribute("data-zoom-group") === group;
      }).map(function (n) { return { src: zoomSrcOf(n), label: zoomLabelOf(n) }; });
    }
    if (!list.length) {
      var scope = (el && el.closest && el.closest(".wj-ce-drawer")) || document;
      list = $$("[data-zoom]", scope).map(function (n) {
        return { src: zoomSrcOf(n), label: zoomLabelOf(n) };
      });
    }
    // 静态图 / 数据未同步时，保证当前点击的图一定在序列里
    var has = list.some(function (x) { return x.src === src; });
    if (src && !has) list = [{ src: src, label: label }].concat(list);
    return zoomDedup(list);
  }

  function showZoom() {
    var lb = $("#wj-ce-lightbox");
    if (!lb) return;
    var it = zoom.list[zoom.index] || { src: "", label: "" };
    var img = $(".wj-lb-img", lb);
    var cap = $(".wj-lb-caption", lb);
    var counter = $(".wj-lb-counter", lb);
    img.src = it.src;
    img.alt = it.label || "大图预览";
    cap.textContent = it.label || "";
    var multi = zoom.list.length > 1;
    counter.textContent = multi ? (zoom.index + 1) + " / " + zoom.list.length : "";
    $$(".wj-lb-nav", lb).forEach(function (b) { b.style.display = multi ? "" : "none"; });
    // 预加载相邻图片，切换时不闪白
    if (multi) {
      [1, -1].forEach(function (d) {
        var n = zoom.list[(zoom.index + d + zoom.list.length) % zoom.list.length];
        if (n && n.src) { var pre = new Image(); pre.src = n.src; }
      });
    }
  }
  function stepZoom(delta) {
    if (zoom.list.length < 2) return;
    zoom.index = (zoom.index + delta + zoom.list.length) % zoom.list.length;
    showZoom();
  }
  function openZoom(src, label, el) {
    var lb = $("#wj-ce-lightbox");
    if (!lb || !src) return;
    zoom.list = zoomGallery(el, src, label);
    var idx = -1;
    zoom.list.forEach(function (it, i) { if (idx < 0 && it.src === src) idx = i; });
    zoom.index = idx < 0 ? 0 : idx;
    lb.classList.add("open");
    document.body.style.overflow = "hidden";
    showZoom();
  }
  function closeZoom() {
    var lb = $("#wj-ce-lightbox");
    if (!lb) return;
    lb.classList.remove("open");
    var drawer = $("#wj-char-editor");
    document.body.style.overflow = drawer && drawer.classList.contains("open") ? "hidden" : "";
  }

  /* 页面级灯箱：模块加载即初始化，覆盖全部角色 / 场景 / 道具卡片主图 + 抽屉内所有图片 */
  function initLightbox() {
    if ($("#wj-ce-lightbox")) return;
    var lb = document.createElement("div");
    lb.id = "wj-ce-lightbox";
    lb.className = "wj-ce-lightbox";
    lb.innerHTML =
      '<div class="wj-lb-backdrop" data-lb-close></div>' +
      '<button class="wj-lb-nav wj-lb-prev" type="button" data-lb-step="-1" title="上一张（←）" aria-label="上一张">‹</button>' +
      '<div class="wj-lb-content">' +
      '<img class="wj-lb-img" src="" alt="">' +
      '<div class="wj-lb-caption"></div>' +
      '<div class="wj-lb-counter"></div>' +
      "</div>" +
      '<button class="wj-lb-nav wj-lb-next" type="button" data-lb-step="1" title="下一张（→）" aria-label="下一张">›</button>' +
      '<button class="wj-lb-close" type="button" data-lb-close title="关闭">✕</button>';
    document.body.appendChild(lb);
    $$("[data-lb-close]", lb).forEach(function (el) {
      el.addEventListener("click", closeZoom);
    });
    $$("[data-lb-step]", lb).forEach(function (el) {
      el.addEventListener("click", function (e) {
        e.stopPropagation();
        stepZoom(Number(el.dataset.lbStep));
      });
    });
    document.addEventListener("keydown", function (e) {
      var opened = lb.classList.contains("open");
      if (opened && (e.key === "ArrowLeft" || e.key === "ArrowRight")) {
        e.preventDefault();
        stepZoom(e.key === "ArrowRight" ? 1 : -1);
        return;
      }
      if (e.key !== "Escape") return;
      if (opened) { closeZoom(); return; }
      var drawer = $("#wj-char-editor");
      if (drawer && drawer.classList.contains("open")) close();
    });
    // 全局委托：点击任意 data-zoom 图片 / 按钮弹出大图（含全部角色卡片主图）
    document.addEventListener("click", function (e) {
      var el = e.target && e.target.closest && e.target.closest("[data-zoom]");
      if (!el) return;
      openZoom(zoomSrcOf(el), zoomLabelOf(el), el);
    });
  }
  initLightbox();

  /* ---------- 删除：风格图 / 生成结果（软删除入库资产 + 持久化） ---------- */
  function assetIdFromSrc(src) {
    var m = String(src || "").match(/\/api\/v1\/assets\/([^/]+)\/preview/);
    return m ? decodeURIComponent(m[1]) : null;
  }

  async function persistStyles(list) {
    var pid = (window.WJ && window.WJ.project && window.WJ.project.id) || "p1";
    try {
      await request(
        "/api/v1/drama/projects/" + encodeURIComponent(pid) +
          "/characters/" + encodeURIComponent(state.charId) + "/styles",
        {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ styles: list }),
        }
      );
    } catch (e) {
      setStatus("风格图保存失败：" + e.message);
    }
  }

  async function softDeleteAsset(assetId) {
    if (!assetId) return true;
    try {
      await request(
        "/api/v1/assets/" + encodeURIComponent(assetId) + "?confirm=true&reason=" +
          encodeURIComponent("人物编辑删除图像"),
        { method: "DELETE" }
      );
      return true;
    } catch (e) {
      // 资产可能已不存在；只要当前不是明确报错就继续清理引用
      setStatus("入库资产删除提示：" + e.message);
      return false;
    }
  }

  async function deleteStyle(index, btn) {
    var c = currentChar();
    if (!c) return;
    var list = (c.styles || []).slice();
    var style = list[index];
    if (!style) return;
    if (!window.confirm("确认删除风格图「" + (style.label || "未命名") + "」？对应的入库资产也会被标记删除。")) return;
    if (btn) btn.disabled = true;
    var assetId = assetIdFromSrc(style.src);
    if (assetId) await softDeleteAsset(assetId);
    list.splice(index, 1);
    c.styles = list;
    await persistStyles(list);
    renderInfo();
    renderResults();
    if (window.wjApplyAll) window.wjApplyAll();
    if (window.wjSyncCharCard) window.wjSyncCharCard(state.charId);
    setStatus("已删除风格图「" + (style.label || "未命名") + "」");
    if (window.toast) window.toast("已删除风格图");
  }

  async function deleteResult(assetId, btn) {
    if (!assetId) return;
    if (!window.confirm("确认删除该生成结果图？对应入库资产会被标记删除。")) return;
    if (btn) btn.disabled = true;
    await softDeleteAsset(assetId);
    state.results = state.results.filter(function (r) { return r.assetId !== assetId; });
    // 同一入库资产若已被设为角色风格图，一并从角色 styles 移除
    var c = currentChar();
    if (c) {
      var next = (c.styles || []).filter(function (s) { return assetIdFromSrc(s.src) !== assetId; });
      if (next.length !== (c.styles || []).length) {
        c.styles = next;
        await persistStyles(next);
        renderInfo();
        if (window.wjApplyAll) window.wjApplyAll();
        if (window.wjSyncCharCard) window.wjSyncCharCard(state.charId);
      }
    }
    renderResults();
    setStatus("已删除生成结果图 " + assetId.slice(-6));
    if (window.toast) window.toast("已删除生成结果图");
  }

  /* ---------- 对外入口 ---------- */
  function open(charId, mode) {
    var c = (P.characters || []).filter(function (x) { return x.id === charId; })[0];
    if (!c) { if (window.toast) window.toast("未找到该角色"); return; }
    state.charId = charId;
    state.mode = mode === "extend" ? "extend" : "edit";
    state.tab = state.mode === "extend" ? "text2img" : (state.tab || "text2img");
    state.results = [];
    state.polling = false;
    state.refFile = null;
    var m = ensureDrawer();
    $("#wj-ce-title", m).textContent = state.mode === "extend" ? "《" + c.name + "》· 形象扩展" : "《" + c.name + "》· 人物编辑";
    $("#wj-ce-sub", m).textContent = (state.mode === "extend" ? "基于当前角色描述 · " : "") + c.role + " · " + c.age + " · " + c.gender;
    $$("#wj-ce-tabs button", m).forEach(function (b) { b.classList.toggle("active", b.dataset.tab === state.tab); });
    renderInfo();
    renderForm();
    renderResults();
    setStatus(state.mode === "extend"
      ? "扩展模式 · 基于上方角色描述生成，结果自动加入该角色风格图"
      : "准备就绪 · 生成结果自动登记到资产库");
    var prog = $("#wj-ce-progress"); if (prog) prog.innerHTML = "";
    m.classList.add("open");
    document.body.style.overflow = "hidden";
  }
  function extend(charId) { open(charId, "extend"); }
  function close() {
    var m = $("#wj-char-editor");
    if (m) m.classList.remove("open");
    document.body.style.overflow = "";
  }

  window.CharEditorGen = { open: open, close: close, extend: extend };
  window.openCharEditor = open;
})();
