/* Ref2VA 完整提示词模板页面：加载静态 YAML 原文并做轻量语法高亮渲染。 */
(function () {
  'use strict';

  const YAML_URL = '/static/studio/drama_pages/ref2va_prompt_template.yaml';
  const FIELDS = [
    ['subject_definitions', '主体定义'],
    ['summary', '剧情摘要'],
    ['retention_analysis', '保留约束'],
    ['detailed_description', '分镜描述'],
    ['overall_soundscape', '场景声音'],
    ['non_diegetic_music', '非场景配乐'],
  ];
  let rawYaml = '';

  function notify(message) {
    if (typeof window.toast === 'function') window.toast(message);
    else window.alert(message);
  }

  function escapeHtml(text) {
    return String(text).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
  }

  /* 内容行中的引用标记、镜头编号与保留状态高亮（输入已转义） */
  const TAG_RE = /(&lt;\/?(?:Picture\s*\d+|Subject\s*\d+|d)&gt;)|(\[Shot\s*\d+\])|(fully_preserved)/g;
  function highlightTags(escaped) {
    return escaped.replace(TAG_RE, function (match, tag, shot, state) {
      if (tag) return '<span class="yaml-tag">' + tag + '</span>';
      if (shot) return '<span class="yaml-shot">' + shot + '</span>';
      if (state) return '<span class="yaml-state">' + state + '</span>';
      return match;
    });
  }

  const KEY_LINE_RE = /^([A-Za-z_][A-Za-z0-9_]*):\s*(\|)\s*$/;
  function renderYaml(text) {
    const lines = text.replace(/\r\n/g, '\n').split('\n');
    const out = lines.map(function (line) {
      const keyMatch = line.match(KEY_LINE_RE);
      if (keyMatch) {
        return '<span class="yaml-key">' + escapeHtml(keyMatch[1]) + '</span>: ' +
          '<span class="yaml-block">' + escapeHtml(keyMatch[2]) + '</span>';
      }
      if (!line.trim()) return '';
      return highlightTags(escapeHtml(line));
    });
    return '<pre class="yaml-code"><code>' + out.join('\n') + '</code></pre>';
  }

  function renderFields() {
    const host = document.getElementById('ref2va-fields');
    if (!host) return;
    host.innerHTML = FIELDS.map(function (item, i) {
      return '<span class="prompt-field-chip" title="' + escapeHtml(item[1]) + '">' +
        '<i>' + String(i + 1).padStart(2, '0') + '</i>' +
        '<b>' + escapeHtml(item[0]) + '</b>' +
        '<small>' + escapeHtml(item[1]) + '</small></span>';
    }).join('');
  }

  async function copyFullText() {
    if (!rawYaml) {
      notify('模板尚未加载完成');
      return;
    }
    try {
      await navigator.clipboard.writeText(rawYaml);
      notify('已复制 Ref2VA 提示词模板全文');
      return;
    } catch (e) {
      // 剪贴板 API 在 http 非安全上下文可能不可用，回退到临时 textarea。
    }
    const temp = document.createElement('textarea');
    temp.value = rawYaml;
    temp.style.cssText = 'position:fixed;left:-9999px;top:0';
    document.body.appendChild(temp);
    temp.select();
    let ok = false;
    try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
    temp.remove();
    notify(ok ? '已复制 Ref2VA 提示词模板全文' : '复制失败，请直接下载 YAML');
  }

  function bindToolbar() {
    const copyBtn = document.getElementById('ref2va-copy');
    if (copyBtn) copyBtn.addEventListener('click', copyFullText);
  }

  async function loadDocument() {
    const target = document.getElementById('ref2va-content');
    if (!target) return;
    try {
      const response = await fetch(YAML_URL, { cache: 'no-store' });
      if (!response.ok) throw new Error('HTTP ' + response.status);
      rawYaml = await response.text();
      if (!rawYaml.trim()) throw new Error('模板内容为空');

      target.innerHTML = renderYaml(rawYaml);
      const fieldCount = (rawYaml.match(/^[A-Za-z_][A-Za-z0-9_]*:\s*\|\s*$/gm) || []).length;
      const count = document.getElementById('ref2va-count');
      if (count) count.textContent = (fieldCount || FIELDS.length) + ' 个字段';
    } catch (err) {
      rawYaml = '';
      target.innerHTML = '<div class="prompt-doc-error">加载提示词模板失败：' +
        escapeHtml(err && err.message ? err.message : String(err)) + '</div>';
    }
  }

  function init() {
    renderFields();
    bindToolbar();
    loadDocument();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
