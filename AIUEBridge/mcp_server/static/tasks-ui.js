/* PHASE 06 — 任务面板：列出任务、查看计划、审批/取消/重试。 */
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
    NEEDS_RECONCILIATION: '待核对',
  };

  let selectedId = null;
  const progressCache = new Map();
  const statusCache = new Map();
  const STAGE_LABELS = {
    starting: '准备中',
    imported: '已导入',
    rendering: '渲染中',
    exporting: '导出中',
    finalizing: '收尾',
    completed: '完成',
  };
  let progressTimer = null;

  /* ── 模板动态表单（PHASE 13A） ── */
  const FORM_SCHEMAS = {
    texture_to_ue_material_v1: {
      fields: [
        { key: 'workflow_id', label: '工作流 ID', placeholder: '留空则使用 inline 流程' },
      ],
      note: '生成参数（如 seed/prompt）请写入下方高级 JSON，会作为 parameters 原样传入工作流。',
    },
    blueprint_setup_v1: {
      fields: [
        { key: 'name', label: '名称 *', placeholder: 'BP_Demo' },
        { key: 'path', label: '路径', placeholder: '/Game/Generated/Blueprints' },
        { key: 'parent_class', label: '父类', placeholder: 'Actor' },
      ],
      lists: [
        {
          key: 'components',
          label: '组件',
          cols: [
            { key: 'name', placeholder: '组件名，如 Mesh' },
            { key: 'class', placeholder: '类，如 StaticMeshComponent' },
          ],
        },
        {
          key: 'variables',
          label: '变量',
          cols: [
            { key: 'name', placeholder: '变量名，如 Health' },
            { key: 'type', placeholder: '类型，如 bool / float' },
          ],
        },
      ],
      checkbox: { key: 'save', label: '完成后保存资产' },
    },
    widget_setup_v1: {
      fields: [
        { key: 'name', label: '名称 *', placeholder: 'WBP_HUD' },
        { key: 'path', label: '路径', placeholder: '/Game/Generated/UI' },
      ],
      lists: [
        {
          key: 'nodes',
          label: '控件节点',
          cols: [
            { key: 'class', placeholder: '类，如 TextBlock' },
            { key: 'name', placeholder: '节点名，如 Title' },
            { key: 'parent', placeholder: '父节点名（可选）' },
          ],
        },
      ],
      checkbox: { key: 'save', label: '完成后保存资产' },
    },
    gameplay_setup_v1: {
      fields: [
        { key: 'tag_path', label: '根路径', placeholder: '/Game/Generated' },
      ],
      lists: [
        {
          key: 'tags',
          label: 'GameplayTag',
          cols: [{ key: 'name', placeholder: 'Tag，如 Ability.Fire' }],
        },
        {
          key: 'datatables',
          label: 'DataTable',
          cols: [
            { key: 'name', placeholder: '名称，如 DT_Enemies' },
            { key: 'path', placeholder: '路径（可选）' },
            { key: 'row_struct', placeholder: '行结构（可选）' },
          ],
        },
        {
          key: 'input_actions',
          label: 'InputAction',
          cols: [
            { key: 'name', placeholder: '名称，如 IA_Jump' },
            { key: 'path', placeholder: '路径（可选）' },
            { key: 'value_type', placeholder: '值类型，如 Boolean' },
          ],
        },
        {
          key: 'input_mappings',
          label: 'InputMapping',
          cols: [
            { key: 'name', placeholder: '名称，如 IMC_Default' },
            { key: 'path', placeholder: '路径（可选）' },
            { key: 'bindings', placeholder: '绑定：动作=按键; 如 IA_Jump=Space Bar' },
          ],
        },
      ],
      note: '四类至少填写一项；Mapping 绑定中动作名需与上方 InputAction 一致。',
    },
  };

  function makeInput(placeholder) {
    const input = document.createElement('input');
    input.type = 'text';
    input.className = 'model-select';
    input.placeholder = placeholder || '';
    input.spellcheck = false;
    return input;
  }

  function addListRow(rowsBox, cols) {
    const row = document.createElement('div');
    row.className = 'task-item';
    cols.forEach((col) => {
      const input = makeInput(col.placeholder);
      input.dataset.colKey = col.key;
      row.appendChild(input);
    });
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'btn ghost btn-sm';
    remove.textContent = '删除';
    remove.addEventListener('click', () => row.remove());
    row.appendChild(remove);
    rowsBox.appendChild(row);
  }

  function renderForm(template) {
    const host = document.getElementById('task-form-fields');
    if (!host) return;
    host.innerHTML = '';
    const schema = FORM_SCHEMAS[template];
    if (!schema) return;

    (schema.fields || []).forEach((field) => {
      const label = document.createElement('label');
      label.className = 'field-label';
      label.textContent = field.label;
      host.appendChild(label);
      const input = makeInput(field.placeholder);
      input.dataset.fieldKey = field.key;
      host.appendChild(input);
    });

    (schema.lists || []).forEach((list) => {
      const head = document.createElement('div');
      head.className = 'section-head';
      const badge = document.createElement('span');
      badge.className = 'badge';
      badge.textContent = list.label;
      head.appendChild(badge);
      const rowsBox = document.createElement('div');
      rowsBox.dataset.listKey = list.key;
      const add = document.createElement('button');
      add.type = 'button';
      add.className = 'btn secondary btn-sm';
      add.textContent = '添加';
      add.addEventListener('click', () => addListRow(rowsBox, list.cols));
      head.appendChild(add);
      host.appendChild(head);
      host.appendChild(rowsBox);
    });

    if (schema.checkbox) {
      const label = document.createElement('label');
      label.className = 'field-label';
      const box = document.createElement('input');
      box.type = 'checkbox';
      box.checked = true;
      box.dataset.checkKey = schema.checkbox.key;
      label.appendChild(box);
      label.appendChild(document.createTextNode(' ' + schema.checkbox.label));
      host.appendChild(label);
    }

    if (schema.note) {
      const hint = document.createElement('p');
      hint.className = 'hint';
      hint.textContent = schema.note;
      host.appendChild(hint);
    }
  }

  function parseBindings(text) {
    const bindings = [];
    String(text || '')
      .split(/[;\n]/)
      .map((part) => part.trim())
      .filter(Boolean)
      .forEach((part) => {
        const eq = part.indexOf('=');
        if (eq <= 0) return;
        bindings.push({ action: part.slice(0, eq).trim(), key: part.slice(eq + 1).trim() });
      });
    return bindings;
  }

  function collectParameters(template) {
    const host = document.getElementById('task-form-fields');
    const params = {};
    if (!host) return params;
    const schema = FORM_SCHEMAS[template] || {};

    host.querySelectorAll('[data-field-key]').forEach((input) => {
      const value = input.value.trim();
      if (value) params[input.dataset.fieldKey] = value;
    });

    host.querySelectorAll('[data-check-key]').forEach((box) => {
      params[box.dataset.checkKey] = box.checked;
    });

    (schema.lists || []).forEach((list) => {
      const rowsBox = host.querySelector('[data-list-key="' + list.key + '"]');
      if (!rowsBox) return;
      const items = [];
      rowsBox.querySelectorAll('.task-item').forEach((row) => {
        const item = {};
        row.querySelectorAll('[data-col-key]').forEach((input) => {
          const value = input.value.trim();
          if (value) item[input.dataset.colKey] = value;
        });
        if (item.bindings) {
          item.bindings = parseBindings(item.bindings);
        }
        if (Object.keys(item).length) items.push(item);
      });
      if (items.length) params[list.key] = items;
    });
    return params;
  }

  function unwrap(body) {
    if (!body) return {};
    return body.data !== undefined ? body.data : body;
  }

  async function request(path, options) {
    const response = await window.aiueFetch(path, options);
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      const message = (body && (body.message || body.detail)) || response.status;
      throw new Error(String(message));
    }
    return unwrap(body);
  }

  function statusChip(status) {
    const el = document.createElement('span');
    el.className = 'task-status task-status-' + String(status || 'UNKNOWN').toLowerCase();
    el.textContent = STATUS_LABELS[status] || status || '未知';
    return el;
  }

  function backendLabel(progress) {
    if (!progress) return '';
    const detail = progress.backend_progress || {};
    if (progress.backend === 'comfyui') {
      if (detail.state === 'queued') {
        return detail.queue_position != null
          ? 'ComfyUI · 队列第 ' + (detail.queue_position + 1) + ' 位'
          : 'ComfyUI · 排队中';
      }
      if (detail.state === 'running') return 'ComfyUI · 执行中';
      if (detail.state === 'completed') return 'ComfyUI · 已完成';
      if (detail.state === 'failed') return 'ComfyUI · 失败';
      return 'ComfyUI · 查询中';
    }
    if (progress.backend === 'blender') {
      const stage = STAGE_LABELS[detail.stage] || detail.stage || '';
      const percent =
        typeof detail.percent === 'number' ? detail.percent.toFixed(0) + '%' : '';
      return ['Blender', stage, percent].filter(Boolean).join(' · ');
    }
    if (progress.current_step) return progress.current_step.step_type;
    return '';
  }

  function progressSummary(progress) {
    if (!progress) return '';
    const parts = [];
    if (progress.indeterminate) parts.push('执行中');
    else if (typeof progress.percent === 'number') parts.push(progress.percent.toFixed(1) + '%');
    if (progress.elapsed_seconds != null) parts.push(progress.elapsed_seconds.toFixed(1) + 's');
    const backend = backendLabel(progress);
    if (backend) parts.push(backend);
    return parts.join(' · ');
  }

  function applyProgress(node, progress) {
    if (!node) return;
    const fill = node.querySelector('.task-progress-track > i');
    const label = node.querySelector('.task-progress-label');
    const percent =
      typeof progress?.percent === 'number' ? Math.max(0, Math.min(100, progress.percent)) : 0;
    node.classList.toggle('is-indeterminate', Boolean(progress?.indeterminate));
    node.classList.toggle('is-done', progress?.status === 'SUCCEEDED');
    node.classList.toggle(
      'is-failed',
      ['FAILED', 'CANCELLED', 'NEEDS_RECONCILIATION'].includes(progress?.status)
    );
    if (fill) fill.style.width = (progress?.indeterminate ? 35 : percent) + '%';
    if (label) {
      label.textContent = progress ? progressSummary(progress) : '';
      label.title = label.textContent;
    }
  }

  function buildProgressBar(progress) {
    const wrapper = document.createElement('div');
    wrapper.className = 'task-progress';
    const track = document.createElement('div');
    track.className = 'task-progress-track';
    track.appendChild(document.createElement('i'));
    const label = document.createElement('div');
    label.className = 'task-progress-label';
    wrapper.appendChild(track);
    wrapper.appendChild(label);
    applyProgress(wrapper, progress);
    return wrapper;
  }

  function renderDetailProgress(progress) {
    const box = document.getElementById('task-progress-detail');
    if (!box) return;
    if (!progress) {
      box.hidden = true;
      box.innerHTML = '';
      return;
    }
    box.hidden = false;
    box.innerHTML = '';
    const head = document.createElement('div');
    head.className = 'task-progress-head';
    head.textContent = '执行进度';
    box.appendChild(head);
    box.appendChild(buildProgressBar(progress));
  }

  async function refreshVisibleProgress() {
    const panel = document.getElementById('right-panel-tasks');
    if (!panel || panel.hidden) return;
    const items = Array.from(document.querySelectorAll('#task-list .task-item')).slice(0, 12);
    if (!items.length) return;
    let statusChanged = false;

    await Promise.all(
      items.map(async (item) => {
        const taskId = item.dataset.taskId;
        if (!taskId) return;
        try {
          const progress = await request('/api/v1/tasks/' + taskId + '/progress');
          progressCache.set(taskId, progress);
          applyProgress(item.querySelector('.task-progress'), progress);
          if (statusCache.get(taskId) && statusCache.get(taskId) !== progress.status) {
            statusChanged = true;
          }
          statusCache.set(taskId, progress.status);
        } catch (_) {
          /* 单条进度失败不影响其他任务 */
        }
      })
    );

    if (selectedId) {
      renderDetailProgress(progressCache.get(selectedId) || null);
    }
    if (statusChanged) await loadTasks();
  }

  function actionButton(label, title, handler) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn secondary btn-sm';
    button.textContent = label;
    button.title = title;
    button.addEventListener('click', async (event) => {
      event.stopPropagation();
      button.disabled = true;
      try {
        await handler();
        await loadTasks();
      } catch (err) {
        window.alert('操作失败：' + err.message);
      } finally {
        button.disabled = false;
      }
    });
    return button;
  }

  function renderItem(task) {
    const item = document.createElement('div');
    item.className = 'task-item';
    item.dataset.taskId = task.task_id;

    const head = document.createElement('div');
    head.className = 'task-item-head';
    const title = document.createElement('span');
    title.className = 'task-item-title';
    title.textContent = task.request_text || task.task_id;
    head.appendChild(title);
    head.appendChild(statusChip(task.status));

    const meta = document.createElement('div');
    meta.className = 'task-item-meta';
    const parts = [task.task_id];
    if (task.workflow_id) parts.push(task.workflow_id);
    if (task.error_code) parts.push(task.error_code);
    meta.textContent = parts.join(' · ');

    const actions = document.createElement('div');
    actions.className = 'task-item-actions';
    actions.appendChild(
      actionButton('详情', '查看任务计划与步骤', async () => showDetail(task.task_id))
    );
    if (task.status === 'NEEDS_REVIEW') {
      actions.appendChild(
        actionButton('审批', '通过该执行计划', async () => {
          await request('/api/v1/tasks/' + task.task_id + '/approve-plan', { method: 'POST' });
        })
      );
    }
    if (task.status === 'QUEUED' || task.status === 'RUNNING') {
      actions.appendChild(
        actionButton('取消', '取消任务', async () => {
          await request('/api/v1/tasks/' + task.task_id + '/cancel', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({}),
          });
        })
      );
    }
    if (task.status === 'FAILED' || task.status === 'CANCELLED') {
      actions.appendChild(
        actionButton('重试', '重新排入队列', async () => {
          await request('/api/v1/tasks/' + task.task_id + '/retry', { method: 'POST' });
        })
      );
    }

    item.appendChild(head);
    item.appendChild(meta);
    const progress = buildProgressBar(progressCache.get(task.task_id) || null);
    progress.dataset.taskId = task.task_id;
    item.appendChild(progress);
    item.appendChild(actions);
    item.addEventListener('click', () => showDetail(task.task_id));
    return item;
  }

  async function showDetail(taskId) {
    selectedId = taskId;
    const detail = document.getElementById('task-detail');
    if (!detail) return;
    document.querySelectorAll('.task-item').forEach((el) => {
      el.classList.toggle('active', el.dataset.taskId === taskId);
    });
    detail.textContent = '加载中…';
    const reportBox = document.getElementById('task-report');
    if (reportBox) reportBox.hidden = true;
    try {
      const [task, progress] = await Promise.all([
        request('/api/v1/tasks/' + taskId),
        request('/api/v1/tasks/' + taskId + '/progress').catch(() => null),
      ]);
      progressCache.set(taskId, progress);
      if (progress) statusCache.set(taskId, progress.status);
      renderDetailProgress(progress);
      const item = document.querySelector('.task-item[data-task-id="' + taskId + '"]');
      if (item) applyProgress(item.querySelector('.task-progress'), progress);
      const lines = [
        '任务: ' + task.task_id + '  [' + (STATUS_LABELS[task.status] || task.status) + ']',
        '目标: ' + (task.request_text || '-'),
      ];
      if (task.workflow_id) lines.push('工作流: ' + task.workflow_id);
      if (task.error_code) lines.push('错误: ' + task.error_code + ' — ' + (task.error_message || ''));
      lines.push('', '计划步骤:');
      (task.plan || []).forEach((step, index) => {
        lines.push(
          '  ' + (index + 1) + '. [' + step.status + '] ' + step.step_type +
            ' (attempt ' + step.attempt_count + '/' + step.max_attempts + ')'
        );
      });
      detail.textContent = lines.join('\n');
      renderStepActions(task);
      await loadTaskEvents(taskId);
    } catch (err) {
      detail.textContent = '加载失败：' + err.message;
      renderDetailProgress(null);
      renderStepActions(null);
      renderEvents(null);
    }
  }

  function renderStepActions(task) {
    const box = document.getElementById('task-step-actions');
    if (!box) return;
    box.innerHTML = '';
    if (!task || !Array.isArray(task.steps)) return;
    task.steps.forEach((step, index) => {
      if (step.status !== 'FAILED' && step.status !== 'UNKNOWN_OUTCOME') return;
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'btn secondary btn-sm';
      btn.textContent = '重试步骤 ' + (index + 1) + '（' + step.step_type + '）';
      btn.addEventListener('click', async () => {
        btn.disabled = true;
        try {
          await request(
            '/api/v1/tasks/' + task.task_id + '/steps/' + step.step_id + '/retry',
            { method: 'POST' }
          );
          await showDetail(task.task_id);
          await loadTasks();
        } catch (err) {
          window.alert('步骤重试失败：' + err.message);
          btn.disabled = false;
        }
      });
      box.appendChild(btn);
    });
  }

  function renderEvents(items) {
    const el = document.getElementById('task-events');
    if (!el) return;
    if (!items || !items.length) {
      el.hidden = true;
      el.textContent = '';
      return;
    }
    const lines = ['事件流:'];
    items.forEach((ev) => {
      const time = ev.created_at ? String(ev.created_at).replace('T', ' ').slice(0, 19) : '';
      lines.push('  #' + ev.id + ' [' + ev.event_type + '] ' + time + ' ' + (ev.message || ''));
    });
    el.textContent = lines.join('\n');
    el.hidden = false;
  }

  /* ── 任务报告（PHASE 13C） ── */
  function stepDuration(step) {
    if (!step.started_at || !step.finished_at) return '-';
    const ms = new Date(step.finished_at) - new Date(step.started_at);
    if (!Number.isFinite(ms) || ms < 0) return '-';
    return (ms / 1000).toFixed(2) + 's';
  }

  function renderReport(box, report) {
    box.innerHTML = '';
    const lines = [
      '状态: ' + (STATUS_LABELS[report.status] || report.status),
      '步骤: ' + (report.steps_succeeded || 0) + '/' + (report.steps_total || 0) +
        ' 成功，' + (report.steps_failed || 0) + ' 失败',
    ];
    if (report.duration_seconds != null) lines.push('总耗时: ' + report.duration_seconds + 's');
    lines.push('事件数: ' + (report.events_count || 0));
    lines.push('', '步骤耗时:');
    (report.steps || []).forEach((step, index) => {
      lines.push(
        '  ' + (index + 1) + '. [' + step.status + '] ' + step.step_type +
          ' 耗时 ' + stepDuration(step)
      );
    });
    const assets = Array.isArray(report.assets) ? report.assets : [];
    lines.push('', '产物资产: ' + assets.length + ' 项');
    const text = document.createElement('span');
    text.textContent = lines.join('\n');
    box.appendChild(text);

    assets.forEach((asset) => {
      const row = document.createElement('div');
      row.className = 'task-item';
      const title = document.createElement('div');
      title.className = 'task-item-title';
      title.textContent =
        (asset.logical_name || asset.asset_id) + '（' + (asset.asset_type || '-') + '）';
      row.appendChild(title);
      const meta = document.createElement('div');
      meta.className = 'task-item-meta';
      meta.textContent = asset.ue_object_path || asset.asset_id || '';
      row.appendChild(meta);
      if (String(asset.asset_type || '').toUpperCase() === 'TEXTURE' && asset.asset_id) {
        const img = document.createElement('img');
        img.src = '/api/v1/assets/' + encodeURIComponent(asset.asset_id) + '/preview';
        img.alt = asset.logical_name || '资产预览';
        img.style.maxWidth = '100%';
        img.onerror = () => img.remove();
        row.appendChild(img);
      }
      box.appendChild(row);
    });
  }

  async function loadReport() {
    const box = document.getElementById('task-report');
    if (!box) return;
    if (!selectedId) {
      window.alert('请先选择一个任务');
      return;
    }
    box.hidden = false;
    box.textContent = '加载中…';
    try {
      const report = await request('/api/v1/tasks/' + selectedId + '/report');
      renderReport(box, report);
    } catch (err) {
      box.textContent = '报告加载失败：' + err.message;
    }
  }

  async function loadTaskEvents(taskId) {
    try {
      const body = await request('/api/v1/tasks/' + taskId + '/events?limit=50');
      renderEvents(body.items || []);
    } catch (err) {
      renderEvents(null);
    }
  }

  async function loadTasks() {
    const list = document.getElementById('task-list');
    if (!list) return;
    list.innerHTML = '<div class="empty-hint">加载中…</div>';
    try {
      const body = await request('/api/v1/tasks?limit=20');
      const items = body.items || [];
      list.innerHTML = '';
      if (!items.length) {
        list.innerHTML = '<div class="empty-hint">暂无任务</div>';
        return;
      }
      statusCache.clear();
      const visibleIds = new Set(items.map((task) => task.task_id));
      Array.from(progressCache.keys()).forEach((id) => {
        if (!visibleIds.has(id)) progressCache.delete(id);
      });
      items.forEach((task) => {
        statusCache.set(task.task_id, task.status);
        list.appendChild(renderItem(task));
      });
      if (selectedId) await showDetail(selectedId);
      refreshVisibleProgress();
    } catch (err) {
      list.innerHTML = '<div class="empty-hint">加载失败：' + err.message + '</div>';
    }
  }

  async function submitTask() {
    const select = document.getElementById('task-template-select');
    const paramsEl = document.getElementById('task-params');
    const button = document.getElementById('btn-task-submit');
    if (!select || !paramsEl || !button) return;
    let parameters = {};
    const raw = paramsEl ? paramsEl.value.trim() : '';
    if (raw) {
      try {
        parameters = JSON.parse(raw);
      } catch (err) {
        window.alert('参数 JSON 解析失败：' + err.message);
        return;
      }
      if (typeof parameters !== 'object' || parameters === null || Array.isArray(parameters)) {
        window.alert('参数必须是 JSON 对象');
        return;
      }
    }
    const template = select.value;
    parameters = Object.assign(parameters, collectParameters(template));
    const label = select.options[select.selectedIndex].textContent;
    button.disabled = true;
    try {
      await request('/api/v1/tasks', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          request_text: '[' + label + '] ' + (parameters.name || template),
          plan_template: template,
          parameters: parameters,
        }),
      });
      await loadTasks();
    } catch (err) {
      window.alert('提交失败：' + err.message);
    } finally {
      button.disabled = false;
    }
  }

  function init() {
    const refresh = document.getElementById('btn-task-refresh');
    if (refresh) refresh.addEventListener('click', loadTasks);
    const select = document.getElementById('task-template-select');
    if (select) {
      select.addEventListener('change', () => renderForm(select.value));
      renderForm(select.value);
    }
    const submit = document.getElementById('btn-task-submit');
    if (submit) submit.addEventListener('click', submitTask);
    const reportBtn = document.getElementById('btn-task-report');
    if (reportBtn) reportBtn.addEventListener('click', loadReport);
    const tab = document.querySelector('.tab-bar-main [data-tab="tasks"]');
    if (tab) tab.addEventListener('click', loadTasks);
    loadTasks();
    if (!progressTimer) {
      progressTimer = window.setInterval(refreshVisibleProgress, 4000);
    }
  }

  window.TasksUI = { init, reload: loadTasks, select: showDetail };
})();
