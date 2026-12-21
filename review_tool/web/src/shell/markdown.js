// The little markdown a written wiki page uses, read into blocks and inline pieces for the
// reader of written pages in the Outline and Proofreading tools (pure, tested in node). Blocks: headings (## to ######), paragraphs,
// bullet and numbered lists, block quotes. Inline: **bold**, *italic*, the claims' reference
// marks [^g-…] (shown small), the wiki's links [[page|text]] / [[label:id|text]] and markdown
// links [text](url) (shown as their text). Anything else is plain text.
//
// A move preview (and a proposed fix, and a reviewer's version of one) marks what it changes
// inside the text (the server's review_tool/tools/outline/highlights.py): CHANGE_OPEN and a kind letter before a change,
// CHANGE_CLOSE after it, nested at most once (a reference mark that goes, inside a sentence that
// loses it). Every inline piece carries the kinds of the changes it is inside (`changes`), and a
// "label" piece follows the end of each change that is named in words (`LABELLED`).

const HEADING = /^(#{1,6})[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$/;
const LIST_ITEM = /^[ \t]*(?:([-*+])|(\d{1,9})[.)])[ \t]+(.*)$/;
const QUOTE = /^[ \t]*>[ \t]?(.*)$/;
const FENCE = /^ {0,3}(```|~~~)/;
export const CHANGE_OPEN = "\uE000";
export const CHANGE_CLOSE = "\uE001";
// The kinds, by the letter the server writes: a move's; a proposed fix's (the text it takes
// out, the text it puts in); and, in a reviewer's version drawn over the model's fix
// (review_tool/tools/outline/version_highlights.py), what the version changes in the model's
// version: what only it puts in, the model's words it leaves out, the page's words only it
// takes out, the page's words the model takes out and it keeps.
export const CHANGES = {
  L: "loses",
  B: "bare",
  G: "gone",
  U: "unlinked",
  R: "removed",
  A: "added",
  V: "versionAdded",
  O: "modelLeftOut",
  D: "pageLeftOut",
  K: "kept",
};
const LABELLED = new Set(["loses", "bare", "unlinked"]);
const CHANGE_TOKEN = /\uE000([A-Z])|\uE001/g;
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
        out.push({ type: "code", text: unmarked(code.join("\n")) });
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
  if (code) out.push({ type: "code", text: unmarked(code.join("\n")) });
  flush();
  return out;
}

/** `text` without the change marks of a move preview. */
export function unmarked(text) {
  return String(text ?? "").replace(CHANGE_TOKEN, "");
}

/** The pieces of one stretch of text with no change marks in it (see `inline`). */
function plainPieces(text, titles) {
  const pieces = [];
  let last = 0;
  for (const match of text.matchAll(INLINE)) {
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
  if (last < text.length) pieces.push({ type: "text", text: text.slice(last) });
  return pieces;
}

/** The inline pieces of a text: {type: "text"|"bold"|"italic", text} | {type: "mark", id}
 *  | {type: "link", text, target, kind: "page"|"label"|"url"}, each inside a change of a move
 *  with `changes` (the kinds of those changes, outermost first), and {type: "label", change}
 *  where a change named in words ends. A wiki link without its own text shows
 *  `titles[target]` (a page's or label's title), else its target. */
export function inline(text, titles = {}) {
  const source = String(text ?? "");
  const pieces = [];
  const open = [];
  let last = 0;
  const within = (piece) => (open.length ? { ...piece, changes: [...open] } : piece);
  const flush = (end) => {
    if (end > last) pieces.push(...plainPieces(source.slice(last, end), titles).map(within));
  };
  for (const token of source.matchAll(CHANGE_TOKEN)) {
    flush(token.index);
    last = token.index + token[0].length;
    if (token[1]) open.push(CHANGES[token[1]] ?? "changed");
    else {
      const closed = open.pop();
      if (LABELLED.has(closed)) pieces.push(within({ type: "label", change: closed }));
    }
  }
  flush(source.length);
  return pieces;
}
