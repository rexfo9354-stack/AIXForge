/**
 * UE 资产图标展示 — 解析 AI 回复中的资产，点击可查看内部结构/代码
 */
const UeAssetsUI = (() => {
  const ASSET_TYPE_LABELS = {
    blueprint: "蓝图类",
    interface: "蓝图接口",
    widget: "Widget 蓝图",
    "input-action": "输入操作",
    "input-mapping": "输入映射",
    data: "数据资产",
  };

  /** @type {{ name: string, path: string, kind: string } | null} */
  let currentViewerAsset = null;
  /** @type {Array<{ name: string, path: string, kind: string }>} */
  let viewerAssets = [];
  /** @type {Set<string>} 多选资产 path */
  let selectedAssetPaths = new Set();

  function assetKey(asset) {
    // 用名称稳定标识卡片（路径可能在读取后变化）
    return asset.name || asset.path || "";
  }

  function normalizePath(path) {
    if (!path) return "";
    let p = String(path).replace(/\\/g, "/").trim();
    if (p.startsWith("/Game/") && !p.includes(".")) {
      const name = p.split("/").filter(Boolean).pop();
      p = `${p}.${name}`;
    }
    return p;
  }

  function scoreAssetPath(asset, toolPaths) {
    let score = 0;
    if (toolPaths?.has(asset.path)) score += 100;
    if (asset.classPath) score += 20;
    score += asset.path.split("/").filter(Boolean).length;
    const packagePath = asset.path.replace(/\.[^./]+$/, "");
    if (!toolPaths?.has(asset.path) && packagePath === `/Game/${asset.name}`) {
      score += 15;
    }
    if (!toolPaths?.has(asset.path) && asset.path.includes("/Input/")) {
      score -= 30;
    }
    return score;
  }

  function resolveReadPaths(asset) {
    const paths = [];
    const add = (raw) => {
      const p = normalizePath(raw);
      if (p && !paths.includes(p)) paths.push(p);
    };
    add(asset.path);
    if (asset.kind === "input-action" || asset.kind === "input-mapping") {
      add(`/Game/${asset.name}`);
      add(`/Game/Input/${asset.name}`);
    }
    return paths;
  }

  function inferKind(name, classPath) {
    if (classPath) {
      if (classPath.includes("InputAction")) return "input-action";
      if (classPath.includes("InputMappingContext")) return "input-mapping";
      if (classPath.includes("BlueprintInterface")) return "interface";
      if (classPath.includes("WidgetBlueprint")) return "widget";
      if (classPath.includes("Blueprint")) return "blueprint";
    }
    if (name.startsWith("BPI_")) return "interface";
    if (name.startsWith("WBP_")) return "widget";
    if (name.startsWith("IMC_")) return "input-mapping";
    if (name.endsWith("Action")) return "input-action";
    if (name.startsWith("BP_")) return "blueprint";
    return "data";
  }

  function pickReadTool(kind) {
    switch (kind) {
      case "blueprint":
      case "widget":
        return "read_blueprint";
      case "interface":
        return "read_blueprint_interface";
      case "input-action":
        return "read_input_action";
      case "input-mapping":
        return "read_input_mapping";
      default:
        return "get_asset_info";
    }
  }

  function addAsset(map, rawPath, nameHint, classPath) {
    const path = normalizePath(rawPath);
    if (!path.startsWith("/Game/")) return;
    const name = nameHint || path.split("/").pop().split(".")[0];
    const kind = inferKind(name, classPath);
    map.set(path, { name, path, kind, classPath: classPath || "" });
  }

  function parseFromMarkdown(text) {
    const map = new Map();
    const patterns = [
      /`(\/Game\/[^`\s]+)`/g,
      /\(\s*(\/Game\/[^)\s]+)\s*\)/g,
      /(\/Game\/[A-Za-z0-9_./-]+(?:\.[A-Za-z0-9_]+)?)/g,
    ];
    for (const re of patterns) {
      for (const m of text.matchAll(re)) addAsset(map, m[1]);
    }
    for (const m of text.matchAll(
      /\*\*(BP_[A-Za-z0-9_]+|BPI_[A-Za-z0-9_]+|WBP_[A-Za-z0-9_]+|IMC_[A-Za-z0-9_]+|[A-Z][a-zA-Z0-9]*Action)\*\*/g
    )) {
      const name = m[1];
      if ([...map.values()].some((a) => a.name === name)) continue;
      addAsset(map, `/Game/${name}`, name);
    }
    return [...map.values()];
  }

  function parseFromToolExecutions(executions) {
    const map = new Map();
    for (const ex of executions || []) {
      if (!ex.success) continue;
      const payload = ex.result?.data ?? ex.result ?? {};
      const list =
        payload.assets ||
        payload.results ||
        (Array.isArray(payload) ? payload : null);
      if (list && ex.tool === "list_assets") {
        for (const item of list) {
          addAsset(map, item.path || item.package, item.name, item.class);
        }
      }
      if (list && ex.tool === "search_assets") {
        for (const item of list) {
          addAsset(map, item.path || item.package, item.name, item.class);
        }
      }
      if (ex.tool === "scan_blueprint_assets") {
        for (const key of [
          "blueprints",
          "interfaces",
          "widget_blueprints",
          "widgets",
          "input_actions",
          "input_mappings",
        ]) {
          for (const item of payload[key] || []) {
            addAsset(map, item.path, item.name, item.class || item.kind);
          }
        }
      }
      if (ex.tool === "read_input_action" || ex.tool === "read_input_mapping") {
        const path = ex.params?.asset_path || payload.path;
        const name = payload.name || (path ? path.split("/").pop().split(".")[0] : "");
        const classHint =
          ex.tool === "read_input_mapping" ? "InputMappingContext" : "InputAction";
        if (path) addAsset(map, path, name, classHint);
      }
    }
    return { assets: [...map.values()], toolPaths: new Set(map.keys()) };
  }

  function mergeAssets(markdown, executions) {
    const { assets: toolAssets, toolPaths } = parseFromToolExecutions(executions);
    const map = new Map();
    for (const a of toolAssets) map.set(a.path, a);
    for (const a of parseFromMarkdown(markdown)) {
      if (!map.has(a.path)) map.set(a.path, a);
    }
    const byName = new Map();
    for (const a of map.values()) {
      const existing = byName.get(a.name);
      if (!existing || scoreAssetPath(a, toolPaths) > scoreAssetPath(existing, toolPaths)) {
        byName.set(a.name, a);
      }
    }
    return [...byName.values()].sort((a, b) => a.name.localeCompare(b.name));
  }

  function createIconButton(asset, assets) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `ue-asset-icon ue-kind-${asset.kind}`;
    btn.title = `查看 ${asset.name} 内部结构`;
    btn.setAttribute("aria-label", asset.name);
    btn.innerHTML =
      '<span class="ue-icon-glyph"></span><span class="ue-icon-bar"></span>';
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      openViewer(asset, assets);
    });
    return btn;
  }

  function createTile(asset, assets) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `ue-asset-tile ue-kind-${asset.kind}`;
    btn.title = asset.path;
    btn.innerHTML = `
      <span class="ue-tile-icon"><span class="ue-icon-glyph"></span></span>
      <span class="ue-tile-bar"></span>
      <span class="ue-tile-name">${escapeHtml(asset.name)}</span>
      <span class="ue-tile-type">${ASSET_TYPE_LABELS[asset.kind] || "资产"}</span>`;
    btn.addEventListener("click", () => openViewer(asset, assets));
    return btn;
  }

  function createPickerButton(asset, isActive, isSelected) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `ue-asset-picker-btn ue-kind-${asset.kind}`;
    btn.setAttribute("role", "option");
    btn.setAttribute("aria-selected", isSelected ? "true" : "false");
    btn.title = `${asset.path || asset.name}\n单击：切换选中并预览`;
    btn.innerHTML = `
      <span class="ue-picker-check" aria-hidden="true">${isSelected ? "✓" : ""}</span>
      <span class="ue-picker-icon">
        <span class="ue-icon-glyph"></span>
        <span class="ue-icon-bar"></span>
      </span>
      <span class="ue-picker-meta">
        <span class="ue-picker-name">${escapeHtml(asset.name)}</span>
        <span class="ue-picker-type">${ASSET_TYPE_LABELS[asset.kind] || "资产"}</span>
      </span>`;
    if (isActive) btn.classList.add("is-active");
    if (isSelected) btn.classList.add("is-selected");
    return btn;
  }

  function renderPickerToolbar(assets) {
    const bar = document.createElement("div");
    bar.className = "asset-viewer-picker-toolbar";
    const count = selectedAssetPaths.size;
    const info = document.createElement("span");
    info.className = "asset-viewer-picker-count";
    info.textContent = `已选 ${count} / ${assets.length}`;

    const selectAll = document.createElement("button");
    selectAll.type = "button";
    selectAll.className = "btn ghost btn-sm";
    selectAll.textContent = "全选";
    selectAll.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      selectedAssetPaths = new Set(assets.map(assetKey));
      renderPicker(assets, currentViewerAsset || assets[0]);
    });

    const clearAll = document.createElement("button");
    clearAll.type = "button";
    clearAll.className = "btn ghost btn-sm";
    clearAll.textContent = "清空";
    clearAll.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      selectedAssetPaths = new Set();
      if (currentViewerAsset) selectedAssetPaths.add(assetKey(currentViewerAsset));
      renderPicker(assets, currentViewerAsset || assets[0]);
    });

    bar.appendChild(info);
    bar.appendChild(selectAll);
    bar.appendChild(clearAll);
    return bar;
  }

  function renderPicker(assets, activeAsset) {
    const picker = $("#asset-viewer-picker");
    if (!picker) return;
    picker.replaceChildren();
    if (!assets.length) {
      picker.hidden = true;
      return;
    }
    picker.hidden = false;
    picker.setAttribute("role", "listbox");
    picker.setAttribute("aria-multiselectable", "true");
    picker.appendChild(renderPickerToolbar(assets));

    const grid = document.createElement("div");
    grid.className = "asset-viewer-picker-grid";
    for (const asset of assets) {
      const key = assetKey(asset);
      const isActive = activeAsset ? key === assetKey(activeAsset) : false;
      const isSelected = selectedAssetPaths.has(key);
      const btn = createPickerButton(asset, isActive, isSelected);
      btn.addEventListener("click", (e) => {
        e.preventDefault();
        selectAsset(asset, assets);
      });
      grid.appendChild(btn);
    }
    picker.appendChild(grid);
  }

  function escapeHtml(text) {
    return String(text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  function matchListItemAsset(text, assets) {
    const pathMatch = text.match(/(?:路径|path)\s*[：:]\s*(\/Game\/[^\s,，)]+)/i);
    if (pathMatch) {
      const hinted = normalizePath(pathMatch[1]);
      const hintedPackage = hinted.replace(/\.[^./]+$/, "");
      const exact = assets.find(
        (a) =>
          a.path === hinted ||
          a.path.replace(/\.[^./]+$/, "") === hintedPackage
      );
      if (exact) return exact;
    }
    return assets.find(
      (a) =>
        text.includes(a.name) ||
        text.includes(a.path) ||
        text.includes(a.path.replace(/\.[^./]+$/, ""))
    );
  }

  function enhanceListItems(mdBody, assets) {
    mdBody.querySelectorAll("li").forEach((li) => {
      const asset = matchListItemAsset(li.textContent, assets);
      if (!asset) return;
      li.classList.add("ue-asset-list-item");
      if (!li.querySelector(".ue-asset-icon")) {
        li.prepend(createIconButton(asset, assets));
      }
    });
  }

  function appendAssetGrid(mdBody, assets) {
    if (assets.length < 2) return;
    const grid = document.createElement("div");
    grid.className = "ue-asset-grid";
    for (const asset of assets) grid.appendChild(createTile(asset, assets));
    mdBody.appendChild(grid);
  }

  function formatViewerContent(data, tool) {
    const parts = [];
    if (data.cpp_class_skeleton) {
      parts.push("// C++ 骨架\n" + data.cpp_class_skeleton);
    }
    if (data.cpp_interface_skeleton) {
      parts.push("// C++ Interface 骨架\n" + data.cpp_interface_skeleton);
    }
    if (data.value_type) {
      parts.push(`// Input Action: ${data.value_type}`);
    }
    if (data.mappings && Array.isArray(data.mappings)) {
      parts.push("// 按键映射\n" + JSON.stringify(data.mappings, null, 2));
    }
    parts.push(JSON.stringify(data, null, 2));
    return parts.join("\n\n");
  }

  async function copyViewerContent() {
    const code = $("#asset-viewer-code");
    const btn = $("#btn-copy-asset-code");
    if (!code || !btn) return;

    const text = code.textContent || "";
    if (!text.trim() || text === "加载中…") return;

    try {
      await navigator.clipboard.writeText(text);
      const prev = btn.textContent;
      btn.textContent = "已复制";
      setTimeout(() => {
        btn.textContent = prev;
      }, 1500);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.left = "-9999px";
      document.body.appendChild(ta);
      ta.select();
      try {
        document.execCommand("copy");
        btn.textContent = "已复制";
        setTimeout(() => {
          btn.textContent = "复制代码";
        }, 1500);
      } catch {
        btn.textContent = "复制失败";
        setTimeout(() => {
          btn.textContent = "复制代码";
        }, 1500);
      }
      ta.remove();
    }
  }

  async function fetchAssetContent(asset) {
    const tool = pickReadTool(asset.kind);
    const paths = resolveReadPaths(asset);
    let lastError = "读取失败";
    for (const path of paths) {
      try {
        const result = await fetchJSON("/api/tool/execute", {
          method: "POST",
          body: JSON.stringify({ tool, params: { asset_path: path } }),
        });
        if (!result.success) {
          throw new Error(result.message || "读取失败");
        }
        asset.path = path;
        return formatViewerContent(result.data || {}, tool);
      } catch (e) {
        lastError = e.message || String(e);
      }
    }
    throw new Error(`${asset.name}: ${lastError}`);
  }

  function getSelectedAssets() {
    const selected = viewerAssets.filter((a) => selectedAssetPaths.has(assetKey(a)));
    if (selected.length) return selected;
    return currentViewerAsset ? [currentViewerAsset] : [];
  }

  function getProjectRootFromInput() {
    const input = document.querySelector("#project-path-input");
    const fromInput = (input?.value || "").trim();
    if (fromInput) return fromInput;
    try {
      return (localStorage.getItem("aiue_project_path") || "").trim();
    } catch {
      return "";
    }
  }

  async function exportBlueprintCode() {
    const btn = $("#btn-export-blueprint-code");
    if (!btn) return;

    const projectRoot = getProjectRootFromInput();
    if (!projectRoot) {
      btn.textContent = "先打开项目";
      if (typeof appendMessage === "function") {
        appendMessage("assistant", "请先在右侧「项目」页的打开输入框填入项目路径（如 D:\\UrealEngie\\CPPtest）。");
      }
      setTimeout(() => {
        btn.textContent = "生成蓝图代码";
      }, 1800);
      return;
    }

    const targets = getSelectedAssets();
    if (!targets.length) {
      btn.textContent = "未选择";
      setTimeout(() => {
        btn.textContent = "生成蓝图代码";
      }, 1500);
      return;
    }

    const prev = btn.textContent;
    btn.disabled = true;
    btn.textContent = `保存中 0/${targets.length}…`;

    const items = [];
    const readErrors = [];
    try {
      for (let i = 0; i < targets.length; i++) {
        const asset = targets[i];
        btn.textContent = `读取 ${i + 1}/${targets.length}…`;
        try {
          // 当前预览中的资产直接用已加载内容，其它重新读取
          let content = "";
          if (
            currentViewerAsset &&
            assetKey(asset) === assetKey(currentViewerAsset)
          ) {
            const code = $("#asset-viewer-code");
            content = code?.textContent || "";
            if (!content.trim() || content === "加载中…" || content.startsWith("错误:")) {
              content = await fetchAssetContent(asset);
            }
          } else {
            content = await fetchAssetContent(asset);
          }
          items.push({
            name: asset.name,
            content,
            asset_path: asset.path || "",
          });
        } catch (e) {
          readErrors.push(e.message || String(e));
        }
      }

      if (!items.length) {
        throw new Error(readErrors[0] || "没有可保存的资产内容");
      }

      btn.textContent = "写入中…";
      const data = await fetchJSON("/api/blueprint/export-batch", {
        method: "POST",
        body: JSON.stringify({ items, project_root: projectRoot }),
      });

      const names = (data.saved || []).map((s) => s.filename).join("、");
      btn.textContent = `已保存 ${data.count}`;
      if (typeof appendMessage === "function") {
        let msg = `已生成 ${data.count} 个蓝图代码文件到 ${data.dir}：\n${names}`;
        if (readErrors.length || data.errors?.length) {
          msg += `\n部分失败：${[...readErrors, ...(data.errors || []).map((e) => e.error)].join("；")}`;
        }
        appendMessage("assistant", msg);
      }
      setTimeout(() => {
        btn.textContent = prev;
        btn.disabled = false;
      }, 2000);
    } catch (e) {
      btn.textContent = "保存失败";
      if (typeof appendMessage === "function") {
        appendMessage("assistant", `生成蓝图代码失败: ${e.message}`);
      }
      setTimeout(() => {
        btn.textContent = prev;
        btn.disabled = false;
      }, 1800);
    }
  }

  async function loadAssetCode(asset) {
    const title = $("#asset-viewer-title");
    const code = $("#asset-viewer-code");
    const copyBtn = $("#btn-copy-asset-code");
    const exportBtn = $("#btn-export-blueprint-code");
    if (!code) return;

    currentViewerAsset = asset;
    if (title) {
      const selCount = selectedAssetPaths.size;
      const typeLabel = ASSET_TYPE_LABELS[asset.kind] || "资产";
      title.textContent =
        selCount > 1
          ? `${asset.name} — ${typeLabel}（已选 ${selCount}）`
          : `${asset.name} — ${typeLabel}`;
    }
    code.textContent = "加载中…";
    if (copyBtn) {
      copyBtn.textContent = "复制代码";
      copyBtn.disabled = true;
    }
    if (exportBtn) {
      exportBtn.textContent = "生成蓝图代码";
      exportBtn.disabled = true;
    }

    try {
      code.textContent = await fetchAssetContent(asset);
      currentViewerAsset = asset;
    } catch (e) {
      code.textContent = `错误: ${e.message}`;
    } finally {
      if (copyBtn) copyBtn.disabled = false;
      if (exportBtn) exportBtn.disabled = false;
    }
  }

  async function selectAsset(asset, assets) {
    viewerAssets = assets;
    const key = assetKey(asset);
    // 单击切换多选：再次点击取消选中；至少保留当前预览项
    if (selectedAssetPaths.has(key)) {
      selectedAssetPaths.delete(key);
      if (!selectedAssetPaths.size) selectedAssetPaths.add(key);
    } else {
      selectedAssetPaths.add(key);
    }
    renderPicker(assets, asset);
    await loadAssetCode(asset);
  }

  async function openViewer(asset, allAssets) {
    const modal = $("#asset-viewer");
    const code = $("#asset-viewer-code");
    if (!modal || !code) return;

    const assets = allAssets?.length ? allAssets : [asset];
    viewerAssets = assets;
    selectedAssetPaths = new Set([assetKey(asset)]);
    modal.hidden = false;
    document.body.classList.add("asset-viewer-open");
    renderPicker(assets, asset);
    await loadAssetCode(asset);
  }

  function closeViewer() {
    const modal = $("#asset-viewer");
    if (modal) modal.hidden = true;
    document.body.classList.remove("asset-viewer-open");
    currentViewerAsset = null;
    viewerAssets = [];
    selectedAssetPaths = new Set();
  }

  function initViewer() {
    $("#btn-close-asset-viewer")?.addEventListener("click", closeViewer);
    $("#btn-copy-asset-code")?.addEventListener("click", copyViewerContent);
    $("#btn-export-blueprint-code")?.addEventListener("click", exportBlueprintCode);
    $("#asset-viewer")?.addEventListener("click", (e) => {
      if (e.target.classList.contains("asset-viewer-backdrop")) closeViewer();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !$("#asset-viewer")?.hidden) closeViewer();
    });
  }

  function contentRelToGamePath(relative) {
    const rel = String(relative).replace(/\\/g, "/");
    if (!rel.toLowerCase().startsWith("content/")) return "";
    let assetRel = rel.slice("Content/".length);
    if (!/\.(uasset|umap)$/i.test(assetRel)) return "";
    const packagePath = "/Game/" + assetRel.replace(/\.(uasset|umap)$/i, "");
    const assetName = packagePath.split("/").pop();
    return `${packagePath}.${assetName}`;
  }

  async function openFromProjectFile(relative, name) {
    const gamePath = contentRelToGamePath(relative);
    if (!gamePath) return false;
    const assetName = name || gamePath.split("/").pop().split(".")[0];
    const kind = inferKind(assetName, "");
    await openViewer({ name: assetName, path: gamePath, kind, classPath: "" }, [
      { name: assetName, path: gamePath, kind, classPath: "" },
    ]);
    return true;
  }

  function enhance(mdBody, markdown, toolExecutions) {
    if (!mdBody || mdBody.tagName !== "DIV" || !mdBody.classList.contains("md-body")) return;
    const assets = mergeAssets(markdown || mdBody.textContent, toolExecutions);
    if (!assets.length) return;
    enhanceListItems(mdBody, assets);
    appendAssetGrid(mdBody, assets);
  }

  initViewer();
  return { enhance, openViewer, mergeAssets, openFromProjectFile };
})();
