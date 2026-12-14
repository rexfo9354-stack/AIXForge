const Studio = (() => {
  const page = document.body.dataset.page;

  function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[ch]));
  }

  async function request(path, options) {
    const response = await fetch(path, options);
    const body = await response.json().catch(() => ({}));
    if (!response.ok || body.success === false) {
      const error = new Error(body.message || response.statusText);
      error.code = body.error_code;
      throw error;
    }
    return body;
  }

  const REVIEW_JSON_HEADERS = { "Content-Type": "application/json" };
  async function postReview(assetId, decision, reason) {
    return request("/api/v1/assets/" + encodeURIComponent(assetId) + "/review", {
      method: "POST",
      headers: REVIEW_JSON_HEADERS,
      body: JSON.stringify({ decision, reason: reason || null, reviewer: "studio-assets" }),
    });
  }

  async function postBatchReview(assetIds, decision, reason) {
    return request("/api/v1/assets/review/batch", {
      method: "POST",
      headers: REVIEW_JSON_HEADERS,
      body: JSON.stringify({
        asset_ids: assetIds,
        decision,
        reason: reason || null,
        reviewer: "studio-assets",
      }),
    });
  }

  async function postBatchDelete(assetIds, reason) {
    return request("/api/v1/assets/delete/batch", {
      method: "POST",
      headers: REVIEW_JSON_HEADERS,
      body: JSON.stringify({
        asset_ids: assetIds,
        reason: reason || null,
        confirm: true,
      }),
    });
  }

  function flash(message, tone = "ok") {
    const host = document.getElementById("results") || document.body;
    const node = document.createElement("div");
    node.className = `review-toast ${tone}`;
    node.textContent = message;
    host.prepend(node);
    setTimeout(() => node.remove(), 5000);
  }

  const STATUS_LABEL = {
    PENDING_REVIEW: "待审核",
    APPROVED: "已通过",
    REJECTED: "已驳回",
  };
  const TYPE_LABEL = {
    TEXTURE: "贴图与材质",
    IMAGE: "图片",
    MODEL: "模型",
    MATERIAL: "材质",
    VIDEO: "视频",
    AUDIO: "音频",
  };

  function labelStatus(status) {
    return STATUS_LABEL[status] || status || "—";
  }

  function labelType(type) {
    return TYPE_LABEL[type] || type || "资产";
  }

  function badge(status) {
    const bad = status === "REJECTED" || status === "FAILED";
    const ok = status === "APPROVED" || status === "SUCCEEDED";
    return `<span class="badge ${ok ? "ok" : bad ? "bad" : ""}">${esc(labelStatus(status))}</span>`;
  }

  function prettyName(name) {
    const text = String(name || "").replace(/_+/g, " ").replace(/\s+/g, " ").trim();
    return text || "未命名";
  }

  function statusTone(status) {
    if (status === "APPROVED" || status === "SUCCEEDED") return "ok";
    if (status === "REJECTED" || status === "FAILED") return "bad";
    return "wait";
  }

  const TOP_CAT = {
    "3d-assets": "3D资产",
    "asphalt-bitumen": "沥青",
    "brick-block": "砖块",
    ceramic: "陶瓷",
    concrete: "混凝土",
    glass: "玻璃",
    "ground-terrain": "地面",
    metal: "金属",
    organic: "有机",
    "paper-card": "纸张",
    "plastic-rubber": "塑料与橡胶",
    stone: "石材",
    "textiles-leather": "织物与皮革",
    wood: "木材",
  };

  function sharedBrand(href = "/") {
    return `<a class="fab-logo" href="${esc(href)}" title="返回 AIUEBridge 控制台">
      <span class="fab-mark"></span>
      <span class="fab-brand"><b>AIUEBridge</b><small>Studio · 资产中心</small></span>
    </a>`;
  }

  function sharedNav(active = "assets") {
    return `<nav class="fab-nav" aria-label="主导航">
      <a href="/" ${active === "console" ? 'aria-current="page"' : ""}>控制台</a>
      <a href="/studio/assets" ${active === "assets" ? 'aria-current="page"' : ""}>资产中心</a>
      <a href="/studio/workflows" ${active === "workflows" ? 'aria-current="page"' : ""}>工作流</a>
      <a href="/studio/comfyui" ${active === "comfy" ? 'aria-current="page"' : ""}>ComfyUI</a>
      <a href="/studio/models" ${active === "models" ? 'aria-current="page"' : ""}>AI 模型</a>
      <a href="/studio/ops" ${active === "ops" ? 'aria-current="page"' : ""}>运维</a>
      <a href="/studio/monitor" ${active === "monitor" ? 'aria-current="page"' : ""}>监控</a>
    </nav>`;
  }

  function header(query) {
    const active = page === "assets" || page === "asset" || page === "texture-set" ? "assets" : "console";
    return `
      <header class="fab-header">
        ${sharedBrand("/")}
        ${sharedNav(active)}
        <form class="fab-search" id="header-search" role="search">
          <input id="f-query" type="search" placeholder="搜索名称、材质或编号" value="${esc(query || "")}" autocomplete="off" aria-label="搜索资产">
        </form>
      </header>`;
  }

  function bindSearch(onLocal) {
    const form = document.getElementById("header-search");
    if (!form) return;
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const value = document.getElementById("f-query").value.trim();
      if (onLocal) onLocal(value);
      else location.href = "/studio/assets?q=" + encodeURIComponent(value);
    });
  }

  function modelPosterUrl(item) {
    if (item.preview_url) return item.preview_url;
    if (item.model_url && item.asset_id) {
      return "/api/v1/assets/" + encodeURIComponent(item.asset_id) + "/thumbnail";
    }
    return "";
  }
  const posterFallbackHtml = `<span class="model-thumb-poster model-thumb-placeholder">3D</span>`;
  function modelThumbFallback(img) {
    if (!img || !img.parentNode) return;
    const span = document.createElement("span");
    span.className = "model-thumb-poster model-thumb-placeholder";
    span.textContent = "3D";
    img.parentNode.replaceChild(span, img);
  }
  window.modelThumbFallback = modelThumbFallback;
  function modelThumbHtml(item) {
    const url = modelPosterUrl(item);
    const poster = url
      ? `<img class="model-thumb-poster" src="${esc(url)}" alt="" onerror="window.modelThumbFallback && window.modelThumbFallback(this)">`
      : posterFallbackHtml;
    return `<span class="model-thumb-wrap">${poster}<canvas class="model-thumb" data-model="${esc(item.model_url)}" hidden></canvas></span>`;
  }

  const cardViews = [];
  function disposeCardViews() {
    while (cardViews.length) {
      const view = cardViews.pop();
      cancelAnimationFrame(view.frame);
      view.api.dispose();
    }
  }
  function trimCardViews() {
    while (cardViews.length > 4) {
      const view = cardViews.shift();
      cancelAnimationFrame(view.frame);
      view.api.dispose();
      view.canvas.hidden = true;
      view.canvas.dataset.done = "";
      view.canvas.dataset.queued = "";
      view.canvas.dataset.error = "";
      const poster = view.canvas.parentElement.querySelector(".model-thumb-poster");
      if (poster) poster.hidden = false;
    }
  }
  function mountModelCards() {
    const canvases = [...document.querySelectorAll("canvas.model-thumb")];
    if (!canvases.length) return;
    const pending = [];
    let busy = false;
    const posterOf = (canvas) => canvas.parentElement.querySelector(".model-thumb-poster");
    const showCard = (canvas) => {
      const view = cardViews.find((item) => item.canvas === canvas);
      if (!view) return false;
      canvas.hidden = false;
      const poster = posterOf(canvas);
      if (poster) poster.hidden = true;
      if (!view.frame) {
        const paint = () => {
          view.api.spinBy(0.006, 0);
          view.frame = requestAnimationFrame(paint);
        };
        paint();
      }
      return true;
    };
    const hideCard = (canvas) => {
      const view = cardViews.find((item) => item.canvas === canvas);
      if (view) {
        cancelAnimationFrame(view.frame);
        view.frame = 0;
      }
      canvas.hidden = true;
      const poster = posterOf(canvas);
      if (poster) poster.hidden = false;
    };
    const enqueue = (canvas) => {
      if (showCard(canvas)) return;
      if (canvas.dataset.queued || canvas.dataset.error) return;
      canvas.dataset.queued = "1";
      pending.push(canvas);
      pump();
    };
    canvases.forEach((canvas) => {
      if (canvas.dataset.bound) return;
      canvas.dataset.bound = "1";
      const host = canvas.parentElement;
      host.addEventListener("pointerenter", () => enqueue(canvas));
      host.addEventListener("pointerleave", () => hideCard(canvas));
      host.addEventListener("focusin", () => enqueue(canvas));
      host.addEventListener("focusout", () => hideCard(canvas));
    });
    async function pump() {
      if (busy || !pending.length) return;
      if (!window.THREE || !window.PbrPreview || !window.GLTFLoader) {
        setTimeout(pump, 40);
        return;
      }
      busy = true;
      const canvas = pending.shift();
      try {
        await drawModelCard(canvas);
      } catch (error) {
        canvas.dataset.error = error && error.message ? error.message : "模型预览失败";
      }
      busy = false;
      pump();
    }
    async function drawModelCard(canvas) {
      if (!window.PbrPreview) throw new Error("PbrPreview 没有加载");
      const api = window.PbrPreview.mount(canvas, null, { alpha: true });
      try {
        await api.loadGlb(canvas.dataset.model, "", { transparent: true });
      } catch (error) {
        api.dispose();
        throw error;
      }
      const view = { api, canvas, frame: 0 };
      cardViews.push(view);
      trimCardViews();
      showCard(canvas);
    }
  }

  function shell(title, inner) {
    document.getElementById("app").innerHTML = header("") + `<main class="page"><h1>${esc(title)}</h1>${inner}</main>`;
    bindSearch(null);
  }

  async function showAssets() {
    const initial = new URLSearchParams(location.search);
    const state = {
      asset_type: initial.get("type") || "",
      tag: initial.get("tag") || "",
      query: initial.get("q") || "",
      project_code: initial.get("project") || "",
      review_status: initial.get("status") || "",
      category: initial.get("category") || "",
      view: "grid",
      limit: 24,
      offset: 0,
    };
    document.getElementById("app").innerHTML = `
      <div class="studio-shell">
        <header class="studio-topbar">
          ${sharedBrand("/")}
          <form class="fab-search" id="header-search" role="search">
            <input id="f-query" type="search" placeholder="搜索名称、材质或编号" value="${esc(state.query)}" autocomplete="off" aria-label="搜索资产">
          </form>
        </header>
        <div class="studio-body">
          <aside class="global-rail" id="global-nav" aria-label="全局导航"></aside>
          <aside class="studio-side" id="side"></aside>
          <main class="studio-main" id="results"></main>
        </div>
      </div>`;
    if (window.GlobalNav) window.GlobalNav.mount(document.getElementById("global-nav"));
    bindSearch((value) => {
      state.query = value;
      state.offset = 0;
      load().catch(showError);
    });
    const root = document.getElementById("results");

    async function loadTotals() {
      const key = [state.query, state.tag, state.asset_type, state.project_code].join("|");
      if (state.totalsKey === key && state.totals) return state.totals;
      const codes = [["ALL", ""], ["PENDING_REVIEW", "PENDING_REVIEW"], ["APPROVED", "APPROVED"], ["REJECTED", "REJECTED"]];
      const pairs = await Promise.all(codes.map(async ([name, code]) => {
        const params = new URLSearchParams();
        if (state.query) params.set("query", state.query);
        if (state.tag) params.set("tag", state.tag);
        if (state.asset_type) params.set("asset_type", state.asset_type);
        if (state.project_code) params.set("project_code", state.project_code);
        if (code) params.set("review_status", code);
        params.set("limit", "1");
        try {
          const body = await request("/api/v1/studio/assets?" + params.toString());
          return [name, Number(body.total) || 0];
        } catch {
          return [name, null];
        }
      }));
      state.totals = Object.fromEntries(pairs);
      state.totalsKey = key;
      return state.totals;
    }

    async function load() {
      const params = new URLSearchParams();
      for (const key of ["asset_type", "query", "project_code", "review_status"]) {
        if (state[key]) params.set(key, state[key]);
      }
      if (state.tag) params.set("tag", state.tag);
      if (state.category) params.set("category", state.category);
      params.set("limit", String(state.limit));
      params.set("offset", String(state.offset));
      const totalsPromise = loadTotals();
      const data = await request("/api/v1/studio/assets?" + params.toString());
      const totals = await totalsPromise;
      const assetTotal = Number(data.total) || 0;
      const facets = data.facets || { asset_types: [], tags: [], project_codes: [] };
      disposeCardViews();
      const cards = (data.items || []).map((item) => {
        const thumb = item.model_url
          ? modelThumbHtml(item)
          : item.video_url
          ? `<video muted playsinline preload="metadata" src="${esc(item.video_url)}"></video>`
          : item.audio_url
          ? `<div class="audio-thumb"><span class="audio-glyph">♪</span><span class="audio-wave" aria-hidden="true"></span></div>`
          : item.preview_url
          ? `<img src="${esc(item.preview_url)}" alt="" onerror="this.replaceWith(Object.assign(document.createElement('div'),{className:'empty'}))">`
          : `<div class="empty"></div>`;
        const tone = statusTone(item.review_status);
        const name = prettyName(item.logical_name);
        const width = Number(item.width);
        const height = Number(item.height);
        const size = width >= 1 && height >= 1 && width <= 16384 && height <= 16384 ? `${width}×${height}` : "";
        const sub = [labelType(item.asset_type), item.version ? `v${item.version}` : "", size].filter(Boolean).join(" · ");
        const flag = `<span class="card-flag ${tone}">${esc(labelStatus(item.review_status))}</span>`;
        const copy = `<div class="fab-card-copy"><div class="fab-card-title" title="${esc(item.logical_name)}">${esc(name)}</div><div class="fab-card-sub">${esc(sub)}</div></div>`;
        const pending = item.review_status === "PENDING_REVIEW";
        const selectBox = `<label class="asset-select" title="选择资产"><input type="checkbox" data-asset-select value="${esc(item.asset_id)}" aria-label="选择 ${esc(name)}"></label>`;
        const deleteButton = `<button type="button" class="asset-delete" data-delete-asset="${esc(item.asset_id)}" data-asset-name="${esc(name)}" title="删除资产">删除</button>`;
        const reviewButtons = pending
          ? `<button type="button" data-review="APPROVED" data-asset-id="${esc(item.asset_id)}" title="审核通过">通过</button>
             <button type="button" data-review="REJECTED" data-asset-id="${esc(item.asset_id)}" title="驳回审核">驳回</button>`
          : "";
        const actions = `<div class="card-review" role="group" aria-label="操作 ${esc(name)}">${reviewButtons}${deleteButton}</div>`;
        const href = `/studio/assets/${esc(item.asset_id)}`;
        if (state.view === "list") {
          return `<div class="fab-row asset-review-row asset-manage-row">
            ${selectBox}
            <a class="fab-row-link" href="${href}"><div class="fab-thumb">${thumb}</div>${copy}${flag}</a>
            ${actions}
          </div>`;
        }
        return `<div class="fab-card asset-review-card asset-manage-card">
          ${selectBox}
          <a class="fab-card-link" href="${href}"><div class="fab-thumb">${thumb}${flag}</div>${copy}</a>
          ${actions}
        </div>`;
      }).join("") || `<div class="empty-state"><strong>${state.category ? "这个类目还没有资产" : "没有匹配的资产"}</strong><span>${state.category ? "换一个类目，或先在控制台生成贴图。" : "换个关键词，或到控制台生成、导入贴图。"}</span></div>`;
      let heading = state.category ? categoryTrail(state.category) : (state.query ? `“${state.query}”` : "全部资产");
      if (!state.category && !state.query) {
        const parts = [];
        if (state.asset_type) parts.push(labelType(state.asset_type));
        if (state.review_status) parts.push(labelStatus(state.review_status));
        if (parts.length) heading = parts.join(" · ");
      }
      const countText = (key) => totals[key] == null ? "—" : String(totals[key]);
      const stat = (label, value, tone, hint) => `<button type="button" class="stat-card ${tone}" data-value="${esc(value)}" ${state.review_status === value ? 'aria-current="true"' : ""}><span class="stat-label">${esc(label)}</span><strong>${countText(value || "ALL")}</strong><span class="stat-hint">${esc(hint)}</span></button>`;
      const range = data.total ? `${state.offset + 1}–${Math.min(state.offset + state.limit, data.total)} / ${data.total}` : "0 项";
      const libraryTotal = totals.ALL == null ? assetTotal : totals.ALL;
      const tags = facets.tags || [];
      const assetTypes = facets.asset_types || [];
      const pendingCount = totals.PENDING_REVIEW == null
        ? (data.items || []).filter((item) => item.review_status === "PENDING_REVIEW").length
        : Number(totals.PENDING_REVIEW) || 0;
      const reviewBar = pendingCount > 0 ? `
        <div class="review-bar" id="review-bar">
          <span class="review-count">待审核 <b>${pendingCount}</b></span>
          <input id="review-reason" type="text" maxlength="1000" placeholder="审核备注 / 驳回原因（可选）" aria-label="审核备注">
          <button type="button" data-bulk-review="APPROVED">全部通过</button>
          <button type="button" data-bulk-review="REJECTED">全部驳回</button>
          <span class="review-hint">按当前关键词、类型与类目筛选</span>
        </div>` : "";
      const selectionBar = `
        <div class="selection-bar" id="selection-bar" hidden>
          <span class="selection-count">已选择 <b id="selected-count">0</b> 项</span>
          <input id="delete-reason" type="text" maxlength="1000" placeholder="删除原因（可选）" aria-label="删除原因">
          <button type="button" id="delete-selected" data-delete-selected>删除所选</button>
          <button type="button" id="clear-selection" data-clear-selection>取消选择</button>
        </div>`;
      document.getElementById("side").innerHTML = `
        <p class="side-kicker">浏览</p>
        <button type="button" class="side-all" ${!state.category ? 'aria-current="true"' : ""} data-key="category" data-value=""><span class="tree-label">全部资产</span><span class="fab-count">${libraryTotal}</span></button>
        <p class="side-kicker">类目</p>
        <div class="cat-tree">${renderCategories(window.TEXTURE_CATEGORIES || [], "", 0)}</div>
        <div class="side-card">
          <strong>导入 UE</strong>
          <p>审核通过的贴图可以在详情页导入。</p>
          <a href="/">打开控制台</a>
        </div>`;
      root.innerHTML = `
        <header class="page-head">
          <div class="page-head-main">
            <nav class="breadcrumb"><a href="/studio/assets">资产中心</a><span>/</span><b>${esc(heading)}</b></nav>
            <h1>${esc(heading)}</h1>
            <p>按类型与材质浏览。审核通过后可以导入 UE，预览只在浏览器里查看。</p>
          </div>
          <div class="page-head-actions">
            <div class="view-switch" role="group" aria-label="视图">
              <button type="button" id="view-grid" aria-pressed="${state.view === "grid"}">网格</button>
              <button type="button" id="view-list" aria-pressed="${state.view === "list"}">列表</button>
            </div>
          </div>
        </header>
        <section class="filter-zone" id="status-chips">
          <div class="kpi-row">
            ${stat("全部资产", "", "tone-cyan", "当前库内资产")}
            ${stat("待审核", "PENDING_REVIEW", "tone-purple", "还不能导入 UE")}
            ${stat("已通过", "APPROVED", "tone-green", "可以导入 UE")}
            ${stat("已驳回", "REJECTED", "tone-blue", "需要重新处理")}
          </div>
          ${assetTypes.length > 1 ? `<div class="tag-row"><span class="tag-label">类型</span>${assetTypes.map((code) => `<button type="button" class="tag-chip" data-filter="type" data-value="${esc(code)}" ${state.asset_type === code ? 'aria-current="true"' : ""}>${esc(labelType(code))}</button>`).join("")}</div>` : ""}
          ${tags.length ? `<div class="tag-row"><span class="tag-label">标签</span>${tags.map((code) => `<button type="button" class="tag-chip" data-filter="tag" data-value="${esc(code)}" ${state.tag === code ? 'aria-current="true"' : ""}>${esc(code)}</button>`).join("")}</div>` : ""}
        </section>
        <section class="panel library-panel">
          <div class="panel-head">
            <div class="panel-title">资产列表</div>
            <span class="result-count">${esc(range)}</span>
          </div>
          ${selectionBar}
          ${reviewBar}
          <div class="${state.view === "grid" ? "fab-grid" : "fab-list"}">${cards}</div>
          ${data.total > state.limit ? `<div class="pager"><button type="button" id="prev" ${state.offset <= 0 ? "disabled" : ""}>上一页</button><button type="button" id="next" ${state.offset + state.limit >= data.total ? "disabled" : ""}>下一页</button></div>` : ""}
        </section>`;
      mountModelCards();
      function categoryTrail(slugPath) {
        const names = [];
        let nodes = window.TEXTURE_CATEGORIES || [];
        for (const slug of slugPath.split("/")) {
          const node = nodes.find((item) => item.slug === slug);
          if (!node) return slugPath;
          names.push((names.length === 0 && TOP_CAT[node.slug]) || node.name);
          nodes = node.children || [];
        }
        return names.join(" › ");
      }
      function categoryCount(path) {
        const counts = data.category_counts || {};
        let total = 0;
        for (const [key, value] of Object.entries(counts)) {
          if (key === path || key.startsWith(path + "/")) total += Number(value) || 0;
        }
        return total;
      }
      function renderCategories(nodes, parent, depth) {
        return nodes.map((node) => {
          const path = parent ? `${parent}/${node.slug}` : node.slug;
          const open = Boolean(state.category) && (state.category === path || state.category.startsWith(path + "/"));
          const children = open && node.children ? renderCategories(node.children, path, depth + 1) : "";
          const label = (depth === 0 && TOP_CAT[node.slug]) || node.name;
          const count = categoryCount(path);
          const caret = node.children && node.children.length ? `<span class="tree-caret"></span>` : `<span class="tree-caret tree-caret-empty"></span>`;
          return `<button type="button" data-key="category" data-value="${esc(path)}" title="${esc(node.name)}" style="padding-left:${8 + depth * 14}px" ${state.category === path ? 'aria-current="true"' : ""} class="${open ? "cat-open" : ""}">${caret}<span class="tree-label">${esc(label)}</span>${count ? `<span class="fab-count">${count}</span>` : ""}</button>${children}`;
        }).join("");
      }
      document.getElementById("side").onclick = (event) => {
        const button = event.target.closest("button");
        if (!button || !button.dataset.key) return;
        state[button.dataset.key] = button.dataset.value || "";
        state.offset = 0;
        load().catch(showError);
      };
      document.getElementById("status-chips").onclick = (event) => {
        const button = event.target.closest("button");
        if (!button) return;
        if (button.dataset.filter === "tag") {
          state.tag = state.tag === button.dataset.value ? "" : button.dataset.value;
        } else if (button.dataset.filter === "type") {
          state.asset_type = state.asset_type === button.dataset.value ? "" : button.dataset.value;
        } else {
          state.review_status = button.dataset.value || "";
        }
        state.offset = 0;
        load().catch(showError);
      };
      document.getElementById("view-grid").onclick = () => { state.view = "grid"; load().catch(showError); };
      document.getElementById("view-list").onclick = () => { state.view = "list"; load().catch(showError); };
      const prev = document.getElementById("prev");
      const next = document.getElementById("next");
      if (prev) prev.onclick = () => { state.offset = Math.max(0, state.offset - state.limit); load().catch(showError); };
      if (next) next.onclick = () => { state.offset += state.limit; load().catch(showError); };

      async function collectPendingIds() {
        const params = new URLSearchParams();
        if (state.query) params.set("query", state.query);
        if (state.tag) params.set("tag", state.tag);
        if (state.asset_type) params.set("asset_type", state.asset_type);
        if (state.project_code) params.set("project_code", state.project_code);
        if (state.category) params.set("category", state.category);
        params.set("review_status", "PENDING_REVIEW");
        params.set("limit", "200");
        const ids = [];
        let offset = 0;
        while (true) {
          params.set("offset", String(offset));
          const page = await request("/api/v1/studio/assets?" + params.toString());
          const items = page.items || [];
          for (const item of items) {
            if (item.review_status === "PENDING_REVIEW" && !ids.includes(item.asset_id)) {
              ids.push(item.asset_id);
            }
          }
          offset += items.length;
          const total = Number(page.total) || 0;
          if (!items.length || offset >= total) break;
        }
        return ids;
      }

      function selectedIds() {
        return [...root.querySelectorAll("input[data-asset-select]:checked")].map((input) => input.value);
      }

      function updateSelectionBar() {
        const bar = document.getElementById("selection-bar");
        if (!bar) return;
        const ids = selectedIds();
        bar.hidden = ids.length === 0;
        const count = document.getElementById("selected-count");
        if (count) count.textContent = String(ids.length);
      }

      root.onchange = (event) => {
        if (event.target && event.target.matches("input[data-asset-select]")) updateSelectionBar();
      };

      async function deleteAssets(ids, reason) {
        if (!ids.length) return;
        const buttons = [...root.querySelectorAll("button[data-delete-asset], button[data-delete-selected], button[data-review], button[data-bulk-review]")];
        buttons.forEach((button) => { button.disabled = true; });
        try {
          let result;
          if (ids.length === 1) {
            const query = new URLSearchParams({ confirm: "true" });
            if (reason) query.set("reason", reason);
            await request(`/api/v1/assets/${encodeURIComponent(ids[0])}?${query.toString()}`, { method: "DELETE" });
            result = { succeeded: 1, failed: [] };
          } else {
            result = await postBatchDelete(ids, reason);
          }
          const failed = result.failed || [];
          const succeeded = Number(result.succeeded) || (failed.length ? 0 : ids.length);
          state.offset = 0;
          await load();
          if (failed.length) {
            flash(`删除完成：成功 ${succeeded}，失败 ${failed.length}（${failed.map((item) => item.message).join("；")}）`, "warn");
          } else {
            flash(`已删除 ${succeeded} 项资产`, "ok");
          }
        } catch (error) {
          showError(error);
        } finally {
          buttons.forEach((button) => { button.disabled = false; });
        }
      }

      async function applyReview(ids, decision, reason) {
        if (!ids.length) {
          flash("当前筛选条件下没有待审核资产", "warn");
          return;
        }
        const buttons = [...root.querySelectorAll("button[data-review], button[data-bulk-review]")];
        buttons.forEach((button) => { button.disabled = true; });
        try {
          let result;
          if (ids.length === 1) {
            await postReview(ids[0], decision, reason);
            result = { succeeded: 1, failed: [] };
          } else {
            result = await postBatchReview(ids, decision, reason);
          }
          const failed = result.failed || [];
          const succeeded = Number(result.succeeded) || (failed.length ? 0 : ids.length);
          state.offset = 0;
          await load();
          const verb = decision === "APPROVED" ? "通过" : "驳回";
          if (failed.length) {
            flash(`审核完成：成功 ${succeeded}，失败 ${failed.length}（${failed.map((item) => item.message).join("；")}）`, "warn");
          } else {
            flash(`已${verb} ${succeeded} 项资产`, "ok");
          }
        } catch (error) {
          showError(error);
        } finally {
          buttons.forEach((button) => { button.disabled = false; });
        }
      }

      root.onclick = async (event) => {
        const singleDelete = event.target.closest("button[data-delete-asset]");
        if (singleDelete) {
          event.preventDefault();
          event.stopPropagation();
          const name = singleDelete.dataset.assetName || "该资产";
          if (!window.confirm(`确定删除「${name}」吗？\n删除后资产将从资产中心隐藏。`)) return;
          await deleteAssets([singleDelete.dataset.deleteAsset], `资产中心单选删除：${name}`);
          return;
        }
        const bulkDelete = event.target.closest("button[data-delete-selected]");
        if (bulkDelete) {
          event.preventDefault();
          event.stopPropagation();
          const ids = selectedIds();
          if (!ids.length) return;
          if (!window.confirm(`确定删除选中的 ${ids.length} 项资产吗？\n删除后资产将从资产中心隐藏。`)) return;
          const reason = (document.getElementById("delete-reason")?.value || "").trim()
            || `资产中心批量删除 ${ids.length} 项`;
          await deleteAssets(ids, reason);
          return;
        }
        const clearSelection = event.target.closest("button[data-clear-selection]");
        if (clearSelection) {
          event.preventDefault();
          event.stopPropagation();
          root.querySelectorAll("input[data-asset-select]").forEach((input) => { input.checked = false; });
          updateSelectionBar();
          return;
        }
        const single = event.target.closest("button[data-review]");
        if (single) {
          event.preventDefault();
          event.stopPropagation();
          const reason = (document.getElementById("review-reason")?.value || "").trim();
          await applyReview([single.dataset.assetId], single.dataset.review, reason);
          return;
        }
        const bulk = event.target.closest("button[data-bulk-review]");
        if (bulk) {
          event.preventDefault();
          event.stopPropagation();
          const reason = (document.getElementById("review-reason")?.value || "").trim();
          try {
            await applyReview(await collectPendingIds(), bulk.dataset.bulkReview, reason);
          } catch (error) {
            showError(error);
          }
        }
      };
      mountModelCards();
    }
    await load();
  }

  function showError(error) {
    const main = document.querySelector("#results") || document.querySelector(".page") || document.body;
    const node = document.createElement("p");
    node.className = "error";
    node.textContent = error.message || String(error);
    main.prepend(node);
  }

  async function showAsset() {
    const assetId = decodeURIComponent(location.pathname.split("/").pop());
    const [data, library] = await Promise.all([
      request("/api/v1/studio/assets/" + encodeURIComponent(assetId)),
      request("/api/v1/studio/assets?limit=12").catch(() => ({ items: [] })),
    ]);
    const asset = data.asset;
    const provenance = data.provenance || {};
    const similar = (library.items || []).filter((item) => item.asset_id !== asset.asset_id).slice(0, 7);
    const preview = asset.preview_url || "";
    const modelUrl = asset.model_url || "";
    const posterUrl = preview || modelPosterUrl(asset);
    const videoUrl = asset.video_url || "";
    const audioUrl = asset.audio_url || "";
    const detailWidth = Number(asset.width);
    const detailHeight = Number(asset.height);
    const detailSize = detailWidth >= 1 && detailHeight >= 1 && detailWidth <= 16384 && detailHeight <= 16384 ? `${detailWidth}×${detailHeight}` : "";
    document.getElementById("app").innerHTML = `
      <div class="asset-page${modelUrl ? " is-model" : ""}${videoUrl ? " is-video" : ""}${audioUrl ? " is-audio" : ""}">
        <div class="studio-body asset-shell">
          <aside class="global-rail" id="global-nav" aria-label="全局导航"></aside>
          <div class="asset-main">
            <header class="dash-top asset-topbar">
              ${sharedBrand("/")}
              <nav class="crumbs" aria-label="面包屑导航">
                <a href="/studio/assets">资产中心</a>
                <span class="crumb-sep" aria-hidden="true">/</span>
                <span class="crumb-current" aria-current="page" title="${esc(asset.logical_name)}">${esc(prettyName(asset.logical_name))}</span>
              </nav>
              <form class="fab-search" id="header-search" role="search">
                <input id="f-query" type="search" placeholder="搜索名称、材质或编号" autocomplete="off" aria-label="搜索资产">
              </form>
            </header>
            <div class="asset-split">
          <div class="asset-view">
            <div class="asset-top">
              <a href="/studio/assets">浏览</a>
              <h1 title="${esc(asset.logical_name)}">${esc(prettyName(asset.logical_name))}</h1>
              <span class="muted">v${esc(asset.version)} · ${esc(labelStatus(asset.review_status))}${asset.format ? ` · ${esc(asset.format)}` : ""}${detailSize ? ` · ${esc(detailSize)}` : ""}</span>
              ${String(asset.asset_type).toUpperCase() === "MODEL" ? `<p class="muted" id="blender-scene-status"></p>` : ""}
              <div class="actions">
                ${String(asset.asset_type).toUpperCase() === "MODEL" ? `<button type="button" class="secondary" id="blender-scene">导入到 Blender 场景</button>` : ""}
                <button type="button" class="primary" id="ue-import">导入到 UE</button>
              </div>
            </div>
            <div class="asset-stage" id="stage">
              ${modelUrl ? `<div class="model-poster" id="model-poster">${posterUrl ? `<img src="${esc(posterUrl)}" alt="模型预览" onerror="this.style.display='none'">` : `<svg class="model-placeholder" viewBox="0 0 240 180" role="img" aria-label="3D 模型占位图"><path d="M120 24 L192 66 L192 132 L120 174 L48 132 L48 66 Z" fill="#1b2430" stroke="#5b7899" stroke-width="2"/><path d="M120 24 L120 96 M120 96 L192 66 M120 96 L48 66 M120 96 L120 174" fill="none" stroke="#5b7899" stroke-width="2"/></svg>`}<span class="model-hover-hint">悬停加载 3D · 拖拽旋转 · 滚轮缩放</span></div><canvas id="pbr" hidden></canvas>` : videoUrl ? `<video id="flat-view" controls playsinline src="${esc(videoUrl)}"></video><canvas id="pbr" hidden></canvas>` : audioUrl ? `<audio id="flat-view" controls preload="metadata" src="${esc(audioUrl)}"></audio><canvas id="pbr" hidden></canvas>` : preview ? `<img id="flat-view" src="${esc(preview)}" alt=""><canvas id="pbr" hidden></canvas>` : `<p class="muted">当前格式不能在浏览器里预览。</p><canvas id="pbr" hidden></canvas>`}
            </div>
            <div class="asset-controls">
              <div class="asset-dock">
                <button type="button" class="mode-3d" id="mode-3d" aria-pressed="false" title="${modelUrl ? "悬停预览区加载 3D，或点击此处加载" : "切换 3D 材质预览"}" ${preview || modelUrl ? "" : "disabled"}>3D</button>
                <button type="button" class="dock-thumb" data-mode="sphere" title="球体"><span class="dock-sphere" style="background-image:url('${esc(posterUrl)}')"></span></button>
                <button type="button" class="dock-thumb is-on" data-mode="flat" title="贴图">${posterUrl ? `<img src="${esc(posterUrl)}" alt="">` : ""}</button>
                <button type="button" class="dock-thumb" data-mode="plane" title="平面">${posterUrl ? `<img src="${esc(posterUrl)}" alt="">` : ""}</button>
              </div>
              <div class="mat-row">
                <button type="button" id="mat-folder-btn">载入材质文件夹</button>
                <input id="mat-folder" type="file" webkitdirectory multiple hidden>
                ${[["BaseColor", "漫反射"], ["Normal", "法线"], ["Roughness", "粗糙度"], ["Height", "置换"]].map(([channel, label]) => `<div class="mat-slot" data-channel="${channel}"><span>${label}</span><b>未设置</b></div>`).join("")}
                <label class="env-pick">环境<select id="env-map">${["ballroom", "brown photostudio", "cape hill", "cannon", "metro noord", "the sky is on fire", "studio small 09", "wide street 01"].map((name) => `<option value="${esc(name)}"${name === "ballroom" ? " selected" : ""}>${esc(name)}</option>`).join("")}</select></label>
                <button type="button" id="mat-clear">清除</button>
                <p id="mat-status" class="muted"></p>
              </div>
            </div>
            <section class="similar-section">
              <div class="similar-head">
                <h2 class="similar-title">相似资产<span class="similar-count">${similar.length}</span></h2>
                <a class="similar-more" href="/studio/assets">查看全部 →</a>
              </div>
              <div class="similar-grid">
                ${similar.map((item) => `<a class="similar-card" href="/studio/assets/${esc(item.asset_id)}" title="${esc(item.logical_name)}">
                  <span class="similar-thumb">${item.model_url ? modelThumbHtml(item) : item.video_url ? `<video muted playsinline preload="metadata" src="${esc(item.video_url)}"></video>` : item.audio_url ? `<span class="audio-thumb audio-thumb-mini">♪</span>` : item.preview_url ? `<img src="${esc(item.preview_url)}" alt="" onerror="this.remove()">` : `<span class="empty"></span>`}${item.format ? `<span class="similar-format">${esc(item.format)}</span>` : ""}</span>
                  <span class="similar-name">${esc(prettyName(item.logical_name))}</span>
                </a>`).join("") || `<p class="muted similar-empty">没有其他资产。</p>`}
              </div>
            </section>
          </div>
          <aside class="asset-meta">
            <div class="meta-head">
              <div class="meta-head-row">
                <span class="meta-title">资产信息</span>
                <span class="badge ${statusTone(asset.review_status)}">${esc(labelStatus(asset.review_status))}</span>
              </div>
              <div class="tabs" id="tabs">
                ${[["Preview", "概览"], ["Versions", "版本"], ["Generation", "生成信息"], ["UE Integration", "UE"], ["History", "历史"]].map(([name, label], index) => `<button type="button" data-tab="${name}" aria-selected="${index === 0}">${label}</button>`).join("")}
              </div>
            </div>
            <section id="tab-body"></section>
          </aside>
            </div>
          </div>
        </div>
      </div>`;
    if (window.GlobalNav) window.GlobalNav.mount(document.getElementById("global-nav"));
    bindSearch(null);
    const ueRuns = [];
    let ueFilter = "ALL";
    const UE_STATUS_LABEL = { RUNNING: "导入中", SUCCEEDED: "已导入", FAILED: "导入失败" };

    const blenderButton = document.getElementById("blender-scene");
    if (blenderButton) {
      blenderButton.onclick = async () => {
        const status = document.getElementById("blender-scene-status");
        blenderButton.disabled = true;
        blenderButton.textContent = "正在打开 Blender…";
        if (status) status.textContent = "正在把当前模型导入 Blender 场景，请稍候…";
        try {
          const result = await request(
            "/api/v1/blender/assets/" + encodeURIComponent(assetId) + "/scene",
            {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ open_gui: true }),
            },
          );
          if (status) {
            status.textContent = result.launched
              ? "已在 Blender 中打开：" + (result.scene_path || "场景已保存")
              : "场景已保存，但未自动打开界面：" + (result.scene_path || "未知路径");
          }
        } catch (error) {
          if (status) status.textContent = "导入 Blender 失败：" + (error.message || error);
        } finally {
          blenderButton.disabled = false;
          blenderButton.textContent = "导入到 Blender 场景";
        }
      };
    }

    function nowLabel() {
      return new Date().toLocaleString("zh-CN", { hour12: false });
    }

    function renderUeSection() {
      const counts = { ALL: ueRuns.length, RUNNING: 0, SUCCEEDED: 0, FAILED: 0 };
      ueRuns.forEach((run) => { counts[run.status] += 1; });
      const rows = ueRuns.filter((run) => ueFilter === "ALL" || run.status === ueFilter);
      const steps = (data.task && data.task.steps) || [];
      return `<p class="muted">沿用现有导入接口。未审核资产会被拒绝。材质创建仍由现有任务步骤完成。</p>
      <div class="tabs ue-status-tabs" id="ue-status-tabs">
        ${[["ALL", "全部"], ["RUNNING", "导入中"], ["SUCCEEDED", "已导入"], ["FAILED", "导入失败"]]
          .map(([key, label]) => `<button type="button" data-ue-filter="${key}" aria-selected="${ueFilter === key}">${label} ${counts[key]}</button>`).join("")}
      </div>
      <div class="ue-runs">
        ${rows.length ? rows.map((run) => `<div class="ue-run">
          <div class="ue-run-head">
            <span class="badge ${run.status === "SUCCEEDED" ? "ok" : run.status === "FAILED" ? "bad" : ""}">${UE_STATUS_LABEL[run.status]}</span>
            <span class="muted">${esc(run.finished_at || run.started_at)}</span>
          </div>
          ${run.object_path ? `<p class="ue-object-path">${esc(run.object_path)}</p>` : ""}
          ${run.message ? `<p class="ue-message">${esc(run.message)}</p>` : ""}
        </div>`).join("") : `<p class="muted">${ueFilter === "ALL" ? "还没有导入记录，点击右上角“导入到 UE”开始。" : "该状态下没有记录。"}</p>`}
      </div>
      ${steps.length ? `<div class="ue-steps">
        <h4>任务步骤</h4>
        ${steps.map((step) => `<p>${esc(step.step_type)} ${badge(step.status)} ${esc(step.output && (step.output.asset_path || step.output.ue_object_path || ""))}</p>`).join("")}
      </div>` : ""}`;
    }

    const sections = {
      Preview: () => `<div class="asset-facts">
        ${[
          ["编号", asset.asset_id],
          ["类型", labelType(asset.asset_type)],
          ["格式", asset.format],
          ["版本", `v${asset.version}`],
          ["分辨率", detailSize || "—"],
          ["来源", asset.source],
          ["创建时间", String(asset.created_at || "").replace("T", " ").slice(0, 19)],
          ["SHA-256", asset.sha256],
        ].map(([label, value]) => `<div class="fact"><span>${esc(label)}</span><b title="${esc(value ?? "")}"${label === "SHA-256" ? ` class="mono"` : ""}>${esc(value || "—")}</b></div>`).join("")}
      </div>
      <p class="asset-facts-hint">${modelUrl ? "模型已在左侧画布中实时渲染，可切换 3D 与贴图模式。" : videoUrl ? "视频在左侧播放器中播放。" : audioUrl ? "音频在左侧播放器中播放。" : preview ? "贴图在左侧预览，可切换球体 / 平面并载入材质。" : "当前格式不能在浏览器里预览。"}</p>`,
      Versions: () => `<table><tr><th>版本</th><th>尺寸</th><th>格式</th><th>SHA-256</th><th>时间</th></tr>${
        (data.versions || []).map((item) => `<tr><td>v${item.version}${item.version_id === asset.version_id ? " 当前" : ""}</td><td>${Number(item.width) > 0 && Number(item.height) > 0 ? `${item.width}×${item.height}` : "—"}</td><td>${esc(item.format)}</td><td class="muted">${esc(item.sha256)}</td><td>${esc(item.created_at)}</td></tr>`).join("")
      }</table>`,
      Generation: () => `<div class="kv">
        ${[
          ["Prompt", provenance.prompt],
          ["Seed", provenance.seed],
          ["Model", provenance.model],
          ["Workflow", provenance.workflow_id],
          ["Workflow Version", provenance.workflow_version],
          ["Task", provenance.task_id],
          ["Prompt ID", provenance.prompt_id],
          ["SHA-256", provenance.sha256],
          ["格式", provenance.format],
          ["分辨率", provenance.width ? `${provenance.width}×${provenance.height}` : ""],
          ["生成时间", provenance.generated_at],
          ["来源", data.source],
        ].map(([label, value]) => `<div>${esc(label)}</div><div>${esc(value ?? "—")}</div>`).join("")}
      </div>`,
      "UE Integration": () => renderUeSection(),
      History: () => (data.events || []).length
        ? (data.events || []).map((event) => `<p>${esc(event.created_at)} · ${esc(event.event_type)} · ${esc(event.message || "")}</p>`).join("")
        : `<p class="muted">这个资产没有关联任务事件。</p>`,
    };
    const body = document.getElementById("tab-body");

    function bindUeFilters() {
      const bar = document.getElementById("ue-status-tabs");
      if (!bar) return;
      bar.addEventListener("click", (event) => {
        const target = event.target.closest("button[data-ue-filter]");
        if (!target) return;
        ueFilter = target.dataset.ueFilter;
        body.innerHTML = sections["UE Integration"]();
        bindUeFilters();
      });
    }

    function select(name) {
      document.querySelectorAll("#tabs button").forEach((button) => {
        button.setAttribute("aria-selected", button.dataset.tab === name ? "true" : "false");
      });
      body.innerHTML = sections[name]();
      if (name === "UE Integration") bindUeFilters();
      const button = document.getElementById("ue-import");
      if (button) {
        button.onclick = async () => {
          button.disabled = true;
          const run = {
            status: "RUNNING",
            started_at: nowLabel(),
            finished_at: "",
            message: "",
            object_path: "",
          };
          ueRuns.unshift(run);
          ueFilter = "ALL";
          select("UE Integration");
          try {
            const result = await request("/api/v1/assets/" + encodeURIComponent(assetId) + "/ue-import", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({}),
            });
            run.status = "SUCCEEDED";
            run.object_path = result.ue_object_path || "";
            run.finished_at = nowLabel();
            if (!run.object_path) run.message = "UE 未返回对象路径，请到编辑器内核对";
            asset.ue_object_path = run.object_path || asset.ue_object_path;
            try {
              const fresh = await request("/api/v1/studio/assets/" + encodeURIComponent(assetId));
              data.task = fresh.task;
              data.events = fresh.events;
            } catch (_) {
              // 详情刷新失败不影响导入结果展示
            }
          } catch (error) {
            run.status = "FAILED";
            run.message = error.message || String(error);
            run.finished_at = nowLabel();
          } finally {
            const trigger = document.getElementById("ue-import");
            if (trigger) trigger.disabled = false;
            if (document.querySelector('#tabs button[data-tab="UE Integration"][aria-selected="true"]')) {
              body.innerHTML = sections["UE Integration"]();
              bindUeFilters();
            }
          }
        };
      }
    }
    document.getElementById("tabs").addEventListener("click", (event) => {
      const button = event.target.closest("button");
      if (button) select(button.dataset.tab);
    });
    select("Preview");

    let previewApi = null;
    let mode = "flat";
    let modelLoading = false;
    let modelLoaded = false;
    const materialSlots = {};
    let normalSpace = "dx";
    const flatView = document.getElementById("flat-view");
    const canvas = document.getElementById("pbr");
    const stage = document.getElementById("stage");
    const poster = document.getElementById("model-poster");
    const matStatus = document.getElementById("mat-status");
    const slotLabels = { BaseColor: "漫反射", Normal: "法线", Roughness: "粗糙度", Height: "置换", Metallic: "金属", AO: "AO" };
    function markMode(next) {
      mode = next;
      document.getElementById("mode-3d").setAttribute("aria-pressed", next === "flat" ? "false" : "true");
      document.querySelectorAll(".dock-thumb").forEach((thumb) => {
        thumb.classList.toggle("is-on", thumb.dataset.mode === next);
      });
    }
    async function showFlat() {
      if (previewApi && !modelLoaded) {
        previewApi.dispose();
        previewApi = null;
      }
      if (flatView) flatView.hidden = false;
      if (poster) poster.hidden = false;
      canvas.hidden = true;
      markMode("flat");
    }

    async function loadModelScene() {
      if (!modelUrl || modelLoading) return;
      if (modelLoaded) {
        poster.hidden = true;
        canvas.hidden = false;
        markMode("3d");
        return;
      }
      modelLoading = true;
      poster.hidden = true;
      canvas.hidden = false;
      if (matStatus) matStatus.textContent = "正在载入 3D 模型…";
      try {
        await ensureThree();
        previewApi = window.PbrPreview.mount(canvas);
        await new Promise((resolve) => requestAnimationFrame(resolve));
        await previewApi.loadGlb(modelUrl, document.getElementById("env-map").value);
        modelLoaded = true;
        markMode("3d");
        if (matStatus) matStatus.textContent = "";
      } catch (error) {
        if (previewApi) {
          previewApi.dispose();
          previewApi = null;
        }
        if (matStatus) matStatus.textContent = "3D 模型加载失败：" + (error && error.message ? error.message : error);
      } finally {
        modelLoading = false;
      }
    }
    function materialMaps() {
      const result = {};
      for (const channel of Object.keys(slotLabels)) {
        const slot = materialSlots[channel];
        if (slot) result[channel] = slot.texture || slot.url;
      }
      if (!result.BaseColor && preview) result.BaseColor = preview;
      return result;
    }
    async function ensureThree() {
      const started = Date.now();
      while (!(window.THREE && window.EXRLoader && window.KTX2Loader && window.GLTFLoader) && Date.now() - started < 8000) {
        await new Promise((resolve) => setTimeout(resolve, 40));
      }
      if (!window.THREE || !window.EXRLoader || !window.KTX2Loader || !window.GLTFLoader) throw new Error("Three r186 没有加载");
    }
    async function showThree(model) {
      await ensureThree();
      const maps = materialMaps();
      if (!window.PbrPreview || !Object.keys(maps).length) return;
      if (flatView) flatView.hidden = true;
      canvas.hidden = false;
      markMode(model);
      document.getElementById("mode-3d").disabled = false;
      document.getElementById("mode-3d").title = "Three r" + window.THREE.REVISION;
      if (!previewApi) previewApi = window.PbrPreview.mount(canvas);
      await new Promise((resolve) => requestAnimationFrame(resolve));
      const plane = model === "plane";
      const hasHeight = Boolean(materialSlots.Height);
      await previewApi.update({
        model: plane ? "plane" : "sphere",
        channel_view: "combined",
        light: "studio",
        background: "mid",
        environment: document.getElementById("env-map").value,
        exposure: 1,
        background_blurriness: 0,
        normal_strength: materialSlots.Normal ? 1 : 0,
        normal_space: normalSpace,
        roughness: materialSlots.Roughness ? 1 : 0.9,
        metallic: materialSlots.Metallic ? 1 : 0,
        height_scale: hasHeight ? 0.08 : 0,
        height_bias: hasHeight ? -0.04 : 0,
        uv_tiling_x: plane ? 3 : 2,
        uv_tiling_y: plane ? 3 : 2,
        rotation_x: plane ? -68 : -18,
        rotation_y: plane ? 18 : 28,
        quality: "full",
        paused: false,
      }, maps);
    }
    document.getElementById("env-map").onchange = () => {
      if (modelUrl) {
        if (modelLoaded && previewApi) {
          previewApi.loadGlb(modelUrl, document.getElementById("env-map").value).catch((error) => setStatus(error.message || "环境贴图加载失败"));
        }
        return;
      }
      const next = mode === "plane" ? "plane" : "sphere";
      showThree(next).catch((error) => setStatus(error.message || "环境贴图加载失败"));
    };
    mountModelCards();
    if (modelUrl) {
      stage.addEventListener("pointerenter", () => { loadModelScene(); });
      poster.addEventListener("click", () => { loadModelScene(); });
      document.getElementById("mode-3d").title = "拖拽旋转，滚轮缩放";
      loadModelScene();
    }
    document.getElementById("mode-3d").onclick = () => {
      if (modelUrl) { loadModelScene(); return; }
      if (mode === "flat") showThree("sphere").catch(showError);
      else showFlat();
    };
    document.querySelector(".asset-dock").addEventListener("click", (event) => {
      const thumb = event.target.closest(".dock-thumb");
      if (!thumb) return;
      if (thumb.dataset.mode === "flat") showFlat();
      else showThree(thumb.dataset.mode).catch(showError);
    });

    function classifyMap(filename) {
      const stem = filename.toLowerCase().replace(/\.[^.]+$/, "");
      const has = (key) => stem.includes(key);
      if (has("nor_gl") || has("normal_gl") || has("nrm_gl")) return { channel: "Normal", space: "gl" };
      if (has("nor_dx") || has("normal_dx") || has("nrm_dx")) return { channel: "Normal", space: "dx" };
      if (has("rough")) return { channel: "Roughness" };
      if (has("disp") || has("height") || has("displacement")) return { channel: "Height" };
      if (has("metal")) return { channel: "Metallic" };
      if (/(^|[_.-])ao([_.-]|$)/.test(stem) || has("ambientocclusion") || has("ambient_occlusion")) return { channel: "AO" };
      if (has("diff") || has("albedo") || has("basecolor") || has("base_color") || has("_color")) return { channel: "BaseColor" };
      if (has("nor") || has("normal") || has("nrm")) return { channel: "Normal", space: "dx" };
      return null;
    }
    function releaseSlot(slot) {
      if (!slot) return;
      if (slot.url) URL.revokeObjectURL(slot.url);
      if (slot.texture) slot.texture.dispose();
    }
    function paintSlots() {
      document.querySelectorAll(".mat-slot").forEach((node) => {
        const slot = materialSlots[node.dataset.channel];
        const label = node.querySelector("b");
        label.textContent = slot ? slot.name : "未设置";
        label.title = slot ? slot.name : "";
      });
    }
    function setStatus(text) {
      const node = document.getElementById("mat-status");
      if (node) node.textContent = text;
    }
    function loadExr(file) {
      return ensureThree().then(() => new Promise((resolve, reject) => {
        if (!window.EXRLoader) {
          reject(new Error("EXR 预览组件没有加载"));
          return;
        }
        const url = URL.createObjectURL(file);
        new window.EXRLoader().load(url, (texture) => {
          URL.revokeObjectURL(url);
          resolve(texture);
        }, undefined, () => {
          URL.revokeObjectURL(url);
          reject(new Error(file.name + " 读取失败"));
        });
      }));
    }
    function expandScalar(texture) {
      const THREE = window.THREE;
      if (!texture || texture.format !== THREE.RedFormat) return texture;
      const image = texture.image;
      const src = image.data;
      const count = image.width * image.height;
      const half = src instanceof Uint16Array;
      const dst = half ? new Uint16Array(count * 4) : new Float32Array(count * 4);
      for (let i = 0; i < count; i += 1) {
        const value = src[i];
        const offset = i * 4;
        dst[offset] = value;
        dst[offset + 1] = value;
        dst[offset + 2] = value;
        dst[offset + 3] = half ? 0x3C00 : 1;
      }
      const next = new THREE.DataTexture(dst, image.width, image.height, THREE.RGBAFormat, texture.type);
      next.flipY = texture.flipY;
      next.magFilter = THREE.LinearFilter;
      next.minFilter = THREE.LinearFilter;
      next.generateMipmaps = false;
      next.needsUpdate = true;
      texture.dispose();
      return next;
    }
    async function assignFile(file, channel, space) {
      setStatus("正在读取 " + file.name);
      await new Promise((resolve) => requestAnimationFrame(resolve));
      releaseSlot(materialSlots[channel]);
      delete materialSlots[channel];
      if (file.name.toLowerCase().endsWith(".exr")) {
        let texture = await loadExr(file);
        if (channel !== "Normal") texture = expandScalar(texture);
        texture.userData.external = true;
        texture.userData.keepSpace = true;
        texture.colorSpace = window.THREE.NoColorSpace || window.THREE.LinearSRGBColorSpace;
        texture.wrapS = window.THREE.RepeatWrapping;
        texture.wrapT = window.THREE.RepeatWrapping;
        materialSlots[channel] = { name: file.name, texture };
      } else {
        materialSlots[channel] = { name: file.name, url: URL.createObjectURL(file) };
      }
      if (channel === "Normal" && space) normalSpace = space;
    }
    document.getElementById("mat-folder-btn").onclick = () => document.getElementById("mat-folder").click();
    document.getElementById("mat-folder").onchange = async (event) => {
      const files = [...event.target.files];
      event.target.value = "";
      const unknown = [];
      try {
        for (const file of files) {
          const found = classifyMap(file.name);
          if (!found) {
            unknown.push(file.name);
            continue;
          }
          await assignFile(file, found.channel, found.space);
        }
        paintSlots();
        const names = Object.entries(materialSlots).map(([channel, slot]) => `${slotLabels[channel] || channel} ${slot.name}`);
        const spaceNote = materialSlots.Normal ? (normalSpace === "gl" ? "，法线按 OpenGL" : "，法线按 DirectX") : "";
        setStatus((names.length ? "已设置 " + names.join("、") + spaceNote : "没有匹配到漫反射、法线、粗糙度或置换。") + (unknown.length ? " 未识别：" + unknown.slice(0, 8).join("、") : ""));
        if (names.length) await showThree(mode === "plane" ? "plane" : "sphere");
      } catch (error) {
        setStatus(error.message || "材质贴图读取失败");
      }
    };
    document.getElementById("mat-clear").onclick = () => {
      Object.values(materialSlots).forEach(releaseSlot);
      Object.keys(materialSlots).forEach((key) => delete materialSlots[key]);
      normalSpace = "dx";
      paintSlots();
      setStatus("");
      if (mode !== "flat") showThree(mode).catch((error) => setStatus(error.message || "材质预览失败"));
    };
  }

  async function showTextureSet() {
    const setId = decodeURIComponent(location.pathname.split("/").pop());
    shell("Texture Set", `<p class="muted"><a href="/studio/assets">返回资产</a></p><div id="set"></div>`);
    const root = document.getElementById("set");
    let previewApi = null;
    const channels = ["BaseColor", "Normal", "Roughness", "Metallic", "AO", "Height", "Opacity", "Emissive"];

    async function load() {
      const [detail, assets] = await Promise.all([
        request("/api/v1/texture-sets/" + encodeURIComponent(setId)),
        request("/api/v1/studio/assets?asset_type=TEXTURE&limit=100"),
      ]);
      const preview = detail.preview || {};
      const options = (assets.items || []).map((item) => `<option value="${esc(item.asset_id)}">${esc(item.logical_name)} v${esc(item.version)} ${esc(item.width)}×${esc(item.height)}</option>`).join("");
      root.innerHTML = `
        <div class="layout">
          <section class="panel" style="padding:12px">
            <h2>${esc(detail.name)}</h2>
            <p class="muted">${esc(detail.texture_format || "未记录格式")} ${detail.resolution_w ? esc(detail.resolution_w) + "×" + esc(detail.resolution_h) : ""}</p>
            <label class="muted">UV X <input id="uv-x" type="number" step="0.01" min="0.01" max="64" value="${esc(preview.uv_tiling_x)}"></label>
            <label class="muted">UV Y <input id="uv-y" type="number" step="0.01" min="0.01" max="64" value="${esc(preview.uv_tiling_y)}"></label>
            ${channels.map((channel) => {
              const bound = (detail.channels || {})[channel];
              return `<div style="margin-top:8px"><div>${channel}</div><select data-channel="${channel}"><option value="">未绑定</option>${options}</select><div class="muted">${bound ? esc(bound.logical_name) + " v" + bound.version : "未绑定"}</div></div>`;
            }).join("")}
            <div class="actions" style="margin-top:12px">
              <button type="button" id="bind" class="primary">保存通道</button>
              <button type="button" id="check">完整性检查</button>
            </div>
            <div id="check-result"></div>
          </section>
          <section>
            <div class="preview-wrap"><canvas id="pbr"></canvas></div>
            <p class="note">BaseColor 使用 sRGB。Normal、Roughness、Metallic、AO、Height 使用非颜色空间。法线按 UE DirectX 翻转 G 通道。</p>
            <div class="filters">
              <select id="model">${["sphere", "plane", "cube", "cylinder"].map((item) => `<option ${preview.model === item ? "selected" : ""}>${item}</option>`).join("")}</select>
              <select id="view"><option value="combined">组合</option>${channels.map((item) => `<option value="${item}" ${preview.channel_view === item ? "selected" : ""}>${item}</option>`).join("")}</select>
              <select id="light">${["studio", "outdoor", "dim"].map((item) => `<option ${preview.light === item ? "selected" : ""}>${item}</option>`).join("")}</select>
              <select id="background">${["dark", "mid", "light", "grid"].map((item) => `<option ${preview.background === item ? "selected" : ""}>${item}</option>`).join("")}</select>
              <label class="muted">Normal <input id="normal-strength" type="number" step="0.1" min="0" max="4" value="${esc(preview.normal_strength)}"></label>
              <label class="muted">Roughness <input id="roughness" type="number" step="0.05" min="0" max="1" value="${esc(preview.roughness)}"></label>
              <label class="muted">Metallic <input id="metallic" type="number" step="0.05" min="0" max="1" value="${esc(preview.metallic)}"></label>
              <label class="muted">Height <input id="height-scale" type="number" step="0.01" min="0" max="1" value="${esc(preview.height_scale)}"></label>
              <button type="button" id="quality">${preview.quality === "low" ? "低质量" : "全质量"}</button>
              <button type="button" id="pause">${preview.paused ? "继续渲染" : "暂停渲染"}</button>
              <button type="button" class="primary" id="save-preview">保存预览配置</button>
            </div>
          </section>
        </div>`;
      for (const select of root.querySelectorAll("select[data-channel]")) {
        const bound = (detail.channels || {})[select.dataset.channel];
        if (bound) select.value = bound.asset_id;
      }
      const canvas = document.getElementById("pbr");
      if (previewApi) previewApi.dispose();
      previewApi = window.PbrPreview ? window.PbrPreview.mount(canvas, (x, y) => {
        state.rotation_x = x;
        state.rotation_y = y;
      }) : null;
      const state = {
        ...preview,
        quality: preview.quality || "full",
        paused: Boolean(preview.paused),
      };
      function read() {
        state.uv_tiling_x = Number(document.getElementById("uv-x").value);
        state.uv_tiling_y = Number(document.getElementById("uv-y").value);
        state.model = document.getElementById("model").value;
        state.channel_view = document.getElementById("view").value;
        state.light = document.getElementById("light").value;
        state.background = document.getElementById("background").value;
        state.normal_strength = Number(document.getElementById("normal-strength").value);
        state.roughness = Number(document.getElementById("roughness").value);
        state.metallic = Number(document.getElementById("metallic").value);
        state.height_scale = Number(document.getElementById("height-scale").value);
        return state;
      }
      function maps() {
        const result = {};
        for (const channel of channels) {
          const bound = (detail.channels || {})[channel];
          if (bound && bound.preview_url) result[channel] = bound.preview_url;
        }
        return result;
      }
      async function paint() {
        if (previewApi) await previewApi.update(read(), maps());
      }
      root.querySelectorAll("input, select").forEach((node) => node.addEventListener("change", () => paint().catch(showError)));
      document.getElementById("quality").onclick = () => {
        state.quality = state.quality === "low" ? "full" : "low";
        document.getElementById("quality").textContent = state.quality === "low" ? "低质量" : "全质量";
        paint().catch(showError);
      };
      document.getElementById("pause").onclick = () => {
        state.paused = !state.paused;
        document.getElementById("pause").textContent = state.paused ? "继续渲染" : "暂停渲染";
        paint().catch(showError);
      };
      document.getElementById("bind").onclick = async () => {
        for (const select of root.querySelectorAll("select[data-channel]")) {
          if (!select.value) continue;
          await request(`/api/v1/texture-sets/${encodeURIComponent(setId)}/channels/${select.dataset.channel}`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ asset_id: select.value }),
          });
        }
        await load();
      };
      document.getElementById("check").onclick = async () => {
        const result = await request(`/api/v1/texture-sets/${encodeURIComponent(setId)}/check`, { method: "POST" });
        const lines = [...(result.errors || []), ...(result.warnings || [])];
        document.getElementById("check-result").innerHTML = `<p class="${result.ok ? "muted" : "error"}">${result.ok ? "检查通过" : "检查未通过"}</p>` + lines.map((item) => `<p class="${item.code === "CHANNEL_MISSING" && item.channel === "Metallic" ? "note" : "error"}">${esc(item.message)}</p>`).join("");
      };
      document.getElementById("save-preview").onclick = async () => {
        await request(`/api/v1/texture-sets/${encodeURIComponent(setId)}/preview`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(read()),
        });
        await load();
      };
      await paint();
    }
    await load();
  }

  const run = page === "assets" ? showAssets : page === "asset" ? showAsset : showTextureSet;
  run().catch(showError);
})();
