(function () {
  var dash = document.getElementById("wj-dash");
  if (!dash) return;
  var slot = document.createElement("div");
  slot.id = "wj-script-slot";
  slot.hidden = true;
  dash.insertAdjacentElement("afterend", slot);
  var cache = {};
  var names = { bible: "剧本管理", world: "人物场景道具" };
  var urls = {
    bible: "/studio/drama/script-bible",
    world: "/studio/drama/script-world"
  };
  var currentView = "";

  function crumb(text) {
    var node = document.querySelector(".crumb b");
    if (node) node.textContent = text;
  }

  function mark(view) {
    var board = document.querySelector("a[data-wj-dashboard]");
    if (board) board.classList.toggle("active", !view);
    document.querySelectorAll(".nav [data-dash-view]").forEach(function (link) {
      link.classList.toggle("active", link.getAttribute("data-dash-view") === view);
    });
    var parent = document.querySelector(".nav-parent");
    if (parent) parent.classList.toggle("active", !!view);
  }

  function showBoard() {
    if (window.WJScriptManage) WJScriptManage.close();
    currentView = "";
    slot.hidden = true;
    dash.hidden = false;
    mark("");
    crumb("短剧创作看板");
  }

  function extractTemplate(text) {
    var doc = new DOMParser().parseFromString(text, "text/html");
    var tpl = doc.getElementById("drama-page-template");
    return tpl ? tpl.innerHTML : "";
  }

  function showView(view) {
    if (window.WJScriptManage) WJScriptManage.close();
    currentView = view;
    dash.hidden = true;
    slot.hidden = false;
    mark(view);
    crumb(names[view] || "剧本管理");
    function render(html) {
      slot.innerHTML = html;
      if (window.WJScriptManage) WJScriptManage.mount(slot);
      var scroller = document.querySelector(".main");
      if (scroller) scroller.scrollTop = 0;
      window.scrollTo(0, 0);
    }
    if (cache[view]) {
      render(cache[view]);
      return;
    }
    slot.innerHTML = '<p class="note">正在打开…</p>';
    fetch(urls[view], { cache: "no-cache" }).then(function (response) {
      return response.text();
    }).then(function (text) {
      cache[view] = extractTemplate(text);
      if (!slot.hidden && currentView === view) render(cache[view]);
    });
  }

  if (new URLSearchParams(location.search).get("view") === "world") showView("world");
  var nav = document.querySelector(".nav");
  if (nav) {
    nav.addEventListener("click", function (event) {
      var link = event.target.closest("[data-dash-view]");
      if (!link) return;
      event.preventDefault();
      showView(link.getAttribute("data-dash-view"));
    });
  }
  var board = document.querySelector("a[data-wj-dashboard]");
  if (board) {
    board.addEventListener("click", function (event) {
      var path = (location.pathname || "").replace(/\/+$/, "");
      if (path !== "/studio/drama/dashboard") return;
      event.preventDefault();
      showBoard();
    });
  }
})();
