// Word-by-word comparison of two texts (pure, no React), for the "Proposed changes" cards:
// what a change deletes, adds and keeps. A word is a run of letters, digits and marks with the
// marks that live inside Hebrew words (gershayim ״ and geresh ׳, or plain " and ' typed for
// them, a hyphen or maqaf between two parts), so חו״ל, תמ״ל, ארה״ב and ארה"ב stay one word;
// a decimal point or comma between digits stays inside a number. Every other punctuation mark
// is a word of its own (an opening or closing quote, a bracket, a comma). Whitespace belongs to
// the word before it and is never compared. The words are matched by the longest common
// subsequence, so a moved sentence shows as deleted in one place and added in another.

const WORD = /[\p{L}\p{N}\p{M}]+(?:(?:[״׳"'־-]|(?<=\p{N})[.,:](?=\p{N}))[\p{L}\p{N}\p{M}]+)*|[^\s\p{L}\p{N}\p{M}]/gu;
const LEADING_SPACE = /^\s+/;

/** `[{word, text}]`: each word with the whitespace after it (`text`); leading space is its own. */
export function tokenize(text) {
  const tokens = [];
  const lead = (text ?? "").match(LEADING_SPACE)?.[0] ?? "";
  if (lead) tokens.push({ word: "", text: lead });
  const source = text ?? "";
  const matches = [...source.matchAll(WORD)];
  matches.forEach((match, index) => {
    const end = index + 1 < matches.length ? matches[index + 1].index : source.length;
    tokens.push({ word: match[0], text: source.slice(match.index, end) });
  });
  return tokens;
}

/** Pairs of indexes `[i, j]` of the longest common subsequence of `a` and `b` (by `word`). */
function commonPairs(a, b) {
  const rows = a.length + 1;
  const cols = b.length + 1;
  const table = new Uint32Array(rows * cols);
  for (let i = a.length - 1; i >= 0; i -= 1) {
    for (let j = b.length - 1; j >= 0; j -= 1) {
      table[i * cols + j] = a[i].word === b[j].word ? table[(i + 1) * cols + j + 1] + 1 : Math.max(table[(i + 1) * cols + j], table[i * cols + j + 1]);
    }
  }
  const pairs = [];
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i].word === b[j].word) {
      pairs.push([i, j]);
      i += 1;
      j += 1;
    } else if (table[(i + 1) * cols + j] >= table[i * cols + j + 1]) i += 1;
    else j += 1;
  }
  return pairs;
}

function trailingSpace(text) {
  return text.match(/\s*$/)[0];
}

function push(segments, type, text) {
  if (!text) return;
  const last = segments[segments.length - 1];
  if (last?.type === type) last.text += text;
  else segments.push({ type, text });
}

/**
 * The texts compared word by word: `[{type: "same" | "del" | "add", text}]` in reading order
 * (for each changed stretch, what is deleted comes before what replaces it). Joined, the
 * "same" and "add" segments give `after`; the "same" and "del" segments give `before` up to
 * whitespace (a deletion keeps the space a kept word lost before it).
 */
export function wordDiff(before, after) {
  const a = tokenize(before);
  const b = tokenize(after);
  const segments = [];
  let i = 0;
  let j = 0;
  for (const [pi, pj] of [...commonPairs(a, b), [a.length, b.length]]) {
    // A kept word shows the after text's spacing; when that dropped the space before what is
    // deleted ("לידה בארה״ב" → "לידה"), the deletion keeps it, so the words stay apart.
    const deleted = a.slice(i, pi).map((token) => token.text).join("");
    const lost = i > 0 && j > 0 && deleted ? trailingSpace(a[i - 1].text).slice(trailingSpace(b[j - 1].text).length) : "";
    push(segments, "del", deleted && lost + deleted);
    push(segments, "add", b.slice(j, pj).map((token) => token.text).join(""));
    if (pi < a.length) push(segments, "same", b[pj].text);
    i = pi + 1;
    j = pj + 1;
  }
  return segments;
}

/** Two lists of texts (aliases) compared item by item: `[{type, text}]`, kept ones first in
 * their order, removed ones after them, added ones last. */
export function listDiff(before, after) {
  const old = before ?? [];
  const next = after ?? [];
  return [
    ...next.filter((item) => old.includes(item)).map((text) => ({ type: "same", text })),
    ...old.filter((item) => !next.includes(item)).map((text) => ({ type: "del", text })),
    ...next.filter((item) => !old.includes(item)).map((text) => ({ type: "add", text })),
  ];
}
