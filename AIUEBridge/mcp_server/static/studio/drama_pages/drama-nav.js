/* 短剧平台导航控制 v3
 * 布局规则（2026-11-27）：
 * - 顶部菜单栏：页面总览 / 剧本创作 / 任务中心 / 系统设置（由各页静态提供）
 * - 创作菜单（创作看板/角色与场景/分镜设计/图片生成/视频生成/音频生成/成片管理/素材资产库）
 *   直接放在页面侧栏中：已进入剧本时显示，未进入时隐藏并显示引导提示；
 *   已选剧本时侧栏显示「当前剧本」与「退出剧本」按钮。
 * 进入剧本：点击「我的剧本」卡片 → WJNav.enterScript(id, name)（停留在当前页，侧栏菜单解锁）
 * 提示词规范是公开参考文档，不做剧本门控。
 * 退出剧本：侧栏「退出剧本」按钮 → 清除状态并回到剧本创作页
 * 依赖：无（可独立加载；current 信息存 localStorage）
 */
(function () {
  var KEY = "wj_current_script";

  function current() {
    try { return JSON.parse(localStorage.getItem(KEY) || "null"); }
    catch (e) { return null; }
  }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }

  /* 进入剧本：记录并刷新侧栏（创作菜单解锁），不跳转 */
  function enterScript(id, name) {
    localStorage.setItem(KEY, JSON.stringify({ id: id, name: name, at: Date.now() }));
    mount();
    if (window.toast) window.toast("已进入《" + name + "》· 创作菜单已解锁");
    else if (window.WJToast) window.WJToast.show("已进入《" + name + "》· 创作菜单已解锁");
  }

  function exitScript() {
    localStorage.removeItem(KEY);
    mount();
  }

  function showFullNav() {
    var path = (location.pathname || "").replace(/\/+$/, "");
    return path === "/studio/drama/dashboard" || path === "/studio/drama/script-bible";
  }

  /* 侧栏中属于「创作菜单」的链接（需按是否已选剧本做门控） */
  function isWorkflowHref(href) {
    href = String(href || "").split("?")[0].replace(/\/+$/, "");
    if (href === "#") return true;
    if (href.indexOf("/studio/drama/") !== 0) return false;
    /* 平台级菜单（已在顶部菜单栏）不参与门控 */
    if (href === "/studio/drama/script") return false;
    if (href === "/studio/drama/tasks") return false;
    if (href === "/studio/drama/settings") return false;
    if (href === "/studio/drama/prompt-spec") return false;
    if (href === "/studio/drama/prompt-template") return false;
    if (href === "/studio/drama/script-bible") return false;
    if (href === "/studio/drama/script-world") return false;
    return true;
  }

  function mount() {
    var nav = document.querySelector(".nav");
    if (!nav) return;
    var cur = current();

    /* 清理旧注入，保证幂等 */
    var oldTip = document.getElementById("wj-nav-tip");
    if (oldTip) oldTip.remove();
    var oldExit = document.getElementById("wj-nav-exit");
    if (oldExit) oldExit.remove();

    /* 确保侧栏有「创作看板」入口（幂等） */
    var dash = nav.querySelector("a[data-wj-dashboard]");
    if (!dash) {
      dash = document.createElement("a");
      dash.setAttribute("href", "/studio/drama/dashboard");
      dash.setAttribute("data-wj-dashboard", "1");
      dash.innerHTML = '<span class="nav-icon">◧</span>创作看板';
      var path = (location.pathname || "").replace(/\/+$/, "");
      if (path === "/studio/drama/dashboard") dash.className = "active";
      nav.insertBefore(dash, nav.firstChild);
    }

    /* 看板左侧始终展示全部菜单，不因未选剧本而隐藏，也不提供退出跳转。 */
    var currentPath = (location.pathname || "").replace(/\/+$/, "");
    var showAll = showFullNav();
    Array.prototype.slice.call(nav.querySelectorAll("a")).forEach(function (a) {
      var href = String(a.getAttribute("href") || "").replace(/\/+$/, "");
      var isCurrentPage = href && href === currentPath;
      if (isWorkflowHref(a.getAttribute("href"))) a.style.display = (showAll || cur || isCurrentPage) ? "" : "none";
    });
    Array.prototype.slice.call(nav.querySelectorAll(".nav-group")).forEach(function (group) {
      var links = Array.prototype.slice.call(group.querySelectorAll("a"));
      var visible = links.some(function (a) { return a.style.display !== "none"; });
      group.style.display = visible ? "" : "none";
    });

    if (showAll) return;
    var tip = document.createElement("div");
    tip.id = "wj-nav-tip";
    tip.style.cssText = "font-size:11px;line-height:1.7;color:#6b7fa8;padding:10px 14px 4px;";
    if (cur) {
      tip.innerHTML = "当前剧本：<b style=\"color:#9db8e8\">" + esc(cur.name) + "</b>";
    } else {
      tip.textContent = "请先在「剧本创作」中选择一个剧本，解锁创作菜单。";
    }
    nav.insertAdjacentElement("afterend", tip);
  }

  window.WJNav = {
    current: current,
    enterScript: enterScript,
    exitScript: exitScript,
    mount: mount,
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mount);
  } else {
    mount();
  }
})();
