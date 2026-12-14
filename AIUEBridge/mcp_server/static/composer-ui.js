/* ComfyUI 创作对话框：模式 / 模型 / 创作设置 / 参考图 / 生成入口。 */
(function () {
  const MODE_TO_GENERATE = {
    image: "text2img",
    video: "text2vid",
    img23d: "img23d",
    pixal3d: "img23d_pixal3d",
    bgedit: "img2img_bg_replace",
    bgeditMulti: "img2img_bg_replace_multi",
    music: "ace_step15",
    sa3: "stable_audio3",
    flux: "flux1_dev",
  };
  const MODE_LABELS = {
    agent: "Agent 模式",
    image: "图片生成",
    video: "视频生成",
    img23d: "图生3D模型",
    pixal3d: "图生3D · Pixal3D MV",
    bgedit: "换背景",
    bgeditMulti: "换背景 · 多图",
    music: "音乐生成",
    sa3: "Stable Audio 3 音乐",
    flux: "FLUX.1-dev 文生图",
  };
  const MODEL_LABELS = {
    minimaxH3: "MiniMax H3",
    "z-image": "Z-Image Turbo",
    trellis2: "图生3D · Trellis2",
    pixal3d: "Pixal3D · 多视图",
    qwenImageEdit: "Qwen-Image-Edit 2511",
    qwenImageEditMulti: "Qwen-Image-Edit 2511 · 多图",
    aceStep: "ACE-Step 1.5",
    stableAudio3: "Stable Audio 3",
    flux1Dev: "FLUX.1-dev",
  };
  // 模式 → 实际执行该模式的模型 / 工作流。切换模式时同步模型显示，避免出现
  // 「选了图片生成，顶部却仍显示 MiniMax H3」这类与后端不一致的展示。
  const MODE_TO_MODEL = {
    agent: "minimaxH3",
    image: "z-image",
    video: "minimaxH3",
    img23d: "trellis2",
    pixal3d: "pixal3d",
    bgedit: "qwenImageEdit",
    bgeditMulti: "qwenImageEditMulti",
    music: "aceStep",
    sa3: "stableAudio3",
    flux: "flux1Dev",
  };
  const MODEL_TO_MODE = {
    minimaxH3: "video",
    "z-image": "image",
    trellis2: "img23d",
    pixal3d: "pixal3d",
    qwenImageEdit: "bgedit",
    qwenImageEditMulti: "bgeditMulti",
    aceStep: "music",
    stableAudio3: "sa3",
    flux1Dev: "flux",
  };

  /* ---------- 6 大生成类别 → 右下角模型自动过滤 ----------
   * 先选生成类别（文生图 / 图生图 / 文生视频 / 图生视频 / 图生3D / 音乐生成），
   * 右下角模型下拉只显示该类别可用的模型；无论从创作框模式菜单、右栏生成 tab
   * 还是类别 chip 切换，类别都会自动推导并重新过滤。 */
  const GEN_CATEGORIES = [
    { key: "text2img", label: "文生图", models: ["z-image", "flux1Dev"] },
    { key: "img2img", label: "图生图", models: ["qwenImageEdit", "qwenImageEditMulti"] },
    { key: "text2vid", label: "文生视频", models: ["minimaxH3"] },
    { key: "img2vid", label: "图生视频", models: ["minimaxH3"] },
    { key: "img23d", label: "图生3D", models: ["trellis2", "pixal3d"] },
    { key: "music", label: "音乐生成", models: ["aceStep", "stableAudio3"] },
  ];
  const CATEGORY_BY_KEY = {};
  GEN_CATEGORIES.forEach((cat) => { CATEGORY_BY_KEY[cat.key] = cat; });

  // 创作框模式 → 类别。video 需结合是否带参考图再判定文生 / 图生视频。
  const MODE_TO_CATEGORY = {
    agent: null,
    image: "text2img",
    flux: "text2img",
    bgedit: "img2img",
    bgeditMulti: "img2img",
    video: "video",
    img23d: "img23d",
    pixal3d: "img23d",
    music: "music",
    sa3: "music",
  };

  // 右栏生成面板 gmode → 类别（tab 切换时反向驱动模型过滤）。
  const GMODE_TO_CATEGORY = {
    text2img: "text2img",
    flux1_dev: "text2img",
    img2img_bg_replace: "img2img",
    img2img_bg_replace_multi: "img2img",
    text2vid: "text2vid",
    video_chain24: "text2vid",
    img2vid: "img2vid",
    img23d: "img23d",
    img23d_pixal3d: "img23d",
    ace_step15: "music",
    stable_audio3: "music",
  };

  // 类别 → 默认创作模式 / 模型 / 生成 tab（点类别 chip 时切换）。
  const CATEGORY_DEFAULTS = {
    text2img: { mode: "image", model: "z-image", gmode: "text2img" },
    img2img: { mode: "bgedit", model: "qwenImageEdit", gmode: "img2img_bg_replace" },
    text2vid: { mode: "video", model: "minimaxH3", gmode: "text2vid" },
    img2vid: { mode: "video", model: "minimaxH3", gmode: "img2vid" },
    img23d: { mode: "img23d", model: "trellis2", gmode: "img23d" },
    music: { mode: "music", model: "aceStep", gmode: "ace_step15" },
  };

  const state = {
    mode: "agent",
    model: "minimaxH3",
    category: null, // null = Agent 模式，显示全部模型
    settingTab: "video",
    // 多张参考图：{ id, name, url, primary }；imageName/imageUrl 始终指向主图，兼容旧逻辑。
    images: [],
    imageName: "",
    imageUrl: "",
    imageSeq: 0,
    ratio: { video: "smart", image: "smart" },
    quality: { video: "smart", image: "smart" },
  };

  const MAX_IMAGES = 6;

  // 多图换背景按实际上传张数接入，不套用创作框默认的 6 张上限。
  function imageLimit() {
    return state.mode === "bgeditMulti" ? Infinity : MAX_IMAGES;
  }

  const $ = (id) => document.getElementById(id);

  function closeMenus() {
    ["composer-mode-menu", "composer-model-menu"].forEach((id) => {
      const menu = $(id);
      if (menu) menu.hidden = true;
    });
    ["composer-mode-btn", "composer-model-btn"].forEach((id) => {
      const btn = $(id);
      if (btn) btn.setAttribute("aria-expanded", "false");
    });
  }

  function closeSettings() {
    const panel = $("composer-settings-panel");
    const btn = $("composer-settings");
    if (panel) panel.hidden = true;
    if (btn) btn.setAttribute("aria-expanded", "false");
  }

  function toggleMenu(menuId, btnId) {
    const menu = $(menuId);
    const btn = $(btnId);
    if (!menu || !btn) return;
    const opening = menu.hidden;
    closeMenus();
    menu.hidden = !opening;
    btn.setAttribute("aria-expanded", String(opening));
  }

  function setMenuActive(menuId, attr, value) {
    document.querySelectorAll(`#${menuId} [${attr}]`).forEach((item) => {
      item.classList.toggle("active", item.getAttribute(attr) === value);
      const check = item.querySelector(".composer-check");
      if (check) check.hidden = item.getAttribute(attr) !== value;
    });
  }

  /* 按当前模式推导生成类别：video 依是否有参考图区分文生 / 图生视频；
   * agent 返回 null，表示不过滤（显示全部模型）。 */
  function deriveCategory() {
    const cat = MODE_TO_CATEGORY[state.mode];
    if (cat === "video") return state.imageName ? "img2vid" : "text2vid";
    return cat || null;
  }

  /** 按 state.category 过滤右下角模型下拉：类别 chip 高亮、模型项显隐、标题与空态。
   *  纯 UI 操作，不改模式 / 模型，避免与各处联动形成递归。 */
  function syncModelFilter() {
    // 类别 chip 已移除：模型菜单始终展示全部可用模型。
    const catsBox = $("composer-model-cats");
    const cat = catsBox && state.category ? CATEGORY_BY_KEY[state.category] : null;
    const allowed = cat ? cat.models : null;
    if (catsBox) {
      catsBox.querySelectorAll("[data-cat]").forEach((btn) => {
        btn.classList.toggle("active", !!cat && btn.dataset.cat === cat.key);
      });
    }
    const menu = $("composer-model-menu");
    let shown = 0;
    if (menu) {
      menu.querySelectorAll("[data-model]").forEach((btn) => {
        const visible = !allowed || allowed.indexOf(btn.dataset.model) >= 0;
        btn.hidden = !visible;
        if (visible) shown += 1;
      });
    }
    const empty = $("composer-model-empty");
    if (empty) empty.hidden = shown > 0;
    const title = $("composer-model-cat-title");
    if (title) {
      title.textContent = cat
        ? cat.label + " · " + cat.models.length + " 个模型可选"
        : "全部模型 · " + shown + " 个";
    }
  }

  /** 选择 6 大类别：切到该类别默认模式 / 模型 / 生成 tab，
   *  并保持模型菜单展开，便于继续挑具体模型。 */
  function setCategory(key) {
    const def = CATEGORY_DEFAULTS[key];
    if (!def) return;
    // 文生视频必须无参考图；图生视频保留已上传的参考图。
    if (key === "text2vid") clearImage();
    setMode(def.mode);
    state.category = key; // setMode 按模式推导，这里强制为用户所选类别
    if (window.GenerationUI && window.GenerationUI.setMode) {
      window.GenerationUI.setMode(def.gmode);
    }
    syncModelFilter();
    const menu = $("composer-model-menu");
    if (menu) menu.hidden = false;
    const btn = $("composer-model-btn");
    if (btn) btn.setAttribute("aria-expanded", "true");
  }

  /** 右栏生成 tab / 参考图变化时的反向联动：只更新类别与过滤，不改创作框模式。 */
  function syncCategoryFromGMode(gmode) {
    const cat = GMODE_TO_CATEGORY[gmode];
    if (!cat) return;
    state.category = cat;
    syncModelFilter();
  }

  function settingModelLabel() {
    const model = MODE_TO_MODEL[state.mode] || state.model;
    return MODEL_LABELS[model] || MODEL_LABELS.minimaxH3;
  }

  function refreshSettingsModel() {
    document.querySelectorAll(".settings-model-value").forEach((el) => {
      el.textContent = settingModelLabel();
    });
  }

  /* 设置按钮摘要：非智能项显示在工具条上（如 16:9 · 720P），全智能时显示“创作设置” */
  function syncSettingsSummary() {
    const el = document.getElementById("composer-settings-summary");
    if (!el) return;
    const tab = state.settingTab || "video";
    const pane = document.querySelector(`[data-setting-pane="${tab}"]`);
    const ratioBtn = pane ? pane.querySelector("[data-ratio].active") : null;
    const qualityBtn = pane ? pane.querySelector("[data-quality].active") : null;
    const ratio = ratioBtn ? String(ratioBtn.dataset.ratio || "smart") : "smart";
    const quality = qualityBtn ? String(qualityBtn.dataset.quality || "smart") : "smart";
    const parts = [];
    if (ratio !== "smart") parts.push(ratio.toUpperCase());
    if (quality !== "smart") parts.push(quality.toUpperCase());
    el.textContent = parts.length ? parts.join(" · ") : "创作设置";
  }

  function setSettingTab(tab) {
    state.settingTab = tab;
    document.querySelectorAll("[data-setting-tab]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.settingTab === tab);
    });
    document.querySelectorAll("[data-setting-pane]").forEach((pane) => {
      pane.hidden = pane.dataset.settingPane !== tab;
    });
    syncSettingsSummary();
  }

  function generationMode() {
    if (state.mode === "video") return state.imageName ? "img2vid" : "text2vid";
    return MODE_TO_GENERATE[state.mode] || null;
  }

  function setMode(mode) {
    if (!(mode in MODE_LABELS)) return;
    state.mode = mode;
    const label = $("composer-mode-label");
    if (label) label.textContent = MODE_LABELS[mode];
    setMenuActive("composer-mode-menu", "data-compose-mode", mode);
    const model = MODE_TO_MODEL[mode];
    if (model) {
      state.model = model;
      const modelLabel = $("composer-model-label");
      if (modelLabel) modelLabel.textContent = MODEL_LABELS[model];
      setMenuActive("composer-model-menu", "data-model", model);
    }
    refreshSettingsModel();
    // 模式变化自动推导生成类别并过滤右下角模型列表
    state.category = deriveCategory();
    syncModelFilter();
    closeMenus();

    if (mode === "agent") return;

    const gmode = generationMode();
    if (window.showRightPanel) window.showRightPanel("generate");
    if (gmode && window.GenerationUI) window.GenerationUI.setMode(gmode);
    setSettingTab(mode === "video" ? "video" : "image");
  }

  function setModel(model) {
    if (!(model in MODEL_LABELS)) return;
    state.model = model;
    const label = $("composer-model-label");
    if (label) label.textContent = MODEL_LABELS[model];
    setMenuActive("composer-model-menu", "data-model", model);
    refreshSettingsModel();
    closeMenus();

    // 模型与生成模式一一对应：选模型即切到对应模式，保证界面展示与实际执行链路一致。
    const target = MODEL_TO_MODE[model];
    if (target) {
      setMode(target); // 内部会按模式推导类别并重新过滤模型
    } else {
      state.category = deriveCategory();
      syncModelFilter();
    }
  }

  function applyGenerateSetting(key, value) {
    const map = {
      width: "generate-width",
      height: "generate-height",
      steps: "generate-steps",
    };
    const el = $(map[key]);
    if (el) el.value = String(value);
    // 创作框的快捷档位写的是右栏参数，记为当前模式的手动微调值。
    if (window.GenerationUI && window.GenerationUI.captureParams) {
      window.GenerationUI.captureParams();
    }
  }

  function primaryImage() {
    return state.images.find((item) => item.primary) || state.images[0] || null;
  }

  /* 多参考图自动编排：每张图带 pic 编号（对应剧本里的 <Picture N>）。
   * 默认按上传/粘贴顺序自动编号；点击缩略图角标可交换编号。
   * 发送时按编号排序送入工作流：P1 → ref_image_0 → <Picture 1>，依此类推。 */
  function renumberPictures() {
    const ordered = state.images
      .slice()
      .sort((a, b) => (a.pic || a.seq) - (b.pic || b.seq) || a.seq - b.seq);
    ordered.forEach((item, index) => {
      item.pic = index + 1;
    });
  }

  function imageNames() {
    // 按剧本编号顺序输出：后端 ref_images[0] 对应 <Picture 1>（ref_image_0）。
    // 主图仍单独用于单图参数 image，但不再强行占据 Picture 1。
    return state.images
      .slice()
      .sort((a, b) => (a.pic || a.seq) - (b.pic || b.seq) || a.seq - b.seq)
      .map((item) => item.name)
      .filter(Boolean);
  }

  /* 主图用于单图参数 image，全部图片用于多图参数 images。 */
  function syncPrimary() {
    const main = primaryImage();
    state.imageName = main ? main.name : "";
    state.imageUrl = main ? main.url : "";
    if (window.GenerationUI) {
      if (window.GenerationUI.setImages) window.GenerationUI.setImages(imageNames());
      window.GenerationUI.setImage(state.imageName);
    }
    if (state.mode === "video" && window.GenerationUI) {
      window.GenerationUI.setMode(state.imageName ? "img2vid" : "text2vid");
    }
  }

  function renderThumbs() {
    const box = $("composer-thumbs");
    if (!box) return;
    box.innerHTML = "";
    if (!state.images.length) {
      box.hidden = true;
      return;
    }
    box.hidden = false;
    state.images.forEach((item) => {
      const wrap = document.createElement("div");
      wrap.className = "composer-thumb" + (item.primary ? " is-primary" : "");
      wrap.dataset.imageId = item.id;
      wrap.title = item.name + (item.primary ? "（主图）" : "（点击设为主图）");
      const img = document.createElement("img");
      img.src = item.url;
      img.alt = item.name;
      wrap.appendChild(img);
      wrap.addEventListener("click", () => setPrimary(item.id));
      // <Picture N> 编号角标：对应剧本里的标记，可下拉交换编号
      const picSel = document.createElement("select");
      picSel.className = "composer-thumb-pic";
      picSel.title = "剧本标记 <Picture " + item.pic + "> 对应这张图；下拉可改成其他编号";
      for (let i = 1; i <= state.images.length; i += 1) {
        const opt = document.createElement("option");
        opt.value = String(i);
        opt.textContent = "P" + i;
        picSel.appendChild(opt);
      }
      picSel.value = String(item.pic);
      picSel.addEventListener("click", (event) => event.stopPropagation());
      picSel.addEventListener("change", () => {
        const target = Number(picSel.value) || item.pic;
        if (target === item.pic) return;
        const other = state.images.find((o) => o !== item && o.pic === target);
        const prev = item.pic;
        item.pic = target;
        if (other) other.pic = prev;
        renumberPictures();
        renderThumbs();
        syncPrimary();
      });
      wrap.appendChild(picSel);
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "composer-thumb-remove";
      remove.title = "移除这张图片";
      remove.textContent = "×";
      remove.addEventListener("click", (event) => {
        event.stopPropagation();
        removeImage(item.id);
      });
      wrap.appendChild(remove);
      box.appendChild(wrap);
    });
    const clear = document.createElement("button");
    clear.type = "button";
    clear.className = "composer-thumbs-clear";
    clear.title = "清空全部参考图";
    clear.textContent = "清空";
    clear.addEventListener("click", clearImage);
    box.appendChild(clear);
  }

  function setPrimary(id) {
    state.images.forEach((item) => {
      item.primary = item.id === id;
    });
    renderThumbs();
    syncPrimary();
  }

  function removeImage(id) {
    const index = state.images.findIndex((item) => item.id === id);
    if (index < 0) return;
    const [item] = state.images.splice(index, 1);
    if (item && item.url) URL.revokeObjectURL(item.url);
    if (state.images.length && !state.images.some((entry) => entry.primary)) {
      state.images[0].primary = true;
    }
    renumberPictures();
    renderThumbs();
    syncPrimary();
  }

  function clearImage() {
    state.images.forEach((item) => {
      if (item.url) URL.revokeObjectURL(item.url);
    });
    state.images = [];
    state.imageName = "";
    state.imageUrl = "";
    const file = $("composer-file");
    if (file) file.value = "";
    renderThumbs();
    if (window.GenerationUI) {
      if (window.GenerationUI.setImages) window.GenerationUI.setImages([]);
      window.GenerationUI.setImage("");
    }
    if (state.mode === "video" && window.GenerationUI) window.GenerationUI.setMode("text2vid");
  }

  function imageFileName(file) {
    const ext = {
      "image/png": "png",
      "image/jpeg": "jpg",
      "image/webp": "webp",
      "image/gif": "gif",
      "image/bmp": "bmp",
    }[file && file.type] || "png";
    const d = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    state.imageSeq += 1;
    return `pasted-${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}-${state.imageSeq}.${ext}`;
  }

  /* 收集剪贴板里的全部图片（多张截图 / 一次复制多图），按内容去重。
   * 坑：同一次 paste 里 clipboardData.items[i].getAsFile() 与 clipboardData.files[i]
   * 是同一张图的两个不同 File 实例，lastModified 可能不同。若两个集合都遍历，
   * 旧去重键 name|size|lastModified 会失效，同一张图被添加两次（表现为粘贴一张
   * 图出现两个缩略图）。这里优先读 items，仅当 items 无图片时才用 files 兜底，
   * 并用 type|size|name 作为稳定指纹。 */
  function clipboardImages(event) {
    const data = event && event.clipboardData;
    if (!data) return [];
    const found = [];
    const seen = new Set();
    const add = (file) => {
      if (!file || !(file.type || "").startsWith("image/")) return;
      const key = [file.type || "", file.size, file.name || ""].join("|");
      if (seen.has(key)) return;
      seen.add(key);
      found.push(file);
    };
    Array.from(data.items || []).forEach((item) => {
      if (item && item.kind === "file") add(item.getAsFile && item.getAsFile());
    });
    if (!found.length) Array.from(data.files || []).forEach(add);
    return found;
  }

  async function handleFiles(files) {
    // 同批次内再去重一次：拖入 / 选择 / 粘贴都可能把同一个文件传入两次
    const batchSeen = new Set();
    const list = Array.from(files || []).filter((file) => {
      if (!file || !(file.type || "").startsWith("image/")) return false;
      const key = [file.type || "", file.size, file.name || ""].join("|");
      if (batchSeen.has(key)) return false;
      batchSeen.add(key);
      return true;
    });
    if (!list.length) return;
    const room = imageLimit() - state.images.length;
    if (room <= 0) {
      window.alert(`最多只能添加 ${MAX_IMAGES} 张参考图`);
      return;
    }
    const accepted = list.slice(0, room);
    if (list.length > room) {
      window.alert(`最多 ${MAX_IMAGES} 张参考图，本次只添加前 ${room} 张`);
    }

    const entries = accepted.map((file) => {
      const name = imageFileName(file);
      state.imageSeq += 1;
      return {
        id: "img-" + Date.now() + "-" + state.imageSeq,
        name: name,
        url: URL.createObjectURL(file),
        primary: false,
        pic: 0,
        seq: state.imageSeq,
        file,
      };
    });
    if (!state.images.length && entries.length) entries[0].primary = true;
    state.images.push(...entries);
    renumberPictures();
    renderThumbs();
    syncPrimary();

    await Promise.all(
      entries.map(async (entry) => {
        try {
          const form = new FormData();
          form.append("file", entry.file, entry.name);
          const response = await window.aiueFetch("/api/v1/comfyui/input-images", {
            method: "POST",
            body: form,
          });
          const body = await response.json().catch(() => ({}));
          if (!response.ok) {
            const message = (body && (body.message || body.detail)) || response.status;
            throw new Error(typeof message === "string" ? message : JSON.stringify(message));
          }
          const detail = body && body.data !== undefined ? body.data : body;
          entry.name = (detail && detail.name) || entry.name;
          entry.file = null;
          renderThumbs();
          syncPrimary();
        } catch (err) {
          window.alert("参考图上传到 ComfyUI 失败：" + err.message);
          removeImage(entry.id);
        }
      })
    );
  }

  /* 生成任务提交成功后调用：清空文字、参考图，创作设置恢复默认。
   * 模式/模型保留，便于连续生成同类内容。 */
  function resetForSubmit() {
    const input = $("chat-input");
    if (input) {
      input.value = "";
      input.style.height = "";
      // 触发联动刷新（清空 @ 引用胶囊、关闭候选菜单）
      input.dispatchEvent(new Event("input", { bubbles: true }));
    }
    clearImage();

    state.ratio = { video: "smart", image: "smart" };
    state.quality = { video: "smart", image: "smart" };
    document.querySelectorAll("[data-ratio-group]").forEach((group) => {
      group.querySelectorAll("[data-ratio]").forEach((btn) => {
        btn.classList.toggle("active", btn.dataset.ratio === "smart");
      });
    });
    document.querySelectorAll("[data-quality-group]").forEach((group) => {
      group.querySelectorAll("[data-quality]").forEach((btn) => {
        btn.classList.toggle("active", btn.dataset.quality === "smart");
      });
    });

    // 同步右栏生成面板的宽高/步数为当前模式对应的“智能”默认值
    const groupKey = state.mode === "video" ? "video" : "image";
    const ratioGroup = document.querySelector(`[data-ratio-group="${groupKey}"]`);
    const smartRatio = ratioGroup && ratioGroup.querySelector('[data-ratio="smart"]');
    if (smartRatio) {
      applyGenerateSetting("width", smartRatio.dataset.width);
      applyGenerateSetting("height", smartRatio.dataset.height);
    }
    const qualityGroup = document.querySelector(`[data-quality-group="${groupKey}"]`);
    const smartQuality = qualityGroup && qualityGroup.querySelector('[data-quality="smart"]');
    if (smartQuality) applyGenerateSetting("steps", smartQuality.dataset.steps);

    syncSettingsSummary();
    closeSettings();
  }

  function syncImageName(name) {
    if (!name) {
      clearImage();
      return;
    }
    const existing = state.images.find((item) => item.name === name);
    if (existing) {
      setPrimary(existing.id);
      return;
    }
    // 下拉里选的是 ComfyUI input 目录中已有的图片，直接作为唯一参考图
    state.images.forEach((item) => {
      if (item.url) URL.revokeObjectURL(item.url);
    });
    state.images = [
      {
        id: "img-external-" + Date.now(),
        name: name,
        url: "/api/v1/comfyui/view?type=input&filename=" + encodeURIComponent(name),
        primary: true,
        pic: 1,
        seq: ++state.imageSeq,
        file: null,
      },
    ];
    renderThumbs();
    syncPrimary();
  }

  /* 历史生成记录「复用参数」：把该次生成的全部参考图一次性回显到创作框。
   * 这些文件已在 ComfyUI input 目录中，无需重新上传；按原顺序恢复 <Picture N>
   * 编号，第一张作为主图（单图参数 image）。 */
  function restoreImageNames(names) {
    const list = Array.isArray(names) ? names.filter(Boolean) : [];
    const seen = new Set();
    const unique = [];
    list.forEach((name) => {
      const key = String(name);
      if (seen.has(key)) return;
      seen.add(key);
      unique.push(key);
    });
    if (!unique.length) {
      clearImage();
      return;
    }
    const limit = imageLimit();
    if (unique.length > limit) unique.length = limit;

    state.images.forEach((item) => {
      if (item.url && item.url.indexOf("blob:") === 0) URL.revokeObjectURL(item.url);
    });
    state.images = unique.map((name, index) => ({
      id: "img-reuse-" + Date.now() + "-" + index,
      name: name,
      url: "/api/v1/comfyui/view?type=input&filename=" + encodeURIComponent(name),
      primary: index === 0,
      pic: index + 1,
      seq: ++state.imageSeq,
      file: null,
    }));
    const file = $("composer-file");
    if (file) file.value = "";
    renderThumbs();
    syncPrimary();
  }

  function getImageNames() {
    return imageNames();
  }

  function insertAtCursor(text) {
    const input = $("chat-input");
    if (!input) return;
    const start = input.selectionStart ?? input.value.length;
    const end = input.selectionEnd ?? input.value.length;
    input.value = input.value.slice(0, start) + text + input.value.slice(end);
    const pos = start + text.length;
    input.setSelectionRange(pos, pos);
    input.focus();
  }

  function initVoice() {
    const btn = $("composer-mic");
    if (!btn) return;
    btn.addEventListener("click", () => {
      const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!Recognition) {
        insertAtCursor("");
        return;
      }
      const recognition = new Recognition();
      recognition.lang = "zh-CN";
      recognition.interimResults = false;
      recognition.onresult = (event) => {
        const text = event.results[0][0].transcript;
        insertAtCursor(text);
      };
      recognition.start();
    });
  }

  function init() {
    const modeBtn = $("composer-mode-btn");
    const modelBtn = $("composer-model-btn");
    const settingsBtn = $("composer-settings");
    const settingsPanel = $("composer-settings-panel");
    const upload = $("composer-upload");
    const fileInput = $("composer-file");
    const form = $("chat-form");

    if (modeBtn) modeBtn.addEventListener("click", () => toggleMenu("composer-mode-menu", "composer-mode-btn"));
    if (modelBtn) modelBtn.addEventListener("click", () => toggleMenu("composer-model-menu", "composer-model-btn"));

    document.querySelectorAll("[data-compose-mode]").forEach((btn) => {
      btn.addEventListener("click", () => setMode(btn.dataset.composeMode));
    });
    document.querySelectorAll("[data-model]").forEach((btn) => {
      btn.addEventListener("click", () => setModel(btn.dataset.model));
    });
    // 6 大生成类别 chip：选中后模型下拉自动过滤，并切到该类别默认模式 / 模型
    document.querySelectorAll("#composer-model-cats [data-cat]").forEach((btn) => {
      btn.addEventListener("click", () => setCategory(btn.dataset.cat));
    });

    if (settingsBtn && settingsPanel) {
      settingsBtn.addEventListener("click", () => {
        const opening = settingsPanel.hidden;
        closeMenus();
        settingsPanel.hidden = !opening;
        settingsBtn.setAttribute("aria-expanded", String(opening));
      });
    }

    document.addEventListener("click", (event) => {
      if (!event.target.closest(".composer-dropdown")) closeMenus();
      if (!event.target.closest("#composer-settings-panel") && !event.target.closest("#composer-settings")) {
        closeSettings();
      }
    });

    document.querySelectorAll("[data-setting-tab]").forEach((btn) => {
      btn.addEventListener("click", () => setSettingTab(btn.dataset.settingTab));
    });

    document.querySelectorAll("[data-ratio]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const group = btn.closest("[data-ratio-group]");
        const key = group ? group.dataset.ratioGroup : "video";
        state.ratio[key] = btn.dataset.ratio;
        group.querySelectorAll("[data-ratio]").forEach((item) => item.classList.toggle("active", item === btn));
        applyGenerateSetting("width", btn.dataset.width);
        applyGenerateSetting("height", btn.dataset.height);
        syncSettingsSummary();
      });
    });

    document.querySelectorAll("[data-quality]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const group = btn.closest("[data-quality-group]");
        const key = group ? group.dataset.qualityGroup : "video";
        state.quality[key] = btn.dataset.quality;
        group.querySelectorAll("[data-quality]").forEach((item) => item.classList.toggle("active", item === btn));
        applyGenerateSetting("steps", btn.dataset.steps);
        syncSettingsSummary();
      });
    });

    if (upload && fileInput) upload.addEventListener("click", () => fileInput.click());
    if (fileInput) {
      fileInput.addEventListener("change", () => {
        void handleFiles(fileInput.files);
      });
    }

    // 直接在输入框粘贴剪贴板图片（可一次多张），全部上传到 ComfyUI input
    // 仅 ComfyUI 作用域启用：其他作用域（UE / Blender）使用默认对话框
    const isComfyScope = () => {
      const chatForm = document.getElementById("chat-form");
      return !!(chatForm && chatForm.classList.contains("comfy-composer"));
    };
    if (form) {
      let lastPaste = { at: 0, key: "" };
      form.addEventListener("paste", (event) => {
        if (!isComfyScope()) return;
        const files = clipboardImages(event);
        if (!files.length) return;
        event.preventDefault();
        // 同一批图片若被 paste 事件重复触发（浏览器/重复绑定监听器），只处理一次
        const key = files
          .map((file) => [file.type || "", file.size, file.name || ""].join("|"))
          .join(";");
        const now = Date.now();
        if (key === lastPaste.key && now - lastPaste.at < 500) return;
        lastPaste = { at: now, key: key };
        void handleFiles(files);
      });
    }

    // 支持把多张图片一次拖进创作框
    const composerMain = document.querySelector(".composer-main");
    if (composerMain) {
      const stopHighlight = () => composerMain.classList.remove("is-dropping");
      composerMain.addEventListener("dragover", (event) => {
        if (!event.dataTransfer || !Array.from(event.dataTransfer.types || []).includes("Files")) return;
        event.preventDefault();
        composerMain.classList.add("is-dropping");
      });
      composerMain.addEventListener("dragleave", (event) => {
        if (!composerMain.contains(event.relatedTarget)) stopHighlight();
      });
      composerMain.addEventListener("drop", (event) => {
        if (!isComfyScope()) return;
        const files = event.dataTransfer && event.dataTransfer.files;
        const images = files && Array.from(files).filter((item) => (item.type || "").startsWith("image/"));
        if (!images || !images.length) return;
        event.preventDefault();
        stopHighlight();
        void handleFiles(images);
      });
      window.addEventListener("dragend", stopHighlight);
    }

    const skills = $("composer-skills");
    if (skills) skills.addEventListener("click", () => insertAtCursor("/"));
    const mention = $("composer-mention");
    if (mention) {
      mention.addEventListener("click", () => {
        const input = $("chat-input");
        if (input && window.GenerationUI && window.GenerationUI.openImageMention) {
          // 打开 @图片引用候选（即梦式 @image#N:文件名）
          window.GenerationUI.openImageMention(input);
        } else {
          insertAtCursor("@");
        }
      });
    }

    // 聊天创作框提示词 @图片引用：与右栏生成面板共用解析/候选/胶囊组件。
    // 提交时 GenerationUI.buildParameters 会把引用映射到 image/images/ref_images，
    // 并把标记从 prompt 中剥离后再发给工作流。
    const chatInput = $("chat-input");
    if (chatInput && window.GenerationUI && window.GenerationUI.attachImageMention) {
      const refsBar = document.createElement("div");
      refsBar.id = "composer-refs";
      refsBar.className = "at-ref-bar";
      refsBar.hidden = true;
      const toolbar = document.querySelector(".composer-toolbar");
      const host = toolbar ? toolbar.parentElement : chatInput.parentElement;
      if (host) host.insertBefore(refsBar, toolbar || chatInput.nextSibling);
      window.GenerationUI.attachImageMention(chatInput, { refsBar });
    }

    if (form) {
      form.addEventListener(
        "submit",
        (event) => {
          if (state.mode === "agent") return;
          event.preventDefault();
          event.stopImmediatePropagation();
          const input = $("chat-input");
          const text = (input && input.value.trim()) || "";
          if (!text && state.mode !== "img23d") {
            if (input) input.focus();
            return;
          }
          if (window.GenerationUI) {
            window.GenerationUI.setPrompt(text);
            window.GenerationUI.submit();
          }
        },
        true
      );
    }

    initVoice();
    refreshSettingsModel();
    syncModelFilter(); // 初始按当前模式（默认 Agent → 全部模型）渲染过滤
  }

  window.ComposerUI = {
    init,
    setMode,
    setModel,
    setCategory,
    syncCategoryFromGMode,
    syncModelFilter,
    syncImageName,
    restoreImageNames,
    resetForSubmit,
    getImageNames,
    getCategory: () => state.category,
    getMode: () => state.mode,
    getModel: () => state.model,
  };
})();
