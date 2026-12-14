/* 统一生成面板：文生图 / 图生视频 / 文生视频。
 * 只调用统一生成入口 /api/v1/generate，产物由后端登记进资产库；
 * 是否推送 UE 由用户在结果卡片上按需触发。 */
(function () {
  const STATUS_LABELS = {
    DRAFT: '草稿',
    VALIDATING: '校验中',
    QUEUED: '排队中',
    RUNNING: '执行中',
    SUCCEEDED: '成功',
    FAILED: '失败',
    CANCELLED: '已取消',
    NEEDS_REVIEW: '待审批',
    NEEDS_RECONCILIATION: '需人工核对',
  };
  const TERMINAL = new Set(['SUCCEEDED', 'FAILED', 'CANCELLED', 'NEEDS_RECONCILIATION']);
  const REVIEW_LABELS = {
    PENDING_REVIEW: '待审核',
    APPROVED: '已通过',
    REJECTED: '已驳回',
  };
  const STATIC_FIELDS = new Set(['prompt', 'negative_prompt', 'width', 'height', 'seed', 'steps']);
  // images / ref_images 由创作框的多图列表程序化提交（按 <Picture N> 编号排序），
  // 不在右栏生成表单里放置输入控件。
  const HIDDEN_FIELDS = new Set(['images', 'ref_images']);
  const EXTRA_LABELS = {
    image: '参考图片',
    cfg: 'CFG 引导强度',
    cfg_scale: 'LM 引导强度',
    duration: '时长（秒）',
    lora_strength: 'LoRA 强度',
    texture_size: '贴图分辨率（UV）',
    target_resolution: '形状分辨率（体素）',
    ss_steps: '结构采样步数',
    ss_cfg: '结构引导强度',
    slat_steps: '形状采样步数',
    sampler_name: '采样器',
    texture_steps: '纹理采样步数',
    target_face_count: '网格面数上限',
    remesh_resolution: '重网格分辨率',
    remove_background: '自动抠图',
    filename_prefix: '输出文件名前缀',
    lyrics: '歌词（留空=纯BGM）',
    bpm: '速度 BPM',
    language: '歌词语言',
    keyscale: '调式',
    timesignature: '拍号',
    temperature: 'LM 采样温度',
  };

  const PRESET_TIERS = ['low', 'medium', 'high'];
  const PRESET_LABELS = { low: '低', medium: '中', high: '高' };
  // 目标机器：32G 内存 + RTX 4070 Ti Super(16G)。这些值只写入右栏表单，
  // 不修改工作流文件；提交时仍由 schema 做类型/上下限校验。
  const IMAGE_PRESETS = {
    low: {
      width: 768, height: 768, steps: 6, cfg: 1.0, seed: 42,
      negative_prompt: 'blurry, low quality, watermark',
    },
    medium: {
      width: 1024, height: 1024, steps: 9, cfg: 1.0, seed: 42,
      negative_prompt: 'blurry, low quality, watermark',
    },
    high: {
      width: 1280, height: 1280, steps: 16, cfg: 1.0, seed: 42,
      negative_prompt: 'blurry, low quality, watermark',
    },
  };
  const VIDEO_PRESETS = {
    low: {
      width: 480, height: 864, duration: 5, steps: 6, lora_strength: 0.65,
      ref_image_size: 'match', seed: 42,
    },
    medium: {
      width: 480, height: 864, duration: 8, steps: 8, lora_strength: 0.75,
      ref_image_size: 'match', seed: 42,
    },
    high: {
      width: 720, height: 1280, duration: 10, steps: 12, lora_strength: 0.85,
      ref_image_size: 'max', seed: 42,
    },
  };
  const PRESETS = {
    text2img: IMAGE_PRESETS,
    flux1_dev: {
      low: { width: 768, height: 768, steps: 12, cfg: 1.0, seed: 42 },
      medium: { width: 1024, height: 1024, steps: 20, cfg: 1.0, seed: 42 },
      high: { width: 1280, height: 1280, steps: 28, cfg: 1.0, seed: 42 },
    },
    img2vid: VIDEO_PRESETS,
    text2vid: VIDEO_PRESETS,
    img23d: {
      low: {
        ss_steps: 8, ss_cfg: 7.5, slat_steps: 12, sampler_name: 'euler',
        texture_steps: 8, target_resolution: 1024, texture_size: 2048,
        remove_background: true, target_face_count: 800000, remesh_resolution: 768,
        seed: 42, filename_prefix: '3d/ComfyUI',
      },
      medium: {
        ss_steps: 12, ss_cfg: 7.5, slat_steps: 20, sampler_name: 'euler',
        texture_steps: 12, target_resolution: 1024, texture_size: 4096,
        remove_background: true, target_face_count: 1537900, remesh_resolution: 1332,
        seed: 42, filename_prefix: '3d/ComfyUI',
      },
      high: {
        ss_steps: 16, ss_cfg: 7.5, slat_steps: 28, sampler_name: 'euler',
        texture_steps: 16, target_resolution: 1536, texture_size: 6144,
        remove_background: true, target_face_count: 2500000, remesh_resolution: 1536,
        seed: 42, filename_prefix: '3d/ComfyUI',
      },
    },
    img2img_bg_replace: {
      low: { steps: 2, cfg: 1.0, seed: 42 },
      medium: { steps: 4, cfg: 1.0, seed: 42 },
      high: { steps: 8, cfg: 1.2, seed: 42 },
    },
    ace_step15: {
      low: {
        duration: 20, steps: 6, cfg: 1.0, cfg_scale: 1.5, temperature: 0.8,
        bpm: 80, language: 'en', keyscale: 'C major', timesignature: '4', seed: 31,
      },
      medium: {
        duration: 30, steps: 8, cfg: 1.0, cfg_scale: 2.0, temperature: 0.85,
        bpm: 80, language: 'en', keyscale: 'C major', timesignature: '4', seed: 31,
      },
      high: {
        duration: 60, steps: 12, cfg: 1.0, cfg_scale: 2.5, temperature: 0.9,
        bpm: 80, language: 'en', keyscale: 'C major', timesignature: '4', seed: 31,
      },
    },
    stable_audio3: {
      low: { duration: 15, steps: 30, cfg: 6.0, seed: 42 },
      medium: { duration: 30, steps: 50, cfg: 7.0, seed: 42 },
      high: { duration: 60, steps: 80, cfg: 7.5, seed: 42 },
    },
  };
  // Pixal3D MV 与 Trellis2 共用同一套 3D 参数档次，避免重复维护。
  PRESETS.img23d_pixal3d = PRESETS.img23d;
  PRESETS.img2img_bg_replace_multi = PRESETS.img2img_bg_replace;

  // 后端接口尚未重启/新模板尚未注册时，仍让下拉选择反映目标工作流；
  // 后端返回同名模式时以后端为准，available 也会随注册状态更新。
  const FALLBACK_MODES = {
    img23d_pixal3d: {
      mode: 'img23d_pixal3d',
      label: '图生3D · Pixal3D MV',
      workflow_id: 'img23d_pixal3d_mv_v1',
      asset_type: 'MODEL',
      available: false,
    },
    img2img_bg_replace_multi: {
      mode: 'img2img_bg_replace_multi',
      label: '换背景 · 多图',
      workflow_id: 'img2img_bg_replace_multi',
      asset_type: 'IMAGE',
      available: false,
    },
  };

  const state = {
    mode: 'text2img',
    modes: [],
    schemas: {},
    extras: {},
    presetByMode: {},
    modeParams: {},
    polling: false,
    imageName: '',
    imageNames: [],
    inputImages: [],
    live: { socket: null, promptId: null, nodes: {}, label: '', percent: null },
    chat: {
      taskId: null,
      userEl: null,
      assistantEl: null,
      bubble: null,
      card: null,
      percent: null,
      label: '',
      taskLabel: '',
      elapsed: '',
      status: 'idle',
      mode: '',
      uid: '',
      images: [],
      prompt: '',
      assets: [],
      savedAt: '',
    },
  };

  function unwrap(body) {
    if (!body) return {};
    return body.data !== undefined ? body.data : body;
  }

  async function request(path, options) {
    const response = await window.aiueFetch(path, options);
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      const message = (body && (body.message || body.detail)) || response.status;
      throw new Error(typeof message === 'string' ? message : JSON.stringify(message));
    }
    return unwrap(body);
  }

  const $ = (id) => document.getElementById(id);
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  function setStatus(text) {
    const el = $('generate-status');
    if (el) el.textContent = text;
  }

  function modeSpec(mode) {
    return state.modes.find((item) => item.mode === mode) || null;
  }

  function isParamField(el) {
    if (!el || !el.id) return false;
    if (
      ['generate-negative', 'generate-width', 'generate-height', 'generate-seed', 'generate-steps'].includes(
        el.id
      )
    ) {
      return true;
    }
    return el.id.startsWith('generate-extra-');
  }

  function coercePresetValue(value, spec) {
    if (value === undefined || !spec || typeof spec !== 'object') return undefined;
    if (spec.type === 'boolean') return value === true || value === 'true';
    let out = value;
    if (spec.type === 'integer' || spec.type === 'number') {
      out = Number(value);
      if (!Number.isFinite(out)) return undefined;
      if (typeof spec.minimum === 'number') out = Math.max(spec.minimum, out);
      if (typeof spec.maximum === 'number') out = Math.min(spec.maximum, out);
      if (spec.type === 'integer') out = Math.round(out);
    }
    if (Array.isArray(spec.enum) && spec.enum.length && !spec.enum.includes(out)) {
      return spec.default !== undefined ? spec.default : spec.enum[0];
    }
    return out;
  }

  function presetValuesFor(mode, tier, properties) {
    const raw = ((PRESETS[mode] || {})[tier]) || {};
    const values = {};
    Object.entries(raw).forEach(([key, value]) => {
      if (!properties[key]) return;
      const coerced = coercePresetValue(value, properties[key]);
      if (coerced !== undefined) values[key] = coerced;
    });
    return values;
  }

  function presetKeysFor(mode) {
    const keys = new Set();
    Object.values(PRESETS[mode] || {}).forEach((values) => {
      Object.keys(values).forEach((key) => keys.add(key));
    });
    return keys;
  }

  function applyPresetTabs() {
    const tier = state.presetByMode[state.mode] || 'medium';
    document.querySelectorAll('#generate-presets [data-preset]').forEach((button) => {
      button.classList.toggle('active', button.dataset.preset === tier);
    });
    const hint = $('generate-preset-hint');
    if (hint) {
      const custom = Boolean(
        state.modeParams[state.mode] && Object.keys(state.modeParams[state.mode]).length
      );
      hint.textContent = custom
        ? '当前为手动微调值；点击高/中/低可恢复预设。'
        : '按 32G 内存 / RTX 4070 Ti Super 预设，可手动微调。';
    }
  }

  function captureCurrentParams() {
    if (!state.mode) return;
    const values = {};
    presetKeysFor(state.mode).forEach((key) => {
      const field = ['negative_prompt', 'width', 'height', 'seed', 'steps'].includes(key)
        ? $('generate-' + key)
        : (state.extras[key] || {}).input;
      if (field) values[key] = field.value;
    });
    state.modeParams[state.mode] = values;
    applyPresetTabs();
  }

  function applyCurrentParams(properties) {
    const mode = state.mode;
    const tier = state.presetByMode[mode] || 'medium';
    const values = state.modeParams[mode] || presetValuesFor(mode, tier, properties);
    Object.entries(values).forEach(([key, value]) => {
      if (!properties[key]) return;
      const text = typeof value === 'boolean' ? (value ? 'true' : 'false') : String(value);
      if (['negative_prompt', 'width', 'height', 'seed', 'steps'].includes(key)) {
        const field = $('generate-' + key);
        if (field) field.value = text;
        return;
      }
      const extra = state.extras[key];
      if (extra) extra.input.value = text;
    });
  }

  async function applyPreset(tier) {
    if (!PRESET_TIERS.includes(tier)) return;
    const mode = state.mode;
    state.presetByMode[mode] = tier;
    delete state.modeParams[mode];
    applyPresetTabs();
    const schema = await loadSchema(mode);
    if (state.mode !== mode) return;
    applyCurrentParams(schema.properties || {});
    setStatus('已应用' + PRESET_LABELS[tier] + '档参数，可继续手动微调');
  }

  /* ---------------- 模式 ---------------- */

  function applyModeTabs() {
    document.querySelectorAll('#generate-modes .tab').forEach((tab) => {
      const spec = modeSpec(tab.dataset.gmode);
      const available = Boolean(spec && spec.available);
      tab.disabled = !available;
      tab.classList.toggle('active', tab.dataset.gmode === state.mode);
      tab.title = available
        ? '使用工作流 ' + spec.workflow_id
        : '需要先注册工作流 ' + (spec ? spec.workflow_id : tab.dataset.gmode);
    });
    const badge = $('generate-workflow-badge');
    const spec = modeSpec(state.mode);
    if (badge) badge.textContent = spec ? spec.workflow_id : '—';
    const promptInput = $('generate-prompt');
    if (promptInput) {
      promptInput.placeholder =
        (state.mode === 'img2img_bg_replace' || state.mode === 'img2img_bg_replace_multi')
          ? '编辑指令，例如：Replace the background with a misty ancient Chinese street in spring, keep the person exactly unchanged'
          : state.mode === 'ace_step15'
            ? '风格与配器标签，例如：warm mandopop, soft female vocal, acoustic guitar, gentle piano, 80 BPM, clean mix'
            : state.mode === 'stable_audio3'
              ? '音乐描述，例如：Lo-fi hip-hop chill track with mellow electric piano, warm vinyl crackle, soft drums, 80 BPM'
              : state.mode === 'flux1_dev'
                ? '画面描述（英文最稳），例如：Cinematic portrait of a young artist, warm natural daylight, film grain, high detail'
                : '描述你想要的画面，例如：A classic soccer ball on a plain white studio background, product photo';
    }
  }

  function updateModeHint() {
    const hint = $('generate-hint');
    const spec = modeSpec(state.mode);
    if (!hint || !spec) return;
    if (state.mode === 'img23d_pixal3d') {
      hint.textContent = spec.available
        ? 'Pixal3D 多视图：按 front / left / back / right 顺序上传 4 张参考图，生成 GLB 并登记为 MODEL。'
        : 'Pixal3D MV 所需工作流 img23d_pixal3d_mv_v1 未注册或已停用。';
      return;
    }
    if (state.mode === 'img23d') {
      hint.textContent = spec.available
        ? '图生3D Trellis2：上传参考图（可多张）生成 GLB，结果自动登记到资产库。'
        : '图生3D 所需工作流 img23d_trellis2_multi 未注册或已停用。';
      return;
    }
    if (state.mode === 'img2img_bg_replace') {
      hint.textContent = spec.available
        ? '需先选择或上传参考图；提示词写「换成什么背景 + 保留什么主体」，产物按图片登记到资产库。'
        : '换背景所需工作流 img2img_bg_replace 未注册或已停用。';
      return;
    }
    if (state.mode === 'img2img_bg_replace_multi') {
      hint.textContent = spec.available
        ? '参考图数量不限，按创作框中的顺序全部送入；提示词写「换成什么背景 + 保留什么主体」，产物按图片登记。'
        : '多图换背景所需工作流 img2img_bg_replace_multi 未注册或已停用。';
      return;
    }
    if (state.mode === 'ace_step15') {
      hint.textContent = spec.available
        ? '提示词写风格与配器标签（英文最稳），歌词可留空出纯 BGM；产物为 FLAC 音频，自动登记到资产库。'
        : '音乐生成所需工作流 ace_step15 未注册或已停用。';
      return;
    }
    if (state.mode === 'stable_audio3') {
      hint.textContent = spec.available
        ? 'Stable Audio 3 Small-Music：写详细音乐描述（英文最稳），最长 120 秒；产物为 FLAC 音频，自动登记到资产库。'
        : 'Stable Audio 3 所需工作流 stable_audio3 未注册或已停用。';
      return;
    }
    if (state.mode === 'flux1_dev') {
      hint.textContent = spec.available
        ? 'FLUX.1-dev FP8：写详细画面描述（英文最稳），默认 1024×1024 / 20 步 / CFG 1；产物为 PNG 图片，自动登记到资产库。'
        : 'FLUX.1-dev 所需工作流 flux1_dev 未注册或已停用。';
      return;
    }
    hint.textContent = spec.available
      ? '当前模式使用工作流 ' + spec.workflow_id + '，结果自动登记到资产库。'
      : '当前模式缺少工作流模板，请先在工作流页注册后再使用。';
  }

  function selectMode(mode) {
    if (!modeSpec(mode)) return false;
    state.mode = mode;
    applyModeTabs();
    updateModeHint();
    if (state.imageName) setImage(state.imageName);
    applySchemaToForm(mode);
    // 右栏生成 tab / 参考图自动切换（text2vid ↔ img2vid）时，反向驱动
    // 创作框右下角模型下拉按类别过滤，保持两处选择一致。
    if (window.ComposerUI && window.ComposerUI.syncCategoryFromGMode) {
      window.ComposerUI.syncCategoryFromGMode(mode);
    }
    return true;
  }

  function setPrompt(text) {
    const input = $('generate-prompt');
    if (input) {
      input.value = text || '';
      syncRefMirror(input); // 直接赋值不触发 input 事件，需手动同步镜像层
    }
  }

  function refreshImageOptions() {
    const input = $('generate-extra-image');
    if (!input || input.tagName !== 'SELECT') return;
    const current = input.value || state.imageName || '';
    input.innerHTML = '';
    const placeholder = document.createElement('option');
    placeholder.value = '';
    placeholder.textContent = '选择或上传参考图片…';
    input.appendChild(placeholder);
    const names = [];
    const add = (name) => {
      if (!name || names.includes(name)) return;
      names.push(name);
      const option = document.createElement('option');
      option.value = name;
      option.textContent = name;
      input.appendChild(option);
    };
    state.imageNames.forEach(add);
    state.inputImages.forEach(add);
    if (current) add(current);
    input.value = current;
    updateImagePreview();
  }

  function comfyInputPreviewUrl(name) {
    if (!name) return '';
    const normalized = String(name).replace(/\\/g, '/');
    const parts = normalized.split('/').filter(Boolean);
    const filename = parts.pop() || '';
    const subfolder = parts.join('/');
    const params = new URLSearchParams({ filename, type: 'input' });
    if (subfolder) params.set('subfolder', subfolder);
    return '/api/v1/comfyui/view?' + params.toString();
  }

  function updateImagePreview() {
    const img = $('generate-extra-image-preview');
    if (!img) return;
    const select = $('generate-extra-image');
    const name = state.imageName || (select && select.value) || '';
    if (!name) {
      img.hidden = true;
      img.removeAttribute('src');
      return;
    }
    img.src = comfyInputPreviewUrl(name);
    img.alt = '参考图片：' + name;
    img.title = '参考图片：' + name;
    img.hidden = false;
  }

  function setImages(names) {
    state.imageNames = Array.isArray(names) ? names.filter(Boolean) : [];
    refreshImageOptions();
  }

  function setImage(name) {
    state.imageName = name || '';
    const input = $('generate-extra-image');
    if (!input) return;
    if (input.tagName === 'SELECT') {
      let found = false;
      Array.from(input.options).forEach((option) => {
        if (option.value === state.imageName) found = true;
      });
      if (state.imageName && !found) {
        const option = document.createElement('option');
        option.value = state.imageName;
        option.textContent = state.imageName;
        input.appendChild(option);
      }
      input.value = state.imageName;
    } else {
      input.value = state.imageName;
    }
    updateImagePreview();
  }

  async function loadInputImages() {
    try {
      const body = await request('/api/v1/comfyui/input-images');
      state.inputImages = body.items || [];
    } catch (err) {
      state.inputImages = [];
    }
  }

  async function loadModes() {
    try {
      const body = await request('/api/v1/generate/modes');
      state.modes = body.items || [];
      Object.entries(FALLBACK_MODES).forEach(([mode, spec]) => {
        if (!state.modes.some((item) => item && item.mode === mode)) {
          state.modes.push({ ...spec });
        }
      });
    } catch (err) {
      state.modes = Object.values(FALLBACK_MODES).map((spec) => ({ ...spec }));
    }
    const active = modeSpec(state.mode);
    if (!active || !active.available) {
      const first = state.modes.find((item) => item.available);
      if (first) {
        state.mode = first.mode;
      }
    }
    applyModeTabs();
    updateModeHint();
    await applySchemaToForm(state.mode);
    if (state.imageName) setImage(state.imageName);
  }

  async function loadSchema(mode, workflowId) {
    const spec = modeSpec(mode);
    const wf = workflowId || (spec ? spec.workflow_id : null);
    if (!wf) {
      state.schemas[mode] = {};
      return state.schemas[mode];
    }
    if (state.schemas[wf] !== undefined) return state.schemas[wf];
    try {
      const body = await request(
        '/api/v1/workflows/' + encodeURIComponent(wf) + '/schema'
      );
      state.schemas[wf] = body.schema || {};
    } catch (err) {
      state.schemas[wf] = {};
    }
    return state.schemas[wf];
  }

  /* 解析剧本中的 <Picture N> 标记，返回升序去重的编号数组。 */
  function parsePictureMarkers(text) {
    const found = [];
    const re = /<Picture\s*(\d+)\s*>/gi;
    let match;
    while ((match = re.exec(String(text || '')))) {
      const num = Number(match[1]);
      if (num >= 1 && !found.includes(num)) found.push(num);
    }
    return found.sort((a, b) => a - b);
  }

  /* 三段串联分节：--- 单独成行或行内以空格包围（"。 --- 第二段"）均可，
   * 分出正好 3 个非空段时判定为串联任务。 */
  function splitChainPrompts(text) {
    const blocks = String(text || '')
      .split(/\n\s*-{3,}\s*\n|\s+-{3,}\s+/)
      .map((block) => block.trim())
      .filter(Boolean);
    return blocks.length === 3 ? blocks : null;
  }

  /* ---------------- @图片引用（即梦式 @image#N:文件名） ----------------
   * 提示词中写 @image#1:pasted-xxx.png 即引用一张参考图；同一文件重复引用
   * 自动复用同一编号。发送前由 buildParameters 解析：首个引用 → 单图参数
   * image，全部引用 → images / ref_images（显式引用优先于表单下拉与上传框），
   * 并把标记从 prompt 中剥离，后端收到的提示词保持干净。 */

  // 引用标记兼容两种格式：短格式 `@image#N`（推荐，界面不暴露文件全名）
  // 与旧的长格式 `@image#N:文件名`（历史 prompt / 手工输入仍可解析）。
  const AT_REF_RE = /@image#(\d+)(?::([^\s@，。；！？,;!?]+))?/g;
  // 触发候选的 @ 片段：行首/空白/常见标点 + @ + 未含空白与句读的片段
  const AT_TOKEN_RE = /(?:^|[\s（(<【])@([^\s@，。；！？,;!?]*)$/;

  // 短标记 @image#N 的编号 → 文件名映射（插入时登记，两个输入框共享）。
  const AT_REF_NAMES = new Map();

  /* 短标记缺失文件名时的解析兜底：先查插入映射，再按上传顺序 P1..PN 对应。 */
  function atRefResolver() {
    return (num) => AT_REF_NAMES.get(num) || state.imageNames[num - 1] || '';
  }

  function parseImageRefs(text, resolver) {
    const resolve = resolver || atRefResolver(); // 未显式传入时默认兜底
    const byNum = new Map();
    String(text || '').replace(AT_REF_RE, (raw, num, name) => {
      const n = Number(num);
      if (n < 1 || byNum.has(n)) return raw;
      const file = String(name || '').trim() || resolve(n);
      byNum.set(n, file);
      return raw;
    });
    return Array.from(byNum.keys())
      .sort((a, b) => a - b)
      .map((num) => ({ num, name: byNum.get(num) }));
  }

  function stripImageRefs(text) {
    return String(text || '')
      .replace(AT_REF_RE, '')
      .replace(/[ \t]+([，。；,;])/g, '$1')
      .replace(/[ \t]{2,}/g, ' ')
      .replace(/\n{3,}/g, '\n\n')
      .trim();
  }

  function nextRefNum(text, name) {
    const refs = parseImageRefs(text, atRefResolver());
    const hit = refs.find((item) => item.name === name);
    if (hit) return hit.num;
    // 同名图此前插入过短标记且仍在文本中 → 复用编号
    for (const [num, known] of AT_REF_NAMES) {
      if (known === name && refs.some((item) => item.num === num)) return num;
    }
    return refs.reduce((max, item) => Math.max(max, item.num), 0) + 1;
  }

  /* 候选数据源：创作框上传图（已同步进 imageNames）+ ComfyUI input 目录。 */
  function atMentionCandidates() {
    const seen = new Set();
    const list = [];
    const add = (name) => {
      const key = String(name && name.name ? name.name : name || '').trim();
      if (!key || seen.has(key)) return;
      seen.add(key);
      list.push({ name: key, url: comfyInputPreviewUrl(key) });
    };
    state.imageNames.forEach(add);
    (Array.isArray(state.inputImages) ? state.inputImages : []).forEach(add);
    return list;
  }

  const atMention = { menu: null, owner: null, items: [], active: 0 };

  function closeAtMention() {
    if (atMention.menu) {
      atMention.menu.hidden = true;
      atMention.menu.innerHTML = '';
    }
    atMention.owner = null;
    atMention.items = [];
  }

  function ensureAtMentionMenu() {
    if (atMention.menu) return atMention.menu;
    const menu = document.createElement('div');
    menu.className = 'at-ref-menu';
    menu.hidden = true;
    // mousedown 阻止默认行为，避免点击候选时输入框先失焦
    menu.addEventListener('mousedown', (event) => event.preventDefault());
    menu.addEventListener('click', (event) => {
      const item = event.target.closest('[data-index]');
      if (item) pickAtMention(Number(item.dataset.index));
    });
    document.body.appendChild(menu);
    atMention.menu = menu;
    return menu;
  }

  function renderAtMentionMenu(textarea) {
    const menu = ensureAtMentionMenu();
    menu.innerHTML = '';
    atMention.items.forEach((item, index) => {
      const row = document.createElement('button');
      row.type = 'button';
      row.className = 'at-ref-item' + (index === atMention.active ? ' active' : '');
      row.dataset.index = String(index);
      const img = document.createElement('img');
      img.src = item.url;
      img.alt = '';
      img.loading = 'lazy';
      row.appendChild(img);
      const label = document.createElement('span');
      label.className = 'at-ref-item-name';
      label.textContent = item.name;
      row.appendChild(label);
      menu.appendChild(row);
    });
    menu.hidden = false;
    const rect = textarea.getBoundingClientRect();
    menu.style.left =
      Math.max(8, Math.min(rect.left, window.innerWidth - menu.offsetWidth - 8)) + 'px';
    const below = rect.bottom + menu.offsetHeight + 12 < window.innerHeight;
    menu.style.top =
      (below ? rect.bottom + 4 : Math.max(8, rect.top - menu.offsetHeight - 4)) + 'px';
  }

  /* 光标前存在 @片段 时打开候选菜单；返回是否命中。 */
  function openAtMention(textarea) {
    const caret = textarea.selectionStart ?? textarea.value.length;
    const before = textarea.value.slice(0, caret);
    const match = before.match(AT_TOKEN_RE);
    if (!match) {
      if (atMention.owner === textarea) closeAtMention();
      return false;
    }
    const token = (match[1] || '').toLowerCase();
    const filtered = atMentionCandidates().filter(
      (item) => !token || item.name.toLowerCase().includes(token)
    );
    if (!filtered.length) {
      if (atMention.owner === textarea) closeAtMention();
      return false;
    }
    atMention.owner = textarea;
    atMention.items = filtered;
    atMention.active = 0;
    renderAtMentionMenu(textarea);
    return true;
  }

  /* 把光标前的 @片段 替换为完整引用标记 @image#N:文件名（尾随一个空格）。 */
  function insertImageRefToken(textarea, name) {
    const start = textarea.selectionStart ?? textarea.value.length;
    const end = textarea.selectionEnd ?? start;
    const before = textarea.value.slice(0, start);
    const after = textarea.value.slice(end);
    const match = before.match(AT_TOKEN_RE);
    const replaceFrom = match
      ? start - match[0].length + match[0].indexOf('@')
      : start;
    const num = nextRefNum(textarea.value, name);
    // 短格式：只插 @image#N，不暴露文件全名；文件名登记进映射供解析与挂参。
    AT_REF_NAMES.set(num, name);
    const token = '@image#' + num + ' ';
    textarea.value = textarea.value.slice(0, replaceFrom) + token + after;
    const pos = replaceFrom + token.length;
    textarea.setSelectionRange(pos, pos);
    textarea.focus();
    textarea.dispatchEvent(new Event('input', { bubbles: true }));
  }

  function pickAtMention(index) {
    const textarea = atMention.owner;
    const item = atMention.items[index];
    closeAtMention();
    if (!textarea || !item) return;
    insertImageRefToken(textarea, item.name);
  }

  /* 无 @片段 时（如点击 @ 按钮）：按需补一个 @ 再打开候选。 */
  function openImageMention(textarea) {
    if (!textarea) return;
    textarea.focus();
    if (openAtMention(textarea)) return;
    const start = textarea.selectionStart ?? textarea.value.length;
    const end = textarea.selectionEnd ?? start;
    const prev = textarea.value[start - 1] || '';
    const pad = prev && !/[\s（(<【]/.test(prev) ? ' ' : '';
    const insertText = pad + '@';
    textarea.value =
      textarea.value.slice(0, start) + insertText + textarea.value.slice(end);
    const pos = start + insertText.length;
    textarea.setSelectionRange(pos, pos);
    openAtMention(textarea);
  }

  /* 引用 pill 条：把当前文本中的引用渲染成「缩略图 + @image#N」的可删除胶囊。 */
  function renderRefChips(textarea, container) {
    if (!textarea || !container) return;
    const refs = parseImageRefs(textarea.value, atRefResolver());
    container.innerHTML = '';
    if (!refs.length) {
      container.hidden = true;
      return;
    }
    container.hidden = false;
    refs.forEach((ref) => {
      const chip = document.createElement('span');
      chip.className = 'at-ref-chip';
      if (ref.name) {
        const img = document.createElement('img');
        img.src = comfyInputPreviewUrl(ref.name);
        img.alt = '';
        img.loading = 'lazy';
        img.addEventListener('error', () => img.classList.add('is-broken'));
        chip.appendChild(img);
      }
      const label = document.createElement('span');
      label.className = 'at-ref-chip-name';
      // 只显示短标记 @image#N，文件全名放进悬停提示
      label.textContent = '@image#' + ref.num;
      label.title = ref.name || '未匹配到文件（提交时按上传顺序 P' + ref.num + ' 兜底）';
      chip.appendChild(label);
      const del = document.createElement('button');
      del.type = 'button';
      del.className = 'at-ref-chip-del';
      del.title = '移除该引用';
      del.textContent = '×';
      del.addEventListener('click', () => {
        // 兼容长短两种标记格式
        const re = new RegExp('@image#' + ref.num + '(?::[^\\s@，。；！？,;!?]+)? ?', 'g');
        textarea.value = textarea.value.replace(re, '');
        const still = new RegExp('@image#' + ref.num + '(?::[^\\s@，。；！？,;!?]+)?');
        if (!still.test(textarea.value)) AT_REF_NAMES.delete(ref.num);
        textarea.dispatchEvent(new Event('input', { bubbles: true }));
        textarea.focus();
      });
      chip.appendChild(del);
      container.appendChild(chip);
    });
  }

  /* 聊天气泡内的引用增强：把 @image#N[:文件名] 原文替换为「小缩略图 + 短标记」
   * 的行内胶囊（即梦样式）。仅做展示层替换，持久化文本保持原文，
   * 「复用参数 / 编辑重发」仍能取回完整标记。resolver 提供编号 → 文件名兜底。 */
  function enhanceImageRefPills(bubble, resolver) {
    if (!bubble) return;
    const re = /@image#(\d+)(?::([^\s@，。；！？,;!?]+))?/g;
    const has = /@image#\d+/;
    const walker = document.createTreeWalker(bubble, NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        if (!node.nodeValue || !has.test(node.nodeValue)) return NodeFilter.FILTER_REJECT;
        if (node.parentNode && node.parentNode.closest('.chat-gen-images, .msg-edit, .at-ref-inline, .at-ref-chip')) {
          return NodeFilter.FILTER_REJECT;
        }
        return NodeFilter.FILTER_ACCEPT;
      },
    });
    const targets = [];
    while (walker.nextNode()) targets.push(walker.currentNode);
    targets.forEach((node) => {
      const value = String(node.nodeValue);
      const frag = document.createDocumentFragment();
      let last = 0;
      value.replace(re, (raw, num, name, offset) => {
        if (offset > last) frag.appendChild(document.createTextNode(value.slice(last, offset)));
        const n = Number(num);
        const file = String(name || '').trim() || (resolver ? resolver(n) : '');
        const pill = document.createElement('span');
        pill.className = 'at-ref-inline';
        pill.title = file ? '@image#' + n + ':' + file : '@image#' + n;
        if (file) {
          const img = document.createElement('img');
          img.src = comfyInputPreviewUrl(file);
          img.alt = '';
          img.loading = 'lazy';
          img.addEventListener('error', () => img.classList.add('is-broken'));
          pill.appendChild(img);
        }
        pill.appendChild(document.createTextNode('@image#' + n));
        frag.appendChild(pill);
        last = offset + raw.length;
        return raw;
      });
      if (last < value.length) frag.appendChild(document.createTextNode(value.slice(last)));
      if (node.parentNode) node.parentNode.replaceChild(frag, node);
    });
  }

  /* ── 输入框内联缩略图（textarea 镜像层） ─────────────────────────
   * textarea 无法内联显示图片：用一层与 textarea 同字体/同排版/同尺寸的
   * 绝对定位镜像 div 渲染文本，把 @image#N[:文件名] 包成「等宽」行内标签，
   * 并在标签左侧（@ 前面）绝对定位一枚圆形缩略图。textarea 本身文字透明，
   * 仍保留 caret 与全部原生编辑行为；value 仍是纯文本，提交/解析/复用不变。
   * 用等宽标签 + 绝对定位缩略图（而非占位 pill），保证换行与光标位置一致。 */
  const REF_MIRROR_PROPS = [
    'fontFamily', 'fontSize', 'fontWeight', 'fontStyle', 'lineHeight', 'letterSpacing',
    'wordSpacing', 'textTransform', 'textIndent', 'textAlign', 'tabSize',
    'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft',
    'borderTopWidth', 'borderRightWidth', 'borderBottomWidth', 'borderLeftWidth',
    'boxSizing', 'overflowWrap', 'wordBreak',
  ];
  const refComposing = new Set();

  function ensureRefMirror(textarea) {
    if (!textarea) return null;
    if (textarea.__refMirror) return textarea.__refMirror;
    const parent = textarea.parentNode;
    if (!parent) return null;
    if (getComputedStyle(parent).position === 'static') parent.style.position = 'relative';
    const mirror = document.createElement('div');
    mirror.className = 'at-ref-input-mirror';
    mirror.setAttribute('aria-hidden', 'true');
    mirror.hidden = true;
    textarea.after(mirror);
    textarea.__refMirror = mirror;
    return mirror;
  }

  function syncRefMirror(textarea) {
    const mirror = ensureRefMirror(textarea);
    if (!mirror) return;
    const value = textarea.value;
    if (!/@image#\d+/.test(value) || refComposing.has(textarea)) {
      mirror.hidden = true;
      textarea.classList.remove('at-ref-mirrored');
      return;
    }
    const cs = getComputedStyle(textarea);
    REF_MIRROR_PROPS.forEach((key) => { mirror.style[key] = cs[key]; });
    mirror.style.left = textarea.offsetLeft + 'px';
    mirror.style.top = textarea.offsetTop + 'px';
    mirror.style.width = textarea.offsetWidth + 'px';
    mirror.style.height = textarea.offsetHeight + 'px';
    mirror.style.borderStyle = 'solid';
    mirror.style.borderColor = 'transparent';
    mirror.style.overflow = 'hidden';
    mirror.style.whiteSpace = 'pre-wrap';
    mirror.hidden = false;
    textarea.classList.add('at-ref-mirrored');

    const frag = document.createDocumentFragment();
    const resolver = atRefResolver();
    let last = 0;
    value.replace(AT_REF_RE, (raw, num, name, offset) => {
      if (offset > last) frag.appendChild(document.createTextNode(value.slice(last, offset)));
      const n = Number(num);
      const file = String(name || '').trim() || resolver(n);
      const tag = document.createElement('span');
      tag.className = 'at-ref-inline-text';
      tag.title = file ? '@image#' + n + ':' + file : '@image#' + n;
      if (file) {
        const img = document.createElement('img');
        img.className = 'at-ref-inline-thumb';
        img.src = comfyInputPreviewUrl(file);
        img.alt = '';
        img.addEventListener('error', () => img.classList.add('is-broken'));
        tag.appendChild(img);
      }
      tag.appendChild(document.createTextNode('@image#' + n));
      // 旧长格式的文件名部分保留原字符宽度但不显示，保证镜像层换行与 textarea 一致
      if (name) {
        const hiddenFile = document.createElement('span');
        hiddenFile.className = 'at-ref-hidden-file';
        hiddenFile.textContent = ':' + name;
        tag.appendChild(hiddenFile);
      }
      frag.appendChild(tag);
      last = offset + raw.length;
      return raw;
    });
    if (last < value.length) frag.appendChild(document.createTextNode(value.slice(last)));
    frag.appendChild(document.createTextNode('\u200b')); // 保证尾行高度
    mirror.replaceChildren(frag);
    mirror.scrollTop = textarea.scrollTop;
  }

  /* 绑定一个提示词输入框：@ 候选 + 引用条联动。键盘在 capture 阶段处理，
   * 避免与 app.js 先注册的 Enter 提交监听冲突。 */
  function attachImageMention(textarea, options) {
    if (!textarea) return null;
    const opts = options || {};
    const sync = () => {
      openAtMention(textarea);
      if (opts.refsBar) renderRefChips(textarea, opts.refsBar);
      syncRefMirror(textarea);
    };
    textarea.addEventListener('input', sync);
    textarea.addEventListener('keyup', () => openAtMention(textarea));
    textarea.addEventListener('click', () => openAtMention(textarea));
    textarea.addEventListener('blur', () => setTimeout(closeAtMention, 120));
    // 中文输入法组字期间临时关闭镜像层，避免透明文字看不到候选字
    textarea.addEventListener('compositionstart', () => {
      refComposing.add(textarea);
      textarea.classList.remove('at-ref-mirrored');
      if (textarea.__refMirror) textarea.__refMirror.hidden = true;
    });
    textarea.addEventListener('compositionend', () => {
      refComposing.delete(textarea);
      syncRefMirror(textarea);
    });
    textarea.addEventListener('scroll', () => {
      if (textarea.__refMirror) textarea.__refMirror.scrollTop = textarea.scrollTop;
    });
    if (window.ResizeObserver) {
      new ResizeObserver(() => syncRefMirror(textarea)).observe(textarea);
    } else {
      window.addEventListener('resize', () => syncRefMirror(textarea));
    }
    syncRefMirror(textarea);
    textarea.addEventListener(
      'keydown',
      (event) => {
        if (atMention.owner !== textarea || !atMention.menu || atMention.menu.hidden) return;
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
          event.preventDefault();
          event.stopImmediatePropagation();
          const delta = event.key === 'ArrowDown' ? 1 : -1;
          atMention.active =
            (atMention.active + delta + atMention.items.length) % atMention.items.length;
          renderAtMentionMenu(textarea);
        } else if (event.key === 'Enter' || event.key === 'Tab') {
          event.preventDefault();
          event.stopImmediatePropagation();
          pickAtMention(atMention.active);
        } else if (event.key === 'Escape') {
          event.preventDefault();
          event.stopImmediatePropagation();
          closeAtMention();
        }
      },
      true
    );
    document.addEventListener('click', (event) => {
      if (
        atMention.owner === textarea &&
        event.target !== textarea &&
        !event.target.closest('.at-ref-menu')
      ) {
        closeAtMention();
      }
    });
    return {
      open: () => openImageMention(textarea),
      insert: (name) => {
        textarea.focus();
        insertImageRefToken(textarea, name);
      },
      sync,
    };
  }

  /* ---------------- 参数 ---------------- */

  function readInputs() {
    return {
      prompt: ($('generate-prompt') || {}).value || '',
      negative_prompt: ($('generate-negative') || {}).value || '',
      width: Number(($('generate-width') || {}).value || 0),
      height: Number(($('generate-height') || {}).value || 0),
      seed: Number(($('generate-seed') || {}).value || 0),
      steps: Number(($('generate-steps') || {}).value || 0),
    };
  }

  async function buildParameters(mode, workflowId) {
    const inputs = readInputs();
    const schema = await loadSchema(mode, workflowId);
    const properties = schema.properties || {};
    const parameters = {};
    Object.entries(inputs).forEach(([key, value]) => {
      if (!properties[key]) return;
      if (typeof value === 'string' && !value.trim()) return;
      if (typeof value === 'number' && !Number.isFinite(value)) return;
      // 右栏设置留空时 readInputs 会得到 0，直接发送会被 schema 下限拒绝
      // （如"不能小于 256"）；越界时省略该键，交由后端默认值兜底。
      const spec = properties[key];
      if (
        typeof value === 'number' &&
        typeof spec.minimum === 'number' &&
        value < spec.minimum
      ) {
        return;
      }
      if (
        typeof value === 'number' &&
        typeof spec.maximum === 'number' &&
        value > spec.maximum
      ) {
        return;
      }
      parameters[key] = value;
    });
    Object.entries(state.extras).forEach(([key, spec]) => {
      const raw = spec.input.value;
      if (raw === '') return;
      // extras 由模式默认工作流的 schema 生成；实际提交可能切换到别的工作流
      // （如图生视频多图时切到 minimax_h3_ref2vid），其 schema 不含这些键且
      // additionalProperties=false，硬发会被"工作流参数校验失败"拒绝——过滤掉。
      if (!properties[key]) return;
      const isNumber = spec.type === 'integer' || spec.type === 'number';
      let value = isNumber ? Number(raw) : raw;
      if (isNumber && !Number.isFinite(value)) return;
      if (spec.type === 'boolean') value = raw === 'true';
      parameters[key] = value;
    });
    // 部分工作流（如图生3D）不接受 prompt，不能把创作框文本硬塞进参数里。
    // 发送前剥离 @image#N:文件名 引用标记，后端收到的提示词保持干净。
    if (properties.prompt) {
      const cleaned = stripImageRefs(inputs.prompt);
      if (cleaned) parameters.prompt = cleaned;
    }
    // 多图工作流（img23d）按创作框中的顺序送入 BatchImagesNode；单图时数组长度为 1，
    // 后端不会追加额外节点，与原有单图链路完全等价。
    if (properties.images) {
      const names = state.imageNames.length
        ? state.imageNames
        : state.imageName
          ? [state.imageName]
          : [];
      if (names.length) {
        // Pixal3D MV 固定 4 视角：创作框最多可挂 6 张，这里按 schema 上限截断。
        const maxItems = Number(properties.images.maxItems);
        parameters.images = Number.isFinite(maxItems) && maxItems > 0
          ? names.slice(0, maxItems)
          : names.slice();
      }
    }
    // 多参考图视频（minimax_h3_ref2vid）：ref_images 按创作框 <Picture N> 编号
    // 顺序送入，后端 ref_images[0] → ref_image_0 → 剧本 <Picture 1>。
    // 剧本标记数少于上传图数时，只取标记引用的前 N 张，多余图不送入。
    if (properties.ref_images) {
      const names = state.imageNames.length
        ? state.imageNames
        : state.imageName
          ? [state.imageName]
          : [];
      if (names.length) {
        let picked = names.slice();
        if (state.mode === 'img2vid') {
          const marks = parsePictureMarkers(inputs.prompt);
          if (marks.length && marks.length < picked.length) {
            picked = picked.slice(0, marks.length);
          }
        }
        parameters.ref_images = picked;
      }
    }
    // @图片引用（即梦式 @image#N 短标记）：显式写在提示词里的引用优先于
    // 表单下拉与上传框选择。首个引用送单图参数 image，全部引用按编号顺序
    // 送 images / ref_images；标记本身已在 prompt 剥离，不会进入工作流。
    const atRefs = parseImageRefs(inputs.prompt, atRefResolver());
    if (atRefs.length) {
      const refNames = atRefs.map((item) => item.name).filter(Boolean);
      if (properties.image) parameters.image = refNames[0];
      if (properties.images) {
        const maxItems = Number(properties.images.maxItems);
        parameters.images =
          Number.isFinite(maxItems) && maxItems > 0
            ? refNames.slice(0, maxItems)
            : refNames.slice();
      }
      if (properties.ref_images) parameters.ref_images = refNames.slice();
    }
    return parameters;
  }

  /* 依 schema 调整表单：视频模板隐藏反向提示词，补首帧/时长等动态字段。 */
  async function applySchemaToForm(mode) {
    const schema = await loadSchema(mode);
    if (state.mode !== mode) return;
    const properties = schema.properties || {};
    if (properties.image) await loadInputImages();

    const negativeWrap = $('generate-negative-wrap');
    if (negativeWrap) negativeWrap.style.display = properties.negative_prompt ? '' : 'none';

    ['width', 'height', 'seed', 'steps'].forEach((key) => {
      const field = $('generate-' + key);
      const spec = properties[key];
      if (field && spec && spec.default !== undefined) field.value = String(spec.default);
    });

    // 宽高和步数只对带对应参数的工作流有意义（图生3D/音乐等模板没有这些键，
    // 留着会让用户以为能改）；schema 未加载成功时保持原样，避免误隐藏。
    const hasSchema = Object.keys(properties).length > 0;
    ['width', 'height', 'steps'].forEach((key) => {
      const field = $('generate-' + key);
      const wrap = field ? field.closest('label') : null;
      if (wrap) wrap.style.display = hasSchema && !properties[key] ? 'none' : '';
    });

    const container = $('generate-extra');
    state.extras = {};
    if (container) {
      container.innerHTML = '';
      Object.entries(properties).forEach(([key, spec]) => {
        if (STATIC_FIELDS.has(key) || HIDDEN_FIELDS.has(key) || !spec || typeof spec !== 'object') return;
        const isNumber = spec.type === 'integer' || spec.type === 'number';
        const label = document.createElement('label');
        label.className = key === 'image' ? 'generate-field generate-image-field' : 'generate-field';
        label.textContent = EXTRA_LABELS[key] || key;

        let input;
        if (spec.type === 'boolean') {
          input = document.createElement('select');
          input.className = 'model-select';
          input.id = 'generate-extra-' + key;
          [['true', '开启'], ['false', '关闭']].forEach(([value, text]) => {
            const option = document.createElement('option');
            option.value = value;
            option.textContent = text;
            input.appendChild(option);
          });
          input.value = spec.default === false ? 'false' : 'true';
        } else if (key === 'image') {
          input = document.createElement('select');
          input.className = 'model-select';
          input.id = 'generate-extra-image';
          const placeholder = document.createElement('option');
          placeholder.value = '';
          placeholder.textContent = '选择或上传参考图片…';
          input.appendChild(placeholder);
          const listed = [];
          const addOption = (name) => {
            if (!name || listed.includes(name)) return;
            listed.push(name);
            const option = document.createElement('option');
            option.value = name;
            option.textContent = name;
            input.appendChild(option);
          };
          state.imageNames.forEach(addOption);
          state.inputImages.forEach(addOption);
          if (state.imageName) {
            addOption(state.imageName);
            input.value = state.imageName;
          }
          input.addEventListener('change', () => {
            state.imageName = input.value || '';
            updateImagePreview();
            if (window.ComposerUI && window.ComposerUI.syncImageName) {
              window.ComposerUI.syncImageName(state.imageName);
            }
          });
        } else if (key === 'lyrics') {
          // 歌词是多行文本（含 [Verse]/[Chorus] 段落标签），单行 input 会很难用。
          input = document.createElement('textarea');
          input.className = 'model-select';
          input.id = 'generate-extra-lyrics';
          input.rows = 3;
          input.spellcheck = false;
          if (spec.default !== undefined) input.value = String(spec.default);
          if (spec.description) input.placeholder = spec.description;
        } else if (Array.isArray(spec.enum) && spec.enum.length) {
          input = document.createElement('select');
          input.className = 'model-select';
          input.id = 'generate-extra-' + key;
          spec.enum.forEach((value) => {
            const option = document.createElement('option');
            option.value = String(value);
            option.textContent = String(value);
            input.appendChild(option);
          });
          if (spec.default !== undefined) input.value = String(spec.default);
        } else {
          input = document.createElement('input');
          input.className = 'model-select';
          input.id = 'generate-extra-' + key;
          if (isNumber) {
            input.type = 'number';
            input.step = spec.type === 'integer' ? '1' : '0.05';
            if (spec.minimum !== undefined) input.min = String(spec.minimum);
            if (spec.maximum !== undefined) input.max = String(spec.maximum);
          } else {
            input.type = 'text';
            input.spellcheck = false;
          }
          if (spec.default !== undefined) input.value = String(spec.default);
          if (spec.description) input.placeholder = spec.description;
        }

        if (key === 'image') {
          const row = document.createElement('div');
          row.className = 'generate-image-row';
          row.appendChild(input);
          const preview = document.createElement('img');
          preview.className = 'generate-image-preview';
          preview.id = 'generate-extra-image-preview';
          preview.alt = '参考图片预览';
          preview.title = '参考图片预览';
          preview.hidden = true;
          preview.addEventListener('error', () => { preview.hidden = true; });
          row.appendChild(preview);
          label.appendChild(row);
        } else {
          label.appendChild(input);
        }
        container.appendChild(label);
        state.extras[key] = { input: input, type: spec.type };
      });
    }

    applyPresetTabs();
    applyCurrentParams(properties);
    updateImagePreview();
  }

  /* ---------------- ComfyUI 实时进度（WebSocket 代理） ---------------- */

  function renderLive() {
    chatGenSetLive(state.live.label, state.live.percent);
    const wrap = $('generate-live');
    if (!wrap) return;
    wrap.hidden = false;
    const label = $('generate-live-label');
    const percent = $('generate-live-percent');
    const fill = $('generate-live-fill');
    if (label) label.textContent = state.live.label || 'ComfyUI 生成中…';
    if (percent) percent.textContent = state.live.percent === null ? '' : state.live.percent + '%';
    if (fill) fill.style.width = (state.live.percent === null ? 0 : state.live.percent) + '%';
  }

  function closeLiveSocket() {
    const socket = state.live.socket;
    state.live.socket = null;
    if (socket) {
      try { socket.close(); } catch (err) { /* 已断开 */ }
    }
  }

  function resetLive() {
    closeLiveSocket();
    state.live.promptId = null;
    state.live.nodes = {};
    state.live.label = '';
    state.live.percent = null;
    const wrap = $('generate-live');
    if (wrap) wrap.hidden = true;
  }

  function updateLiveFromNodes(nodes) {
    state.live.nodes = nodes || {};
    const values = Object.values(state.live.nodes);
    let value = 0;
    let max = 0;
    let active = null;
    values.forEach((item) => {
      if (!item || !(item.max > 0)) return;
      value += Number(item.value) || 0;
      max += Number(item.max) || 0;
      if (!active || (Number(item.value) || 0) < Number(active.max)) active = item;
    });
    state.live.percent = max > 0 ? Math.min(100, Math.round((value / max) * 100)) : null;
    if (active) {
      const name = active.display_node || active.node_id || '采样';
      state.live.label = '执行节点 ' + name + '：' + (active.value ?? 0) + '/' + active.max;
    } else {
      state.live.label = 'ComfyUI 生成中…';
    }
    renderLive();
  }

  function handleLiveMessage(message) {
    const data = message && message.data;
    if (!data || typeof data !== 'object') return;
    const promptId = data.prompt_id;
    if (state.live.promptId && promptId && promptId !== state.live.promptId) return;
    if (message.type === 'progress_state') {
      updateLiveFromNodes(data.nodes || {});
    } else if (message.type === 'executing' && data.node) {
      state.live.label = '执行节点 ' + (data.display_node || data.node);
      renderLive();
    } else if (message.type === 'execution_error') {
      state.live.label = '执行失败：' + (data.exception_message || data.node_type || '未知错误');
      state.live.percent = null;
      renderLive();
    } else if (message.type === 'executed') {
      state.live.label = '生成完成，正在登记资产…';
      state.live.percent = 100;
      renderLive();
    }
  }

  function ensureLiveSocket() {
    if (state.live.socket && state.live.socket.readyState <= 1) return;
    const protocol = window.location.protocol === 'https:' ? 'wss' : 'ws';
    const socket = new WebSocket(protocol + '://' + window.location.host + '/api/v1/comfyui/ws');
    state.live.socket = socket;
    socket.addEventListener('message', (event) => {
      if (typeof event.data !== 'string') return;
      let message;
      try { message = JSON.parse(event.data); } catch (err) { return; }
      handleLiveMessage(message);
    });
    socket.addEventListener('close', () => {
      if (state.live.socket === socket) state.live.socket = null;
    });
    socket.addEventListener('error', () => {
      if (state.live.socket === socket) state.live.socket = null;
    });
  }

  /* ---------------- 聊天对话框中的生成对话 ---------------- */

  const CHAT_MODE_LABELS = {
    text2img: '文生图',
    text2vid: '文生视频',
    img2vid: '图生视频',
    video_chain24: '三段串联24秒视频',
    img23d: '图片转三维模型',
    img23d_pixal3d: 'Pixal3D 多视图图生3D',
    img2img_bg_replace: '换背景',
    img2img_bg_replace_multi: '换背景 · 多图',
    ace_step15: '音乐生成',
    stable_audio3: 'Stable Audio 3 音乐',
    flux1_dev: 'FLUX.1-dev 文生图',
  };

  function chatModeLabel(mode) {
    return CHAT_MODE_LABELS[mode] || mode || '生成';
  }

  function chatUserText(mode, text) {
    if (text) return text;
    if (mode === 'img23d') return '将这张参考图片转换为三维模型';
    if (mode === 'img23d_pixal3d') return '将 4 张多视图参考图转换为三维模型';
    if (mode === 'img2vid') return '根据参考图片生成视频';
    if (mode === 'img2img_bg_replace') return '替换这张参考图片的背景';
    if (mode === 'img2img_bg_replace_multi') return '替换多张参考图片的背景';
    return '开始' + chatModeLabel(mode);
  }

  function chatIntroText(mode) {
    if (mode === 'img23d') return '正在将参考图片转换为三维模型…';
    if (mode === 'img23d_pixal3d') return '正在用多视图参考图生成三维模型…';
    if (mode === 'img2img_bg_replace') return '正在按编辑指令替换背景…';
    if (mode === 'img2img_bg_replace_multi') return '正在用多张参考图按编辑指令替换背景…';
    return '正在' + chatModeLabel(mode) + '…';
  }

  function ensureChatCard() {
    const chat = state.chat;
    if (chat.card && chat.card.isConnected) return chat.card;
    if (!chat.bubble || !chat.bubble.isConnected) return null;
    const card = document.createElement('div');
    card.className = 'chat-task-progress task-progress chat-gen-progress';
    card.dataset.chatGen = '1';
    card.title = '点击在任务面板中查看';

    const head = document.createElement('div');
    head.className = 'chat-task-progress-head';
    const title = document.createElement('span');
    title.className = 'chat-task-progress-title';
    title.textContent = '转换进度';
    const status = document.createElement('span');
    status.className = 'chat-task-progress-status';
    status.textContent = '准备中…';
    head.append(title, status);

    const track = document.createElement('div');
    track.className = 'task-progress-track';
    track.appendChild(document.createElement('i'));
    const label = document.createElement('div');
    label.className = 'task-progress-label';
    label.textContent = '';
    card.append(head, track, label);
    card.addEventListener('click', () => {
      if (!chat.taskId) return;
      const tab = document.querySelector('.tab-bar-main [data-tab="tasks"]');
      if (tab) tab.click();
      if (window.TasksUI && window.TasksUI.select) window.TasksUI.select(chat.taskId);
    });
    chat.bubble.appendChild(card);
    chat.card = card;
    return card;
  }

  function renderChatGen() {
    const chat = state.chat;
    const card = ensureChatCard();
    if (!card) return;
    const done = chat.status === 'succeeded';
    const failed = chat.status === 'failed';
    const percent =
      typeof chat.percent === 'number' ? Math.max(0, Math.min(100, chat.percent)) : null;
    card.classList.toggle('is-indeterminate', percent === null && !done && !failed);
    card.classList.toggle('is-done', done);
    card.classList.toggle('is-failed', failed);
    const fill = card.querySelector('.task-progress-track > i');
    if (fill) fill.style.width = (percent === null ? 35 : percent) + '%';
    const statusEl = card.querySelector('.chat-task-progress-status');
    if (statusEl) {
      const head = percent === null && !done && !failed ? '' : percent !== null ? percent.toFixed(0) + '%' : '';
      const text = chat.label || chat.taskLabel || (done ? '完成' : failed ? '失败' : '准备中…');
      statusEl.textContent = [head, text].filter(Boolean).join(' · ');
    }
    const labelEl = card.querySelector('.task-progress-label');
    if (labelEl) {
      labelEl.textContent = [chat.taskId, chat.elapsed].filter(Boolean).join(' · ');
    }
  }

  /* ---------------- 聊天记录存档 ---------------- */

  function newGenUid() {
    return 'gen-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 8);
  }

  function chatSessionId() {
    const api = window.AiueChat;
    const current = api && api.getSessionId ? api.getSessionId() : null;
    if (current) return current;
    const sid = 'chat-' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
    if (api && api.setSessionId) api.setSessionId(sid);
    return sid;
  }

  function chatScope() {
    const api = window.AiueChat;
    return (api && api.getScope && api.getScope()) || 'ue';
  }

  function persistChat(payload) {
    const api = window.AiueChat;
    const body = Object.assign(
      { session_id: chatSessionId(), scope: chatScope(), kind: 'generation' },
      payload
    );
    const options = {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    };
    const send = window.aiueFetch ? window.aiueFetch('/api/chat/append', options) : fetch('/api/chat/append', options);
    return Promise.resolve(send)
      .then((res) => {
        if (res && res.ok === false) throw new Error('archive failed: ' + res.status);
        if (api && api.refreshSessions) api.refreshSessions();
      })
      .catch((err) => {
        console.warn('聊天记录存档失败', err);
      });
  }

  function saveGenUser() {
    const chat = state.chat;
    if (!chat.uid) return Promise.resolve();
    return persistChat({
      role: 'user',
      content: chatUserText(chat.mode, chat.prompt || ''),
      uid: chat.uid + '-user',
      meta: { mode: chat.mode, images: chat.images.slice(), prompt: chat.prompt || '', part: 'user' },
    });
  }

  function saveGenAssistant(statusOverride) {
    const chat = state.chat;
    if (!chat.uid) return Promise.resolve();
    const status = statusOverride || chat.status;
    const meta = {
      mode: chat.mode,
      status,
      task_id: chat.taskId || null,
      percent: typeof chat.percent === 'number' ? chat.percent : null,
      label: chat.label || '',
      task_label: chat.taskLabel || '',
      elapsed: chat.elapsed || '',
      assets: chat.assets || [],
      images: chat.images.slice(),
      part: 'assistant',
    };
    return persistChat({
      role: 'assistant',
      content: chatIntroText(chat.mode),
      uid: chat.uid + '-assistant',
      meta,
    });
  }

  function chatGenStart(mode, text, imageNames) {
    const chat = state.chat;
    const names = Array.isArray(imageNames)
      ? imageNames.filter(Boolean)
      : imageNames
        ? [imageNames]
        : [];
    chat.mode = mode;
    chat.taskId = null;
    chat.percent = null;
    chat.label = '';
    chat.taskLabel = '';
    chat.elapsed = '';
    chat.status = 'running';
    chat.uid = newGenUid();
    chat.prompt = text || '';
    chat.images = names.slice();
    chat.assets = [];

    if (typeof window.appendMessage !== 'function') return;
    const userEl = window.appendMessage('user', chatUserText(mode, text));
    // 聊天气泡里的 @ 引用渲染成行内缩略图胶囊（原文仍持久化）
    if (userEl) enhanceImageRefPills(userEl.querySelector('.bubble'), atRefResolver());
    // 提示词含 @ 引用时缩略图已在文字内联展示，不再追加下方参考图画廊避免重复
    const hasInlineRefs = /@image#\d+/.test(text || '');
    if (userEl && names.length && !hasInlineRefs) {
      const bubble = userEl.querySelector('.bubble');
      if (bubble) {
        const gallery = document.createElement('div');
        gallery.className = 'chat-gen-images';
        names.forEach((imageName) => {
          const img = document.createElement('img');
          img.className = 'chat-gen-image';
          img.src = '/api/v1/comfyui/view?type=input&filename=' + encodeURIComponent(imageName);
          img.alt = '参考图片：' + imageName;
          img.title = '参考图片：' + imageName;
          img.dataset.filename = imageName;
          gallery.appendChild(img);
        });
        bubble.appendChild(gallery);
      }
    }
    const assistantEl = window.appendMessage('assistant', chatIntroText(mode));
    chat.userEl = userEl;
    chat.assistantEl = assistantEl;
    chat.bubble = assistantEl ? assistantEl.querySelector('.bubble') : null;
    chat.card = null;
    renderChatGen();
    void saveGenUser();
    void saveGenAssistant('running');
  }

  function chatGenSetTask(task, progress) {
    const chat = state.chat;
    if (!chat.bubble) return;
    if (task && task.task_id) chat.taskId = task.task_id;
    if (chat.taskId && chat.taskId !== chat.savedTaskId) {
      chat.savedTaskId = chat.taskId;
      void saveGenAssistant('running');
    }
    chat.status = 'running';
    const parts = [];
    if (task && task.status) parts.push(STATUS_LABELS[task.status] || task.status);
    const backend = progress && progress.backend_progress;
    if (backend && backend.backend === 'comfyui') {
      if (backend.state) parts.push('ComfyUI ' + backend.state);
      if (backend.queue_position !== null && backend.queue_position !== undefined) {
        parts.push('队列第 ' + (Number(backend.queue_position) + 1) + ' 位');
      }
    }
    chat.taskLabel = parts.join(' · ');
    if (progress && typeof progress.elapsed_seconds === 'number') {
      chat.elapsed = progress.elapsed_seconds.toFixed(1) + 's';
    }
    renderChatGen();
  }

  function chatGenSetLive(label, percent) {
    const chat = state.chat;
    if (!chat.bubble) return;
    if (label) chat.label = label;
    if (typeof percent === 'number') chat.percent = percent;
    renderChatGen();
  }

  function chatGenFinish(assets) {
    const chat = state.chat;
    if (!chat.bubble) return;
    chat.status = 'succeeded';
    chat.percent = 100;
    chat.label = '生成完成';
    chat.taskLabel = '';
    chat.assets = (assets || [])
      .filter((item) => item && item.asset_id)
      .map((item) => ({ asset_id: item.asset_id, asset_type: item.asset_type || '' }));
    renderChatGen();
    void saveGenAssistant('succeeded');
    const result = document.createElement('div');
    result.className = 'chat-gen-result';
    chat.bubble.appendChild(result);
    (assets || []).forEach((item) => {
      if (item && item.asset_id) void addChatResult(result, item.asset_id);
    });
  }

  function chatGenFail(message) {
    const chat = state.chat;
    if (!chat.bubble) return;
    chat.status = 'failed';
    chat.label = message ? '生成失败：' + message : '生成失败';
    chat.taskLabel = '';
    renderChatGen();
    void saveGenAssistant('failed');
  }

  async function addChatResult(container, assetId) {
    let detail;
    try {
      detail = await request('/api/v1/assets/' + encodeURIComponent(assetId));
    } catch (err) {
      const note = document.createElement('div');
      note.className = 'chat-gen-result-meta';
      note.textContent = '资产 ' + assetId + ' 详情加载失败：' + err.message;
      container.appendChild(note);
      return;
    }
    const isVideo = String(detail.asset_type || '').toUpperCase() === 'VIDEO';
    const isAudio =
      String(detail.asset_type || '').toUpperCase() === 'AUDIO' ||
      ['MP3', 'WAV', 'FLAC', 'OGG', 'M4A', 'AAC'].includes(
        String(detail.format || '').toUpperCase()
      );
    const isModel =
      String(detail.asset_type || '').toUpperCase() === 'MODEL' ||
      String(detail.format || '').toUpperCase() === 'GLB';
    const previewUrl = '/api/v1/assets/' + encodeURIComponent(assetId) + '/preview';

    const box = document.createElement('div');
    box.className = 'chat-gen-result-item';
    if (isModel) {
      const preview = document.createElement('div');
      preview.className = 'generate-model-preview chat-gen-model';
      box.appendChild(preview);
      void renderModelPreview(preview, previewUrl, 160);
    } else if (isVideo) {
      const media = document.createElement('video');
      media.className = 'chat-gen-media';
      media.src = previewUrl;
      media.controls = true;
      media.muted = true;
      box.appendChild(media);
    } else if (isAudio) {
      const media = document.createElement('audio');
      media.className = 'chat-gen-media';
      media.src = previewUrl;
      media.controls = true;
      box.appendChild(media);
    } else {
      const media = document.createElement('img');
      media.className = 'chat-gen-media';
      media.src = previewUrl;
      media.alt = detail.logical_name || assetId;
      media.dataset.filename = detail.logical_name || assetId;
      box.appendChild(media);
    }
    const meta = document.createElement('div');
    meta.className = 'chat-gen-result-meta';
    meta.textContent = assetId + ' · ' + (detail.logical_name || detail.asset_type || '');
    const link = document.createElement('a');
    link.href = '/studio/assets/' + encodeURIComponent(assetId);
    link.target = '_blank';
    link.rel = 'noopener';
    link.textContent = '资产详情 ↗';
    box.append(meta, link);
    container.appendChild(box);
  }

  /* ---------------- 历史对话回显 ---------------- */

  function buildArchivedCard(meta) {
    const card = document.createElement('div');
    card.className = 'chat-task-progress task-progress chat-gen-progress';
    card.dataset.chatGen = '1';

    const head = document.createElement('div');
    head.className = 'chat-task-progress-head';
    const title = document.createElement('span');
    title.className = 'chat-task-progress-title';
    title.textContent = '转换进度';
    const status = document.createElement('span');
    status.className = 'chat-task-progress-status';
    head.append(title, status);

    const track = document.createElement('div');
    track.className = 'task-progress-track';
    track.appendChild(document.createElement('i'));
    const label = document.createElement('div');
    label.className = 'task-progress-label';
    card.append(head, track, label);

    if (meta && meta.task_id) {
      card.title = '点击在任务面板中查看 ' + meta.task_id;
      card.addEventListener('click', () => {
        const tab = document.querySelector('.tab-bar-main [data-tab="tasks"]');
        if (tab) tab.click();
        if (window.TasksUI && window.TasksUI.select) window.TasksUI.select(meta.task_id);
      });
    }
    applyArchivedCard(card, meta || {});
    return card;
  }

  function applyArchivedCard(card, meta) {
    const status = meta.status || 'succeeded';
    const percent =
      typeof meta.percent === 'number'
        ? Math.max(0, Math.min(100, meta.percent))
        : status === 'succeeded'
          ? 100
          : null;
    card.classList.toggle('is-indeterminate', percent === null && status === 'running');
    card.classList.toggle('is-done', status === 'succeeded');
    card.classList.toggle('is-failed', status === 'failed');
    const fill = card.querySelector('.task-progress-track > i');
    if (fill) fill.style.width = (percent === null ? 35 : percent) + '%';
    const statusEl = card.querySelector('.chat-task-progress-status');
    if (statusEl) {
      const head = percent === null ? '' : Math.round(percent) + '%';
      const text =
        meta.label ||
        (status === 'succeeded' ? '完成' : status === 'failed' ? '失败' : '执行中…');
      statusEl.textContent = [head, text].filter(Boolean).join(' · ');
    }
    const labelEl = card.querySelector('.task-progress-label');
    if (labelEl) {
      const parts = [meta.task_id, meta.elapsed].filter(Boolean);
      labelEl.textContent = parts.join(' · ');
    }
  }

  function archivedImages(meta) {
    return Array.isArray(meta.images) ? meta.images.filter(Boolean) : [];
  }

  // 生成对话 → 创作框模式反查，供历史记录「复用参数」
  const GEN_TO_COMPOSE = {
    text2img: 'image',
    text2vid: 'video',
    video_chain24: 'video',
    img2vid: 'video',
    img23d: 'img23d',
    img23d_pixal3d: 'pixal3d',
    img2img_bg_replace: 'bgedit',
    img2img_bg_replace_multi: 'bgeditMulti',
    ace_step15: 'music',
    stable_audio3: 'sa3',
    flux1_dev: 'flux',
  };

  /** 把历史生成记录的参数回填到创作框，便于改完再发。 */
  function reuseGeneration(meta, fallbackText) {
    const info = meta && typeof meta === 'object' ? meta : {};
    const composer = window.ComposerUI;
    if (composer && composer.setMode) composer.setMode(GEN_TO_COMPOSE[info.mode] || 'image');
    const raw = info.prompt || fallbackText || '';
    const text = /^开始/.test(raw) ? '' : raw;
    const input = document.getElementById('chat-input');
    if (input && text) {
      input.value = text;
      input.style.height = '';
      input.dispatchEvent(new Event('input', { bubbles: true }));
      input.focus();
      input.setSelectionRange(input.value.length, input.value.length);
    }
    // 全部参考图一次性回填（含 <Picture N> 顺序）；旧版 syncImageName 只接受单张，
    // 会把创作框重置成一张图，故优先使用 restoreImageNames。
    const names = archivedImages(info);
    if (composer && composer.restoreImageNames) {
      composer.restoreImageNames(names);
    } else if (composer && composer.syncImageName) {
      composer.syncImageName(names[0] || '');
    }
  }

  function renderArchivedMessage(item) {
    if (typeof window.appendMessage !== 'function' || !item) return null;
    const meta = item.meta && typeof item.meta === 'object' ? item.meta : {};
    const isUser = item.role === 'user';
    const el = window.appendMessage(
      isUser ? 'user' : 'assistant',
      item.content || (isUser ? chatUserText(meta.mode, '') : chatIntroText(meta.mode))
    );
    if (!el) return el;
    const bubble = el.querySelector('.bubble');
    if (!bubble) return el;

    if (isUser) {
      // 历史消息同样把 @ 引用渲染为行内胶囊；按 meta 中参考图顺序做编号兜底
      const archivedNames = archivedImages(meta);
      enhanceImageRefPills(
        bubble,
        (num) => AT_REF_NAMES.get(num) || archivedNames[num - 1] || ''
      );
      // 提示词含 @ 引用时缩略图已内联展示，不追加下方画廊避免重复
      const hasInlineRefs = /@image#\d+/.test(item.content || '');
      const names = archivedNames;
      if (names.length && !hasInlineRefs) {
        const gallery = document.createElement('div');
        gallery.className = 'chat-gen-images';
        names.forEach((imageName) => {
          const img = document.createElement('img');
          img.className = 'chat-gen-image';
          img.src = '/api/v1/comfyui/view?type=input&filename=' + encodeURIComponent(imageName);
          img.alt = '参考图片：' + imageName;
          img.title = '参考图片：' + imageName;
          img.dataset.filename = imageName;
          gallery.appendChild(img);
        });
        bubble.appendChild(gallery);
      }
      const reuse = document.createElement('button');
      reuse.type = 'button';
      reuse.className = 'msg-edit';
      reuse.textContent = '复用参数';
      reuse.title = '把这次生成的模式、提示词和全部参考图填回创作框，可修改后重新提交';
      reuse.onclick = () => reuseGeneration(meta, item.content);
      bubble.appendChild(reuse);
      return el;
    }

    const card = buildArchivedCard(meta);
    bubble.appendChild(card);

    if (meta.status === 'running' && meta.task_id) {
      void watchArchivedTask(item, card, bubble);
      return el;
    }
    if (meta.status !== 'failed') {
      appendArchivedAssets(bubble, meta.assets);
    }
    return el;
  }

  function appendArchivedAssets(bubble, assets) {
    const list = Array.isArray(assets) ? assets : [];
    if (!bubble || !list.length) return;
    const result = document.createElement('div');
    result.className = 'chat-gen-result';
    bubble.appendChild(result);
    list.forEach((asset) => {
      const assetId = typeof asset === 'string' ? asset : asset && asset.asset_id;
      if (assetId) void addChatResult(result, assetId);
    });
  }

  async function watchArchivedTask(item, card, bubble) {
    const meta = Object.assign({}, item.meta || {});
    const taskId = meta.task_id;
    if (!taskId) return;
    const deadline = Date.now() + 30 * 60 * 1000;
    const save = () =>
      persistChat({
        role: 'assistant',
        content: item.content || chatIntroText(meta.mode),
        uid: item.uid,
        meta,
      });
    while (Date.now() < deadline) {
      let task = null;
      try {
        task = await request('/api/v1/tasks/' + encodeURIComponent(taskId));
      } catch (err) {
        await sleep(4000);
        continue;
      }
      if (!task) return;
      if (!TERMINAL.has(task.status)) {
        meta.status = 'running';
        applyArchivedCard(card, meta);
        await sleep(3000);
        continue;
      }
      if (task.status !== 'SUCCEEDED') {
        const message =
          (STATUS_LABELS[task.status] || task.status) +
          (task.error_message ? '：' + task.error_message : '');
        meta.status = 'failed';
        meta.label = '生成失败：' + message;
        meta.percent = null;
        applyArchivedCard(card, meta);
        void save();
        return;
      }
      const registerStep = (task.steps || []).find((step) => step.step_type === 'asset_register');
      const assets = (registerStep && registerStep.output && registerStep.output.assets) || [];
      if (!assets.length) {
        meta.status = 'failed';
        meta.label = '生成完成，但未拿到已登记的资产';
        applyArchivedCard(card, meta);
        void save();
        return;
      }
      meta.status = 'succeeded';
      meta.percent = 100;
      meta.label = '生成完成';
      meta.assets = assets
        .filter((asset) => asset && asset.asset_id)
        .map((asset) => ({ asset_id: asset.asset_id, asset_type: asset.asset_type || '' }));
      applyArchivedCard(card, meta);
      appendArchivedAssets(bubble, meta.assets);
      void save();
      return;
    }
  }

  function resetChat() {
    const chat = state.chat;
    chat.taskId = null;
    chat.userEl = null;
    chat.assistantEl = null;
    chat.bubble = null;
    chat.card = null;
    chat.percent = null;
    chat.label = '';
    chat.taskLabel = '';
    chat.elapsed = '';
    chat.status = 'idle';
    chat.mode = '';
    chat.uid = '';
    chat.prompt = '';
    chat.images = [];
    chat.assets = [];
    chat.savedTaskId = '';
  }

  /* ---------------- 提交与轮询 ---------------- */

  async function submit() {
    const spec = modeSpec(state.mode);
    if (!spec || !spec.available) {
      window.alert('当前模式缺少已注册的工作流模板');
      return;
    }
    const inputs = readInputs();
    if (state.polling) {
      window.alert('已有生成任务在执行，请等待完成');
      return;
    }
    /* 三段串联：剧本用单独一行 --- 分成正好 3 段时，一次发送自动连跑
     * 3×8s 并抽尾帧接缝、拼接成片（1 张图 = 首帧串联，4 张 = 首尾帧串联）。 */
    const chainPrompts =
      state.mode === 'img2vid' ? splitChainPrompts(inputs.prompt) : null;
    if (chainPrompts) {
      await submitChain(chainPrompts);
      return;
    }
    /* 多参考图自动编排：视频模式下上传了 ≥2 张参考图（或剧本含多个 <Picture N>
     * 标记）时，自动改走多参考图工作流 minimax_h3_ref2vid，并按创作框编号
     * 顺序自动挂载图片——无需在 ComfyUI 里手动逐个指定。 */
    const markers = parsePictureMarkers(inputs.prompt);
    const useRef2Vid =
      state.mode === 'img2vid' &&
      (state.imageNames.length >= 2 ||
        (markers.length >= 2 && state.imageNames.length >= 1));
    const workflowId = useRef2Vid ? 'minimax_h3_ref2vid' : null;
    const schema = await loadSchema(state.mode, workflowId);
    if ((schema.required || []).includes('prompt') && !inputs.prompt.trim()) {
      window.alert('请先填写提示词');
      return;
    }
    if (useRef2Vid && markers.length) {
      const count = state.imageNames.length;
      const maxMark = markers[markers.length - 1];
      if (maxMark > count) {
        window.alert(
          '剧本中 <Picture ' + maxMark + '> 超出已上传的 ' + count +
          ' 张参考图，请补齐图片或调整标记编号'
        );
        return;
      }
      // 标记数少于图数：只送剧本标记引用的前 N 张，多余图片静默忽略。
    }
    const button = $('btn-generate-submit');
    if (button) button.disabled = true;
    resetLive();
    try {
      const parameters = await buildParameters(state.mode, workflowId);
      const missing = (schema.required || []).filter(
        (key) => parameters[key] === undefined || parameters[key] === ''
      );
      if (missing.length) {
        const labels = missing.map((key) =>
          key === 'image' || key === 'images' || key === 'ref_images'
            ? '上传参考图片'
            : EXTRA_LABELS[key] || key
        );
        window.alert('请' + labels.join('、'));
        return;
      }
      setStatus('正在提交生成任务…');
      // 聊天记录保留原始提示词（含 @image#N 引用标记），用户气泡渲染成行内
      // 缩略图胶囊；送进工作流的参数已在 buildParameters 中剥离标记，互不影响。
      chatGenStart(
        state.mode,
        inputs.prompt.trim(),
        Array.isArray(parameters.ref_images)
          ? parameters.ref_images
          : Array.isArray(parameters.images)
            ? parameters.images
            : parameters.image
              ? [parameters.image]
              : []
      );
      const task = await request('/api/v1/generate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          mode: state.mode,
          workflow_id: workflowId || undefined,
          parameters: parameters,
        }),
      });
      // 提交成功后清空创作框：文字、参考图与创作设置恢复默认
      if (window.ComposerUI && window.ComposerUI.resetForSubmit) {
        window.ComposerUI.resetForSubmit();
      }
      state.polling = true;
      chatGenSetTask(task, null);
      renderLive();
      ensureLiveSocket();
      await pollTask(task.task_id);
    } catch (err) {
      setStatus('提交失败：' + err.message);
      chatGenFail('提交失败：' + err.message);
    } finally {
      state.polling = false;
      if (button) button.disabled = false;
    }
  }

  /* 三段串联提交：1 张参考图 = auto 首帧串联；4 张 = keyframe 首尾帧串联。
   * 后端 video_chain 步骤内部自动完成：段1 → 抽尾帧 → 段2 → 抽尾帧 → 段3 → 拼接。 */
  async function submitChain(prompts) {
    // 聊天展示保留原始段文本（含 @image#N 引用，气泡渲染成行内缩略图胶囊）；
    // 送进工作流的段提示词剥离标记，串联图片仍由 first_image / keyframes 提供。
    const rawPrompts = prompts.map((text) => String(text || '').trim());
    const cleanPrompts = rawPrompts.map((text) => stripImageRefs(text) || text);
    const count = state.imageNames.length;
    const parameters = {
      chain_mode: '',
      prompts: cleanPrompts,
    };
    if (count === 1) {
      parameters.chain_mode = 'auto';
      parameters.first_image = state.imageNames[0];
    } else if (count === 4 || count === 6) {
      parameters.chain_mode = 'keyframe';
      parameters.keyframes = state.imageNames.slice();
    } else {
      window.alert(
        '三段串联的参考图数量应为：1 张（开场首帧，自动尾帧接缝）、4 张' +
          '（K0-K3 相邻段共享接缝关键帧）或 6 张（每段独立首尾帧：' +
          'S1首/S1尾/S2首/S2尾/S3首/S3尾），当前 ' + count +
          ' 张。请调整创作框里的参考图。'
      );
      return;
    }
    const width = Number((($('generate-width') || {}).value) || 0);
    const height = Number((($('generate-height') || {}).value) || 0);
    const steps = Number((($('generate-steps') || {}).value) || 0);
    const seedRaw = ($('generate-seed') || {}).value;
    if (width >= 256) parameters.width = width;
    if (height >= 256) parameters.height = height;
    if (steps >= 1) parameters.steps = steps;
    if (seedRaw !== '' && seedRaw !== undefined && Number(seedRaw) >= 0) {
      parameters.seed = Number(seedRaw);
    }

    const button = $('btn-generate-submit');
    if (button) button.disabled = true;
    resetLive();
    state.polling = true;
    setStatus('正在提交三段串联任务（3×8s，全程约 30-60 分钟）…');
    try {
      chatGenStart('video_chain24', rawPrompts.join('\n---\n'), state.imageNames.slice());
      const task = await request('/api/v1/generate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode: 'video_chain24', parameters: parameters }),
      });
      // 提交成功后清空创作框：文字、参考图与创作设置恢复默认
      if (window.ComposerUI && window.ComposerUI.resetForSubmit) {
        window.ComposerUI.resetForSubmit();
      }
      chatGenSetTask(task, null);
      renderLive();
      ensureLiveSocket();
      // 三段 × 约 15 分钟 + 拼接，轮询上限放宽到 150 分钟
      await pollTask(task.task_id, 150 * 60 * 1000);
    } catch (err) {
      setStatus('串联提交失败：' + err.message);
      chatGenFail('串联提交失败：' + err.message);
    } finally {
      state.polling = false;
      if (button) button.disabled = false;
    }
  }

  function describeProgress(task, progress) {
    const parts = (task.steps || []).map(
      (step) => (step.step_type || 'step') + ':' + (STATUS_LABELS[step.status] || step.status)
    );
    const backend = progress && progress.backend_progress;
    let backendLine = '';
    if (backend && backend.backend === 'comfyui') {
      backendLine =
        '\nComfyUI: ' +
        (backend.state || 'unknown') +
        (backend.queue_position !== null && backend.queue_position !== undefined
          ? ' 队列位置 ' + backend.queue_position
          : '') +
        (backend.elapsed_seconds ? ' 已用时 ' + backend.elapsed_seconds + 's' : '');
    }
    return (
      '任务 ' +
      task.task_id +
      ' [' +
      (STATUS_LABELS[task.status] || task.status) +
      ']' +
      (parts.length ? '\n' + parts.join('  |  ') : '') +
      backendLine
    );
  }

  async function pollTask(taskId, timeoutMs) {
    const deadline = Date.now() + (timeoutMs || 30 * 60 * 1000);
    while (Date.now() < deadline) {
      let task = null;
      let progress = null;
      try {
        [task, progress] = await Promise.all([
          request('/api/v1/tasks/' + encodeURIComponent(taskId)),
          request('/api/v1/tasks/' + encodeURIComponent(taskId) + '/progress'),
        ]);
      } catch (err) {
        setStatus('查询任务失败：' + err.message);
        await sleep(3000);
        continue;
      }
      const backend = progress && progress.backend_progress;
      if (backend && backend.prompt_id && !state.live.promptId) {
        state.live.promptId = backend.prompt_id;
        ensureLiveSocket();
      }
      setStatus(describeProgress(task, progress));
      chatGenSetTask(task, progress);
      if (TERMINAL.has(task.status)) {
        await handleTerminal(task);
        return;
      }
      await sleep(1500);
    }
    setStatus('任务超时未返回，请到「任务」页查看 ' + taskId);
  }

  async function handleTerminal(task) {
    if (task.status !== 'SUCCEEDED') {
      const message =
        (STATUS_LABELS[task.status] || task.status) +
        (task.error_message ? '：' + task.error_message : '');
      setStatus('任务 ' + task.task_id + ' ' + message);
      chatGenFail(message);
      return;
    }
    const registerStep = (task.steps || []).find((step) => step.step_type === 'asset_register');
    const assets =
      (registerStep && registerStep.output && registerStep.output.assets) || [];
    if (!assets.length) {
      setStatus('生成完成，但未拿到已登记的资产');
      chatGenFail('生成完成，但未拿到已登记的资产');
      return;
    }
    setStatus('生成完成，已登记 ' + assets.length + ' 个资产');
    chatGenFinish(assets);
    for (const item of assets) {
      if (item.asset_id) await addResultCard(item.asset_id);
    }
  }

  /* ---------------- 结果卡片 ---------------- */

  function statusClass(status) {
    if (status === 'APPROVED') return 'task-status-succeeded';
    if (status === 'REJECTED') return 'task-status-failed';
    return 'task-status-needs_review';
  }

  async function addResultCard(assetId) {
    const container = $('generate-results');
    if (!container) return;
    if (container.querySelector('[data-asset-id="' + assetId + '"]')) return;

    const card = document.createElement('div');
    card.className = 'generate-card';
    card.dataset.assetId = assetId;
    container.prepend(card);

    let detail = null;
    try {
      detail = await request('/api/v1/assets/' + encodeURIComponent(assetId));
    } catch (err) {
      card.textContent = '资产 ' + assetId + ' 详情加载失败：' + err.message;
      return;
    }
    renderCard(card, detail);
  }

  async function waitForThree(timeoutMs = 10000) {
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      if (window.THREE && window.GLTFLoader) return;
      await sleep(200);
    }
    throw new Error('3D 预览组件未加载');
  }

  async function renderModelPreview(container, url, previewSize = 96) {
    const loading = document.createElement('div');
    loading.className = 'model-loading';
    loading.textContent = '模型加载中…';
    container.appendChild(loading);
    try {
      await waitForThree();
      const THREE = window.THREE;
      const scene = new THREE.Scene();
      const camera = new THREE.PerspectiveCamera(45, 1, 0.01, 10000);
      const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      renderer.setSize(previewSize, previewSize, false);
      container.prepend(renderer.domElement);

      scene.add(new THREE.HemisphereLight(0xffffff, 0x333333, 2.2));
      const light = new THREE.DirectionalLight(0xffffff, 2);
      light.position.set(3, 5, 4);
      scene.add(light);
      const grid = new THREE.GridHelper(2, 8, 0x888888, 0x444444);
      scene.add(grid);

      const gltf = await new window.GLTFLoader().loadAsync(url);
      const model = gltf.scene;
      scene.add(model);
      const box = new THREE.Box3().setFromObject(model);
      const size = box.getSize(new THREE.Vector3()).length() || 1;
      const center = box.getCenter(new THREE.Vector3());
      camera.position.copy(center.clone().add(new THREE.Vector3(size, size * 0.6, size)));
      camera.lookAt(center);

      const animate = () => {
        if (!container.isConnected) {
          renderer.dispose();
          return;
        }
        model.rotation.y += 0.006;
        renderer.render(scene, camera);
        requestAnimationFrame(animate);
      };
      animate();
      // 直接移除加载提示节点：.model-loading 的 display:flex 会覆盖 [hidden] 默认样式，
      // 仅设置 hidden 会让「模型加载中…」继续显示。
      loading.remove();
    } catch (err) {
      loading.textContent = '模型预览失败：' + err.message;
      loading.title = '可点击“资产详情”查看模型文件';
    }
  }

  function renderCard(card, detail) {
    const assetId = detail.asset_id;
    const review = detail.review_status || 'PENDING_REVIEW';
    const isVideo = String(detail.asset_type || '').toUpperCase() === 'VIDEO';
    const isAudio =
      String(detail.asset_type || '').toUpperCase() === 'AUDIO' ||
      ['MP3', 'WAV', 'FLAC', 'OGG', 'M4A', 'AAC'].includes(
        String(detail.format || '').toUpperCase()
      );
    const isModel =
      String(detail.asset_type || '').toUpperCase() === 'MODEL' ||
      String(detail.format || '').toUpperCase() === 'GLB';
    const previewUrl = '/api/v1/assets/' + encodeURIComponent(assetId) + '/preview';

    card.innerHTML = '';
    if (isModel) {
      const preview = document.createElement('div');
      preview.className = 'generate-model-preview';
      preview.title = '3D 模型预览（自动旋转）';
      card.appendChild(preview);
      void renderModelPreview(preview, previewUrl);
    } else {
      const tag = isModel ? 'div' : isVideo ? 'video' : isAudio ? 'audio' : 'img';
      const media = document.createElement(tag);
      media.className = 'generate-thumb';
      media.src = previewUrl;
      if (isVideo || isAudio) {
        media.controls = true;
        if (isVideo) media.muted = true;
      } else {
        media.alt = detail.logical_name || assetId;
        media.loading = 'lazy';
      }
      card.appendChild(media);
    }

    const body = document.createElement('div');
    body.className = 'generate-card-body';

    const title = document.createElement('div');
    title.className = 'generate-card-title';
    title.textContent = assetId + ' · ' + (detail.logical_name || '未命名');
    body.appendChild(title);

    const meta = document.createElement('div');
    meta.className = 'generate-card-meta';
    const parts = [detail.asset_type || '-'];
    if (detail.format) parts.push(detail.format);
    parts.push('审核：' + (REVIEW_LABELS[review] || review));
    if (detail.ue_object_path) parts.push('UE：' + detail.ue_object_path);
    meta.textContent = parts.join(' · ');
    meta.title = meta.textContent;
    body.appendChild(meta);

    const actions = document.createElement('div');
    actions.className = 'generate-card-actions';

    if (review !== 'APPROVED') {
      const approve = document.createElement('button');
      approve.type = 'button';
      approve.className = 'btn secondary btn-sm';
      approve.textContent = '通过审核';
      approve.addEventListener('click', () => reviewAsset(assetId, card, approve));
      actions.appendChild(approve);
    }

    const toUe = document.createElement('button');
    toUe.type = 'button';
    toUe.className = 'btn primary btn-sm';
    toUe.textContent = detail.ue_object_path ? '重新推送 UE' : '发送到 UE';
    toUe.addEventListener('click', () => pushToUe(assetId, card, toUe));
    actions.appendChild(toUe);

    const link = document.createElement('a');
    link.className = 'btn ghost btn-sm';
    link.href = '/studio/assets/' + encodeURIComponent(assetId);
    link.target = '_blank';
    link.rel = 'noopener';
    link.textContent = '资产详情 ↗';
    actions.appendChild(link);

    body.appendChild(actions);
    card.appendChild(body);
  }

  async function refreshCard(card, assetId) {
    try {
      const detail = await request('/api/v1/assets/' + encodeURIComponent(assetId));
      renderCard(card, detail);
    } catch (err) {
      setStatus('刷新资产失败：' + err.message);
    }
  }

  async function reviewAsset(assetId, card, button) {
    button.disabled = true;
    try {
      await request('/api/v1/assets/' + encodeURIComponent(assetId) + '/review', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ decision: 'APPROVED', reviewer: 'console' }),
      });
      setStatus('资产 ' + assetId + ' 已通过审核');
      await refreshCard(card, assetId);
    } catch (err) {
      button.disabled = false;
      window.alert('审核失败：' + err.message);
    }
  }

  async function pushToUe(assetId, card, button) {
    button.disabled = true;
    try {
      await request('/api/v1/assets/' + encodeURIComponent(assetId) + '/ue-import', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({}),
      });
      setStatus('资产 ' + assetId + ' 已推送到 UE');
      await refreshCard(card, assetId);
    } catch (err) {
      button.disabled = false;
      const message = String(err.message || '');
      if (message.includes('未通过审核') || message.includes('ASSET_NOT_APPROVED')) {
        window.alert('请先「通过审核」再推送 UE');
      } else {
        window.alert('推送 UE 失败：' + message);
      }
    }
  }

  /* ---------------- 初始化 ---------------- */

  function init() {
    const panel = $('right-panel-generate');
    if (!panel) return;

    // 生成面板提示词支持 @图片引用（即梦式 @image#N:文件名）：
    // 输入 @ 弹出候选（已上传图 + ComfyUI input 目录），下方实时渲染引用胶囊。
    const promptInput = $('generate-prompt');
    if (promptInput) {
      const refsBar = document.createElement('div');
      refsBar.id = 'generate-refs';
      refsBar.className = 'at-ref-bar';
      refsBar.hidden = true;
      promptInput.after(refsBar);
      attachImageMention(promptInput, { refsBar });
    }

    document.querySelectorAll('#generate-modes .tab').forEach((tab) => {
      tab.addEventListener('click', () => {
        if (tab.disabled) return;
        selectMode(tab.dataset.gmode);
      });
    });

    document.querySelectorAll('#generate-presets [data-preset]').forEach((button) => {
      button.addEventListener('click', () => applyPreset(button.dataset.preset));
    });
    const onParamEdit = (event) => {
      if (isParamField(event.target)) captureCurrentParams();
    };
    panel.addEventListener('input', onParamEdit);
    panel.addEventListener('change', onParamEdit);

    const submitBtn = $('btn-generate-submit');
    if (submitBtn) submitBtn.addEventListener('click', submit);

    const randomBtn = $('btn-generate-random-seed');
    if (randomBtn) {
      randomBtn.addEventListener('click', () => {
        const seed = $('generate-seed');
        if (seed) seed.value = String(Math.floor(Math.random() * 4294967295));
      });
    }

    const tab = document.querySelector('.tab-bar-main [data-tab="generate"]');
    if (tab) tab.addEventListener('click', loadModes);

    loadModes();
  }

  window.GenerationUI = {
    init,
    reload: loadModes,
    setMode: selectMode,
    setPrompt,
    setImage,
    setImages,
    captureParams: captureCurrentParams,
    submit,
    renderArchivedMessage,
    resetChat,
    /* @图片引用：供创作框（composer-ui）与受控测试复用 */
    parseImageRefs,
    stripImageRefs,
    attachImageMention,
    renderRefChips,
    openImageMention,
    enhanceImageRefPills,
    syncRefMirror,
    /* 供受控测试直接验证参数映射（正常 UI 链路走 submit()） */
    buildParameters,
  };
})();
