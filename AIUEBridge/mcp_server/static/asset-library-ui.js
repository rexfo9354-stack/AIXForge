/* PHASE 08 — 资产库面板：资产检索与人工审核（通过 / 驳回）。 */
(function () {
  const STATUS_LABELS = {
    PENDING_REVIEW: '待审核',
    APPROVED: '已通过',
    REJECTED: '已驳回',
  };
  const STATUS_CLASS = {
    APPROVED: 'task-status-succeeded',
    REJECTED: 'task-status-failed',
    PENDING_REVIEW: 'task-status-needs_review',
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

  function formatSize(bytes) {
    const n = Number(bytes) || 0;
    if (n < 1024) return n + ' B';
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' KB';
    return (n / 1024 / 1024).toFixed(1) + ' MB';
  }

  function statusChip(status) {
    const el = document.createElement('span');
    el.className = ('task-status ' + (STATUS_CLASS[status] || '')).trim();
    el.textContent = STATUS_LABELS[status] || status || '未知';
    return el;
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
        await loadAssets();
      } catch (err) {
        window.alert('操作失败：' + err.message);
      } finally {
        button.disabled = false;
      }
    });
    return button;
  }

  async function reviewAsset(assetId, decision) {
    let reason = null;
    if (decision === 'REJECTED') {
      reason = window.prompt('请输入驳回原因（可留空）：') || null;
    }
    await request('/api/v1/assets/' + encodeURIComponent(assetId) + '/review', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ decision: decision, reason: reason, reviewer: 'web-console' }),
    });
  }

  function renderItem(asset) {
    const item = document.createElement('div');
    item.className = 'task-item';
    item.dataset.assetId = asset.asset_id;

    const head = document.createElement('div');
    head.className = 'task-item-head';
    const title = document.createElement('span');
    title.className = 'task-item-title';
    title.textContent = asset.logical_name || asset.asset_id;
    head.appendChild(title);
    head.appendChild(statusChip(asset.review_status));

    const meta = document.createElement('div');
    meta.className = 'task-item-meta';
    const parts = [asset.asset_id];
    if (asset.asset_type) parts.push(asset.asset_type);
    if (asset.source) parts.push(asset.source);
    meta.textContent = parts.filter(Boolean).join(' · ');

    const actions = document.createElement('div');
    actions.className = 'task-item-actions';
    actions.appendChild(
      actionButton('详情', '查看资产详情与版本', async () => showDetail(asset.asset_id))
    );
    if (asset.review_status === 'PENDING_REVIEW') {
      actions.appendChild(
        actionButton('通过', '审核通过该资产', async () => {
          await reviewAsset(asset.asset_id, 'APPROVED');
        })
      );
      actions.appendChild(
        actionButton('驳回', '驳回该资产', async () => {
          await reviewAsset(asset.asset_id, 'REJECTED');
        })
      );
    }
    if (asset.review_status === 'APPROVED') {
      const imported = Boolean(asset.ue_object_path);
      actions.appendChild(
        actionButton(imported ? '重新导入 UE' : '导入 UE', imported
          ? '已导入：' + asset.ue_object_path + '（点击重新导入）'
          : '将该资产导入 Unreal Engine', async () => {
          const target = window.prompt('UE 目标路径（留空使用默认 /Game/Generated/Textures）：') || null;
          await request('/api/v1/assets/' + encodeURIComponent(asset.asset_id) + '/ue-import', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ target: target }),
          });
        })
      );
    }

    item.appendChild(head);
    item.appendChild(meta);
    item.appendChild(actions);
    item.addEventListener('click', () => showDetail(asset.asset_id));
    return item;
  }

  async function showDetail(assetId) {
    selectedId = assetId;
    const detail = document.getElementById('asset-detail');
    if (!detail) return;
    document.querySelectorAll('#asset-list .task-item').forEach((el) => {
      el.classList.toggle('active', el.dataset.assetId === assetId);
    });
    detail.textContent = '加载中…';
    try {
      const asset = await request('/api/v1/assets/' + encodeURIComponent(assetId));
      const lines = [
        '资产: ' + (asset.logical_name || '-') +
          '  [' + (STATUS_LABELS[asset.review_status] || asset.review_status) + ']',
        'ID: ' + asset.asset_id,
        '类型: ' + (asset.asset_type || '-') + ' · 来源: ' + (asset.source || '-'),
        '生命周期: ' + (asset.lifecycle_stage || '-'),
      ];
      if (asset.task_id) lines.push('关联任务: ' + asset.task_id);
      if (asset.ue_object_path) lines.push('UE 路径: ' + asset.ue_object_path);
      if (asset.tags && asset.tags.length) lines.push('标签: ' + asset.tags.join(', '));
      lines.push('创建: ' + (asset.created_at || '-'));
      lines.push('更新: ' + (asset.updated_at || '-'));
      lines.push('', '版本:');
      (asset.versions || []).forEach((v) => {
        let line = '  v' + v.version + ' · ' + (v.format || '?') + ' · ' + formatSize(v.size_bytes);
        if (v.width && v.height) line += ' · ' + v.width + 'x' + v.height;
        if (v.sha256) line += ' · sha256 ' + String(v.sha256).slice(0, 12);
        lines.push(line);
      });
      detail.textContent = lines.join('\n');
      renderPreview(asset);
    } catch (err) {
      detail.textContent = '加载失败：' + err.message;
      renderPreview(null);
    }
  }

  function renderPreview(asset) {
    const box = document.getElementById('asset-preview');
    if (!box) return;
    box.innerHTML = '';
    box.hidden = true;
    if (!asset || String(asset.asset_type || '').toUpperCase() !== 'TEXTURE') return;
    const img = document.createElement('img');
    img.src = '/api/v1/assets/' + encodeURIComponent(asset.asset_id) + '/preview';
    img.alt = asset.logical_name || '资产预览';
    img.style.maxWidth = '100%';
    img.onerror = () => {
      box.innerHTML = '';
      box.textContent = '预览不可用';
    };
    box.appendChild(img);
    box.hidden = false;
  }

  async function loadAssets() {
    const list = document.getElementById('asset-list');
    if (!list) return;
    list.innerHTML = '<div class="empty-hint">加载中…</div>';
    const params = new URLSearchParams();
    const statusEl = document.getElementById('asset-filter-status');
    const queryEl = document.getElementById('asset-filter-query');
    if (statusEl && statusEl.value) params.set('review_status', statusEl.value);
    if (queryEl && queryEl.value.trim()) params.set('query', queryEl.value.trim());
    params.set('limit', '50');
    try {
      const body = await request('/api/v1/assets?' + params.toString());
      const items = body.items || [];
      list.innerHTML = '';
      if (!items.length) {
        list.innerHTML = '<div class="empty-hint">暂无符合条件的资产</div>';
        return;
      }
      items.forEach((asset) => list.appendChild(renderItem(asset)));
      if (selectedId) await showDetail(selectedId);
    } catch (err) {
      list.innerHTML = '<div class="empty-hint">加载失败：' + err.message + '</div>';
    }
  }

  function init() {
    const refresh = document.getElementById('btn-asset-refresh');
    if (refresh) refresh.addEventListener('click', loadAssets);
    const statusEl = document.getElementById('asset-filter-status');
    if (statusEl) statusEl.addEventListener('change', loadAssets);
    const queryEl = document.getElementById('asset-filter-query');
    if (queryEl) {
      queryEl.addEventListener('keydown', (event) => {
        if (event.key === 'Enter') {
          event.preventDefault();
          loadAssets();
        }
      });
    }
    const tab = document.querySelector('.tab-bar-main [data-tab="assets"]');
    if (tab) tab.addEventListener('click', loadAssets);
    loadAssets();
  }

  window.AssetLibraryUI = { init, reload: loadAssets };
})();
