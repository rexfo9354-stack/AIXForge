(function () {
  var specMeta = {
    s1: ["Subject1", "林栖", "Lin Qi · 永栖 AI 治愈师 · 24 岁"],
    s2: ["Subject2", "阿念", "画外音为主 · 本集情感主角"],
    s3: ["Subject3", "外婆", "历史照片、声音纪念"],
    "scene-a": ["SCENE_A_STUDIO", "永栖 AI 治愈工作室", "深夜主场景"],
    "scene-b": ["SCENE_B_SCREEN", "电脑屏幕", "界面文字后期合成"],
    "scene-c": ["SCENE_C_PHOTO", "祖孙照片", "第一集最重要的视觉资产"],
    prop01: ["PROP01", "笔记本电脑", "桌面中央偏右"],
    prop02: ["PROP02", "暖黄色台灯", "工作室主光"],
    prop03: ["PROP03", "透明玻璃水杯", "林栖递水"],
    prop04: ["PROP04", "晒干的满天星", "桌面装饰"],
    prop05: ["PROP05", "原始祖孙合照", "照片修复前"],
    prop06: ["PROP06", "修复后祖孙合照", "照片修复后"],
    prop07: ["PROP07", "无线鼠标", "操作电脑"],
    prop08: ["PROP08", "便签纸", "桌面装饰"],
    prop09: ["PROP09", "阿念旧手机", "第二集伏笔"]
  };
  var specCopyText = {
    s1: [
      "# Subject1：林栖（Lin Qi）",
      "",
      "## 1. 人物基础设定",
      "",
      "- 年龄：24岁",
      "- 性别：中国女性",
      "- 身形：清瘦匀称，肩颈线条自然，体态舒展",
      "- 脸型：偏鹅蛋脸，轮廓柔和，下颌线自然",
      "- 五官：眉形自然，眼睛清澈，内双或自然窄双眼皮，鼻梁秀气，唇形柔和",
      "- 肤色：自然白皙，保留真实皮肤纹理，不使用过度磨皮效果",
      "- 发型：黑色中长发至长发，松松挽起，耳侧和额前保留自然碎发",
      "- 服装：素色米白针织衫，简约、柔软、自然",
      "- 配饰：无醒目首饰",
      "- 职业：永栖 AI 治愈师",
      "",
      "## 2. 核心气质",
      "",
      "温柔、安静、理性、克制、具有亲和力。",
      "",
      "不刻意微笑，不表现出过度悲伤，眼神温和而专注，具有自然的倾听感和情绪承接能力。",
      "",
      "整体给人真实、亲近、可信赖的感觉，而不是传统意义上的精致网红或商业模特形象。",
      "",
      "## 3. 视觉风格",
      "",
      "- 风格：真人写实、电影级人物摄影",
      "- 画面：高真实度，避免动漫、插画及明显 AI 塑料质感",
      "- 光线：柔和自然光，面部光影过渡细腻",
      "- 肤质：真实毛孔、自然肤色、轻微皮肤细节",
      "- 色调：低饱和度、温暖、干净、柔和",
      "- 镜头：自然人像摄影，面部比例真实",
      "- 景深：适度浅景深，人物主体清晰",
      "",
      "## 4. 人物一致性约束",
      "",
      "所有生成画面必须保持林栖的核心身份特征一致：",
      "",
      "- 固定脸型、五官比例、眼型和鼻唇特征",
      "- 固定黑色长发及松散挽发造型",
      "- 固定24岁年龄感",
      "- 固定清瘦身形",
      "- 默认保持米白色针织衫",
      "- 不随场景、光线、角度改变人物基础外貌",
      "",
      "允许变化：表情、视线、头部角度、身体姿态、镜头距离及环境光线。",
      "",
      "## 5. 人物表演与声音",
      "",
      "- 说话语速偏慢，音量轻柔",
      "- 普通话自然，不使用播音腔",
      "- 不做夸张面部表情",
      "- 倾听时保持专注眼神，不频繁点头",
      "- 面对用户遗憾时，先倾听，再回应",
      "- 年轻中国女性声音，音色柔和清晰",
      "- 句间保留自然停顿，情绪稳定，不刻意煽情"
    ].join("\n")
  };
  var root = document;
  var keyBound = false;
  var currentSpec = "";

  function q(id) { return root.querySelector("#" + id); }

  function closeDrawers() {
    var drawer = q("ep-drawer");
    var mask = q("drawer-mask");
    if (drawer) {
      drawer.classList.remove("open");
      drawer.setAttribute("aria-hidden", "true");
    }
    if (mask) mask.classList.remove("show");
    document.body.style.overflow = "";
  }

  function mount(next) {
    root = next || document;
    var shots = q("shots");
    var timeline = q("timeline");
    var dialogue = q("dialogue");
    var drawer = q("ep-drawer");
    var spec = q("spec-drawer");
    var mask = q("drawer-mask");
    if (shots) {
      var shotHeads = Array.prototype.map.call(shots.querySelectorAll("thead th"), function (th) {
        return th.textContent;
      });
      shots.querySelectorAll("tbody tr").forEach(function (row) {
        Array.prototype.forEach.call(row.children, function (cell, index) {
          cell.setAttribute("data-label", shotHeads[index] || "");
        });
      });
    }
    function openEpisode(event) {
      if (event) {
        event.preventDefault();
        event.stopPropagation();
      }
      if (!drawer || !timeline || !dialogue || !shots) return;
      closeDrawers();
      dialogue.classList.remove("open");
      shots.classList.remove("open");
      var empty = q("shot-empty");
      if (empty) empty.hidden = false;
      timeline.querySelectorAll("tbody tr").forEach(function (row) { row.classList.remove("picked"); });
      drawer.classList.add("open");
      drawer.setAttribute("aria-hidden", "false");
      var body = q("drawer-body");
      var detail = q("detail-col");
      if (body) body.scrollTop = 0;
      if (detail) detail.scrollTop = 0;
    }
    ["theme-ep1", "spine-ep1"].forEach(function (id) {
      var row = q(id);
      if (row) row.addEventListener("click", openEpisode);
    });
    var episodeClose = q("drawer-close");
    if (episodeClose) episodeClose.addEventListener("click", closeDrawers);
    if (timeline) {
      timeline.querySelector("tbody").addEventListener("click", function (event) {
        var row = event.target.closest("tr");
        if (!row) return;
        var shot = row.getAttribute("data-shot");
        timeline.querySelectorAll("tbody tr").forEach(function (item) {
          item.classList.toggle("picked", item === row);
        });
        var empty = q("shot-empty");
        if (empty) empty.hidden = true;
        [dialogue, shots].forEach(function (section) {
          if (!section) return;
          section.classList.add("open");
          section.querySelectorAll("tbody tr").forEach(function (item) {
            item.classList.toggle("show", item.getAttribute("data-shot") === shot);
          });
        });
        var detail = q("detail-col");
        if (detail) detail.scrollTop = 0;
      });
    }
    function copyText(text, button) {
      var done = function () {
        if (!button) return;
        var old = button.textContent;
        button.textContent = "已复制";
        setTimeout(function () { button.textContent = old; }, 1200);
      };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(done).catch(function () {
          var area = document.createElement("textarea");
          area.value = text;
          document.body.appendChild(area);
          area.select();
          try { document.execCommand("copy"); done(); } catch (e) {}
          area.remove();
        });
        return;
      }
      var area = document.createElement("textarea");
      area.value = text;
      document.body.appendChild(area);
      area.select();
      try { document.execCommand("copy"); done(); } catch (e) {}
      area.remove();
    }
    function openSpec(id) {
      var meta = specMeta[id];
      if (!spec || !meta) return;
      currentSpec = id;
      var kicker = q("spec-kicker");
      var title = q("spec-title");
      var sub = q("spec-sub");
      if (kicker) kicker.textContent = meta[0];
      if (title) title.textContent = meta[1];
      if (sub) sub.textContent = meta[2];
      spec.querySelectorAll(".spec-panel").forEach(function (panel) {
        panel.hidden = panel.getAttribute("data-spec") !== id;
      });
      var copyBtn = q("spec-copy");
      if (copyBtn) {
        copyBtn.hidden = !specCopyText[id];
        copyBtn.textContent = "一键复制";
      }
      spec.setAttribute("aria-hidden", "false");
      var worldRoot = q("view-world");
      if (worldRoot) {
        worldRoot.querySelectorAll("tr[data-spec]").forEach(function (item) {
          item.classList.toggle("picked", item.getAttribute("data-spec") === id);
        });
      }
      var body = q("spec-body");
      if (body) body.scrollTop = 0;
    }
    var bibleTabs = root.querySelector("#bible-tabs");
    if (bibleTabs) {
      function showBible(name) {
        bibleTabs.querySelectorAll("[data-bible-tab]").forEach(function (btn) {
          var on = btn.getAttribute("data-bible-tab") === name;
          btn.classList.toggle("active", on);
          btn.setAttribute("aria-selected", on ? "true" : "false");
        });
        root.querySelectorAll("[data-bible-panel]").forEach(function (panel) {
          panel.hidden = panel.getAttribute("data-bible-panel") !== name;
        });
      }
      bibleTabs.addEventListener("click", function (event) {
        var btn = event.target.closest("[data-bible-tab]");
        if (!btn || !bibleTabs.contains(btn)) return;
        showBible(btn.getAttribute("data-bible-tab"));
      });
    }
    var worldTabs = root.querySelector("#world-tabs");
    if (worldTabs) {
      function showWorld(name) {
        worldTabs.querySelectorAll("[data-world-tab]").forEach(function (btn) {
          var on = btn.getAttribute("data-world-tab") === name;
          btn.classList.toggle("active", on);
          btn.setAttribute("aria-selected", on ? "true" : "false");
        });
        root.querySelectorAll("[data-world-panel]").forEach(function (panel) {
          panel.hidden = panel.getAttribute("data-world-panel") !== name;
        });
        closeDrawers();
      }
      worldTabs.addEventListener("click", function (event) {
        var btn = event.target.closest("[data-world-tab]");
        if (!btn || !worldTabs.contains(btn)) return;
        showWorld(btn.getAttribute("data-world-tab"));
      });
    }
    var world = q("view-world");
    if (world) {
      world.addEventListener("click", function (event) {
        var row = event.target.closest("tr[data-spec]");
        if (!row || !world.contains(row)) return;
        event.preventDefault();
        openSpec(row.getAttribute("data-spec"));
      });
      openSpec("s1");
    }
    var specCopy = q("spec-copy");
    if (specCopy && !specCopy.dataset.bound) {
      specCopy.dataset.bound = "1";
      specCopy.addEventListener("click", function () {
        var text = specCopyText[currentSpec];
        if (!text) return;
        copyText(text, specCopy);
      });
    }
    if (spec && !spec.dataset.inlineCopyBound) {
      spec.dataset.inlineCopyBound = "1";
      spec.addEventListener("click", function (event) {
        var btn = event.target.closest("[data-copy-target]");
        if (!btn || !spec.contains(btn)) return;
        var target = q(btn.getAttribute("data-copy-target"));
        if (!target) return;
        var text = "value" in target ? target.value : target.textContent;
        if (!text) return;
        copyText(text, btn);
      });
    }
    if (mask) mask.addEventListener("click", closeDrawers);
    if (!keyBound) {
      keyBound = true;
      document.addEventListener("keydown", function (event) {
        if (event.key === "Escape") closeDrawers();
      });
    }
  }

  window.WJScriptManage = { mount: mount, close: closeDrawers };
  if (document.getElementById("ep-drawer") || document.getElementById("view-world")) mount(document);
})();
