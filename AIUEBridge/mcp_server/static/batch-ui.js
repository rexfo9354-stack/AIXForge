/* PHASE 08 — 批量面板：选择工作流提交受限批量，跟踪批次进度。 */
(function () {
  const STATUS_LABELS = {
    CREATED: '已创建',
    QUEUED: '排队中',
    RUNNING: '执行中',
    SUCCEEDED: '成功',
    PARTIAL_FAILED: '部分失败',
    NEEDS_REVIEW: '待审批',
  };
  const STATUS_CLASS = {
    SUCCEEDED: 'task-status-succeeded',
    PARTIAL_FAILED: 'task-status-failed',
    RUNNING: 'task-status-running',
    NEEDS_REVIEW: 'task-status-needs_review',
  };

  let selectedId = null;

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
    el.className = ('task-status ' + (STATUS_CLASS[status] || '')).trim();
    el.textContent = STATUS_LABELS[status] || status || '未知';
    return el;
  }

  /* ---------------- 工作流选项 ---------------- */

  function syncCountLimit() {
    const select = document.getElementById('batch-workflow-select');
    const count = document.getElementById('batch-count');
    if (!select || !count) return;
    const option = select.selectedOptions && select.selectedOptions[0];
    if (option && option.dataset.maxBatch) {
      count.max = option.dataset.maxBatch;
      count.title = '该工作流批量上限：' + option.dataset.maxBatch;
    } else {
      count.removeAttribute('max');
      count.removeAttribute('title');
    }
  }

  async function loadWorkflowOptions() {
    const select = document.getElementById('batch-workflow-select');
    if (!select) return;
    try {
      const body = await request('/api/v1/workflows');
      const items = (body.items || []).filter((item) => item && item.workflow_id);
      select.innerHTML = '';
      if (!items.length) {
        const option = document.createElement('option');
        option.value = '';
        option.textContent = '（暂无已注册工作流）';
        select.appendChild(option);
        return;
      }
      items.forEach((item) => {
        const option = document.createElement('option');
        option.value = item.workflow_id;
        const limit = item.max_batch != null ? '（上限 ' + item.max_batch + '）' : '';
        option.textContent = (item.name || item.workflow_id) + ' · ' + item.workflow_id + limit;
        if (item.max_batch != null) option.dataset.maxBatch = String(item.max_batch);
        select.appendChild(option);
      });
      syncCountLimit();
    } catch (err) {
      select.innerHTML = '';
      const option = document.createElement('option');
      option.value = '';
      option.textContent = '（工作流加载失败）';
      select.appendChild(option);
    }
  }

  /* ---------------- 提交 ---------------- */

  async function submitBatch(button) {
    const select = document.getElementById('batch-workflow-select');
    const paramsEl = document.getElementById('batch-params');
    const countEl = document.getElementById('batch-count');
    const workflowId = select ? select.value : '';
    if (!workflowId) {
      window.alert('请先选择工作流');
      return;
    }
    let parameters = {};
    const raw = paramsEl ? paramsEl.value.trim() : '';
    if (raw) {
      try {
        parameters = JSON.parse(raw);
      } catch (err) {
        window.alert('参数不是合法 JSON：' + err.message);
        return;
      }
      if (!parameters || typeof parameters !== 'object' || Array.isArray(parameters)) {
        window.alert('参数必须是 JSON 对象');
        return;
      }
    }
    const count = parseInt(countEl ? countEl.value : '', 10);
    if (!Number.isInteger(count) || count < 1) {
      window.alert('数量必须是 ≥ 1 的整数');
      return;
    }
    button.disabled = true;
    try {
      const batch = await request('/api/v1/batches', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ workflow_id: workflowId, parameters: parameters, count: count }),
      });
      window.alert('批次已创建：' + (batch.batch_id || ''));
      await loadBatches();
      if (batch.batch_id) await showDetail(batch.batch_id);
    } catch (err) {
      window.alert('批量提交失败：' + err.message);
    } finally {
      button.disabled = false;
    }
  }

  /* ---------------- 批次列表与详情 ---------------- */

  function renderItem(batch) {
    const item = document.createElement('div');
    item.className = 'task-item';
    item.dataset.batchId = batch.batch_id;

    const head = document.createElement('div');
    head.className = 'task-item-head';
    const title = document.createElement('span');
    title.className = 'task-item-title';
    title.textContent = batch.batch_id;
    head.appendChild(title);
    head.appendChild(statusChip(batch.status));

    const meta = document.createElement('div');
    meta.className = 'task-item-meta';
    const progress = batch.progress || {};
    const parts = [batch.workflow_id || '-'];
    parts.push('进度 ' + (progress.succeeded || 0) + '/' + (progress.total || 0));
    if (progress.failed) parts.push('失败 ' + progress.failed);
    meta.textContent = parts.join(' · ');

    item.appendChild(head);
    item.appendChild(meta);
    item.addEventListener('click', () => showDetail(batch.batch_id));
    return item;
  }

  async function showDetail(batchId) {
    selectedId = batchId;
    const detail = document.getElementById('batch-detail');
    if (!detail) return;
    document.querySelectorAll('#batch-list .task-item').forEach((el) => {
      el.classList.toggle('active', el.dataset.batchId === batchId);
    });
    detail.textContent = '加载中…';
    try {
      const batch = await request('/api/v1/batches/' + encodeURIComponent(batchId));
      const progress = batch.progress || {};
      const lines = [
        '批次: ' + batch.batch_id + '  [' + (STATUS_LABELS[batch.status] || batch.status) + ']',
        '工作流: ' + (batch.workflow_id || '-'),
        '进度: 成功 ' + (progress.succeeded || 0) + ' / 共 ' + (progress.total || 0) +
          '，失败 ' + (progress.failed || 0),
        '创建: ' + (batch.created_at || '-'),
        '',
        '基础参数: ' + JSON.stringify(batch.base_parameters || {}),
        '',
        '任务条目:',
      ];
      (batch.items || []).forEach((entry) => {
        let line =
          '  #' + (entry.item_index + 1) +
          ' [' + (STATUS_LABELS[entry.status] || entry.status) + '] ' + entry.task_id;
        if (entry.seed != null) line += ' (seed ' + entry.seed + ')';
        if (entry.error_code) line += ' — ' + entry.error_code + ': ' + (entry.error_message || '');
        lines.push(line);
      });
      detail.textContent = lines.join('\n');
    } catch (err) {
      detail.textContent = '加载失败：' + err.message;
    }
  }

  async function loadBatches() {
    const list = document.getElementById('batch-list');
    if (!list) return;
    list.innerHTML = '<div class="empty-hint">加载中…</div>';
    try {
      const body = await request('/api/v1/batches?limit=20');
      const items = body.items || [];
      list.innerHTML = '';
      if (!items.length) {
        list.innerHTML = '<div class="empty-hint">暂无批次，提交一个批量任务试试</div>';
        return;
      }
      items.forEach((batch) => list.appendChild(renderItem(batch)));
      if (selectedId) await showDetail(selectedId);
    } catch (err) {
      list.innerHTML = '<div class="empty-hint">加载失败：' + err.message + '</div>';
    }
  }

  /* ---------------- 初始化 ---------------- */

  function init() {
    const refresh = document.getElementById('btn-batch-refresh');
    if (refresh) refresh.addEventListener('click', loadBatches);
    const submit = document.getElementById('btn-batch-submit');
    if (submit) submit.addEventListener('click', () => submitBatch(submit));
    const select = document.getElementById('batch-workflow-select');
    if (select) select.addEventListener('change', syncCountLimit);
    const tab = document.querySelector('.tab-bar-main [data-tab="batch"]');
    if (tab) {
      tab.addEventListener('click', () => {
        loadWorkflowOptions();
        loadBatches();
      });
    }
    // 预载一次，失败不阻塞页面
    loadWorkflowOptions();
    loadBatches();
  }

  window.BatchUI = { init, reload: loadBatches };
})();
