/**
 * UE 项目浏览器 — 磁盘目录树 + 右侧内联代码预览
 */
const ProjectBrowser = (() => {
  const STORAGE_KEY = "aiue_project_path";
  const PLACEHOLDER = "// 点击左侧文件树中的 .cpp / .h / .ini 或 .uasset";

  function $(sel) {
    return document.querySelector(sel);
  }

  function $$(sel) {
    return document.querySelectorAll(sel);
  }

  async function fetchProjectFile(rel) {
    try {
      return await fetchJSON(`/api/project/file?rel=${encodeURIComponent(rel)}`);
    } catch (e) {
      if (!String(e.message).includes("项目未加载")) throw e;
      const input = $("#project-path-input");
      const path = input?.value?.trim();
      if (!path) throw e;
      await fetchJSON("/api/project/open", {
        method: "POST",
        body: JSON.stringify({ path }),
      });
      return await fetchJSON(`/api/project/file?rel=${encodeURIComponent(rel)}`);
    }
  }

  function countNodes(nodes) {
    let n = 0;
    for (const node of nodes || []) {
      n += 1;
      if (node.children) n += countNodes(node.children);
    }
    return n;
  }

  function formatSize(bytes) {
    if (bytes == null || bytes < 1024) return `${bytes || 0} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }

  function setStatus(text, isError) {
    const el = $("#project-browser-status");
    if (!el) return;
    el.textContent = text;
    el.classList.toggle("err", !!isError);
  }

  function inferKindFromName(name) {
    if (name.startsWith("IMC_")) return "input-mapping";
    if (name.endsWith("Action")) return "input-action";
    if (name.startsWith("BPI_")) return "interface";
    if (name.startsWith("WBP_")) return "widget";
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

  function normalizeGamePath(raw) {
    let p = String(raw).replace(/\\/g, "/").trim();
    if (p.startsWith("/Game/") && !p.includes(".")) {
      const name = p.split("/").filter(Boolean).pop();
      p = `${p}.${name}`;
    }
    return p;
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

  function resolveGamePaths(relative, name) {
    const paths = [];
    const add = (raw) => {
      const p = normalizeGamePath(raw);
      if (p && !paths.includes(p)) paths.push(p);
    };
    const fromContent = contentRelToGamePath(relative);
    if (fromContent) add(fromContent);
    add(`/Game/${name}`);
    add(`/Game/Input/${name}`);
    return paths;
  }

  function showInCodePane(title, content, subtitle) {
    const titleEl = $("#project-code-title");
    const codeEl = $("#project-code-content");
    const copyBtn = $("#btn-project-copy-code");
    if (titleEl) titleEl.textContent = title;
    if (codeEl) codeEl.textContent = content;
    if (copyBtn) {
      copyBtn.disabled = !content || content === PLACEHOLDER || content === "加载中…";
    }
    if (subtitle && codeEl) {
      codeEl.dataset.subtitle = subtitle;
    }
  }

  function resetCodePane() {
    showInCodePane("选择文件查看内容", PLACEHOLDER, "");
  }

  async function copyCodePane() {
    const codeEl = $("#project-code-content");
    const copyBtn = $("#btn-project-copy-code");
    if (!codeEl || !copyBtn) return;
    const text = codeEl.textContent || "";
    if (!text.trim() || text === PLACEHOLDER) return;
    try {
      await navigator.clipboard.writeText(text);
      const prev = copyBtn.textContent;
      copyBtn.textContent = "已复制";
      setTimeout(() => {
        copyBtn.textContent = prev;
      }, 1500);
    } catch {
      copyBtn.textContent = "复制失败";
      setTimeout(() => {
        copyBtn.textContent = "复制";
      }, 1500);
    }
  }

  async function previewUeAsset(node) {
    const kind = inferKindFromName(node.name);
    const tool = pickReadTool(kind);
    const paths = resolveGamePaths(node.rel, node.name.replace(/\.(uasset|umap)$/i, ""));
    showInCodePane(node.name, "加载中…", node.rel);

    let lastError = "UE 插件未连接或资产路径无效";
    for (const path of paths) {
      try {
        const result = await fetchJSON("/api/tool/execute", {
          method: "POST",
          body: JSON.stringify({ tool, params: { asset_path: path } }),
        });
        if (!result.success) {
          lastError = result.message || "读取失败";
          continue;
        }
        const header = `// ${node.rel}\n// /Game 路径: ${path}\n// 工具: ${tool}\n\n`;
        showInCodePane(
          node.name,
          header + JSON.stringify(result.data || {}, null, 2),
          node.rel
        );
        setStatus(`已打开 ${node.name}`);
        return;
      } catch (e) {
        lastError = e.message || String(e);
      }
    }

    showInCodePane(
      node.name,
      `无法读取 UE 资产。\n\n${lastError}\n\n已尝试路径:\n${paths.map((p) => `- ${p}`).join("\n")}\n\n请确认 UE 已打开同一项目且插件已连接。`,
      node.rel
    );
    setStatus(`${node.name}：${lastError}`, true);
  }

  async function previewFile(node) {
    if (node.kind !== "file") return;

    if (node.file_kind === "ue-asset") {
      await previewUeAsset(node);
      return;
    }

    if (node.file_kind === "binary") {
      showInCodePane(
        node.name,
        `无法预览二进制文件。\n\n路径: ${node.rel}\n大小: ${formatSize(node.size)}`,
        node.rel
      );
      setStatus(`已打开 ${node.name}`);
      return;
    }

    try {
      setStatus(`正在读取 ${node.name}…`);
      showInCodePane(node.name, "加载中…", node.rel);
      const data = await fetchProjectFile(node.rel);
      const body = data.content ?? "";
      const emptyNote = body.length === 0 ? "（文件为空）\n\n" : "";
      const header = `// ${data.rel}  (${formatSize(data.size)}, ${data.encoding || "utf-8"})\n\n`;
      showInCodePane(node.name, header + emptyNote + body, data.rel);
      setStatus(body.length === 0 ? `${node.name} 为空文件` : `已打开 ${node.name}`);
    } catch (e) {
      showInCodePane(node.name, `错误: ${e.message}`, node.rel);
      setStatus(e.message, true);
    }
  }

  function createTreeNode(node, depth) {
    if (node.kind === "dir") {
      const details = document.createElement("details");
      details.className = "tree-dir";
      if (depth < 2) details.open = true;

      const summary = document.createElement("summary");
      summary.className = "tree-row tree-row-dir";
      summary.innerHTML = `<span class="tree-icon">📁</span><span class="tree-label">${escapeHtml(node.label || node.name)}</span>`;
      details.appendChild(summary);

      const childWrap = document.createElement("div");
      childWrap.className = "tree-children";
      for (const child of node.children || []) {
        childWrap.appendChild(createTreeNode(child, depth + 1));
      }
      details.appendChild(childWrap);
      return details;
    }

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `tree-row tree-row-file file-kind-${node.file_kind || "binary"}`;
    const icon =
      node.file_kind === "ue-asset"
        ? "🎮"
        : node.file_kind === "text"
          ? "📄"
          : "📦";
    btn.innerHTML = `<span class="tree-icon">${icon}</span><span class="tree-label">${escapeHtml(node.name)}</span>`;
    btn.title = node.rel;
    btn.addEventListener("click", () => {
      $$(".tree-row.is-active").forEach((el) => el.classList.remove("is-active"));
      btn.classList.add("is-active");
      previewFile(node);
    });
    return btn;
  }

  function escapeHtml(text) {
    return String(text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  function currentProjectPath() {
    const input = $("#project-path-input");
    return (input?.value || localStorage.getItem(STORAGE_KEY) || "").trim();
  }

  async function refreshProject() {
    const path = currentProjectPath();
    if (!path) {
      setStatus("请先打开项目", true);
      return;
    }
    await openProject(path);
  }

  function renderTree(project) {
    const host = $("#project-tree");
    if (!host) return;
    host.replaceChildren();
    resetCodePane();

    const header = document.createElement("div");
    header.className = "project-tree-header";

    const info = document.createElement("div");
    info.className = "project-tree-info";
    info.innerHTML = `
      <div class="project-tree-title">${escapeHtml(project.name)}</div>
      <div class="project-tree-meta">${escapeHtml(project.uproject)} · UE ${escapeHtml(project.engine || "?")}</div>`;

    const refreshBtn = document.createElement("button");
    refreshBtn.type = "button";
    refreshBtn.className = "btn-icon btn-project-refresh";
    refreshBtn.title = "刷新项目";
    refreshBtn.setAttribute("aria-label", "刷新项目");
    refreshBtn.textContent = "↻";
    refreshBtn.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      refreshProject();
    });

    header.appendChild(info);
    header.appendChild(refreshBtn);
    host.appendChild(header);

    for (const group of project.groups || []) {
      host.appendChild(createTreeNode(group, 0));
    }

    if (project.root_files?.length) {
      const rootGroup = {
        kind: "dir",
        label: "项目根",
        name: "项目根",
        children: project.root_files,
      };
      host.appendChild(createTreeNode(rootGroup, 0));
    }

    const total = countNodes(project.groups) + (project.root_files?.length || 0);
    setStatus(`已加载 ${total} 项`);
  }

  async function openProject(path) {
    const trimmed = (path || "").trim();
    if (!trimmed) {
      setStatus("请输入项目路径", true);
      return;
    }
    setStatus("正在扫描…");
    try {
      const data = await fetchJSON("/api/project/open", {
        method: "POST",
        body: JSON.stringify({ path: trimmed }),
      });
      localStorage.setItem(STORAGE_KEY, trimmed);
      renderTree(data);
    } catch (e) {
      setStatus(e.message, true);
    }
  }

  async function restoreProject() {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (!saved) return;
    const input = $("#project-path-input");
    if (input) input.value = saved;
    try {
      const data = await fetchJSON("/api/project/current");
      if (data?.root) renderTree(data);
    } catch {
      /* 服务重启后会话丢失，忽略 */
    }
  }

  function init() {
    const btn = $("#btn-project-open");
    const input = $("#project-path-input");
    btn?.addEventListener("click", () => openProject(input?.value));
    input?.addEventListener("keydown", (e) => {
      if (e.key === "Enter") openProject(input.value);
    });
    $("#btn-project-copy-code")?.addEventListener("click", copyCodePane);
    restoreProject();
  }

  return { init, openProject };
})();
