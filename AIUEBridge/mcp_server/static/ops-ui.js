/* 运维面板：数据备份/恢复、日志查看、工作流浏览。 */
(function () {
  let workflowsLoaded = false;
  let opsLoaded = false;
  let selectedWorkflowId = null;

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

  function formatSize(bytes) {
    const n = Number(bytes) || 0;
    if (n < 1024) return n + ' B';
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' KB';
    return (n / 1024 / 1024).toFixed(1) + ' MB';
  }

  /* ---------------- 备份 ---------------- */

  function renderBackupItem(item) {
    const row = document.createElement('div');
    row.className = 'task-item';

    const head = document.createElement('div');
    head.className = 'task-item-head';
    const title = document.createElement('span');
    title.className = 'task-item-title';
    title.textContent = item.name;
    head.appendChild(title);

    const meta = document.createElement('div');
    meta.className = 'task-item-meta';
    meta.textContent = formatSize(item.size_bytes);

    const actions = document.createElement('div');
    actions.className = 'task-item-actions';
    const restoreBtn = document.createElement('button');
    restoreBtn.type = 'button';
    restoreBtn.className = 'btn secondary btn-sm';
    restoreBtn.textContent = '恢复';
    restoreBtn.title = '从该备份恢复（覆盖当前数据）';
    restoreBtn.addEventListener('click', async (event) => {
      event.stopPropagation();
      await restoreBackup(item.name);
    });
    actions.appendChild(restoreBtn);
    const deleteBtn = document.createElement('button');
    deleteBtn.type = 'button';
    deleteBtn.className = 'btn secondary btn-sm';
    deleteBtn.textContent = '删除';
    deleteBtn.title = '删除该备份文件（不可恢复）';
    deleteBtn.addEventListener('click', async (event) => {
      event.stopPropagation();
      await deleteBackup(item.name);
    });
    actions.appendChild(deleteBtn);

    row.appendChild(head);
    row.appendChild(meta);
    row.appendChild(actions);
    return row;
  }

  async function loadBackups() {
    const list = document.getElementById('backup-list');
    if (!list) return;
    list.innerHTML = '<div class="empty-hint">加载中…</div>';
    try {
      const body = await request('/api/v1/backups');
      const items = body.items || [];
      list.innerHTML = '';
      if (!items.length) {
        list.innerHTML = '<div class="empty-hint">暂无备份，点击「立即备份」创建</div>';
        return;
      }
      items.forEach((item) => list.appendChild(renderBackupItem(item)));
    } catch (err) {
      list.innerHTML = '<div class="empty-hint">加载失败：' + err.message + '</div>';
    }
  }

  async function createBackup(button) {
    button.disabled = true;
    try {
      const info = await request('/api/v1/backups', { method: 'POST' });
      window.alert('备份完成：' + (info.backup_path || ''));
      await loadBackups();
    } catch (err) {
      window.alert('备份失败：' + err.message);
    } finally {
      button.disabled = false;
    }
  }

  async function restoreBackup(name) {
    const first = window.confirm(
      '恢复将用备份覆盖当前数据库与资产目录：\n\n' + name + '\n\n确定继续？'
    );
    if (!first) return;
    const second = window.confirm(
      '二次确认：恢复前会自动对当前状态做一次安全备份，恢复完成后需要重启 Web 服务。\n\n确认执行恢复？'
    );
    if (!second) return;
    try {
      const info = await request(
        '/api/v1/backups/' + encodeURIComponent(name) + '/restore',
        { method: 'POST' }
      );
      let message = '恢复完成：' + (info.restored_from || name);
      if (info.safety_backup) message += '\n恢复前状态已备份到：' + info.safety_backup;
      if (info.restart_required) message += '\n\n请重启 Web 服务以使用恢复后的数据。';
      window.alert(message);
      await loadBackups();
    } catch (err) {
      window.alert('恢复失败：' + err.message);
    }
  }

  async function deleteBackup(name) {
    const ok = window.confirm(
      '删除备份文件：\n\n' + name + '\n\n删除后不可恢复，确定继续？'
    );
    if (!ok) return;
    try {
      await request('/api/v1/backups/' + encodeURIComponent(name), { method: 'DELETE' });
      await loadBackups();
    } catch (err) {
      window.alert('删除失败：' + err.message);
    }
  }

  /* ---------------- 日志 ---------------- */

  async function loadLogs() {
    const viewer = document.getElementById('log-viewer');
    if (!viewer) return;
    const fileSelect = document.getElementById('log-file-select');
    const file = fileSelect ? fileSelect.value : 'aiuebridge.log';
    viewer.textContent = '加载中…';
    try {
      const body = await request('/api/v1/logs/tail?lines=300&file=' + encodeURIComponent(file));
      const lines = body.lines || [];
      viewer.textContent = lines.length
        ? lines.join('\n')
        : '（' + file + ' 为空或尚未生成）';
      viewer.scrollTop = viewer.scrollHeight;
    } catch (err) {
      viewer.textContent = '日志加载失败：' + err.message;
    }
  }

  /* ---------------- 工作流 ---------------- */

  function renderWorkflowItem(item) {
    const row = document.createElement('div');
    row.className = 'task-item';
    row.dataset.workflowId = item.workflow_id || '';

    const head = document.createElement('div');
    head.className = 'task-item-head';
    const title = document.createElement('span');
    title.className = 'task-item-title';
    title.textContent = item.name || item.workflow_id || '(未命名)';
    head.appendChild(title);
    if (item.is_default) {
      const chip = document.createElement('span');
      chip.className = 'task-status task-status-succeeded';
      chip.textContent = '默认';
      head.appendChild(chip);
    }

    const meta = document.createElement('div');
    meta.className = 'task-item-meta';
    const parts = [item.workflow_id];
    if (item.version != null) parts.push('v' + item.version);
    if (item.resource_class) parts.push(item.resource_class);
    meta.textContent = parts.filter(Boolean).join(' · ');

    row.appendChild(head);
    row.appendChild(meta);
    row.addEventListener('click', () => showWorkflow(item.workflow_id));
    return row;
  }

  async function showWorkflow(workflowId) {
    if (!workflowId) return;
    selectedWorkflowId = workflowId;
    const detail = document.getElementById('workflow-detail');
    if (!detail) return;
    document.querySelectorAll('#workflow-list .task-item').forEach((el) => {
      el.classList.toggle('active', el.dataset.workflowId === workflowId);
    });
    detail.textContent = '加载中…';
    try {
      const info = await request('/api/v1/workflows/' + encodeURIComponent(workflowId));
      const lines = [
        '工作流: ' + (info.workflow_id || workflowId),
        '名称: ' + (info.name || '-'),
        '版本: ' + (info.version != null ? info.version : '-'),
      ];
      if (info.resource_class) lines.push('资源类: ' + info.resource_class);
      if (info.max_batch != null) lines.push('批量上限: ' + info.max_batch);
      const validation = info.validation || {};
      lines.push('校验: ' + (validation.valid ? '通过' : '未通过/未校验'));
      (validation.errors || []).forEach((err) => lines.push('  - ' + err));
      try {
        const schema = await request(
          '/api/v1/workflows/' + encodeURIComponent(workflowId) + '/schema'
        );
        lines.push('', '参数 Schema:', JSON.stringify(schema, null, 2));
      } catch (schemaErr) {
        lines.push('', '参数 Schema: （无）');
      }
      detail.textContent = lines.join('\n');
    } catch (err) {
      detail.textContent = '加载失败：' + err.message;
    }
  }

  async function loadWorkflows() {
    const list = document.getElementById('workflow-list');
    if (!list) return;
    list.innerHTML = '<div class="empty-hint">加载中…</div>';
    try {
      const body = await request('/api/v1/workflows');
      const items = body.items || [];
      list.innerHTML = '';
      if (!items.length) {
        list.innerHTML = '<div class="empty-hint">暂无已注册工作流</div>';
        return;
      }
      items.forEach((item) => list.appendChild(renderWorkflowItem(item)));
      if (selectedWorkflowId) await showWorkflow(selectedWorkflowId);
    } catch (err) {
      list.innerHTML = '<div class="empty-hint">加载失败：' + err.message + '</div>';
    }
  }

  /* ---------------- 初始化 ---------------- */

  function loadOps() {
    loadBackups();
    loadLogs();
  }

  function init() {
    const createBtn = document.getElementById('btn-backup-create');
    if (createBtn) {
      createBtn.addEventListener('click', () => createBackup(createBtn));
    }
    const logRefresh = document.getElementById('btn-log-refresh');
    if (logRefresh) logRefresh.addEventListener('click', loadLogs);
    const logFileSelect = document.getElementById('log-file-select');
    if (logFileSelect) logFileSelect.addEventListener('change', loadLogs);
    const workflowRefresh = document.getElementById('btn-workflow-refresh');
    if (workflowRefresh) workflowRefresh.addEventListener('click', loadWorkflows);

    const opsTab = document.querySelector('.tab-bar-main [data-tab="ops"]');
    if (opsTab) {
      opsTab.addEventListener('click', () => {
        loadOps();
        opsLoaded = true;
      });
    }
    const workflowsTab = document.querySelector('.tab-bar-main [data-tab="workflows"]');
    if (workflowsTab) {
      workflowsTab.addEventListener('click', () => {
        loadWorkflows();
        workflowsLoaded = true;
      });
    }

    // 初始预载一次，便于直接切 tab 前有数据；失败不阻塞页面
    if (!opsLoaded) loadBackups();
    if (!workflowsLoaded) loadWorkflows();
  }

  window.OpsUI = { init, reload: loadOps };
})();
