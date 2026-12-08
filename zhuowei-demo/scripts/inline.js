/* ============================================================
   行内格式：DOM ⇄ Markdown ⇄ 内联 HTML
   ------------------------------------------------------------
   后端三个渲染端各读一个字段（已实测）：
     · 官网预览 web_renderer._render_inline_markdown  → 只读 text，按 Markdown 解析
     · 秀米编译 xiumi_compiler._block_inner_html       → 有 html 用 html，否则转义 text
     · Markdown 导出 pipeline.blocks_to_markdown       → 只读 text
   因此契约是双写：text 存 Markdown 行内（权威），html 存内联标签（供秀米）。
   秀米白名单只认 b/strong/i/em/u/s/strike/del/br，a 会被丢弃（链接退化为文字）。
   ============================================================ */

const INLINE_TAGS = new Set(["B", "STRONG", "I", "EM", "U", "S", "STRIKE", "DEL", "A", "BR"]);

/** 把 DOM 节点序列化成 { text: Markdown, html: 内联 HTML } */
export function domToInline(root) {
  let text = "";
  let html = "";

  const walk = (node) => {
    if (node.nodeType === Node.TEXT_NODE) {
      const raw = node.nodeValue || "";
      text += raw;
      html += escapeHtml(raw);
      return;
    }
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    const tag = node.tagName;
    if (tag === "BR") {
      text += "\n";
      html += "<br />";
      return;
    }
    if (!INLINE_TAGS.has(tag)) {
      // 块级或未知标签：只取其文本内容，不保留结构
      node.childNodes.forEach(walk);
      return;
    }
    const inner = { text: "", html: "" };
    const saved = { text, html };
    text = "";
    html = "";
    node.childNodes.forEach(walk);
    inner.text = text;
    inner.html = html;
    text = saved.text;
    html = saved.html;

    if (tag === "B" || tag === "STRONG") {
      text += `**${inner.text}**`;
      html += `<b>${inner.html}</b>`;
    } else if (tag === "I" || tag === "EM") {
      text += `*${inner.text}*`;
      html += `<i>${inner.html}</i>`;
    } else if (tag === "U") {
      // Markdown 无下划线语法：text 侧退化为纯文字，html 侧保留
      text += inner.text;
      html += `<u>${inner.html}</u>`;
    } else if (tag === "S" || tag === "STRIKE" || tag === "DEL") {
      text += inner.text;
      html += `<s>${inner.html}</s>`;
    } else if (tag === "A") {
      const href = node.getAttribute("href") || "";
      const safe = /^(https?:|mailto:)/i.test(href) ? href : "";
      text += safe ? `[${inner.text}](${safe})` : inner.text;
      html += safe ? `<a href="${escapeAttr(safe)}">${inner.html}</a>` : inner.html;
    }
  };

  root.childNodes.forEach(walk);
  return { text, html };
}

/** Markdown 行内 → 可编辑 DOM（用于初次渲染） */
export function markdownToFragment(md, doc = document) {
  const frag = doc.createDocumentFragment();
  const src = String(md || "");
  // 先按行拆，保留换行
  const lines = src.split("\n");
  lines.forEach((line, idx) => {
    if (idx > 0) frag.appendChild(doc.createElement("br"));
    appendInline(line, frag, doc);
  });
  return frag;
}

function appendInline(line, parent, doc) {
  // 链接 [text](url)
  const re = /\[([^\]]+)\]\((https?:\/\/[^\s)]+|mailto:[^\s)]+)\)|\*\*([^*]+)\*\*|\*([^*]+)\*|`([^`]+)`/g;
  let last = 0;
  let m;
  while ((m = re.exec(line))) {
    if (m.index > last) parent.appendChild(doc.createTextNode(line.slice(last, m.index)));
    if (m[1] !== undefined) {
      const a = doc.createElement("a");
      a.setAttribute("href", m[2]);
      a.textContent = m[1];
      parent.appendChild(a);
    } else if (m[3] !== undefined) {
      const b = doc.createElement("b");
      b.textContent = m[3];
      parent.appendChild(b);
    } else if (m[4] !== undefined) {
      const i = doc.createElement("i");
      i.textContent = m[4];
      parent.appendChild(i);
    } else if (m[5] !== undefined) {
      const c = doc.createElement("code");
      c.textContent = m[5];
      parent.appendChild(c);
    }
    last = re.lastIndex;
  }
  if (last < line.length) parent.appendChild(doc.createTextNode(line.slice(last)));
}

/** 纯文本 → 可编辑 DOM（无格式） */
export function plainToFragment(text, doc = document) {
  const frag = doc.createDocumentFragment();
  String(text || "")
    .split("\n")
    .forEach((line, idx) => {
      if (idx > 0) frag.appendChild(doc.createElement("br"));
      if (line) frag.appendChild(doc.createTextNode(line));
    });
  return frag;
}

export function escapeHtml(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export function escapeAttr(s) {
  return escapeHtml(s).replace(/'/g, "&#39;");
}
