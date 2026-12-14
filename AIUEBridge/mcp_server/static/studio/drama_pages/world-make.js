/* 永栖设定行对应的制作档案。只按 specId 对接，不使用其他短剧里的同名角色。 */
(function () {
  "use strict";
  var STORE = "wj_yongqi_spec_records";
  var FIELDS = ["name", "age", "gender", "costume", "hair", "face", "voice", "appearance", "promptPos", "promptNeg"];
  var CATALOG = {
    s1: { kind: "character", code: "Subject1", name: "林栖", role: "永栖 AI 治愈师", age: "24岁", gender: "中国女性", body: "清瘦匀称，肩颈线条自然，体态舒展", hair: "黑色中长发至长发，松松挽起，耳侧和额前保留自然碎发", face: "偏鹅蛋脸，轮廓柔和，下颌线自然。眉形自然，眼睛清澈，内双或自然窄双眼皮，鼻梁秀气，唇形柔和。自然白皙，保留真实皮肤纹理", costume: "素色米白针织衫，简约、柔软、自然。无醒目首饰", voice: "年轻中国女性声音，音色柔和清晰。语速偏慢，句间有自然停顿。普通话自然，不使用播音腔。情绪稳定，不刻意煽情。", appearance: "24岁中国女性林栖，清瘦匀称，柔和的鹅蛋脸，黑色长发松松挽起，素色米白针织衫。气质温柔、安静、理性、克制。", promptPos: "24岁中国女性林栖，清瘦匀称，柔和的鹅蛋脸，自然眉形，清澈温和的眼睛，秀气鼻梁，柔和唇形，自然白皙肤色，黑色长发松松挽起，额前和耳侧有自然碎发，身穿简约素色米白针织衫，无醒目首饰。气质温柔、安静、理性、克制，具有自然的亲和力和倾听感。\n\n真人写实摄影，电影级人物质感，自然皮肤纹理，柔和自然光，低饱和度暖色调，真实人像比例，细腻面部细节，适度浅景深，真实摄影镜头效果。\n\n保持人物面部身份、五官比例、发型、年龄感及服装设定稳定。", promptNeg: "动漫，插画，明显AI塑料质感，过度磨皮，精致网红脸，商业模特形象，夸张面部表情，播音腔，醒目首饰，改变脸型、五官比例、发型、年龄感或米白针织衫。" },
    s2: { kind: "character", code: "Subject2", name: "阿念", role: "本集情感主角", age: "22 岁", gender: "中国女性", voice: "年轻女性声音。前期略带鼻音，说话有迟疑，压抑但不持续哭泣。", appearance: "22 岁中国女性。本集以语音为主，不强制正脸。" },
    s3: { kind: "character", code: "Subject3", name: "外婆", role: "历史照片与声音纪念", age: "约 65–75 岁", gender: "中国女性", costume: "朴素家常服装", face: "慈祥，有自然皱纹，不做过度美颜", voice: "年长中国女性声音，略带沙哑，温暖宽厚，语速缓慢。", appearance: "约 65–75 岁中国家庭长辈。只出现在历史照片和声音纪念里，不生成数字人。" },
    "scene-a": { kind: "scene", code: "SCENE_A_STUDIO", name: "永栖 AI 治愈工作室", line: "深夜主场景。独立、安静、温暖的小型工作室。" },
    "scene-b": { kind: "scene", code: "SCENE_B_SCREEN", name: "电脑屏幕", line: "展示模糊照片、修复对比、上传状态、修复进度和声音纪念播放界面。" },
    "scene-c": { kind: "scene", code: "SCENE_C_PHOTO", name: "祖孙照片", line: "第一集最重要的视觉资产。修复必须守住原构图。" },
    prop01: { kind: "prop", code: "PROP01", name: "笔记本电脑", line: "展示照片与修复界面" },
    prop02: { kind: "prop", code: "PROP02", name: "暖黄色台灯", line: "工作室主光" },
    prop03: { kind: "prop", code: "PROP03", name: "透明玻璃水杯", line: "林栖递水" },
    prop04: { kind: "prop", code: "PROP04", name: "晒干的满天星", line: "场景装饰" },
    prop05: { kind: "prop", code: "PROP05", name: "原始祖孙合照", line: "照片修复前" },
    prop06: { kind: "prop", code: "PROP06", name: "修复后祖孙合照", line: "照片修复后" },
    prop07: { kind: "prop", code: "PROP07", name: "无线鼠标", line: "操作电脑" },
    prop08: { kind: "prop", code: "PROP08", name: "便签纸", line: "桌面装饰" },
    prop09: { kind: "prop", code: "PROP09", name: "阿念旧手机", line: "第二集剧情伏笔" }
  };
  var BOARDS = {
    cast: ["s1", "s2", "s3"],
    scenes: ["scene-a", "scene-b", "scene-c"],
    props: ["prop01", "prop02", "prop03", "prop04", "prop05", "prop06", "prop07", "prop08", "prop09"]
  };
  var selected = { cast: "s1", scenes: "scene-a", props: "prop01" };

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }
  function project() {
    return (window.WJ && window.WJ.project) || null;
  }
  function people() {
    var p = project();
    if (!p) return [];
    if (!Array.isArray(p.characters)) p.characters = [];
    return p.characters;
  }
  function readStore() {
    try { return JSON.parse(localStorage.getItem(STORE) || "[]"); }
    catch (e) { return []; }
  }
  function writeStore(list) {
    try { localStorage.setItem(STORE, JSON.stringify(list)); } catch (e) {}
  }
  function remember(record) {
    var list = readStore().filter(function (item) { return item.specId !== record.specId; });
    list.push(record);
    writeStore(list);
  }
  function findRecord(specId) {
    return people().filter(function (item) { return item.specId === specId; })[0] || null;
  }
  function hydrate() {
    readStore().forEach(function (record) {
      if (!record || !record.specId || findRecord(record.specId)) return;
      people().push(record);
    });
  }
  function authHeaders(extra) {
    var headers = Object.assign({ "Content-Type": "application/json" }, extra || {});
    try {
      var token = localStorage.getItem("aiue_auth_token") || "";
      if (token) headers["X-Auth-Token"] = token;
    } catch (e) {}
    return headers;
  }
  function toast(text) {
    if (window.toast) window.toast(text);
  }
  function box() {
    var page = document.querySelector("#world-page:not([hidden]) [data-make]");
    if (page) return page;
    var open = document.querySelector("[data-world-panel]:not([hidden]) [data-make]");
    return open || document.querySelector("[data-make]");
  }
  function field(name, label, value, area) {
    var control = area
      ? '<textarea data-field="' + name + '">' + esc(value) + "</textarea>"
      : '<input data-field="' + name + '" value="' + esc(value) + '">';
    return "<label>" + label + "</label>" + control;
  }
  function portrait(record) {
    var styles = record.styles || [];
    var index = Number(record.styleIndex) || 0;
    if (index < 0 || index >= styles.length) index = 0;
    var current = styles[index] || (record.image ? { src: record.image, label: "当前形象" } : null);
    if (!current || !current.src) return "";
    var thumbs = styles.map(function (style, i) {
      return '<button type="button" class="' + (i === index ? "active" : "") + '" data-style-index="' + i + '" title="' + esc(style.label) + '">' +
        '<img src="' + esc(style.src) + '" alt="' + esc(style.label) + '"></button>';
    }).join("");
    return '<img class="make-portrait" src="' + esc(current.src) + '" alt="' + esc(record.name) + '" data-zoom="1" data-zoom-src="' + esc(current.src) + '" data-zoom-label="' + esc(record.name) + '">' +
      (thumbs ? '<div class="spec-thumbs">' + thumbs + "</div>" : "");
  }
  function renderCharacter(meta, record) {
    var node = box();
    if (!node) return;
    node.setAttribute("data-spec", meta && record ? record.specId : (node.getAttribute("data-spec") || ""));
    if (!record) {
      node.setAttribute("data-open", Object.keys(CATALOG).filter(function (key) { return CATALOG[key] === meta; })[0] || "");
      node.innerHTML = "<h3>制作档案</h3><p>当前项目里还没有和 " + esc(meta.code) + "「" + esc(meta.name) +
        "」对应的档案。其他短剧里的角色不会出现在这里。</p>" +
        '<div class="make-actions"><button type="button" class="primary" id="spec-create">用此设定创建档案</button></div>';
      var create = document.getElementById("spec-create");
      if (create) create.addEventListener("click", function () { createCharacter(node.getAttribute("data-open") || ""); });
      return;
    }
    node.setAttribute("data-spec", record.specId);
    node.innerHTML = "<h3>制作档案</h3><p class=\"make-note\">" + esc(meta.code) + " · " + esc(record.role || meta.role || "") + "</p>" +
      portrait(record) +
      field("name", "名字", record.name) +
      field("age", "年龄", record.age) +
      field("gender", "性别", record.gender) +
      field("costume", "服装", record.costume) +
      field("hair", "发型", record.hair) +
      field("face", "面部", record.face) +
      field("voice", "声音", record.voice, true) +
      field("appearance", "外观", record.appearance, true) +
      field("promptPos", "正向提示词", record.promptPos, true) +
      field("promptNeg", "负面提示词", record.promptNeg, true) +
      '<div class="make-actions"><button type="button" class="primary" id="spec-save">保存档案</button>' +
      '<button type="button" id="spec-ai">用 AI 生成形象</button></div>';
    var save = document.getElementById("spec-save");
    var ai = document.getElementById("spec-ai");
    if (save) save.addEventListener("click", function () { saveCharacter(record.specId); });
    if (ai) ai.addEventListener("click", function () {
      if (window.CharEditorGen) window.CharEditorGen.open(record.id);
      else toast("生成面板尚未加载");
    });
    node.querySelectorAll("[data-style-index]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        record.styleIndex = Number(btn.getAttribute("data-style-index"));
        var styles = record.styles || [];
        if (styles[record.styleIndex]) record.image = styles[record.styleIndex].src;
        remember(record);
        renderCharacter(meta, record);
      });
    });
  }
  function renderLocked(meta) {
    var node = box();
    if (!node) return;
    node.removeAttribute("data-spec");
    var label = meta.kind === "scene" ? "场景" : "道具";
    node.innerHTML = "<h3>本条要点</h3><p class=\"make-note\">" + esc(meta.code) + " · " + esc(meta.line || meta.name) + "</p>" +
      "<p>" + label + "「" + esc(meta.name) + "」的设定在左侧页面。档案保存接口还没有接通，当前以这一页为准。</p>";
  }
  function show(specId) {
    var meta = CATALOG[specId];
    var node = box();
    if (!node) return;
    if (!meta) {
      node.innerHTML = "";
      return;
    }
    if (meta.kind !== "character") {
      renderLocked(meta);
      return;
    }
    renderCharacter(meta, findRecord(specId));
  }
  function blank(specId, meta) {
    return {
      id: "yongqi-" + meta.code.toLowerCase(),
      specId: specId,
      name: meta.name,
      role: meta.role || "",
      age: meta.age || "",
      gender: meta.gender || "",
      costume: meta.costume || "",
      hair: meta.hair || "",
      face: meta.face || "",
      body: meta.body || "",
      voice: meta.voice || "",
      appearance: meta.appearance || "",
      promptPos: meta.promptPos || "",
      promptNeg: meta.promptNeg || "",
      image: "",
      styles: [],
      styleIndex: 0,
      refs: [],
      note: "由永栖设定 " + meta.code + " 创建。"
    };
  }
  function createCharacter(specId) {
    var meta = CATALOG[specId];
    if (!meta) return;
    var record = blank(specId, meta);
    if (findRecord(record.specId)) {
      show(record.specId);
      return;
    }
    people().push(record);
    remember(record);
    persist(record, "已按「" + meta.name + "」创建设定档案");
    show(record.specId);
  }
  function saveCharacter(specId) {
    var record = findRecord(specId);
    var node = box();
    if (!record || !node) return;
    FIELDS.forEach(function (name) {
      var input = node.querySelector('[data-field="' + name + '"]');
      if (input) record[name] = input.value;
    });
    remember(record);
    persist(record, "已保存「" + record.name + "」");
  }
  function persist(record, okText) {
    var p = project();
    var pid = (p && p.id) || "p1";
    fetch("/api/v1/drama/projects/" + encodeURIComponent(pid) + "/characters/" + encodeURIComponent(record.id), {
      method: "PUT",
      headers: authHeaders(),
      body: JSON.stringify({ character: record })
    }).then(function (response) {
      if (!response.ok) throw new Error("HTTP " + response.status);
      toast(okText);
    }).catch(function () {
      toast(okText + "。服务器暂未收下，档案留在这台浏览器里");
    });
  }

  var LINQI_PROMPT = "24岁中国女性林栖，清瘦匀称，柔和的鹅蛋脸，自然眉形，清澈温和的眼睛，秀气鼻梁，柔和唇形，自然白皙肤色，黑色长发松松挽起，额前和耳侧有自然碎发，身穿简约素色米白针织衫，无醒目首饰。气质温柔、安静、理性、克制，具有自然的亲和力和倾听感。\n\n真人写实摄影，电影级人物质感，自然皮肤纹理，柔和自然光，低饱和度暖色调，真实人像比例，细腻面部细节，适度浅景深，真实摄影镜头效果。\n\n保持人物面部身份、五官比例、发型、年龄感及服装设定稳定。";
  var LINQI = {
    subject: "Subject1",
    name: "林栖",
    nameEn: "Lin Qi",
    modules: [
      { title: "人物档案", rows: [
        ["年龄", "24岁"],
        ["性别", "中国女性"],
        ["职业", "永栖 AI 治愈师"],
        ["性格", "温柔、安静、理性、克制、具有亲和力。不刻意微笑，不表现出过度悲伤，眼神温和而专注，具有自然的倾听感和情绪承接能力。"],
        ["背景", "永栖 AI 治愈师。整体给人真实、亲近、可信赖的感觉，而不是传统意义上的精致网红或商业模特形象。"]
      ]},
      { title: "外貌设定", rows: [
        ["脸型", "偏鹅蛋脸，轮廓柔和，下颌线自然"],
        ["五官", "眉形自然，眼睛清澈，内双或自然窄双眼皮，鼻梁秀气，唇形柔和"],
        ["肤色", "自然白皙，保留真实皮肤纹理，不使用过度磨皮效果"],
        ["发型", "黑色中长发至长发，松松挽起，耳侧和额前保留自然碎发"],
        ["服装", "素色米白针织衫，简约、柔软、自然"],
        ["配饰", "无醒目首饰"],
        ["身形", "清瘦匀称，肩颈线条自然，体态舒展"]
      ]},
      { title: "视觉规范", rows: [
        ["摄影风格", "真人写实、电影级人物摄影。自然人像摄影，面部比例真实"],
        ["光线", "柔和自然光，面部光影过渡细腻"],
        ["色调", "低饱和度、温暖、干净、柔和"],
        ["画面质感", "高真实度，避免动漫、插画及明显 AI 塑料质感。真实毛孔、自然肤色、轻微皮肤细节。适度浅景深，人物主体清晰"]
      ]},
      { title: "角色参考图", rows: [
        ["正面", "REF_S1_LinQi_Front.png：正面标准参考"],
        ["45度", "REF_S1_LinQi_45Degree.png：45度面部参考"],
        ["侧面", "REF_S1_LinQi_Profile.png：侧面轮廓参考"],
        ["半身", "REF_S1_LinQi_DeskPose.png：坐姿及半身参考。这份设定没有单独的全身参考文件"],
        ["动作", "REF_S1_LinQi_Hands.png：手部细节参考"]
      ]},
      { title: "生成提示词", rows: [
        ["正向提示词", LINQI_PROMPT, "textarea"],
        ["负面提示词", "动漫，插画，明显AI塑料质感，过度磨皮，精致网红脸，商业模特形象，夸张面部表情，播音腔，醒目首饰，改变脸型、五官比例、发型、年龄感或米白针织衫。"],
        ["一致性约束", "固定脸型、五官比例、眼型和鼻唇特征。固定黑色长发及松散挽发造型。固定24岁年龄感。固定清瘦身形。默认保持米白色针织衫。不随场景、光线、角度改变人物基础外貌。允许变化：表情、视线、头部角度、身体姿态、镜头距离及环境光线。"]
      ]},
      { title: "表演设定", rows: [
        ["表情", "不做夸张面部表情。不刻意微笑，不表现出过度悲伤，眼神温和而专注。"],
        ["动作", "倾听时保持专注眼神，不频繁点头。面对用户遗憾时，先倾听，再回应。"],
        ["肢体语言", "肩颈线条自然，体态舒展，具有自然的倾听感和情绪承接能力。"]
      ]},
      { title: "声音设定", rows: [
        ["音色", "年轻中国女性声音，音色柔和清晰"],
        ["语速", "偏慢，句间保留自然停顿"],
        ["语气", "普通话自然，不使用播音腔，音量轻柔"],
        ["情绪", "稳定，不刻意煽情"]
      ]}
    ]
  };
  function linqiJson() {
    var out = { subject: LINQI.subject, name: LINQI.name, nameEn: LINQI.nameEn };
    LINQI.modules.forEach(function (mod) {
      var block = {};
      mod.rows.forEach(function (row) { block[row[0]] = row[1]; });
      out[mod.title] = block;
    });
    return out;
  }
  function linqiText() {
    var lines = [LINQI.subject + "：" + LINQI.name + "（" + LINQI.nameEn + "）", ""];
    LINQI.modules.forEach(function (mod, index) {
      lines.push((index + 1) + ". " + mod.title);
      mod.rows.forEach(function (row) { lines.push(row[0] + "：" + row[1]); });
      lines.push("");
    });
    return lines.join("\n").replace(/\s+$/, "");
  }
  function renderLinqi(panel) {
    var html = '<div class="spec-copybar"><button type="button" data-linqi-copy="text">复制文本</button><button type="button" data-linqi-copy="json">复制 JSON</button></div>';
    LINQI.modules.forEach(function (mod, index) {
      html += '<section class="sheet"><h2>' + (index + 1) + ". " + esc(mod.title) + "</h2>";
      if (mod.title === "角色参考图") html += '<p class="note">文件名是制作标签，不是素材库资产编号。</p>';
      var table = "";
      var prompt = "";
      mod.rows.forEach(function (row) {
        if (row[2] === "textarea") {
          prompt += "<label>" + esc(row[0]) + '</label><textarea class="spec-prompt" readonly>' + esc(row[1]) + "</textarea>";
        } else {
          table += "<tr><th>" + esc(row[0]) + "</th><td>" + esc(row[1]) + "</td></tr>";
        }
      });
      if (prompt) html += prompt;
      if (table) html += '<table class="kv fit"><tbody>' + table + "</tbody></table>";
      html += "</section>";
    });
    panel.innerHTML = html;
  }
  function copyLinqi(kind, button) {
    var text = kind === "json" ? JSON.stringify(linqiJson(), null, 2) : linqiText();
    var done = function () {
      var old = button.textContent;
      button.textContent = "已复制";
      setTimeout(function () { button.textContent = old; }, 1200);
      toast(kind === "json" ? "已复制 JSON" : "已复制文本");
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(function () { fallbackCopy(text, done); });
    } else {
      fallbackCopy(text, done);
    }
  }
  function fallbackCopy(text, done) {
    var area = document.createElement("textarea");
    area.value = text;
    document.body.appendChild(area);
    area.select();
    try { document.execCommand("copy"); done(); } catch (e) { toast("复制失败"); }
    area.remove();
  }
  function linqiSections() {
    return LINQI.modules.map(function (mod) {
      return {
        title: mod.title,
        note: mod.title === "角色参考图" ? "文件名是制作标签，不是素材库资产编号。" : "",
        rows: mod.rows,
        lines: []
      };
    });
  }
  function sectionsFromPanel(scope, specId) {
    var panel = scope.querySelector('.spec-panel[data-spec="' + specId + '"]');
    if (!panel) return [];
    var sections = [];
    panel.querySelectorAll("section").forEach(function (sec) {
      var title = sec.querySelector("h2");
      var note = sec.querySelector(".note");
      var headers = [];
      var rows = [];
      var lines = [];
      sec.querySelectorAll("tr").forEach(function (tr) {
        if (tr.parentElement && tr.parentElement.tagName === "THEAD") {
          headers = [].map.call(tr.querySelectorAll("th"), function (th) { return th.textContent.trim(); }).filter(Boolean);
          return;
        }
        var ths = [].map.call(tr.querySelectorAll("th"), function (th) { return th.textContent.trim(); }).filter(Boolean);
        var tds = [].map.call(tr.querySelectorAll("td"), function (td) { return td.textContent.trim(); }).filter(Boolean);
        if (ths.length && tds.length) rows.push([ths[0], tds.join(" / ")]);
        else if (headers.length >= 2 && tds.length >= 2) rows.push([headers[0] + " · " + tds[0], headers.slice(1).map(function (head, i) { return head + " · " + (tds[i + 1] || ""); }).join(" / ")]);
        else if (tds.length >= 2) rows.push([tds[0], tds.slice(1).join(" / ")]);
        else if (tds.length === 1) lines.push(tds[0]);
      });
      sections.push({ title: title ? title.textContent : "设定", note: note ? note.textContent : "", rows: rows, lines: lines });
    });
    return sections;
  }
  function sectionBlock(sec, index) {
    var rows = sec.rows || [];
    var lines = sec.lines || [];
    var isRef = sec.title.indexOf("参考") >= 0;
    var html = '<section class="wp-sec" id="' + esc(sec.anchor || ("wp-sec-" + index)) + '"><h2>' + esc(sec.title) + "</h2>";
    if (sec.note) html += '<p class="wp-note">' + esc(sec.note) + "</p>";
    if (isRef && (rows.length || lines.length)) {
      html += '<div class="wp-files">';
      rows.forEach(function (row) {
        html += '<div class="wp-file"><b>' + esc(row[0]) + "</b><code>" + esc(row[1]) + '</code><button type="button" data-wp-copy>复制</button></div>';
      });
      lines.forEach(function (line) {
        html += '<div class="wp-file"><b>素材</b><code>' + esc(line) + '</code><button type="button" data-wp-copy>复制</button></div>';
      });
      html += "</div></section>";
      return html;
    }
    var shorts = [];
    var longs = [];
    rows.forEach(function (row) {
      var value = row[1] || "";
      if (row[2] === "textarea" || value.length > 72 || value.indexOf("\n") >= 0) longs.push(row);
      else shorts.push(row);
    });
    if (shorts.length) {
      html += '<div class="wp-fields">' + shorts.map(function (row) {
        return '<div class="wp-field"><b>' + esc(row[0]) + "</b><span>" + esc(row[1]) + "</span></div>";
      }).join("") + "</div>";
    }
    longs.forEach(function (row) {
      var prompt = row[2] === "textarea" || String(row[0]).indexOf("提示词") >= 0;
      if (prompt) {
        html += '<div class="wp-prompt"><div class="wp-prompt-bar"><b>' + esc(row[0]) + '</b><button type="button" data-wp-copy>复制</button></div><pre>' + esc(row[1]) + "</pre></div>";
      } else {
        html += '<div class="wp-block"><b>' + esc(row[0]) + "</b><p>" + esc(row[1]) + "</p></div>";
      }
    });
    if (lines.length) {
      html += '<ul class="wp-checks">' + lines.map(function (line) { return "<li>" + esc(line) + "</li>"; }).join("") + "</ul>";
    }
    return html + "</section>";
  }
  function pageBody(sections, meta, specId) {
    var facts = [];
    if (meta.kind === "character") {
      if (meta.age) facts.push(meta.age);
      if (meta.gender) facts.push(meta.gender);
      if (meta.role) facts.push(meta.role);
    } else {
      facts.push(meta.kind === "scene" ? "场景" : "道具");
      if (meta.code) facts.push(meta.code);
    }
    var lead = meta.appearance || "";
    var toc = sections.map(function (sec, i) {
      return '<button type="button" data-wp-jump="wp-sec-' + i + '">' + esc(sec.title) + "</button>";
    }).join("");
    var main = sections.length
      ? sections.map(sectionBlock).join("")
      : '<p class="wp-note">没有这条设定。</p>';
    return '<div class="wp-hero"><div class="wp-mark ' + toneOf(specId) + '">' + esc((meta.name || "设").charAt(0)) + '</div><div><div class="wp-facts">' +
      facts.map(function (fact) { return "<span>" + esc(fact) + "</span>"; }).join("") + "</div>" +
      (lead ? '<p class="wp-lead">' + esc(lead) + "</p>" : "") + "</div></div>" +
      (toc ? '<nav class="wp-toc" aria-label="设定章节">' + toc + "</nav>" : "") +
      '<div class="wp-layout"><div class="wp-main">' + main + '</div><aside class="wp-side"><div class="spec-make" data-make></div></aside></div>';
  }
  function bindToc(page) {
    var buttons = page.querySelectorAll("[data-wp-jump]");
    buttons.forEach(function (btn) {
      btn.addEventListener("click", function () {
        buttons.forEach(function (item) { item.classList.toggle("active", item === btn); });
        var sec = page.querySelector("#" + btn.getAttribute("data-wp-jump"));
        if (sec) sec.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    });
    if (buttons[0]) buttons[0].classList.add("active");
  }
  function toneOf(specId) {
    if (specId === "s1") return "p1";
    if (specId === "s2") return "p2";
    if (specId === "s3") return "p3";
    if (String(specId).indexOf("scene") === 0) return "p4";
    return "p5";
  }
  function pillOf(kind) {
    if (kind === "prop") return "purple";
    if (kind === "scene") return "green";
    return "blue";
  }
  function control(label, value) {
    var text = value == null || value === "" ? "—" : String(value);
    if (text.length > 28 || text.indexOf("\n") >= 0) {
      return "<label>" + esc(label) + "</label><textarea readonly>" + esc(text) + "</textarea>";
    }
    return "<label>" + esc(label) + '</label><input readonly value="' + esc(text) + '">';
  }
  function portraitBlock(meta, specId) {
    return '<div class="portrait large ' + toneOf(specId) + '">' + esc((meta.name || "设").charAt(0)) + "</div>";
  }
  function makeSlot() {
    return '<div class="spec-make" data-make></div>';
  }
  function linqiInspector() {
    var html = '<div class="section-head"><div><h3>角色信息</h3><p>当前选中：林栖</p></div>' +
      '<div class="spec-copybar"><button type="button" data-linqi-copy="text">复制文本</button><button type="button" data-linqi-copy="json">复制 JSON</button></div></div>' +
      portraitBlock(CATALOG.s1, "s1");
    LINQI.modules.forEach(function (mod, index) {
      html += '<h3 class="world-block">' + (index + 1) + ". " + esc(mod.title) + "</h3>";
      if (mod.title === "角色参考图") html += '<div class="wj-note">文件名是制作标签，不是素材库资产编号。</div>';
      mod.rows.forEach(function (row) { html += control(row[0], row[1]); });
    });
    return html + makeSlot();
  }
  function specInspector(scope, specId, meta) {
    var title = meta.kind === "scene" ? "场景信息" : meta.kind === "prop" ? "道具信息" : "角色信息";
    var html = '<div class="section-head"><div><h3>' + title + "</h3><p>当前选中：" + esc(meta.name) + "</p></div></div>" +
      portraitBlock(meta, specId);
    var panel = scope.querySelector('.spec-panel[data-spec="' + specId + '"]');
    if (!panel) return html + '<p class="note">没有这条设定。</p>' + makeSlot();
    panel.querySelectorAll("section").forEach(function (sec) {
      var heading = sec.querySelector("h2");
      html += '<h3 class="world-block">' + esc(heading ? heading.textContent : "设定") + "</h3>";
      var note = sec.querySelector(".note");
      if (note) html += '<div class="wj-note">' + esc(note.textContent) + "</div>";
      var chips = [];
      sec.querySelectorAll("tr").forEach(function (tr) {
        if (tr.parentElement && tr.parentElement.tagName === "THEAD") return;
        var ths = [].map.call(tr.querySelectorAll("th"), function (th) { return th.textContent.trim(); }).filter(Boolean);
        var tds = [].map.call(tr.querySelectorAll("td"), function (td) { return td.textContent.trim(); }).filter(Boolean);
        if (ths.length && tds.length) html += control(ths[0], tds.join(" / "));
        else if (tds.length >= 2) html += control(tds[0], tds.slice(1).join(" / "));
        else if (tds.length === 1) chips.push(tds[0]);
      });
      if (chips.length) {
        html += '<div class="chips">' + chips.map(function (item) { return "<span>" + esc(item) + "</span>"; }).join("") + "</div>";
      }
    });
    return html + makeSlot();
  }
  function inspectorHtml(scope, specId) {
    var meta = CATALOG[specId] || { kind: "character", name: specId, code: specId };
    if (specId === "s1") return linqiInspector();
    return specInspector(scope, specId, meta);
  }
  function cardHtml(specId) {
    var meta = CATALOG[specId];
    var sub = meta.kind === "character"
      ? [meta.age, meta.gender].filter(Boolean).join(" · ")
      : (meta.line || "");
    var small = meta.kind === "character" ? (meta.role || "") : (meta.code || "");
    return '<article class="character" data-spec="' + esc(specId) + '" role="button" tabindex="0">' +
      '<div class="portrait ' + toneOf(specId) + '">' + esc((meta.name || "设").charAt(0)) + "</div>" +
      '<div class="card-body"><span class="pill ' + pillOf(meta.kind) + '">' + esc(meta.code) + "</span>" +
      "<h4>" + esc(meta.name) + "</h4><p>" + esc(sub) + "</p><small>" + esc(small) + "</small><em>查看设定</em></div></article>";
  }
  function boardKey(specId) {
    if (BOARDS.cast.indexOf(specId) >= 0) return "cast";
    if (BOARDS.scenes.indexOf(specId) >= 0) return "scenes";
    return "props";
  }
  function gridOf(scope, key) {
    return scope.querySelector(key === "cast" ? "#world-cast-grid" : key === "scenes" ? "#world-scene-grid" : "#world-prop-grid");
  }
  function markCards(scope, key) {
    var grid = gridOf(scope, key);
    if (!grid) return;
    grid.querySelectorAll("[data-spec]").forEach(function (card) {
      var on = card.getAttribute("data-spec") === selected[key];
      card.classList.toggle("selected", on);
      if (on) card.setAttribute("aria-current", "true");
      else card.removeAttribute("aria-current");
    });
  }
  function applyFilter(scope) {
    var input = scope.querySelector("#world-q");
    var query = ((input && input.value) || "").trim().toLowerCase();
    scope.querySelectorAll(".world-cards [data-spec]").forEach(function (card) {
      var meta = CATALOG[card.getAttribute("data-spec")] || {};
      var blob = [meta.name, meta.code, meta.role, meta.line, meta.age, meta.gender].join(" ").toLowerCase();
      card.classList.toggle("is-out", !!(query && blob.indexOf(query) < 0));
    });
    var panel = scope.querySelector("[data-world-panel]:not([hidden])");
    var empty = scope.querySelector("#world-empty");
    if (!panel || !empty) return;
    var here = panel.querySelectorAll(".world-cards [data-spec]:not(.is-out)").length;
    var labels = { cast: "人物", scenes: "场景", props: "道具" };
    var elsewhere = [];
    if (query && !here) {
      Object.keys(BOARDS).forEach(function (key) {
        var board = scope.querySelector('[data-world-panel="' + key + '"]');
        if (!board || board === panel) return;
        var count = board.querySelectorAll(".world-cards [data-spec]:not(.is-out)").length;
        if (count) elsewhere.push(labels[key] + "里有 " + count + " 条");
      });
    }
    empty.textContent = elsewhere.length ? (elsewhere.join("，") + "。切换标签可以查看。") : "没有匹配的设定。";
    empty.hidden = here !== 0;
  }
  function openCard(scope, key, specId) {
    selected[key] = specId;
    markCards(scope, key);
    openPage(specId, scope);
  }
  function renderBoards(scope) {
    Object.keys(BOARDS).forEach(function (key) {
      var grid = gridOf(scope, key);
      if (!grid) return;
      grid.innerHTML = BOARDS[key].map(cardHtml).join("");
      if (!grid.dataset.bound) {
        grid.dataset.bound = "1";
        grid.addEventListener("click", function (event) {
          var card = event.target.closest("[data-spec]");
          if (!card || !grid.contains(card)) return;
          openCard(scope, key, card.getAttribute("data-spec"));
        });
        grid.addEventListener("keydown", function (event) {
          if (event.key !== "Enter" && event.key !== " ") return;
          var card = event.target.closest("[data-spec]");
          if (!card || !grid.contains(card)) return;
          event.preventDefault();
          openCard(scope, key, card.getAttribute("data-spec"));
        });
      }
      markCards(scope, key);
    });
    applyFilter(scope);
  }
  function focus(name, root) {
    var scope = root && root.querySelector ? root : document;
    if (!BOARDS[name]) return;
    markCards(scope, name);
  }
  function openPage(specId, root) {
    var scope = root && root.querySelector ? root : document;
    var page = scope.querySelector("#world-page");
    var panels = scope.querySelector(".world-panels");
    var intro = scope.querySelector(".page-intro");
    var meta = CATALOG[specId] || { code: specId, name: specId, role: "" };
    if (!page) return;
    if (panels) panels.hidden = true;
    if (intro) intro.hidden = true;
    var toolsBar = scope.querySelector(".world-tools");
    if (toolsBar) toolsBar.hidden = true;
    page.hidden = false;
    page.dataset.spec = specId;
    page.querySelector(".world-page-kicker").textContent = meta.code || specId;
    page.querySelector("h1").textContent = meta.name || "";
    page.querySelector(".world-page-sub").textContent = meta.role || meta.line || "";
    var list = BOARDS[boardKey(specId)] || [];
    var pos = page.querySelector(".world-page-pos");
    if (pos) pos.textContent = (list.indexOf(specId) + 1) + " / " + list.length;
    var tools = page.querySelector(".world-page-tools");
    if (tools) {
      tools.innerHTML = specId === "s1"
        ? '<button type="button" data-linqi-copy="text">复制文本</button><button type="button" data-linqi-copy="json">复制 JSON</button>'
        : "";
    }
    var sections = specId === "s1" ? linqiSections() : sectionsFromPanel(scope, specId);
    page.querySelector("#world-page-main").innerHTML = pageBody(sections, meta, specId);
    bindToc(page);
    show(specId);
    window.scrollTo(0, 0);
    var scroller = document.querySelector(".main");
    if (scroller) scroller.scrollTop = 0;
  }
  function closePage(root) {
    var scope = root && root.querySelector ? root : document;
    var page = scope.querySelector("#world-page");
    var panels = scope.querySelector(".world-panels");
    var intro = scope.querySelector(".page-intro");
    if (page) page.hidden = true;
    if (panels) panels.hidden = false;
    if (intro) intro.hidden = false;
    var toolsBar = scope.querySelector(".world-tools");
    if (toolsBar) toolsBar.hidden = false;
    applyFilter(scope);
  }
  function stepPage(scope, dir) {
    var page = scope.querySelector("#world-page");
    if (!page || page.hidden) return;
    var specId = page.dataset.spec;
    var key = boardKey(specId);
    var list = BOARDS[key] || [];
    if (!list.length) return;
    var index = list.indexOf(specId);
    if (index < 0) index = 0;
    var next = list[(index + dir + list.length) % list.length];
    openCard(scope, key, next);
  }
  function fillBoards(scope) {
    var groups = {
      props: [
        ["prop01", "PROP01", "笔记本电脑", "展示照片与修复界面"],
        ["prop02", "PROP02", "暖黄色台灯", "工作室主光"],
        ["prop03", "PROP03", "透明玻璃水杯", "林栖递水"],
        ["prop04", "PROP04", "晒干的满天星", "场景装饰"],
        ["prop05", "PROP05", "原始祖孙合照", "照片修复前"],
        ["prop06", "PROP06", "修复后祖孙合照", "照片修复后"],
        ["prop07", "PROP07", "无线鼠标", "操作电脑"],
        ["prop08", "PROP08", "便签纸", "桌面装饰"],
        ["prop09", "PROP09", "阿念旧手机", "第二集剧情伏笔"]
      ]
    };
    Object.keys(groups).forEach(function (key) {
      var board = scope.querySelector('[data-board="' + key + '"]');
      if (!board) return;
      board.innerHTML = groups[key].map(function (item) {
        var sections = sectionsFromPanel(scope, item[0]);
        sections.forEach(function (sec, index) { sec.anchor = item[0] + "-" + index; });
        var body = sections.length ? sections.map(sectionBlock).join("") : '<p class="wp-note">没有这条设定。</p>';
        return '<article class="entity" id="entity-' + item[0] + '"><header class="entity-head"><div class="entity-kicker">' + esc(item[1]) + '</div><h3>' + esc(item[2]) + '</h3><p>' + esc(item[3]) + '</p></header><div class="entity-secs">' + body + '</div></article>';
      }).join("");
    });
  }
  function paint(root) {
    var scope = root && root.querySelectorAll ? root : document;
    fillBoards(scope);
    var back = scope.querySelector("#world-back");
    if (back && !back.dataset.bound) {
      back.dataset.bound = "1";
      back.addEventListener("click", function () { closePage(scope); });
    }
    var prev = scope.querySelector("#world-prev");
    var next = scope.querySelector("#world-next");
    if (prev && !prev.dataset.bound) {
      prev.dataset.bound = "1";
      prev.addEventListener("click", function () { stepPage(scope, -1); });
    }
    if (next && !next.dataset.bound) {
      next.dataset.bound = "1";
      next.addEventListener("click", function () { stepPage(scope, 1); });
    }
    var search = scope.querySelector("#world-q");
    if (search && !search.dataset.bound) {
      search.dataset.bound = "1";
      search.addEventListener("input", function () { applyFilter(scope); });
    }
    var tabs = scope.querySelector("#world-tabs");
    if (tabs) {
      tabs.querySelectorAll("[data-world-tab]").forEach(function (btn) {
        var key = btn.getAttribute("data-world-tab");
        var label = key === "cast" ? "人物" : key === "scenes" ? "场景" : "道具";
        btn.textContent = label + " " + (BOARDS[key] ? BOARDS[key].length : 0);
      });
      if (!tabs.dataset.filterBound) {
        tabs.dataset.filterBound = "1";
        tabs.addEventListener("click", function () { applyFilter(scope); });
      }
    }
    renderBoards(scope);
    var record = findRecord("s1");
    var meta = CATALOG.s1;
    if (!record || !meta) return;
    var changed = false;
    ["promptPos", "promptNeg", "appearance", "face", "hair", "body", "costume", "voice"].forEach(function (key) {
      if (meta[key] && !record[key]) {
        record[key] = meta[key];
        changed = true;
      }
    });
    if (changed) remember(record);
  }
  if (!document.documentElement.dataset.linqiCopy) {
    document.documentElement.dataset.linqiCopy = "1";
    document.addEventListener("click", function (event) {
      var button = event.target.closest && event.target.closest("[data-linqi-copy]");
      if (button) {
        copyLinqi(button.getAttribute("data-linqi-copy"), button);
        return;
      }
      var copy = event.target.closest && event.target.closest("[data-wp-copy]");
      if (!copy) return;
      var host = copy.closest(".wp-prompt, .wp-file");
      var node = host && host.querySelector("pre, code");
      if (!node) return;
      var text = node.textContent;
      var done = function () {
        var old = copy.textContent;
        copy.textContent = "已复制";
        setTimeout(function () { copy.textContent = old; }, 1200);
      };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(done).catch(function () { fallbackCopy(text, done); });
      } else {
        fallbackCopy(text, done);
      }
    });
    document.addEventListener("keydown", function (event) {
      if (event.key !== "Escape") return;
      var page = document.querySelector("#world-page");
      if (!page || page.hidden) return;
      closePage(page.parentElement || document);
    });
  }

  hydrate();
  window.wjSyncCharCard = function (id) {
    var record = people().filter(function (item) { return item.id === id && item.specId; })[0];
    if (!record) return;
    remember(record);
    var node = box();
    if (node && node.getAttribute("data-spec") === record.specId) show(record.specId);
  };
  window.WJWorldMake = { show: show, paint: paint, openPage: openPage, closePage: closePage };
})();
