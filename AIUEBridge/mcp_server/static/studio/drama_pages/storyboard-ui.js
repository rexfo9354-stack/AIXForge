/* 分镜设计页交互：新手模式 / 专业模式、镜头拆分、编辑、时间线、草稿与导出 */
(function () {
  "use strict";

  var pics = [
    "https://images.unsplash.com/photo-1483347756197-71ef80e95f73?auto=format&fit=crop&w=900&q=85",
    "https://images.unsplash.com/photo-1519608487953-e999c86e7455?auto=format&fit=crop&w=900&q=85",
    "https://images.unsplash.com/photo-1511497584788-876760111969?auto=format&fit=crop&w=900&q=85",
    "https://images.unsplash.com/photo-1480796927426-f609979314bd?auto=format&fit=crop&w=900&q=85"
  ];
  var fallback = "/static/studio/drama_pages/refs/scene_hall.jpg";
  var shots = [
    { id: 1, title: "雪中车站全景", desc: "展示京都复古电车站台全貌，厚雪覆盖屋檐与轨道，远处五重塔若隐若现。", duration: 5, mood: "电影感", move: "固定镜头（画面不移动）", size: "全景", speed: "缓慢", status: "已确认", img: pics[0], prompt: "Kyoto vintage tram station, heavy snowfall, five-story pagoda in the distance, cinematic wide establishing shot, muted blue-green color grading." },
    { id: 2, title: "电车缓缓驶入", desc: "奶油白与墨绿色复古电车穿过飘雪，柔和车灯亮起，车厢透出暖光。", duration: 4, mood: "电影感", move: "缓慢推进（逐渐靠近）", size: "全景", speed: "缓慢", status: "待确认", img: pics[1], prompt: "Vintage cream and dark green Japanese tram slowly arriving through heavy snow, warm headlights, cinematic." },
    { id: 3, title: "站台与贩卖机", desc: "木质屋檐下的米白色日式贩卖机微微发光，长椅和站牌覆着薄雪。", duration: 4, mood: "温暖治愈", move: "横向移动（从左向右）", size: "中景", speed: "缓慢", status: "已确认", img: pics[2], prompt: "Japanese vintage tram platform, ivory vending machine under wooden eaves, snow-covered bench, cinematic detail shot." },
    { id: 4, title: "京都远景", desc: "镜头望向雪幕后的京都街区，町屋屋顶与五重塔在冬雾中形成层次。", duration: 4, mood: "电影感", move: "缓慢拉远（逐渐远离）", size: "远景", speed: "极慢", status: "已确认", img: pics[3], prompt: "Kyoto traditional machiya rooftops and five-story pagoda in heavy winter snowfall, atmospheric cinematic long shot." }
  ];

  var selectedId = 1;
  var filter = "all";
  var mode = "beginner";
  var $ = function (id) { return document.getElementById(id); };
  function chosen() { return shots.find(function (s) { return s.id === selectedId; }); }

  function esc(v) {
    return String(v == null ? "" : v).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function sbToast(msg) {
    var el = $("sb-toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(window._sbToastTimer);
    window._sbToastTimer = setTimeout(function () { el.classList.remove("show"); }, 2200);
  }

  function imgTag(s, cls) {
    return '<img src="' + s.img + '" alt="' + esc(s.title) + '" class="' + (cls || "") + '" ' +
      'onerror="this.onerror=null;this.src=\'' + fallback + '\'">';
  }

  function render() {
    var grid = $("sb-shot-grid");
    if (!grid) return;
    var list = shots.filter(function (s) { return filter === "all" || s.status === "待确认"; });
    if ($("sb-sort-select") && $("sb-sort-select").value === "duration") {
      list.sort(function (a, b) { return Number(b.duration) - Number(a.duration); });
    }
    grid.innerHTML = list.length ? list.map(function (s) {
      return '<article class="sb-shot ' + (s.id === selectedId ? "selected" : "") + '" data-id="' + s.id + '">' +
        '<div class="sb-shot-img">' + imgTag(s) +
          '<span class="sb-tag">镜头 ' + String(shots.indexOf(s) + 1).padStart(2, "0") + '</span>' +
          '<span class="sb-status">' + esc(s.status) + '</span>' +
          '<span class="sb-duration">' + esc(s.duration) + ' 秒</span>' +
        '</div>' +
        '<div class="sb-shot-info">' +
          '<div class="sb-shot-title">' + esc(s.title) + '</div>' +
          '<div class="sb-desc">' + esc(s.desc) + '</div>' +
          '<div class="sb-meta"><span>' + esc(s.size) + '</span><span>' + esc(String(s.move).split("（")[0]) + '</span></div>' +
          '<div class="sb-shot-actions">' +
            '<button type="button" data-act="up" data-id="' + s.id + '">↑ 上移</button>' +
            '<button type="button" data-act="down" data-id="' + s.id + '">↓ 下移</button>' +
            '<button type="button" data-act="delete" data-id="' + s.id + '">删除</button>' +
          '</div>' +
        '</div>' +
      '</article>';
    }).join("") : '<div class="sb-empty">当前没有待确认镜头，切换“全部镜头”查看内容。</div>';

    $("sb-all-count").textContent = shots.length;
    $("sb-todo-count").textContent = shots.filter(function (s) { return s.status === "待确认"; }).length;
    $("sb-timeline-track").innerHTML = shots.map(function (s) {
      return '<div class="sb-track-item ' + (s.id === selectedId ? "active" : "") + '" data-id="' + s.id + '">' +
        esc(s.title) + ' · ' + esc(s.duration) + 's</div>';
    }).join("");
    var total = shots.reduce(function (n, s) { return n + Number(s.duration || 0); }, 0);
    $("sb-total-time").textContent = "总时长：" + total + " 秒";
    renderEditor();
  }

  function renderEditor() {
    var s = chosen();
    if (!s) return;
    $("sb-selected-label").textContent = "镜头 " + String(shots.indexOf(s) + 1).padStart(2, "0");
    $("sb-preview").innerHTML = imgTag(s);
    $("sb-edit-desc").value = s.desc;
    $("sb-edit-duration").value = s.duration;
    $("sb-edit-mood").value = s.mood;
    $("sb-edit-move").value = s.move;
    $("sb-edit-shot-size").value = s.size;
    $("sb-edit-speed").value = s.speed;
    $("sb-edit-prompt").value = s.prompt;
    $("sb-edit-code").value = "SH-" + String(s.id).padStart(3, "0");
    $("sb-advanced-settings").open = mode === "pro";
    $("sb-beginner-tip").style.display = mode === "beginner" ? "block" : "none";
  }

  function saveEdit() {
    var s = chosen();
    if (!s) return;
    s.desc = $("sb-edit-desc").value.trim() || s.desc;
    s.duration = Number($("sb-edit-duration").value);
    s.mood = $("sb-edit-mood").value;
    s.move = $("sb-edit-move").value;
    s.size = $("sb-edit-shot-size").value;
    s.speed = $("sb-edit-speed").value;
    s.prompt = $("sb-edit-prompt").value;
    s.status = "已确认";
    render();
    sbToast("镜头修改已保存");
  }

  function setMode(next) {
    mode = next;
    $("sb-beginner-mode").classList.toggle("active", next === "beginner");
    $("sb-pro-mode").classList.toggle("active", next === "pro");
    renderEditor();
    sbToast(next === "beginner" ? "已切换到新手模式" : "已切换到专业模式");
  }

  function bind() {
    $("sb-shot-grid").addEventListener("click", function (e) {
      var b = e.target.closest("button[data-act]");
      if (b) {
        e.stopPropagation();
        var id = Number(b.dataset.id);
        var i = shots.findIndex(function (s) { return s.id === id; });
        var act = b.dataset.act;
        if (act === "delete") {
          if (shots.length === 1) { sbToast("至少保留一个镜头"); return; }
          shots.splice(i, 1);
          if (selectedId === id) selectedId = shots[Math.max(0, i - 1)].id;
          sbToast("镜头已删除");
        }
        if (act === "up" && i > 0) { var a = shots[i - 1]; shots[i - 1] = shots[i]; shots[i] = a; }
        if (act === "down" && i < shots.length - 1) { var c = shots[i + 1]; shots[i + 1] = shots[i]; shots[i] = c; }
        render();
        return;
      }
      var card = e.target.closest(".sb-shot");
      if (card) { selectedId = Number(card.dataset.id); render(); }
    });

    $("sb-timeline-track").addEventListener("click", function (e) {
      var item = e.target.closest(".sb-track-item");
      if (item) { selectedId = Number(item.dataset.id); render(); }
    });

    Array.prototype.slice.call(document.querySelectorAll(".sb-tab")).forEach(function (btn) {
      btn.addEventListener("click", function () {
        filter = btn.dataset.filter;
        document.querySelectorAll(".sb-tab").forEach(function (x) { x.classList.toggle("active", x === btn); });
        render();
      });
    });

    $("sb-sort-select").addEventListener("change", render);
    $("sb-apply-edit").addEventListener("click", saveEdit);
    $("sb-regen-one").addEventListener("click", function () { sbToast("已提交单镜头重绘任务（原型演示）"); });
    $("sb-generate-btn").addEventListener("click", function () {
      if (!$("sb-script-input").value.trim()) { sbToast("请先输入剧本内容"); return; }
      sbToast("AI 正在分析剧本并拆分镜头…");
      setTimeout(function () {
        shots.forEach(function (s) { s.status = "已确认"; });
        render();
        sbToast("分镜拆解完成！请逐个检查镜头。");
      }, 800);
    });

    $("sb-script-input").addEventListener("input", function () {
      $("sb-script-count").textContent = "约 " + $("sb-script-input").value.length + " 字";
    });
    $("sb-example-btn").addEventListener("click", function () {
      $("sb-script-input").value = "清晨，京都大雪纷飞。复古电车缓缓驶入站台，木质屋檐、日式贩卖机和远处的五重塔隐约可见。雪花在冷色晨光中飘落，整个站台安静而优雅。";
      $("sb-script-count").textContent = "约 " + $("sb-script-input").value.length + " 字";
      sbToast("已填入示例剧本");
    });

    $("sb-add-shot").addEventListener("click", function () {
      $("sb-new-title").value = "";
      $("sb-new-desc").value = "";
      $("sb-modal-mask").classList.add("show");
      $("sb-new-title").focus();
    });
    $("sb-cancel-modal").addEventListener("click", function () { $("sb-modal-mask").classList.remove("show"); });
    $("sb-modal-mask").addEventListener("click", function (e) {
      if (e.target === $("sb-modal-mask")) $("sb-modal-mask").classList.remove("show");
    });
    $("sb-confirm-add").addEventListener("click", function () {
      var title = $("sb-new-title").value.trim();
      var desc = $("sb-new-desc").value.trim();
      if (!title) { sbToast("请填写镜头名称"); return; }
      var id = Math.max(0, shots.map(function (s) { return s.id; })) + 1;
      shots.push({
        id: id, title: title, desc: desc || title, duration: 4, mood: "电影感",
        move: "AI 自动安排", size: "全景", speed: "缓慢", status: "待确认",
        img: pics[(id - 1) % pics.length], prompt: "Cinematic storyboard frame, photorealistic."
      });
      selectedId = id;
      filter = "all";
      document.querySelectorAll(".sb-tab").forEach(function (x) { x.classList.toggle("active", x.dataset.filter === "all"); });
      $("sb-modal-mask").classList.remove("show");
      render();
      sbToast("新镜头已添加");
    });

    $("sb-beginner-mode").addEventListener("click", function () { setMode("beginner"); });
    $("sb-pro-mode").addEventListener("click", function () { setMode("pro"); });

    $("sb-save-all").addEventListener("click", function () {
      try {
        localStorage.setItem("aiue_storyboard_draft", JSON.stringify({ shots: shots, script: $("sb-script-input").value }));
        sbToast("已保存到当前浏览器");
      } catch (e) { sbToast("保存失败，请检查浏览器设置"); }
    });

    $("sb-export").addEventListener("click", function () {
      var data = { project: "京都雪日电车", episode: "第1集", script: $("sb-script-input").value, shots: shots };
      var blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      var url = URL.createObjectURL(blob);
      var a = document.createElement("a");
      a.href = url;
      a.download = "storyboard.json";
      a.click();
      URL.revokeObjectURL(url);
      sbToast("分镜数据已导出为 JSON");
    });
  }

  function restore() {
    try {
      var raw = localStorage.getItem("aiue_storyboard_draft");
      var d = raw ? JSON.parse(raw) : null;
      if (d && Array.isArray(d.shots)) {
        shots = d.shots;
        if (d.script) $("sb-script-input").value = d.script;
      }
    } catch (e) { /* 忽略损坏草稿 */ }
  }

  function init() {
    if (!$("sb-shot-grid")) return;
    bind();
    restore();
    render();
    $("sb-script-count").textContent = "约 " + $("sb-script-input").value.length + " 字";
  }

  window.StoryboardUI = { init: init, render: render, getShots: function () { return shots; } };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
