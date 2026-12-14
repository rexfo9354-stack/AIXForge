/* PHASE 10 — 资源监控面板：CPU / 内存 / 磁盘 / GPU 快照轮询。 */
(function () {
  const REFRESH_MS = 5000;
  let timer = null;

  function unwrap(body) {
    if (!body) return {};
    return body.data !== undefined ? body.data : body;
  }

  async function load() {
    const hw = document.getElementById('mon-hw');
    if (!hw) return;
    try {
      const response = await window.aiueFetch('/api/v1/system/resources');
      const data = unwrap(await response.json().catch(() => ({})));
      if (!response.ok) throw new Error('HTTP ' + response.status);
      render(data);
    } catch (err) {
      hw.innerHTML = '<div class="mon-empty">加载失败：' + err.message + '</div>';
      setText('mon-v-cpu', '—'); setText('mon-v-mem', '—');
      setText('mon-v-disk', '—'); setText('mon-v-gpu', '—');
    }
  }

  function item(title, meta) {
    const el = document.createElement('div');
    el.className = 'task-item';
    const head = document.createElement('div');
    head.className = 'task-item-head';
    const name = document.createElement('span');
    name.className = 'task-item-title';
    name.textContent = title;
    head.appendChild(name);
    const metaEl = document.createElement('div');
    metaEl.className = 'task-item-meta';
    metaEl.textContent = meta;
    el.appendChild(head);
    el.appendChild(metaEl);
    return el;
  }

  function fmt(value, unit) {
    return value === null || value === undefined ? '—' : value + unit;
  }

  function setText(id, text) {
    const el = document.getElementById(id);
    if (el) el.textContent = text;
  }

  function hwRow(label, valueHtml) {
    return '<div class="mon-row"><span class="mon-row-label">' + label + '</span>' +
      '<span class="mon-row-value">' + valueHtml + '</span></div>';
  }

  function render(data) {
    const updated = document.getElementById('monitor-updated');
    const hw = document.getElementById('mon-hw');

    /* ── 资源概览：四张指标卡 ── */
    setText('mon-v-cpu', fmt(data.cpu_percent, '%'));
    setText('mon-f-cpu', '逻辑核心 ' + fmt(data.cpu_count, '') + ' · 实时占用');

    const mem = data.memory || {};
    setText('mon-v-mem', mem.used_mb === undefined ? '—' : (mem.used_mb / 1024).toFixed(2) + ' GB');
    setText('mon-f-mem', '已用 ' + fmt(mem.used_percent, '%') + ' · 剩余 ' +
      (mem.total_mb !== undefined && mem.used_mb !== undefined ? (mem.total_mb - mem.used_mb).toFixed(2) + ' GB' : '—'));

    const disk = data.disk || {};
    setText('mon-v-disk', disk.used_percent === undefined ? '—' : fmt(disk.used_percent, '%'));
    setText('mon-f-disk', '已用 · 剩余 ' + fmt(disk.free_gb, ' GB') + ' / ' + fmt(disk.total_gb, ' GB'));

    if (data.gpu) {
      const gpu = data.gpu;
      setText('mon-v-gpu', gpu.utilization_percent === undefined ? '—' : fmt(gpu.utilization_percent, '%'));
      setText('mon-f-gpu', '显存 ' + fmt(gpu.memory_used_mb, ' MB') + ' / ' + fmt(gpu.memory_total_mb, ' MB') +
        (gpu.temperature_c !== undefined ? ' · 温度 ' + fmt(gpu.temperature_c, '℃') : ''));
    } else {
      setText('mon-v-gpu', '0 张');
      setText('mon-f-gpu', '未检测到 NVIDIA GPU');
    }

    /* ── 硬件信息卡 ── */
    if (hw) {
      if (data.gpu) {
        const gpu = data.gpu;
        hw.innerHTML =
          hwRow('CPU', '逻辑核心 ' + fmt(data.cpu_count, '') + ' · 占用 ' + fmt(data.cpu_percent, '%')) +
          hwRow('内存', fmt(mem.used_mb, ' MB') + ' / ' + fmt(mem.total_mb, ' MB') + '（' + fmt(mem.used_percent, '%') + '）') +
          hwRow('显卡', gpu.name || 'NVIDIA GPU') +
          hwRow('显存', fmt(gpu.memory_used_mb, ' MB') + ' / ' + fmt(gpu.memory_total_mb, ' MB') +
            (gpu.memory_used_percent !== null && gpu.memory_used_percent !== undefined ? '（' + gpu.memory_used_percent + '%）' : '')) +
          hwRow('温度 / 利用率', fmt(gpu.temperature_c, '℃') + ' / ' + fmt(gpu.utilization_percent, '%'));
      } else {
        hw.innerHTML =
          hwRow('CPU', '逻辑核心 ' + fmt(data.cpu_count, '') + ' · 占用 ' + fmt(data.cpu_percent, '%')) +
          hwRow('内存', fmt(mem.used_mb, ' MB') + ' / ' + fmt(mem.total_mb, ' MB') + '（' + fmt(mem.used_percent, '%') + '）') +
          hwRow('显卡', '<span class="mon-warn">未检测到 NVIDIA GPU（nvidia-smi 不可用）</span>');
      }
      if (disk.path) {
        hw.insertAdjacentHTML('beforeend', hwRow('数据目录', disk.path + ' · 占用 ' + fmt(disk.used_percent, '%')));
      }
    }

    if (updated) {
      updated.textContent = 'AI 本地推理与生成服务运行状态 · 每 5 秒自动刷新 · 上次更新 ' + new Date().toLocaleTimeString();
    }
  }

  function init() {
    const refresh = document.getElementById('btn-monitor-refresh');
    if (refresh) refresh.addEventListener('click', load);
    const tab = document.querySelector('.tab-bar-main [data-tab="monitor"]');
    if (tab) tab.addEventListener('click', function () { load(); loadTokens(); });
    const tokenRefresh = document.getElementById('btn-token-refresh');
    if (tokenRefresh) tokenRefresh.addEventListener('click', loadTokens);
    load();
    loadTokens();
    if (!timer) timer = window.setInterval(load, REFRESH_MS);
  }

  /* ── 模型用量 / Token 统计 ── */

  function fmtNum(n) {
    if (n === null || n === undefined) return '—';
    return Number(n).toLocaleString('en-US');
  }

  /* ── 轻量 SVG 图表（零依赖：纯字符串拼接，无外部库） ──
     选型理由：数据规模小（≤3 模型 / ≤15 工作流 / 30 天），SVG 完全够用；
     0KB 依赖（Chart.js ~60KB、ECharts ~300KB），无网络请求、DPI 无关、直接吃 CSS 变量色。 */

  const CHART_W = 1000; // viewBox 宽；实际 width:100% 自适应面板（宽 viewBox 缩放更细腻）
  const C = {
    input: '#4c7dff',   // --accent  输入 token
    output: '#3ddc97',  // --success 输出 token
    ok: '#3ddc97',      // 成功任务
    fail: '#ff5f72',    // --error 失败任务
    track: '#161f36',   // --border 轨道
    grid: '#1b2540',
    text: '#b3c0dc',    // --text-secondary
    muted: '#68779a',   // --text-muted
  };

  function escXml(s) {
    return String(s).replace(/[<>&"']/g, function (ch) {
      return { '<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;', "'": '&apos;' }[ch];
    });
  }

  /* 渐变定义：同一颜色只建一个渐变 id */
  const gradSeqMap = {};
  let gradSeq = 0;
  function gradOf(color) {
    if (gradSeqMap[color]) return gradSeqMap[color];
    const id = 'mong' + (++gradSeq);
    gradSeqMap[color] = 'url(#' + id + ')';
    /* 渐变定义延迟到下一次拼 svg 时输出：先记下 id，渲染时统一加 defs */
    gradSeqMap['__def__' + id] = '<linearGradient id="' + id + '" x1="0" y1="0" x2="0" y2="1">' +
      '<stop offset="0" stop-color="' + color + '" stop-opacity=".95"/>' +
      '<stop offset="1" stop-color="' + color + '" stop-opacity=".45"/></linearGradient>';
    return gradSeqMap[color];
  }
  function gradDefsSvg() {
    const defs = Object.keys(gradSeqMap).filter(function (k) { return k.indexOf('__def__') === 0; })
      .map(function (k) { return gradSeqMap[k]; }).join('');
    return defs ? '<defs>' + defs + '</defs>' : '';
  }

  /* 横向堆叠条形图：rows=[{label, parts:[{v,color}], right}] */
  function svgHBars(rows) {
    const ROW_H = 42, BAR_H = 13, LABEL_H = 17, PAD_T = 4;
    const h = rows.length * ROW_H + PAD_T * 2 + 6;
    const max = Math.max.apply(null, rows.map(function (r) {
      return r.parts.reduce(function (s, p) { return s + (p.v || 0); }, 0);
    }).concat([1]));
    let svg = '<svg viewBox="0 0 ' + CHART_W + ' ' + h + '" width="100%" xmlns="http://www.w3.org/2000/svg" role="img" class="mon-chart">';
    rows.forEach(function (r) { r.parts.forEach(function (p) { gradOf(p.color); }); });
    svg += gradDefsSvg();
    rows.forEach(function (r, i) {
      const y = PAD_T + i * ROW_H;
      svg += '<text x="0" y="' + (y + LABEL_H - 5) + '" font-size="13" fill="' + C.text + '" font-weight="600">' + escXml(r.label) + '</text>';
      svg += '<text x="' + CHART_W + '" y="' + (y + LABEL_H - 5) + '" font-size="12" fill="' + C.muted + '" text-anchor="end">' + escXml(r.right || '') + '</text>';
      const by = y + LABEL_H + 4;
      svg += '<rect x="0" y="' + by + '" width="' + CHART_W + '" height="' + BAR_H + '" rx="6.5" fill="' + C.track + '"/>';
      const total = r.parts.reduce(function (s, p) { return s + (p.v || 0); }, 0);
      let x = 0;
      r.parts.forEach(function (p, pi) {
        const w = (p.v / max) * CHART_W;
        if (w > 1.2) {
          svg += '<rect x="' + x.toFixed(1) + '" y="' + by + '" width="' + Math.max(2, Math.min(w, CHART_W - x)).toFixed(1) + '" height="' + BAR_H + '" rx="6.5" fill="' + gradOf(p.color) + '" class="mon-bar"><title>' + escXml((p.name || '') + ' ' + fmtNum(p.v) + '（' + (total ? Math.round((p.v || 0) / total * 100) : 0) + '%）') + '</title></rect>';
          x += w + 2; /* 段间 2px 分隔缝 */
        }
      });
      /* 条形末端标注第一段占比 */
      if (total && r.parts[0] && r.parts[0].v) {
        const lx = Math.min(x + 6, CHART_W - 40);
        svg += '<text x="' + lx.toFixed(1) + '" y="' + (by + BAR_H - 3) + '" font-size="11" fill="' + C.muted + '">' + Math.round(r.parts[0].v / total * 100) + '%</text>';
      }
    });
    svg += '</svg>';
    return svg;
  }

  /* 纵向堆叠柱状图（每日趋势）：days=[{label, parts:[{v,color}]}] */
  function svgVBars(days) {
    const W = CHART_W, H = 320, LABEL_H = 22, padB = LABEL_H + 6, padT = 28;
    const plotH = H - padB - padT;
    const n = days.length || 1;
    const slot = W / n;
    const barW = Math.max(4, Math.min(30, slot - Math.max(4, slot * 0.24)));
    const max = Math.max.apply(null, days.map(function (d) {
      return d.parts.reduce(function (s, p) { return s + (p.v || 0); }, 0);
    }).concat([1]));
    let svg = '<svg viewBox="0 0 ' + W + ' ' + H + '" width="100%" xmlns="http://www.w3.org/2000/svg" role="img" class="mon-chart">';
    days.forEach(function (d) { d.parts.forEach(function (p) { gradOf(p.color); }); });
    svg += gradDefsSvg();
    /* 横向虚线网格（4 条）+ 极值刻度 */
    for (let g = 0; g <= 3; g++) {
      const f = g / 3;
      const y = padT + plotH * (1 - f);
      svg += '<line x1="0" y1="' + y.toFixed(1) + '" x2="' + W + '" y2="' + y.toFixed(1) + '" stroke="' + C.grid + '" stroke-width="1" stroke-dasharray="3 5"/>';
      if (g > 0) {
        svg += '<text x="2" y="' + (y - 5).toFixed(1) + '" font-size="11" fill="' + C.muted + '">' + fmtNum(Math.round(max * f)) + '</text>';
      }
    }
    days.forEach(function (d, i) {
      const x = i * slot + (slot - barW) / 2;
      const total = d.parts.reduce(function (s, p) { return s + (p.v || 0); }, 0);
      let acc = 0;
      d.parts.forEach(function (p) {
        const hgt = (p.v / max) * plotH;
        if (hgt > 0.5) {
          const y = padT + plotH - acc - hgt;
          svg += '<rect x="' + x.toFixed(1) + '" y="' + y.toFixed(1) + '" width="' + barW.toFixed(1) + '" height="' + hgt.toFixed(1) + '" rx="3" fill="' + gradOf(p.color) + '" class="mon-bar"><title>' + escXml(d.label + ' ' + (p.name || '') + ' ' + fmtNum(p.v) + ' tok') + '</title></rect>';
          acc += hgt;
        }
      });
      /* 柱顶总量标签（天数 ≤14 时显示） */
      if (n <= 14 && total > 0) {
        svg += '<text x="' + (x + barW / 2).toFixed(1) + '" y="' + (padT + plotH - acc - 6).toFixed(1) + '" font-size="11" fill="' + C.text + '" text-anchor="middle">' + fmtNum(total) + '</text>';
      }
    });
    /* x 轴日期标签：最多 8 个刻度 */
    const step = Math.max(1, Math.ceil(n / 8));
    for (let i = 0; i < n; i += step) {
      const x = i * slot + slot / 2;
      svg += '<text x="' + x.toFixed(1) + '" y="' + (H - 4) + '" font-size="11" fill="' + C.muted + '" text-anchor="middle">' + escXml(days[i].label) + '</text>';
    }
    svg += '</svg>';
    return svg;
  }

  /* 图例（色点 + 文字） */
  function chartLegend(items) {
    return '<div class="chart-legend">' + items.map(function (it) {
      return '<span><i style="background:' + it.color + '"></i>' + escXml(it.name) + '</span>';
    }).join('') + '</div>';
  }

  function chartBox(title, legend, svgHtml) {
    return '<div class="chart-box"><div class="chart-title">' + escXml(title) + '</div>' +
      (legend || '') + '<div class="chart-canvas">' + svgHtml + '</div></div>';
  }

  async function loadTokens() {
    const modelsBox = document.getElementById('token-models');
    const totalsBox = document.getElementById('token-totals');
    const genBox = document.getElementById('token-generation');
    const dailyBox = document.getElementById('token-daily');
    if (!modelsBox) return;
    try {
      const response = await window.aiueFetch('/api/v1/system/token-usage?days=30');
      const data = unwrap(await response.json().catch(() => ({})));
      if (!response.ok) throw new Error('HTTP ' + response.status);
      renderTokens(data, totalsBox, modelsBox, genBox, dailyBox);
    } catch (err) {
      modelsBox.innerHTML = '<div class="empty-hint">加载失败：' + err.message + '</div>';
    }
  }

  function renderTokens(data, totalsBox, modelsBox, genBox, dailyBox) {
    const llm = data.llm || {};
    const totals = llm.totals || {};
    const updated = document.getElementById('token-updated');

    if (totalsBox) {
      totalsBox.innerHTML = '';
      totalsBox.appendChild(
        item(
          'LLM 合计（近 ' + (data.days || 30) + ' 天）',
          '调用 ' + fmtNum(totals.calls) + ' 次 · 输入 ' + fmtNum(totals.prompt_tokens) +
            ' · 输出 ' + fmtNum(totals.output_tokens) + ' · 总计 ' + fmtNum(totals.total_tokens) + ' tokens'
        )
      );
    }

    /* 各模型 token：横向堆叠条形图（输入/输出）+ 明细 */
    modelsBox.innerHTML = '';
    const models = llm.models || [];
    if (!models.length) {
      modelsBox.innerHTML = '<div class="empty-hint">暂无 LLM 调用记录（对话后自动累计）</div>';
    } else {
      modelsBox.insertAdjacentHTML('beforeend',
        chartBox('Token 用量 · 按模型',
          chartLegend([{ name: '输入', color: C.input }, { name: '输出', color: C.output }]),
          svgHBars(models.map(function (m) {
            return {
              label: m.model,
              right: fmtNum(m.total_tokens) + ' tok · ' + fmtNum(m.calls) + ' 次',
              parts: [
                { v: m.prompt_tokens, color: C.input, name: '输入' },
                { v: m.output_tokens, color: C.output, name: '输出' },
              ],
            };
          }))
        )
      );
      models.forEach(function (m) {
        const src = m.sources || {};
        const srcText = Object.keys(src).map(function (k) { return k + '×' + src[k]; }).join(' · ');
        modelsBox.appendChild(
          item(
            m.model,
            '输入 ' + fmtNum(m.prompt_tokens) + ' · 输出 ' + fmtNum(m.output_tokens) +
              ' · 总计 ' + fmtNum(m.total_tokens) + ' tokens · ' + fmtNum(m.calls) + ' 次' +
              (m.output_tps ? ' · ' + m.output_tps + ' tok/s' : '') +
              (srcText ? ' · [' + srcText + ']' : '') +
              (m.last_used ? ' · 最近 ' + String(m.last_used).replace('T', ' ') : '')
          )
        );
      });
    }

    /* 每日 token 趋势：纵向堆叠柱状图 */
    if (dailyBox) {
      const daily = llm.daily || [];
      if (daily.length) {
        dailyBox.innerHTML = chartBox('每日 Token 趋势',
          chartLegend([{ name: '输入', color: C.input }, { name: '输出', color: C.output }]),
          svgVBars(daily.map(function (d) {
            return {
              label: String(d.day || '').slice(5), // MM-DD
              parts: [
                { v: d.prompt_tokens, color: C.input, name: '输入' },
                { v: d.output_tokens, color: C.output, name: '输出' },
              ],
            };
          }))
        );
      } else {
        dailyBox.innerHTML = '';
      }
    }

    /* 生成模型任务：横向堆叠条形图（成功/失败）+ 明细 */
    genBox.innerHTML = '';
    const gen = data.generation || {};
    const items = gen.items || [];
    if (!items.length) {
      genBox.innerHTML = '<div class="empty-hint">暂无生成任务记录</div>';
    } else {
      genBox.insertAdjacentHTML('beforeend',
        chartBox('生成任务数 · 按工作流',
          chartLegend([{ name: '成功', color: C.ok }, { name: '失败', color: C.fail }]),
          svgHBars(items.map(function (g) {
            return {
              label: g.workflow_id,
              right: fmtNum(g.tasks) + ' 任务',
              parts: [
                { v: g.succeeded, color: C.ok, name: '成功' },
                { v: g.failed, color: C.fail, name: '失败' },
              ],
            };
          }))
        )
      );
      items.forEach(function (g) {
        genBox.appendChild(
          item(
            g.workflow_id,
            fmtNum(g.tasks) + ' 个任务 · 成功 ' + fmtNum(g.succeeded) + ' · 失败 ' + fmtNum(g.failed) +
              (g.last_used ? ' · 最近 ' + String(g.last_used).replace('T', ' ') : '')
          )
        );
      });
    }

    if (updated) {
      updated.textContent =
        'LLM 按 token 精确统计（prompt_eval_count/eval_count）· 扩散模型按生成任务计 · 更新于 ' +
        new Date().toLocaleTimeString();
    }

    /* ── 模型与服务卡 ── */
    const services = document.getElementById('mon-services');
    if (services) {
      const firstModel = (llm.models && llm.models.length) ? llm.models[0] : null;
      const genItems = (data.generation && data.generation.items) || [];
      services.innerHTML =
        hwRow('大模型服务', (firstModel ? firstModel.model : 'llm & token 服务') + ' · <span class="mon-good">运行中</span>') +
        hwRow('LLM 调用', '近 ' + (data.days || 30) + ' 天 ' + fmtNum(totals.calls) + ' 次 · ' + fmtNum(totals.total_tokens) + ' tokens') +
        hwRow('生成工作流', genItems.length ? genItems.length + ' 个 · 累计 ' +
          fmtNum(genItems.reduce(function (s, g) { return s + (g.tasks || 0); }, 0)) + ' 任务 · <span class="mon-good">正常</span>'
          : '暂无生成任务记录') +
        hwRow('采样周期', '资源每 5 秒 · 用量每 30 天滚动统计');
      const pill = document.getElementById('mon-pill');
      if (pill) pill.textContent = firstModel || genItems.length ? '运行中' : '在线';
    }
  }

  window.MonitorUI = { init, reload: load, reloadTokens: loadTokens };
})();
