// The little markdown a written wiki page uses, read into blocks and inline pieces for the
// Outline tool's reader (pure, tested in node). Blocks: headings (## to ######), paragraphs,
// bullet and numbered lists, block quotes. Inline: **bold**, *italic*, the claims' reference
// marks [^g-…] (shown small), the wiki's links [[page|text]] / [[label:id|text]] and markdown
// links [text](url) (shown as their text). Anything else is plain text.

const HEADING = /^(#{1,6})[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$/;
const LIST_ITEM = /^[ \t]*(?:([-*+])|(\d{1,9})[.)])[ \t]+(.*)$/;
const QUOTE = /^[ \t]*>[ \t]?(.*)$/;
const FENCE = /^ {0,3}(```|~~~)/;
const INLINE = /\[\^([^\]\s]+)\]|\[\[(label:)?([\w\-./]+)(?:\|([^\]\n]*))?\]\]|\[([^\]\n]+)\]\(([^)\s]+)\)|\*\*(.+?)\*\*|\*([^*\n]+)\*/g;

/** The blocks of a markdown text: {type: "heading", level, text} | {type: "paragraph", text}
 *  | {type: "list", ordered, items: [text]} | {type: "quote", text} | {type: "code", text}. */
export function blocks(markdown) {
  const out = [];
  let paragraph = [];
  let list = null;
  let code = null;
  const flush = () => {
    if (paragraph.length) out.push({ type: "paragraph", text: paragraph.join(" ") });
    if (list) out.push(list);
    paragraph = [];
    list = null;
  };
  for (const line of String(markdown ?? "").split("\n")) {
    if (code) {
      if (FENCE.test(line)) {
        out.push({ type: "code", text: code.join("\n") });
        code = null;
      } else code.push(line);
      continue;
    }
    if (FENCE.test(line)) {
      flush();
      code = [];
      continue;
    }
    const heading = line.match(HEADING);
    const item = line.match(LIST_ITEM);
    const quote = line.match(QUOTE);
    if (!line.trim()) flush();
    else if (heading) {
      flush();
      out.push({ type: "heading", level: heading[1].length, text: heading[2] });
    } else if (item) {
      const ordered = Boolean(item[2]);
      if (paragraph.length || (list && list.ordered !== ordered)) flush();
      list = list ?? { type: "list", ordered, items: [] };
      list.items.push(item[3]);
    } else if (quote) {
      flush();
      out.push({ type: "quote", text: quote[1] });
    } else if (list && /^[ \t]/.test(line)) list.items[list.items.length - 1] += ` ${line.trim()}`;
    else {
      if (list) flush();
      paragraph.push(line.trim());
    }
  }
  if (code) out.push({ type: "code", text: code.join("\n") });
  flush();
  return out;
}

/** The inline pieces of a text: {type: "text"|"bold"|"italic", text} | {type: "mark", id}
 *  | {type: "link", text, target, kind: "page"|"label"|"url"}. A wiki link without its own
 *  text shows `titles[target]` (a page's or label's title), else its target. */
export function inline(text, titles = {}) {
  const pieces = [];
  let last = 0;
  for (const match of String(text ?? "").matchAll(INLINE)) {
    if (match.index > last) pieces.push({ type: "text", text: text.slice(last, match.index) });
    const [, mark, label, target, shown, urlText, url, bold, italic] = match;
    if (mark) pieces.push({ type: "mark", id: mark });
    else if (target) {
      pieces.push({ type: "link", kind: label ? "label" : "page", target, text: shown || titles[target] || target });
    } else if (url) pieces.push({ type: "link", kind: "url", target: url, text: urlText });
    else if (bold) pieces.push({ type: "bold", text: bold });
    else pieces.push({ type: "italic", text: italic });
    last = match.index + match[0].length;
  }
  if (last < String(text ?? "").length) pieces.push({ type: "text", text: text.slice(last) });
  return pieces;
}
