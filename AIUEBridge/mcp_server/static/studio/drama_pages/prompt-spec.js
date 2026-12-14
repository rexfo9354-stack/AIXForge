/* 提示词规范页面：加载静态 Markdown 原文并用 MarkdownLite 渲染为文档。 */
(function () {
  'use strict';

  const MD_URL = '/static/studio/drama_pages/minimax_h3_prompt_spec.md';
  let rawMarkdown = '';

  function notify(message) {
    if (typeof window.toast === 'function') window.toast(message);
    else window.alert(message);
  }

  function renderFallback(text) {
    const escaped = window.MarkdownLite
      ? window.MarkdownLite.escapeHtml(text)
      : String(text).replace(/[&<>"]/g, function (c) {
          return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
        });
    return '<pre>' + escaped + '</pre>';
  }

  async function copyFullText() {
    if (!rawMarkdown) {
      notify('文档尚未加载完成');
      return;
    }
    try {
      await navigator.clipboard.writeText(rawMarkdown);
      notify('已复制提示词规范全文');
      return;
    } catch (e) {
      // 剪贴板 API 在 http 非安全上下文可能不可用，回退到临时 textarea。
    }
    const temp = document.createElement('textarea');
    temp.value = rawMarkdown;
    temp.style.cssText = 'position:fixed;left:-9999px;top:0';
    document.body.appendChild(temp);
    temp.select();
    let ok = false;
    try {
      ok = document.execCommand('copy');
    } catch (e) {
      ok = false;
    }
    temp.remove();
    notify(ok ? '已复制提示词规范全文' : '复制失败，请直接下载 Markdown');
  }

  function bindToolbar() {
    const copyBtn = document.getElementById('prompt-spec-copy');
    if (copyBtn) copyBtn.addEventListener('click', copyFullText);
  }

  async function loadDocument() {
    const target = document.getElementById('prompt-spec-content');
    if (!target) return;

    try {
      const response = await fetch(MD_URL, { cache: 'no-store' });
      if (!response.ok) throw new Error('HTTP ' + response.status);
      rawMarkdown = await response.text();
      if (!rawMarkdown.trim()) throw new Error('文档内容为空');

      if (window.MarkdownLite && typeof window.MarkdownLite.renderDocument === 'function') {
        target.innerHTML = window.MarkdownLite.renderDocument(rawMarkdown);
      } else {
        target.innerHTML = renderFallback(rawMarkdown);
      }

      const sectionCount = (rawMarkdown.match(/^##\s+/gm) || []).length;
      const count = document.getElementById('prompt-spec-count');
      if (count) count.textContent = sectionCount ? sectionCount + ' 个章节' : '完整原文';
    } catch (err) {
      rawMarkdown = '';
      target.textContent = '加载提示词规范失败：' + (err && err.message ? err.message : String(err));
      target.className = 'prompt-doc prompt-doc-error';
    }
  }

  function init() {
    bindToolbar();
    loadDocument();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
