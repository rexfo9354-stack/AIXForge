/* 《外婆，今天我结婚了》项目接入层 —— 把项目数据渲染进各原型页面
 * 依赖 project-data.js 提供的 window.WJ（单一数据源）
 */
(function () {
  if (!window.WJ || !window.WJ.project) return;
  var P = window.WJ.project;
  var $ = function (s) { return document.querySelector(s); };
  var esc = function (s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  };
  var AVATAR = { c1: "👰🏻", c2: "🤵🏻", c3: "🎤", c6: "👵🏻" };
  var PORTRAIT = { c1: "p1", c2: "p2", c3: "p3", c6: "p4" };
  var KEYWORDS = {
    c1: ["温柔", "克制", "思念"],
    c2: ["体贴", "沉稳", "真诚"],
    c3: ["职业", "亲和", "洪亮"],
    c6: ["慈爱", "念旧", "温暖"],
  };
  var CHAR_STYLE_INDEX = {};
  var STYLE_INDEX_KEY = "wj_char_style_index";
  try {
    var savedIdx = window.localStorage && localStorage.getItem(STYLE_INDEX_KEY);
    if (savedIdx) CHAR_STYLE_INDEX = JSON.parse(savedIdx) || {};
  } catch (e) { /* 隐私模式忽略 */ }
  var pendingStyleCharId = null;

  function saveCharStyleIndex(cid, idx) {
    CHAR_STYLE_INDEX[cid] = idx;
    try {
      if (window.localStorage) localStorage.setItem(STYLE_INDEX_KEY, JSON.stringify(CHAR_STYLE_INDEX));
    } catch (e) { /* ignore */ }
  }
  function hasCharStyleIndex(cid) {
    return Object.prototype.hasOwnProperty.call(CHAR_STYLE_INDEX, cid);
  }
  /* 未显式选择过主图时，把最近「设为形象」的 AI 生成图作为该角色当前形象 */
  function defaultCharStyleIndex(c) {
    var list = charStyles(c);
    for (var i = list.length - 1; i >= 0; i -= 1) {
      var st = list[i] || {};
      if (/^\s*AI 生成/.test(st.label || "") ||
          /\/api\/v1\/assets\/[^/]+\/preview/.test(st.src || "")) return i;
    }
    return 0;
  }
  function charStyleIndex(c) {
    var list = charStyles(c);
    var idx = hasCharStyleIndex(c.id) ? Number(CHAR_STYLE_INDEX[c.id]) : defaultCharStyleIndex(c);
    if (!isFinite(idx) || idx < 0 || idx >= list.length) idx = 0;
    return idx;
  }

  function charStyles(c) {
    if (Array.isArray(c.styles) && c.styles.length) return c.styles;
    return c.image ? [{ label: "默认造型", src: c.image }] : [];
  }
  function currentCharStyle(c) {
    var list = charStyles(c);
    return list[charStyleIndex(c)] || null;
  }

  /* 场景 / 道具的风格图（与角色共用缩略图呈现） */
  var ASSET_STYLE_INDEX = {};
  var pendingAssetUpload = null;
  function assetStyles(it) {
    if (Array.isArray(it.styles) && it.styles.length) return it.styles;
    return it.image ? [{ label: "默认参考图", src: it.image }] : [];
  }
  function currentAssetStyle(it) {
    var list = assetStyles(it);
    var idx = Number(ASSET_STYLE_INDEX[it.id] || 0);
    if (idx < 0 || idx >= list.length) idx = 0;
    return list[idx] || null;
  }
  function assetStyleCard(it, kind, badge, title, sub, meta, emoji) {
    var styles = assetStyles(it);
    var activeIdx = Number(ASSET_STYLE_INDEX[it.id] || 0);
    if (activeIdx < 0 || activeIdx >= styles.length) activeIdx = 0;
    var active = styles[activeIdx] || { src: it.image, label: "默认" };
    var main = active.src
      ? '<div class="portrait char-portrait"><img class="char-main-img" src="' + esc(active.src) +
        '" alt="' + esc(title) + '" data-zoom="1" data-zoom-src="' + esc(active.src) +
        '" data-zoom-label="' + esc(title) + " · " + esc(active.label) +
        '" data-zoom-group="asset:' + kind + ":" + esc(it.id) + '" title="点击查看大图"></div>'
      : '<div class="portrait p' + (kind === "scene" ? 2 : 5) + '">' + emoji + "</div>";
    var strip = '<div class="style-strip">' +
      styles.map(function (st, si) {
        return '<button type="button" class="style-thumb' + (si === activeIdx ? " active" : "") +
          '" data-asset-kind="' + kind + '" data-asset-id="' + esc(it.id) + '" data-style-index="' + si + '" title="' + esc(st.label) + '">' +
          '<img src="' + esc(st.src) + '" alt="' + esc(st.label) + '"><span class="style-thumb-label">' + esc(st.label) + "</span></button>";
      }).join("") +
      '<button type="button" class="style-add" data-add-asset-kind="' + kind + '" data-add-asset-id="' + esc(it.id) + '" title="添加参考图">＋</button>' +
      "</div>";
    return '<article class="asset-style-card" data-kind="' + kind + '" data-id="' + esc(it.id) + '">' +
      main + strip +
      '<div class="card-body"><span class="pill ' + (badge.cls || "gray") + '">' + esc(badge.text) + "</span>" +
      "<h4>" + esc(title) + "</h4><p>" + esc(sub) + "</p><small>" + esc(meta) + "</small></div></article>";
  }
  function bindAssetStyleInteractions(grid, kind, onSelect) {
    if (!grid || grid.dataset.bound) return;
    grid.dataset.bound = "1";
    grid.addEventListener("click", function (e) {
      var add = e.target.closest(".style-add[data-add-asset-kind]");
      if (add) {
        e.stopPropagation();
        pendingAssetUpload = { kind: add.dataset.addAssetKind, id: add.dataset.addAssetId };
        var input = $("#wj-asset-upload");
        if (input) input.click();
        return;
      }
      var thumb = e.target.closest(".style-thumb[data-asset-kind]");
      if (thumb) {
        e.stopPropagation();
        var id = thumb.dataset.assetId;
        var idx = Number(thumb.dataset.styleIndex);
        var list = kind === "scene" ? (P.scenes || []) : (P.props || []);
        var it = list.filter(function (x) { return x.id === id; })[0];
        if (!it) return;
        ASSET_STYLE_INDEX[id] = idx;
        var card = thumb.closest(".asset-style-card");
        var img = card && card.querySelector(".char-main-img");
        var style = assetStyles(it)[idx];
        if (img && style) {
          img.src = style.src;
          img.setAttribute("data-zoom-src", style.src);
          img.setAttribute("data-zoom-label", (it.name || it.title || "参考图") + " · " + (style.label || ""));
        }
        thumb.parentNode.querySelectorAll(".style-thumb").forEach(function (x) { x.classList.toggle("active", x === thumb); });
        grid.querySelectorAll(".asset-style-card").forEach(function (x) { x.classList.toggle("selected", x === card); });
        if (onSelect) onSelect(id);
        return;
      }
      var card = e.target.closest(".asset-style-card[data-id]");
      if (card) {
        grid.querySelectorAll(".asset-style-card").forEach(function (x) { x.classList.remove("selected"); });
        card.classList.add("selected");
        if (onSelect) onSelect(card.dataset.id);
      }
    });
  }
  function bindAssetUpload() {
    var input = $("#wj-asset-upload");
    if (!input || input.dataset.bound) return;
    input.dataset.bound = "1";
    input.addEventListener("change", function () {
      var file = input.files && input.files[0];
      var target = pendingAssetUpload;
      pendingAssetUpload = null;
      if (!file || !target) return;
      var list = target.kind === "scene" ? (P.scenes || []) : (P.props || []);
      var it = list.filter(function (x) { return x.id === target.id; })[0];
      if (!it) return;
      var reader = new FileReader();
      reader.onload = function (ev) {
        var styles = assetStyles(it).slice();
        styles.push({ label: file.name.replace(/\.[^.]+$/, ""), src: String(ev.target.result) });
        it.styles = styles;
        ASSET_STYLE_INDEX[it.id] = styles.length - 1;
        if (target.kind === "scene") renderScenes(); else renderProps();
        if (window.toast) window.toast("已添加参考图：" + file.name);
      };
      reader.readAsDataURL(file);
      input.value = "";
    });
  }

  function pillClass(st) {
    if (/失败|异常/.test(st)) return "red";
    if (/完成|成功|已确认|已归档/.test(st)) return "green";
    if (/中|审核|排队/.test(st)) return "blue";
    return "gray";
  }
  function pill(st) { return '<span class="pill ' + pillClass(st) + '">' + esc(st) + "</span>"; }
  function seg2time(t) { return t; }

  /* ═══════════════ 01 剧本创作 ═══════════════ */
  var THUMB = { p1: ["wedding", "💐"], p2: ["city", "🌆"], p3: ["warm", "🌅"] };

  function renderScriptCards() {
    var grid = $("#wj-scripts");
    if (!grid) return;
    var list = [P].concat(window.WJ.others || []);
    grid.innerHTML = list.map(function (p) {
      var t = THUMB[p.id] || ["purple", "🎬"];
      var shots = (p.stats && p.stats.shots) || 0;
      var done = (p.stats && p.stats.tasksDone) || 0;
      return '<article class="project-card" data-id="' + p.id + '">' +
        '<div class="thumb ' + t[0] + '">' + t[1] + "</div>" +
        '<div class="card-body">' + pill(p.status) +
        "<h4>" + esc(p.name) + "</h4>" +
        "<p>" + esc(p.genre) + " · 1 集 · " + esc(p.duration) + "</p>" +
        '<div class="meta"><span>最近编辑：' + esc(p.updated) + '</span><span class="wj-open-detail" data-id="' + p.id + '">详情 ›</span><span>' + done + "/" + shots + " 镜头</span></div>" +
        "</div></article>";
    }).join("");
    grid.querySelectorAll(".project-card").forEach(function (card) {
      card.addEventListener("click", function () {
        var id = card.dataset.id;
        var name = (card.querySelector("h4") || {}).textContent || "";
        /* 点击任一剧本卡片：选中该剧本（解锁创作菜单）后跳转到短剧创作看板 */
        if (window.WJNav) {
          window.WJNav.enterScript(id, name);
          location.href = "/studio/drama/dashboard";
        } else openScriptModal();
      });
    });
    grid.querySelectorAll(".wj-open-detail").forEach(function (el) {
      el.addEventListener("click", function (e) {
        e.stopPropagation();
        if (el.dataset.id === P.id) openScriptModal();
      });
    });
  }

  function openScriptModal() {
    var m = $("#wj-modal");
    if (!m) return;
    var segs = (P.segments || []).map(function (s) {
      return '<div class="wj-seg"><div class="t">' + esc(s.name) +
        '<span class="wj-tag">' + s.t0 + "–" + s.t1 + "s</span>" +
        '<span class="wj-tag">' + esc(s.scene) + "</span>" +
        pill(s.status) + "</div>" +
        '<div class="m"><b>出场：</b>' + esc(s.chars) + "</div>" +
        '<div class="m"><b>剧情：</b>' + esc(s.plot) + "</div>" +
        '<div class="m"><b>衔接约束：</b>' + esc(s.continuity) + "</div></div>";
    }).join("");

    var rows = (P.shots || []).map(function (s) {
      return "<tr><td><b>" + esc(s.no) + "</b></td>" +
        "<td>" + s.t0 + "–" + s.t1 + "s</td>" +
        "<td>" + esc(s.size) + " · " + esc(s.camera) + "</td>" +
        "<td>" + esc(s.desc) + "</td>" +
        "<td>" + esc(s.dialogue) + "</td>" +
        "<td>" + pill(s.status) + "</td>" +
        '<td><button class="ghost cg-gen-btn" onclick="window.CgGen&&window.CgGen.focusShot(\'' + s.id + "')\">✦ 概念图</button></td></tr>";
    }).join("");

    var cons = (P.constraints || []).map(function (c) { return "<li>" + esc(c) + "</li>"; }).join("");

    m.innerHTML = '<div class="wj-sheet"><div class="wj-sheet-head"><div>' +
      "<h2>" + esc(P.name) + "</h2>" +
      '<div class="sub">' + esc(P.code) + " · " + esc(P.genre) + " · " + esc(P.ratio) + " · " + esc(P.duration) +
      " · " + esc(P.resolution) + " · " + esc(P.fps) + "fps</div>" +
      '<div class="wj-tagrow">' + pill(P.status) + '<span class="wj-tag">' + P.stats.segments + " 片段</span>" +
      '<span class="wj-tag">' + P.stats.shots + " 镜头</span>" +
      '<span class="wj-tag">' + P.stats.chars + " 角色</span>" +
      '<span class="wj-tag">' + P.stats.scenes + " 场景</span></div>" +
      '</div><button class="wj-close" onclick="document.getElementById(\'wj-modal\').classList.remove(\'open\')">关闭 ✕</button></div>' +

      '<div class="wj-sec"><h3>剧本正文</h3><div class="wj-kv">' +
      "<b>故事梗概</b><span>" + esc(P.synopsis) + "</span>" +
      "<b>故事背景</b><span>" + esc(P.background) + "</span>" +
      "<b>情绪曲线</b><span>" + esc(P.emotion) + "</span>" +
      "<b>叙事主线</b><span>" + esc(P.narrative) + "</span></div></div>" +

      '<div class="wj-sec"><h3>片段结构（' + P.stats.segments + " 段 × 8 秒）</h3>" + segs + "</div>" +
      '<div class="wj-sec"><h3>分镜表（' + P.stats.shots + " 个镜头）</h3>" +
      '<table class="wj-tbl"><thead><tr><th>镜头</th><th>时间</th><th>景别 · 运镜</th><th>画面</th><th>对白</th><th>状态</th><th>AI 制作</th></tr></thead><tbody>' +
      rows + "</tbody></table></div>" +
      '<div class="wj-sec"><h3>全片统一约束（' + (P.constraints || []).length + " 条）</h3><ol class=\"wj-ol\">" + cons + "</ol></div>" +
      "</div>";
    m.classList.add("open");
    m.scrollTop = 0;
  }

  /* ═══════════════ 02 角色与场景 ═══════════════ */
  function renderChars() {
    var grid = $("#wj-chars");
    if (!grid) return;
    var prevSel = grid.querySelector(".character.selected");
    var prevSelId = prevSel ? prevSel.dataset.id : null;
    var chars = P.characters || [];
    var sum = $("#wj-char-summary");
    if (sum) {
      sum.innerHTML =
        '<div class="wj-kv">' +
        "<b>全片设定</b><span>" + esc(P.background || "") + "</span>" +
        "<b>情绪基调</b><span>" + esc(P.emotion || "") + "</span>" +
        "<b>叙事锚点</b><span>" + esc(P.narrative || "") + "</span>" +
        "<b>角色一致性铁律</b><span>全片同一张脸/发型/头饰/服装；不换装、不瞬移、不改变空间布局；秀禾服红金刺绣、金色头饰、深蓝西装红领带红胸花全程锁定。</span>" +
        "</div>";
    }
    grid.innerHTML = chars.map(function (c, i) {
      var styles = charStyles(c);
      var activeIdx = charStyleIndex(c);
      var active = styles[activeIdx] || { src: c.image, label: "默认造型" };
      var main = active.src
        ? '<div class="portrait char-portrait"><img class="char-main-img" src="' + esc(active.src) +
          '" alt="' + esc(c.name) + '" data-zoom="1" data-zoom-src="' + esc(active.src) +
          '" data-zoom-label="' + esc(c.name) + " · " + esc(active.label) +
          '" data-zoom-group="char:' + esc(c.id) + '" title="点击查看大图"></div>'
        : '<div class="portrait ' + (PORTRAIT[c.id] || "p1") + '">' + (AVATAR[c.id] || "🙂") + "</div>";
      var strip = '<div class="style-strip">' +
        styles.map(function (st, si) {
          return '<button type="button" class="style-thumb' + (si === activeIdx ? " active" : "") +
            '" data-char-id="' + esc(c.id) + '" data-style-index="' + si + '" title="' + esc(st.label) + '">' +
            '<img src="' + esc(st.src) + '" alt="' + esc(st.label) + '"></button>';
        }).join("") +
        '<button type="button" class="style-add" data-add-style="' + esc(c.id) + '" title="基于当前角色描述扩展形象">＋</button>' +
        "</div>";
      var cover = main + strip;
      return '<article class="character' + (i === 0 ? " selected" : "") + '" data-id="' + c.id + '">' +
        cover +
        '<div class="card-body"><span class="pill ' + (i < 2 ? "blue" : i === 3 ? "purple" : "gray") + '">' +
        esc(c.role.split(" · ")[0]) + "</span>" +
        "<h4>" + esc(c.name) + "</h4>" +
        "<p>" + esc(c.age) + " · " + esc(c.gender) + "</p>" +
        "<small>" + esc((KEYWORDS[c.id] || []).join(" · ")) + "</small></div></article>";
    }).join("") +
      '<article class="add-card" onclick="window.WJChars&&window.WJChars.createBlank()"><b>＋</b><span>添加角色</span><small>创建空白角色模板</small></article>';

    /* 重绘后恢复原先选中的角色卡片，避免数据刷新/设为形象把选中态跳回第一张 */
    if (prevSelId) {
      var keepCard = null;
      grid.querySelectorAll(".character").forEach(function (x) { if (x.dataset.id === prevSelId) keepCard = x; });
      if (keepCard) {
        grid.querySelectorAll(".character").forEach(function (x) { x.classList.remove("selected"); });
        keepCard.classList.add("selected");
      }
    }

    grid.querySelectorAll(".character").forEach(function (el) {
      el.addEventListener("click", function () {
        grid.querySelectorAll(".character").forEach(function (x) { x.classList.remove("selected"); });
        el.classList.add("selected");
        selectChar(el.dataset.id);
      });
    });

    /* 风格图缩略图：点击切换当前角色主图（不触发卡片选中事件） */
    grid.querySelectorAll(".style-thumb").forEach(function (btn) {
      btn.addEventListener("click", function (e) {
        e.stopPropagation();
        var cid = btn.dataset.charId;
        var idx = Number(btn.dataset.styleIndex);
        var c = (P.characters || []).filter(function (x) { return x.id === cid; })[0];
        if (!c) return;
        saveCharStyleIndex(cid, idx);
        var card = btn.closest(".character");
        var img = card && card.querySelector(".char-main-img");
        var style = charStyles(c)[idx];
        if (img && style) {
          img.src = style.src;
          img.setAttribute("data-zoom-src", style.src);
          img.setAttribute("data-zoom-label", c.name + " · " + style.label);
        }
        btn.parentNode.querySelectorAll(".style-thumb").forEach(function (x) { x.classList.toggle("active", x === btn); });
        grid.querySelectorAll(".character").forEach(function (x) { x.classList.toggle("selected", x === card); });
        selectChar(cid);
      });
    });

    /* 添加风格图：调用隐藏 file input，读取为 dataURL 后加入当前角色风格列表 */
    /* 角色卡片上的「＋」：基于当前角色描述，用 AI 扩展该角色的形象 / 风格图 */
    grid.querySelectorAll(".style-add").forEach(function (btn) {
      btn.addEventListener("click", function (e) {
        e.stopPropagation();
        var cid = btn.dataset.addStyle;
        if (window.CharEditorGen && window.CharEditorGen.extend) window.CharEditorGen.extend(cid);
        else if (window.toast) window.toast("扩展面板尚未就绪，请稍后再试");
      });
    });

    var filters = $("#wj-char-filters");
    if (filters) {
      filters.innerHTML = '<button class="filter active">全部角色 <b>' + chars.length + "</b></button>";
      filters.querySelectorAll(".filter").forEach(function (b) {
        b.addEventListener("click", function () {
          filters.querySelectorAll(".filter").forEach(function (x) { x.classList.remove("active"); });
          b.classList.add("active");
        });
      });
    }
    selectChar(chars[0] && chars[0].id);
  }

  /* ═══════════ 新建角色（空模板） / 档案保存 ═══════════ */
  function wjCharRequest(path, options) {
    options = options || {};
    var headers = Object.assign({}, options.headers || {});
    try {
      var token = localStorage.getItem("aiue_auth_token") || "";
      if (token) headers["X-Auth-Token"] = token;
    } catch (e) { /* 隐私模式忽略 */ }
    options.headers = headers;
    return fetch(path, options).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (b) {
        if (!r.ok) throw new Error((b && (b.message || b.detail)) || ("HTTP " + r.status));
        return b && b.data !== undefined ? b.data : b;
      });
    });
  }
  function wjCharPath(cid) {
    var pid = (window.WJ && window.WJ.project && window.WJ.project.id) || "p1";
    return "/api/v1/drama/projects/" + encodeURIComponent(pid) + "/characters/" + encodeURIComponent(cid);
  }
  function blankCharacter() {
    var n = (P.characters || []).length + 1;
    return {
      id: "c" + Date.now().toString(36) + Math.floor(Math.random() * 1000).toString(36),
      name: "新角色 " + n,
      role: "", age: "", gender: "", costume: "",
      face: "", hair: "", accessories: "", body: "", voice: "",
      episodes: "", lora: "", loraW: "", seed: 42,
      appearance: "", background: "", summary: "", note: "",
      promptPos: "", promptNeg: "", refs: [], dialogue: [],
      image: "", styles: [], blank: true
    };
  }
  function wjSelectCharCard(id) {
    var grid = $("#wj-chars");
    if (!grid) return;
    grid.querySelectorAll(".character").forEach(function (el) {
      el.classList.toggle("selected", el.dataset.id === id);
    });
  }
  function createBlankCharacter() {
    var c = blankCharacter();
    if (!Array.isArray(P.characters)) P.characters = [];
    P.characters.push(c);
    renderChars();
    wjSelectCharCard(c.id);
    selectChar(c.id);
    wjCharRequest(wjCharPath(c.id), {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ character: c })
    }).catch(function (e) {
      if (window.toast) window.toast("空模板已创建，但持久化失败：" + e.message);
    });
    if (window.toast) window.toast("已创建空模板角色，请在右侧完善档案");
    return c;
  }
  function blankFormHtml(c) {
    var f = function (v) { return esc(v == null ? "" : v); };
    return '<div class="wj-nc-form">' +
      '<div class="section-head"><div><h3>新建角色 · 空模板</h3><p>尚未写入任何人物设定，请完善档案后保存</p></div></div>' +
      '<div class="wj-note" style="margin:0 0 12px">空白模板：所有字段均为空。保存后即可在卡片上点「＋」基于该角色描述用 AI 扩展形象。</div>' +
      '<label>角色名称</label><input id="wj-nc-name" value="' + f(c.name) + '">' +
      '<div class="wj-nc-grid"><div><label>人物定位</label><input id="wj-nc-role" value="' + f(c.role) + '" placeholder="例：主角 / 新娘"></div>' +
      '<div><label>年龄</label><input id="wj-nc-age" value="' + f(c.age) + '" placeholder="例：26 岁"></div></div>' +
      '<div class="wj-nc-grid"><div><label>性别</label><input id="wj-nc-gender" value="' + f(c.gender) + '" placeholder="例：女"></div>' +
      '<div><label>服装</label><input id="wj-nc-costume" value="' + f(c.costume) + '" placeholder="例：秀禾服红金刺绣"></div></div>' +
      '<label>人物设定</label><textarea id="wj-nc-appearance" rows="3" placeholder="五官、发型、气质等一致性描述">' + f(c.appearance) + "</textarea>" +
      '<label>人物背景</label><textarea id="wj-nc-background" rows="2">' + f(c.background) + "</textarea>" +
      '<label>人物总结</label><textarea id="wj-nc-summary" rows="2">' + f(c.summary) + "</textarea>" +
      '<label>正向提示词（用于 AI 扩展形象）</label><textarea id="wj-nc-promptPos" rows="3" placeholder="生成形象时使用的主要描述">' + f(c.promptPos) + "</textarea>" +
      '<label>负面提示词</label><textarea id="wj-nc-promptNeg" rows="2">' + f(c.promptNeg) + "</textarea>" +
      '<div class="wj-nc-grid"><div><label>LoRA</label><input id="wj-nc-lora" value="' + f(c.lora) + '"></div>' +
      '<div><label>LoRA 权重 / seed</label><input id="wj-nc-loraW" value="' + f(c.loraW) + '"></div></div>' +
      '<div class="wj-nc-actions"><button class="primary" type="button" id="wj-nc-save">保存角色档案</button>' +
      '<button class="secondary" type="button" id="wj-nc-del">删除此模板</button></div>' +
      "</div>";
  }
  function bindBlankForm(c) {
    var save = $("#wj-nc-save");
    if (save) save.addEventListener("click", function () {
      var val = function (id) { var el = $("#" + id); return el ? String(el.value).trim() : ""; };
      c.name = val("wj-nc-name") || c.name;
      c.role = val("wj-nc-role");
      c.age = val("wj-nc-age");
      c.gender = val("wj-nc-gender");
      c.costume = val("wj-nc-costume");
      c.appearance = val("wj-nc-appearance");
      c.background = val("wj-nc-background");
      c.summary = val("wj-nc-summary");
      c.promptPos = val("wj-nc-promptPos");
      c.promptNeg = val("wj-nc-promptNeg");
      c.lora = val("wj-nc-lora");
      c.loraW = val("wj-nc-loraW");
      c.blank = false;
      wjCharRequest(wjCharPath(c.id), {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ character: c })
      }).catch(function (e) {
        if (window.toast) window.toast("档案已更新，但持久化失败：" + e.message);
      });
      renderChars();
      wjSelectCharCard(c.id);
      selectChar(c.id);
      if (window.toast) window.toast("《" + c.name + "》档案已保存");
    });
    var del = $("#wj-nc-del");
    if (del) del.addEventListener("click", function () {
      if (!window.confirm("确认删除空模板角色「" + c.name + "」？")) return;
      P.characters = (P.characters || []).filter(function (x) { return x.id !== c.id; });
      wjCharRequest(wjCharPath(c.id), { method: "DELETE" }).catch(function (e) {
        if (window.toast) window.toast("本地已删除，服务端删除失败：" + e.message);
      });
      renderChars();
      if (window.toast) window.toast("已删除空模板角色");
    });
  }
  window.WJChars = { createBlank: createBlankCharacter };

  function selectChar(id) {
    var box = $("#wj-char-detail");
    var c = (P.characters || []).filter(function (x) { return x.id === id; })[0];
    if (!box || !c) return;
    if (c.blank) {
      box.innerHTML = blankFormHtml(c);
      bindBlankForm(c);
      return;
    }
    box.innerHTML =
      '<div class="section-head"><div><h3>角色信息</h3><p>当前选中：' + esc(c.name) + "</p></div>" +
      '<button class="ghost wj-char-edit-btn" type="button" data-char-id="' + esc(c.id) + '">编辑</button></div>' +
      (function () {
        var st = currentCharStyle(c);
        return st && st.src
          ? '<img src="' + esc(st.src) + '" alt="' + esc(c.name) + '" style="width:100%;height:180px;object-fit:cover;border-radius:10px;margin:12px 0 6px;display:block">' +
            '<div class="wj-style-note">当前风格：<b>' + esc(st.label) + "</b> · 可在角色卡片下方切换</div>"
          : '<div class="portrait large ' + (PORTRAIT[c.id] || "p1") + '">' + (AVATAR[c.id] || "🙂") + "</div>";
      })() +
      "<label>角色名称</label><input value=\"" + esc(c.name) + '" readonly>' +
      "<label>人物定位</label><input value=\"" + esc(c.role) + '" readonly>' +
      "<label>性格关键词</label><div class=\"chips\">" +
      (KEYWORDS[c.id] || []).map(function (k) { return "<span>" + esc(k) + "</span>"; }).join("") + "</div>" +
      '<label>人物设定</label><textarea readonly style="min-height:96px">' + esc(c.appearance) + "</textarea>" +
      '<label style="margin-top:12px">人物背景</label><textarea readonly style="min-height:72px">' + esc(c.background || "—") + "</textarea>" +
      '<label style="margin-top:12px">人物总结</label><textarea readonly style="min-height:72px">' + esc(c.summary || "—") + "</textarea>" +
      (c.dialogue && c.dialogue.length
        ? '<label style="margin-top:12px">代表对白</label>' + c.dialogue.map(function (d) {
            return '<div class="wj-mono" style="margin-bottom:6px">「' + esc(d) + "」</div>";
          }).join("")
        : "") +
      '<div style="margin-top:14px" class="wj-kv">' +
      "<b>年龄 / 性别</b><span>" + esc(c.age) + " · " + esc(c.gender) + "</span>" +
      "<b>面部</b><span>" + esc(c.face) + "</span>" +
      "<b>发型 / 头饰</b><span>" + esc(c.hair) + "</span>" +
      "<b>服装</b><span>" + esc(c.costume) + "</span>" +
      "<b>饰品</b><span>" + esc(c.accessories) + "</span>" +
      "<b>身形</b><span>" + esc(c.body) + "</span>" +
      "<b>声音</b><span>" + esc(c.voice) + "</span>" +
      "<b>出现片段</b><span>" + esc(c.episodes) + "</span>" +
      "<b>LoRA</b><span>" + esc(c.lora) + "（权重 " + esc(c.loraW) + " · seed " + esc(c.seed) + "）</span>" +
      "</div>" +
      (c.note ? '<div class="wj-note" style="margin-top:10px">连续性约束：' + esc(c.note) + "</div>" : "") +
      '<label style="margin-top:14px">参考素材</label><div class="wj-tagrow">' +
      (c.refs || []).map(function (r) { return '<span class="wj-tag">' + esc(r) + "</span>"; }).join("") + "</div>" +
      '<label style="margin-top:14px">正向提示词</label><div class="wj-mono">' + esc(c.promptPos) + "</div>" +
      '<label style="margin-top:10px">负面提示词</label><div class="wj-mono">' + esc(c.promptNeg) + "</div>" +
      '<button class="primary full wj-char-edit-btn" type="button" data-char-id="' + esc(c.id) + '">✦ 编辑并用 AI 生成形象</button>';
  }

  /* 人物编辑按钮：展开人物编辑抽屉（含 ComfyUI 文生图 / 图生图） */
  document.addEventListener("click", function (e) {
    var btn = e.target.closest && e.target.closest(".wj-char-edit-btn");
    if (!btn || !window.CharEditorGen) return;
    window.CharEditorGen.open(btn.dataset.charId);
  });

  function renderScenes() {
    var grid = $("#wj-scenes");
    if (!grid) return;
    var scenes = P.scenes || [];
    grid.innerHTML = scenes.map(function (s, i) {
      return assetStyleCard(s, "scene",
        { text: "场景", cls: "blue" },
        s.name, s.type, s.sub + " · " + (s.segments || ""), i === 0 ? "🏛️" : "💐");
    }).join("") +
      '<div class="scene-tile add-card" onclick="toast(\'新建场景面板已打开\')"><b>＋</b><span>新增场景</span></div>';
    var first = grid.querySelector(".asset-style-card");
    if (first) first.classList.add("selected");
    bindAssetStyleInteractions(grid, "scene", selectScene);
    selectScene(scenes[0] && scenes[0].id);
  }

  function selectScene(id) {
    var box = $("#wj-scene-detail");
    var s = (P.scenes || []).filter(function (x) { return x.id === id; })[0];
    if (!box || !s) return;
    box.innerHTML = '<div class="wj-row-between"><div><h3 style="margin:0 0 4px">' + esc(s.name) +
      '</h3><p class="muted" style="margin:0;font-size:12px">' + esc(s.sub) + " · " + esc(s.type) + "</p></div>" +
      pill(s.locked ? "已锁定" : "未锁定") + "</div>" +
      (function () {
        var st = currentAssetStyle(s);
        return st && st.src
          ? '<img src="' + esc(st.src) + '" alt="' + esc(s.name) + '" style="width:100%;height:170px;object-fit:cover;border-radius:10px;margin:12px 0;display:block">' +
            '<div class="wj-style-note">当前参考图：<b>' + esc(st.label) + "</b></div>"
          : "";
      })() +
      '<div class="wj-kv" style="margin-top:14px">' +
      "<b>空间描述</b><span>" + esc(s.desc) + "</span>" +
      "<b>时间 / 天气</b><span>" + esc(s.timeWeather) + "</span>" +
      "<b>色彩光线</b><span>" + esc(s.colorLight) + "</span>" +
      "<b>布局</b><span>" + esc(s.layout) + "</span>" +
      "<b>机位方向</b><span>" + esc(s.cameraDir) + "</span>" +
      "<b>固定道具</b><span>" + esc(s.props) + "</span>" +
      "<b>出现片段</b><span>" + esc(s.segments) + "</span></div>" +
      (s.background ? '<label style="margin-top:12px">场景背景</label><textarea readonly style="min-height:72px">' + esc(s.background) + "</textarea>" : "") +
      (s.summary ? '<label style="margin-top:12px">场景总结</label><textarea readonly style="min-height:72px">' + esc(s.summary) + "</textarea>" : "") +
      '<div class="wj-tagrow">' + (s.refs || []).map(function (r) { return '<span class="wj-tag">' + esc(r) + "</span>"; }).join("") + "</div>" +
      '<label style="margin-top:14px">场景提示词</label><div class="wj-mono">' + esc(s.promptPos) + "</div>" +
      '<label style="margin-top:10px">负面提示词</label><div class="wj-mono">' + esc(s.promptNeg) + "</div>";
  }

  function propIcon(p) {
    var n = p.name || "";
    if (/手机/.test(n)) return "📱";
    if (/玫瑰|花/.test(n)) return "🌹";
    if (/椅/.test(n)) return "🪑";
    if (/酒杯|杯/.test(n)) return "🍷";
    if (/筷/.test(n)) return "🥢";
    if (/麦/.test(n)) return "🎤";
    return "📦";
  }

  function renderProps() {
    var grid = $("#wj-props");
    if (!grid) return;
    var props = P.props || [];
    grid.innerHTML = props.map(function (p) {
      return assetStyleCard(p, "prop",
        { text: "道具", cls: "purple" },
        p.name, p.sub + " · " + p.scene, p.owner + " · " + p.shots, propIcon(p));
    }).join("") +
      '<div class="upload-card" onclick="toast(\'新建道具面板已打开\')"><b>＋</b><span>添加道具</span><small>建立道具档案</small></div>';
    var first = grid.querySelector(".asset-style-card");
    if (first) first.classList.add("selected");
    bindAssetStyleInteractions(grid, "prop", selectProp);
    selectProp(props[0] && props[0].id);
  }

  function selectProp(id) {
    var box = $("#wj-prop-detail");
    var p = (P.props || []).filter(function (x) { return x.id === id; })[0];
    if (!box || !p) return;
    var st = currentAssetStyle(p);
    box.innerHTML = '<div class="wj-row-between"><div><h3 style="margin:0 0 4px">' + esc(p.name) +
      '</h3><p class="muted" style="margin:0;font-size:12px">' + esc(p.sub) + " · 出现于 " + esc(p.shots) + "</p></div></div>" +
      (st && st.src
        ? '<img src="' + esc(st.src) + '" alt="' + esc(p.name) + '" style="width:100%;height:170px;object-fit:cover;border-radius:10px;margin:12px 0;display:block">' +
          '<div class="wj-style-note">当前参考图：<b>' + esc(st.label) + "</b></div>"
        : "") +
      '<div class="wj-kv" style="margin-top:14px">' +
      "<b>所属场景</b><span>" + esc(p.scene) + "</span>" +
      "<b>固定位置</b><span>" + esc(p.position) + "</span>" +
      "<b>使用角色</b><span>" + esc(p.owner) + "</span>" +
      "<b>出现镜头</b><span>" + esc(p.shots) + "</span>" +
      "<b>状态变化</b><span>" + esc(p.change) + "</span></div>" +
      '<div class="wj-note" style="margin-top:12px">连续性要求：' + esc(p.continuity) + "</div>";
  }

  if ($("#wj-chars")) { bindAssetUpload(); renderChars(); renderScenes(); renderProps(); }

  window.wjTab = function (btn) {
    var tabs = btn.parentElement;
    tabs.querySelectorAll("button").forEach(function (b) { b.classList.remove("active"); });
    btn.classList.add("active");
    var key = btn.dataset.pane;
    document.querySelectorAll("#wj-panes .pane").forEach(function (p) {
      p.hidden = p.dataset.pane !== key;
    });
    try { history.replaceState(null, "", "#" + key); } catch (e) {}
  };

  (function initHashTab() {
    var key = (location.hash || "").replace("#", "");
    if (!key) return;
    var btn = document.querySelector('#wj-tabs button[data-pane="' + key + '"]');
    if (btn) window.wjTab(btn);
  })();

  /* ═══════════════ 03 图片生成 ═══════════════ */
  function shotLabel(s) { return "镜头 " + s.no + " · " + s.size + " · " + s.segName; }

  function renderImagePage() {
    var sel = $("#wj-img-shot");
    if (!sel) return;
    var shots = (P.shots || []).map(function (s) {
      var seg = (P.segments || []).filter(function (g) { return g.id === s.seg; })[0];
      s.segName = seg ? seg.name : "";
      return s;
    });
    sel.innerHTML = '<option value="">从分镜导入（' + shots.length + ' 个镜头）</option>' +
      shots.map(function (s, i) { return '<option value="' + i + '">' + esc(shotLabel(s)) + "</option>"; }).join("");
    var ta = $("#wj-img-prompt");
    var hint = $("#wj-img-hint");
    var refs = $("#wj-img-refs");
    function apply(i) {
      var s = shots[i];
      if (!s) return;
      ta.value = s.promptPos;
      if (hint) hint.textContent = "负面：" + s.promptNeg;
      if (refs) refs.textContent = "参考图：" + s.refs;
    }
    sel.addEventListener("change", function () {
      apply(sel.value === "" ? 0 : parseInt(sel.value, 10));
      if (window.toast) toast(sel.value === "" ? "已载入镜头 1-1 提示词" : "已载入 " + shots[sel.value].no + " 提示词");
    });
    apply(0);

    var hist = $("#wj-img-history");
    if (hist) {
      hist.innerHTML = shots.map(function (s) {
        return '<div class="history-card"><div class="thumb wedding">▧</div><b>镜头 ' + esc(s.no) + " · " + esc(s.size) +
          "</b><small>" + esc(s.t0) + "–" + esc(s.t1) + "s · " + esc(s.status) + "</small></div>";
      }).join("");
    }
  }

  /* ═══════════════ 04 视频生成 ═══════════════ */
  function renderVideoPage() {
    var sel = $("#wj-vid-shot");
    if (!sel) return;
    var shots = (P.shots || []).map(function (s) {
      var seg = (P.segments || []).filter(function (g) { return g.id === s.seg; })[0];
      s.segName = seg ? seg.name : "";
      return s;
    });
    sel.innerHTML = '<option value="">选择分镜镜头（' + shots.length + ' 个）</option>' +
      shots.map(function (s, i) { return '<option value="' + i + '">镜头 ' + esc(s.no) + " · " + esc(s.size) + " · " + esc(s.action) + "</option>"; }).join("");
    var ta = $("#wj-vid-prompt");
    var dur = $("#wj-vid-dur");
    var cam = $("#wj-vid-cam");
    var frame = $("#wj-vid-frame");
    var meta = $("#wj-vid-meta");
    function apply(i) {
      var s = shots[i];
      if (!s) return;
      ta.value = s.promptPos;
      if (dur) dur.value = s.t1 - s.t0;
      if (cam) cam.value = /推/.test(s.camera) ? "缓慢推进" : /平移|摇/.test(s.camera) ? "横向平移" : "固定镜头";
      if (frame) frame.textContent = s.first;
      if (meta) meta.textContent = "镜头 " + s.no + " · " + s.size + " · " + (s.t1 - s.t0) + " 秒 · " + s.status;
    }
    sel.addEventListener("change", function () {
      apply(sel.value === "" ? 0 : parseInt(sel.value, 10));
      if (window.toast) toast("已载入镜头提示词与参数");
    });
    apply(0);
    var ratio = $("#wj-vid-ratio");
    if (ratio) ratio.value = P.ratio;

    var hist = $("#wj-vid-history");
    if (hist) {
      hist.innerHTML = (P.tasks || []).map(function (t) {
        return '<div class="history-card"><div class="thumb ' + (/失败/.test(t.status) ? "city" : /生成中|排队/.test(t.status) ? "warm" : "wedding") +
          '">' + (/失败/.test(t.status) ? "!" : /生成中|排队/.test(t.status) ? "◷" : "▶") + "</div><b>" + esc(t.shot) +
          "</b><small>" + esc(t.ver) + " · " + esc(t.status) + "</small></div>";
      }).join("");
    }
  }

  /* ═══════════════ 05 音频生成 ═══════════════ */
  function renderAudioPage() {
    var tb = $("#wj-audio-body");
    if (!tb) return;
    var lines = [
      ["妮妮", "女声，语速轻柔，情感克制"],
      ["小壮", "男声，低沉温和"],
      ["司仪", "男声，洪亮、字正腔圆"],
      ["外婆", "女声，苍老温和，带笑意"],
    ];
    var grid = $("#wj-voices");
    if (grid) {
      grid.innerHTML = lines.map(function (l, i) {
        return '<button class="voice' + (i === 0 ? " active" : "") + '"><span>' +
          (i === 0 ? "👰🏻" : i === 1 ? "🤵🏻" : i === 2 ? "🎤" : "👵🏻") + "</span><b>" + l[0] + " 声音</b><small>" + l[1] + "</small></button>";
      }).join("");
      grid.querySelectorAll(".voice").forEach(function (b) {
        b.addEventListener("click", function () {
          grid.querySelectorAll(".voice").forEach(function (x) { x.classList.remove("active"); });
          b.classList.add("active");
        });
      });
    }
    tb.innerHTML = (P.audio || []).map(function (a) {
      return '<div class="table-row"><div><b>' + esc(a.name) + "</b><small class=\"muted\" style=\"display:block;font-size:11px\">" + esc(a.path) + "</small></div>" +
        "<span>" + esc(a.kind) + "</span><span>" + esc(a.dur) + " · " + esc(a.vol) + "</span>" +
        "<span>" + esc(a.t) + "</span>" + pill(a.status) + "</div>";
    }).join("");

    var arc = $("#wj-bgm-arc");
    if (arc) {
      var d = P.audioDesign || {};
      arc.innerHTML = '<div class="section-head"><div><h3>背景音乐情绪曲线</h3><p>同一首 24 秒连续 BGM，不按段重起</p></div></div>' +
        '<div class="panel table-panel">' + (d.bgmArc || []).map(function (row) {
          return '<div class="table-row"><b style="font-family:ui-monospace,monospace">' + esc(row[0]) + "</b><span>" +
            esc(row[1]) + '</span><span style="grid-column:span 2">' + esc(row[2]) + "</span></div>";
        }).join("") + "</div>" +
        '<div class="panel" style="margin-top:12px;padding:14px 16px"><div class="wj-kv">' +
        (d.rules || []).map(function (r) { return "<b>规则</b><span>" + esc(r) + "</span>"; }).join("") + "</div></div>";
    }
  }

  /* ═══════════════ 06 成片管理 ═══════════════ */
  function renderFilmPage() {
    var grid = $("#wj-films");
    if (grid) {
      var films = (P.films || []).slice().reverse();
      grid.innerHTML = films.map(function (f, i) {
        return '<article class="work-card"><div class="work-cover wedding"><div class="play">▶</div>' +
          pill(f.review) + "<small>00:00:24</small></div>" +
          '<div class="card-body"><h4>' + esc(f.name) + "</h4>" +
          "<p>第 1 集 · 24 秒 · " + esc(f.spec.split(" · ")[0]) + "</p>" +
          '<div class="meta"><span>' + esc(P.updated) + "</span><span>" + esc(f.ver) + " · " + esc(f.size) + "</span></div>" +
          '<div class="actions"><button class="secondary">预览</button>' +
          '<button class="primary" onclick="toast(\'准备导出 ' + esc(f.ver) + '\')">导出</button></div></div></article>';
      }).join("");
    }
    var f2 = $("#wj-film-filters");
    if (f2) {
      f2.innerHTML = '<button class="filter active">全部作品 <b>' + (P.films || []).length + "</b></button>" +
        '<button class="filter">制作中 0</button><button class="filter">已完成 ' + (P.films || []).length + "</button>";
    }
    var ck = $("#wj-checklist");
    if (ck) {
      ck.innerHTML = (P.checklist || []).map(function (row) {
        return '<div class="check-card"><span class="' + (row[1] ? "check" : "pending") + '">' + (row[1] ? "✓" : "!") +
          "</span><b>" + esc(row[0]) + "</b><small>" + (row[1] ? "已确认" : "待确认") + "</small></div>";
      }).join("");
    }
  }

  /* ═══════════════ 07 素材资产库 ═══════════════ */
  function renderAssetPage() {
    var grid = $("#wj-assets");
    if (!grid) return;
    var items = [];
    (P.characters || []).forEach(function (c) {
      items.push({ v: AVATAR[c.id], name: c.name + " 角色参考.png", t: "图片 · 2.4 MB", tags: ["人物", c.role.split(" · ")[0]] });
    });
    (P.scenes || []).forEach(function (s) {
      items.push({ v: "🏛️", name: s.name + " 全景.png", t: "图片 · 4.8 MB", tags: ["场景", s.type.split(" · ")[1] || "内景"] });
    });
    (P.props || []).forEach(function (p) {
      items.push({ v: "📱", name: p.image, t: "图片 · 1.2 MB", tags: ["道具", p.sub] });
    });
    (P.shots || []).slice(0, 4).forEach(function (s) {
      items.push({ v: "▶", name: "镜头 " + s.no + ".mp4", t: "视频 · 8.4 MB", tags: ["镜头", s.size] });
    });
    (P.audio || []).forEach(function (a) {
      items.push({ v: "♫", name: a.path.split("/").pop(), t: "音频 · " + a.dur, tags: [a.kind, a.status] });
    });
    grid.innerHTML = items.map(function (it) {
      return '<div class="asset-card"><div class="asset-visual purple">' + it.v + "</div><b>" + esc(it.name) +
        "</b><small>" + esc(it.t) + '</small><div class="asset-tags">' +
        it.tags.map(function (t) { return "<span>" + esc(t) + "</span>"; }).join("") + "</div></div>";
    }).join("") +
      '<div class="upload-card" onclick="toast(\'上传素材入口已打开\')"><b>＋</b><span>上传新素材</span><small>支持图片、视频、音频</small></div>';

    var stats = $("#wj-asset-stats");
    if (stats) {
      var img = items.filter(function (i) { return /图片/.test(i.t); }).length;
      var vid = items.filter(function (i) { return /视频/.test(i.t); }).length;
      var aud = items.filter(function (i) { return /音频/.test(i.t); }).length;
      stats.innerHTML = ["素材总量|" + items.length + "|个文件", "图片素材|" + img + "|张图片",
        "视频素材|" + vid + "|个视频", "音频素材|" + aud + "|个音频"].map(function (s) {
          var a = s.split("|");
          return '<div class="stat"><small>' + a[0] + "</small><b>" + a[1] + "</b><span>" + a[2] + "</span></div>";
        }).join("");
    }
  }

  /* ═══════════════ 08 任务中心 ═══════════════ */
  function renderTaskPage() {
    var tb = $("#wj-tasks");
    if (!tb) return;
    var tasks = P.tasks || [];
    var done = tasks.filter(function (t) { return /成功|已确认/.test(t.status); }).length;
    var running = tasks.filter(function (t) { return /中|排队|审核/.test(t.status) && !/失败/.test(t.status); }).length;
    var failed = tasks.filter(function (t) { return /失败/.test(t.status); }).length;
    tb.innerHTML = tasks.map(function (t) {
      var pct = /成功|已确认/.test(t.status) ? 100 : /失败/.test(t.status) ? 42 : /排队/.test(t.status) ? 0 : 68;
      var cls = /失败/.test(t.status) ? "error" : "";
      return '<div class="table-row task-row"><div><b>' + esc(t.shot) + "</b><small>任务 ID：" + esc(t.id) + " · " + esc(t.wf) + "</small></div>" +
        "<span>视频生成</span><span>" + esc(t.t) + "</span>" +
        "<div>" + pill(t.status) + '<div class="progress ' + cls + '"><i style="width:' + pct + '%"></i></div><small>' +
        (pct === 0 ? "排队中" : pct + "%") + "</small></div>" +
        '<button class="ghost" onclick="toast(\'' + (pct === 42 ? "已加入重试队列" : "任务详情已打开") + '\')">' +
        (pct === 42 ? "重试" : "查看") + "</button></div>";
    }).join("");

    var stats = $("#wj-task-stats");
    if (stats) {
      stats.innerHTML = [["全部任务", tasks.length, "本项目累计", ""], ["进行中", running, "正在处理", "blue-text"],
        ["已完成", done, "成功任务", "green-text"], ["失败任务", failed, "需要检查", "red-text"]].map(function (a) {
        return '<div class="stat"><small>' + a[0] + '</small><b class="' + a[3] + '">' + a[1] + "</b><span>" + a[2] + "</span></div>";
      }).join("");
    }
    var q = $("#wj-queue");
    if (q) {
      q.innerHTML = '<div class="queue-line"><span>图片生成</span><b>空闲</b></div>' +
        '<div class="queue-line"><span>视频生成</span><b>' + running + " 个运行中</b></div>" +
        '<div class="queue-line"><span>音频生成</span><b>空闲</b></div>';
    }
  }

  function wjApplyAll() {
    renderScriptCards();
    renderImagePage();
    renderVideoPage();
    renderAudioPage();
    renderFilmPage();
    renderAssetPage();
    renderTaskPage();
  }

  /* 人物编辑联动：重绘角色卡片，并让指定图片成为该角色当前显示的主图 */
  function wjSyncCharCard(charId, activateSrc) {
    if (charId && activateSrc) {
      var c = (P.characters || []).filter(function (x) { return x.id === charId; })[0];
      if (c) {
        var list = charStyles(c);
        var idx = -1;
        for (var i = 0; i < list.length; i += 1) {
          if (list[i].src === activateSrc) { idx = i; break; }
        }
        if (idx < 0) idx = list.length - 1; // 兜底：指向最新加入的那张
        saveCharStyleIndex(charId, idx);
      }
    }
    renderChars();
    if (charId) {
      var grid = $("#wj-chars");
      if (grid) grid.querySelectorAll(".character").forEach(function (el) {
        el.classList.toggle("selected", el.dataset.id === charId);
      });
    }
  }
  window.wjSyncCharCard = wjSyncCharCard;

  window.wjApplyAll = wjApplyAll;

  /* 后端数据到达后，角色 / 场景 / 道具卡片也要用最新数据重绘，
     否则卡片会停留在页面加载时的内联快照（抽屉里已 4 张、卡片仍 3 张）。 */
  function wjRenderCards() {
    if ($("#wj-chars")) { renderChars(); renderScenes(); renderProps(); }
  }
  document.addEventListener("wj:data", wjRenderCards);
  if (window.WJ_READY && window.WJ_READY.then) window.WJ_READY.then(wjRenderCards);

  wjApplyAll();
  // 后端数据到达后重渲染（project-data.js 就地覆盖 window.WJ 并广播）
  document.addEventListener("wj:data", wjApplyAll);
  if (window.WJ_READY && window.WJ_READY.then) window.WJ_READY.then(wjApplyAll);

  window.wjOpenScript = openScriptModal;
})();
