(function () {
  const ICONS = {
    console:
      '<rect x="3.5" y="3.5" width="7" height="7" rx="1.2"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.2"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.2"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.2"/>',
    assets:
      '<path d="M3.5 7.5a2 2 0 0 1 2-2h3.6l2 2h7.4a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/><circle cx="9" cy="13" r="2.2"/><path d="M11 15l2.6 2.2"/>',
    drama:
      '<path d="M4 9h16"/><rect x="4" y="9" width="16" height="10.5" rx="1.8"/><path d="M8.5 3.5 11 9M13.5 3.5 16 9M11 13.8v3.4l3-1.7z"/>',
    workflows:
      '<circle cx="5.5" cy="6" r="2"/><circle cx="18.5" cy="12" r="2"/><circle cx="5.5" cy="18" r="2"/><path d="M7.5 6h4.5a4 4 0 0 1 4 4"/><path d="M16 14.5a4 4 0 0 1-4 3.5H7.5"/>',
    comfy:
      '<path d="M12 3.2l7.5 4.3v8.9L12 20.8 4.5 16.4V7.5z"/><path d="M12 3.2v8.7M12 11.9l7.3 4.2M12 11.9L4.7 16.1"/>',
    models:
      '<rect x="7.5" y="7.5" width="9" height="9" rx="1.6"/><path d="M9.5 3.5v2M14.5 3.5v2M9.5 18.5v2M14.5 18.5v2M3.5 9.5h2M3.5 14.5h2M18.5 9.5h2M18.5 14.5h2"/>',
    ops:
      '<path d="M14.4 6.6a3.8 3.8 0 0 1-5.1 5.1L5 16v3h3l4.3-4.3a3.8 3.8 0 0 1 5.1-5.1l-2.3 2.3-2-2z"/>',
    monitor:
      '<path d="M3.5 12h3.8l2.4 6.5 4.2-13 2.4 6.5h4.2"/>',
  };

  const ITEMS = [
    { key: "console", label: "控制台", href: "/" },
    { key: "assets", label: "资产中心", href: "/studio/assets" },
    { key: "workflows", label: "工作流", href: "/studio/workflows" },
    { key: "comfy", label: "ComfyUI", href: "/studio/comfyui" },
    { key: "drama", label: "视频", href: "/studio/drama/script" },
    { key: "models", label: "AI 模型", href: "/studio/models" },
    { key: "ops", label: "运维", href: "/studio/ops" },
    { key: "monitor", label: "监控", href: "/studio/monitor" },
  ];

  function currentKey() {
    const path = (location.pathname || "/").replace(/\/+$/, "") || "/";
    if (path === "/") return "console";
    if (path.startsWith("/studio/assets")) return "assets";
    if (path.startsWith("/studio/drama")) return "drama";
    if (path === "/studio/comfyui") return "comfy";
    const match = path.match(/^\/studio\/(workflows|models|ops|monitor)$/);
    return match ? match[1] : "";
  }

  const STORAGE_KEY = "aiuebridge.rail.collapsed";

  function mount(el) {
    if (!el) return;
    const active = currentKey();
    const collapsed = localStorage.getItem(STORAGE_KEY) === "1";
    document.body.classList.toggle("rail-collapsed", collapsed);
    el.innerHTML = `
      <nav class="rail" aria-label="全局导航">
        ${ITEMS.map(
          (item) => `<a class="rail-item${item.key === active ? " active" : ""}" href="${item.href}" title="${item.label}" ${item.key === active ? 'aria-current="page"' : ""}>
            <span class="rail-icon"><svg viewBox="0 0 24 24" aria-hidden="true">${ICONS[item.key]}</svg></span>
            <span class="rail-label">${item.label}</span>
          </a>`
        ).join("")}
      </nav>
      <button class="rail-toggle" id="rail-toggle" type="button" aria-expanded="${!collapsed}" title="${collapsed ? "展开侧栏" : "折叠侧栏"}">
        <span class="rail-icon"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14.5 6.5 9 12l5.5 5.5"/><path d="M19 5v14"/></svg></span>
        <span class="rail-toggle-label">收起侧栏</span>
      </button>`;

    const toggle = el.querySelector("#rail-toggle");
    toggle.addEventListener("click", () => {
      const next = !document.body.classList.contains("rail-collapsed");
      document.body.classList.toggle("rail-collapsed", next);
      localStorage.setItem(STORAGE_KEY, next ? "1" : "0");
      toggle.setAttribute("aria-expanded", String(!next));
      toggle.setAttribute("title", next ? "展开侧栏" : "折叠侧栏");
    });
  }

  window.GlobalNav = { mount };
})();
