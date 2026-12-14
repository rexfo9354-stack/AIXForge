/**
 * 轻量 Markdown 渲染（AI 回复专用，输出已转义的安全 HTML）
 */
const MarkdownLite = (() => {
  function escapeHtml(text) {
    return String(text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function inlineFormat(text) {
    let s = escapeHtml(text);
    s = s.replace(/`([^`\n]+)`/g, "<code>$1</code>");
    s = s.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
    s = s.replace(/__([^_\n]+)__/g, "<strong>$1</strong>");
    s = s.replace(/\*([^*\n]+)\*/g, "<em>$1</em>");
    s = s.replace(
      /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
      '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>'
    );
    return s;
  }

  function render(markdown) {
    if (!markdown) return "";
    const lines = String(markdown).replace(/\r\n/g, "\n").split("\n");
    const html = [];
    let i = 0;

    while (i < lines.length) {
      const line = lines[i];

      if (line.startsWith("```")) {
        const lang = line.slice(3).trim();
        i += 1;
        const codeLines = [];
        while (i < lines.length && !lines[i].startsWith("```")) {
          codeLines.push(lines[i]);
          i += 1;
        }
        const langClass = lang ? ` class="language-${escapeHtml(lang)}"` : "";
        html.push(
          `<pre><code${langClass}>${escapeHtml(codeLines.join("\n"))}</code></pre>`
        );
        i += 1;
        continue;
      }

      const heading = line.match(/^(#{1,6})\s+(.+)$/);
      if (heading) {
        const level = heading[1].length;
        html.push(`<h${level}>${inlineFormat(heading[2])}</h${level}>`);
        i += 1;
        continue;
      }

      if (/^[-*+]\s+/.test(line)) {
        const items = [];
        while (i < lines.length && /^[-*+]\s+/.test(lines[i])) {
          items.push(`<li>${inlineFormat(lines[i].replace(/^[-*+]\s+/, ""))}</li>`);
          i += 1;
        }
        html.push(`<ul>${items.join("")}</ul>`);
        continue;
      }

      if (/^\d+\.\s+/.test(line)) {
        const items = [];
        while (i < lines.length && /^\d+\.\s+/.test(lines[i])) {
          items.push(`<li>${inlineFormat(lines[i].replace(/^\d+\.\s+/, ""))}</li>`);
          i += 1;
        }
        html.push(`<ol>${items.join("")}</ol>`);
        continue;
      }

      if (line.startsWith("> ")) {
        const quote = [];
        while (i < lines.length && lines[i].startsWith("> ")) {
          quote.push(lines[i].slice(2));
          i += 1;
        }
        html.push(`<blockquote><p>${inlineFormat(quote.join(" "))}</p></blockquote>`);
        continue;
      }

      if (/^---+$/.test(line.trim()) || /^\*\*\*+$/.test(line.trim())) {
        html.push("<hr>");
        i += 1;
        continue;
      }

      if (!line.trim()) {
        i += 1;
        continue;
      }

      const para = [];
      while (
        i < lines.length &&
        lines[i].trim() &&
        !lines[i].startsWith("```") &&
        !/^(#{1,6})\s+/.test(lines[i]) &&
        !/^[-*+]\s+/.test(lines[i]) &&
        !/^\d+\.\s+/.test(lines[i]) &&
        !lines[i].startsWith("> ")
      ) {
        para.push(lines[i]);
        i += 1;
      }
      html.push(`<p>${inlineFormat(para.join(" "))}</p>`);
    }

    return html.join("\n");
  }

  function isTableSeparator(line) {
    const trimmed = String(line || "").trim();
    if (!trimmed.includes("|")) return false;
    const cells = splitTableRow(trimmed);
    return cells.length >= 2 && cells.every((cell) => /^:?-{3,}:?$/.test(cell));
  }

  function splitTableRow(line) {
    return String(line || "")
      .trim()
      .replace(/^\|/, "")
      .replace(/\|$/, "")
      .split("|")
      .map((cell) => cell.trim());
  }

  function tableAlignment(cell) {
    const value = String(cell || "").trim();
    const left = value.startsWith(":");
    const right = value.endsWith(":");
    if (left && right) return "center";
    if (right) return "right";
    if (left) return "left";
    return "";
  }

  function alignClass(align) {
    return align ? ` class="align-${align}"` : "";
  }

  /* 文档渲染：与 render() 共用安全转义，额外支持表格、任务清单和硬换行。 */
  function renderDocument(markdown) {
    if (!markdown) return "";
    const lines = String(markdown).replace(/\r\n/g, "\n").split("\n");
    const html = [];
    let i = 0;

    while (i < lines.length) {
      const line = lines[i];

      if (line.startsWith("```")) {
        const lang = line.slice(3).trim();
        i += 1;
        const codeLines = [];
        while (i < lines.length && !lines[i].startsWith("```")) {
          codeLines.push(lines[i]);
          i += 1;
        }
        const langClass = lang ? ` class="language-${escapeHtml(lang)}"` : "";
        html.push(`<pre><code${langClass}>${escapeHtml(codeLines.join("\n"))}</code></pre>`);
        i += 1;
        continue;
      }

      const heading = line.match(/^(#{1,6})\s+(.+)$/);
      if (heading) {
        const level = heading[1].length;
        html.push(`<h${level}>${inlineFormat(heading[2])}</h${level}>`);
        i += 1;
        continue;
      }

      if (/^[-*+]\s+\[[ xX]\]\s+/.test(line)) {
        const items = [];
        while (i < lines.length && /^[-*+]\s+\[[ xX]\]\s+/.test(lines[i])) {
          const checked = /^[-*+]\s+\[[xX]\]\s+/.test(lines[i]);
          const text = lines[i].replace(/^[-*+]\s+\[[ xX]\]\s+/, "");
          items.push(
            `<li><input type="checkbox" disabled${checked ? " checked" : ""}> ${inlineFormat(text)}</li>`
          );
          i += 1;
        }
        html.push(`<ul class="task-list">${items.join("")}</ul>`);
        continue;
      }

      if (/^[-*+]\s+/.test(line)) {
        const items = [];
        while (i < lines.length && /^[-*+]\s+/.test(lines[i])) {
          items.push(`<li>${inlineFormat(lines[i].replace(/^[-*+]\s+/, ""))}</li>`);
          i += 1;
        }
        html.push(`<ul>${items.join("")}</ul>`);
        continue;
      }

      if (/^\d+\.\s+/.test(line)) {
        const items = [];
        while (i < lines.length && /^\d+\.\s+/.test(lines[i])) {
          items.push(`<li>${inlineFormat(lines[i].replace(/^\d+\.\s+/, ""))}</li>`);
          i += 1;
        }
        html.push(`<ol>${items.join("")}</ol>`);
        continue;
      }

      if (line.startsWith("> ")) {
        const quote = [];
        while (i < lines.length && lines[i].startsWith("> ")) {
          quote.push(inlineFormat(lines[i].slice(2)));
          i += 1;
        }
        html.push(`<blockquote><p>${quote.join("<br>")}</p></blockquote>`);
        continue;
      }

      if (i + 1 < lines.length && line.includes("|") && isTableSeparator(lines[i + 1])) {
        const headers = splitTableRow(line);
        const aligns = splitTableRow(lines[i + 1]).map(tableAlignment);
        i += 2;
        const rows = [];
        while (i < lines.length && lines[i].trim() && lines[i].includes("|")) {
          rows.push(splitTableRow(lines[i]));
          i += 1;
        }
        const head = headers
          .map((cell, index) => `<th${alignClass(aligns[index])}>${inlineFormat(cell)}</th>`)
          .join("");
        const body = rows
          .map((cells) =>
            `<tr>${headers
              .map(
                (_, index) =>
                  `<td${alignClass(aligns[index])}>${inlineFormat(cells[index] || "")}</td>`
              )
              .join("")}</tr>`
          )
          .join("");
        html.push(`<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`);
        continue;
      }

      if (/^---+$/.test(line.trim()) || /^\*\*\*+$/.test(line.trim())) {
        html.push("<hr>");
        i += 1;
        continue;
      }

      if (!line.trim()) {
        i += 1;
        continue;
      }

      const para = [];
      while (
        i < lines.length &&
        lines[i].trim() &&
        !lines[i].startsWith("```") &&
        !/^(#{1,6})\s+/.test(lines[i]) &&
        !/^[-*+]\s+/.test(lines[i]) &&
        !/^\d+\.\s+/.test(lines[i]) &&
        !lines[i].startsWith("> ")
      ) {
        para.push(inlineFormat(lines[i]));
        i += 1;
      }
      html.push(`<p>${para.join("<br>")}</p>`);
    }

    return html.join("\n");
  }

  return { render, renderDocument, escapeHtml };
})();

if (typeof window !== "undefined") window.MarkdownLite = MarkdownLite;
