// Pure helpers for a move preview's highlights (no React). The server sends each page the move
// changes as parts in reading order (`highlights` of POST /preview: "leaves", "arrives",
// "changed", "same"), the changes inside a part marked in its text (markdown.js reads them).
// These fold the unchanged parts away and say which colours a page uses, for the legend.

import { blocks, CHANGE_OPEN, CHANGES } from "./markdown.js";

export const LEAVES = "leaves";
export const ARRIVES = "arrives";
export const SAME = "same";

/** The headings of a markdown text, in order: [{level, text}]. */
export function headingsOf(text) {
  return blocks(text)
    .filter((block) => block.type === "heading")
    .map((block) => ({ level: block.level, text: block.text }));
}

/**
 * The parts as shown: each run of unchanged parts becomes one fold, {kind: "fold", key,
 * parts, headings (theirs, in order)}; every other part stays, with a `key`.
 */
export function shownParts(parts = []) {
  const shown = [];
  parts.forEach((part, index) => {
    const last = shown[shown.length - 1];
    if (part.kind !== SAME) shown.push({ ...part, key: `part:${index}` });
    else if (last?.kind === "fold") last.parts.push(part);
    else shown.push({ kind: "fold", key: `fold:${index}`, parts: [part] });
  });
  return shown.map((item) => (item.kind === "fold" ? { ...item, headings: item.parts.flatMap((part) => headingsOf(part.text)) } : item));
}

/** How many changes of the kind `letter` (CHANGES) the parts mark. */
function countMarked(parts, letter) {
  return parts.reduce((sum, part) => sum + part.text.split(`${CHANGE_OPEN}${letter}`).length - 1, 0);
}

/**
 * What the parts of the pages of one preview (`highlights`: {pageId: parts}) show, for the
 * legend (also the passages of a page's fixes, as parts): {leaves, arrives, loses, bare,
 * unlinked, removed, added}, each the number of places.
 */
export function legendCounts(highlights) {
  const parts = Object.values(highlights ?? {}).flat();
  const letter = (kind) => Object.keys(CHANGES).find((key) => CHANGES[key] === kind);
  return {
    leaves: parts.filter((part) => part.kind === LEAVES).length,
    arrives: parts.filter((part) => part.kind === ARRIVES).length,
    loses: countMarked(parts, letter("loses")),
    bare: countMarked(parts, letter("bare")),
    unlinked: countMarked(parts, letter("unlinked")),
    removed: countMarked(parts, letter("removed")),
    added: countMarked(parts, letter("added")),
  };
}
