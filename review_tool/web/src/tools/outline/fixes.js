// Pure helpers of the Outline tool's Fixes list (no React): the rows of the list (the pages
// whose fixes still wait first, the decided pages folded away), what the list says in one line,
// the fix and the page to show after a decision, the short word of each kind, a fix's claim
// accounting as lines, how a fix's edits are drawn, and the request bodies of a decision. The
// server (GET /fixes, GET /fixes/page) says what each fix is now, whether it can be accepted
// and where its edits stand, marked; these only order and word. The Language list (the edits
// step 10 proposes) is drawn by the same code with its own words (language.js); FIXES_KIND
// gathers the Fixes list's.

import { countText, formatCount } from "@shell";
import { legendCounts } from "./changes.js";

export const PROPOSED = "proposed";
// The kinds of a passage's parts (GET /fixes/page): a paragraph the fix changes, and the
// unchanged text around it.
export const CHANGED = "changed";
export const CONTEXT = "context";
// The artifact key of the fixes file (review_tool/artifacts.py).
export const FIXES_ARTIFACT = "page_fixes";
export const DONE_FOLD = "fold:done";

const KIND_LABELS = {
  repeat: "Repeat",
  conflict: "Conflict",
  pointer: "Pointer",
  pointer_out: "Pointer out",
  new_claim: "New claim",
  changed_claim: "Changed claim",
  lost_mark: "Lost mark",
  opening: "Opening",
  scope: "Scope",
};

/** The short word of a fix's kind (its own name when the tool does not know it). */
export function kindLabel(kind) {
  return KIND_LABELS[kind] ?? kind;
}

/**
 * The rows of the Fixes list: a row per page whose fixes still wait ({key: page_id, kind:
 * "page", page, section}), in the list's order, then one row folding the decided pages away
 * ({key: DONE_FOLD, kind: "fold", count, open}) and, when `open`, those pages under it.
 */
export function fixRows(list, open = false, waitingSection = "Fixes to decide") {
  const pages = list?.pages ?? [];
  const row = (page, section) => ({ key: page.page_id, kind: "page", page, section });
  const waiting = pages.filter((page) => !page.done).map((page) => row(page, waitingSection));
  const done = pages.filter((page) => page.done);
  if (!done.length) return waiting;
  const fold = { key: DONE_FOLD, kind: "fold", count: done.length, open, section: "Decided" };
  return [...waiting, fold, ...(open ? done.map((page) => row(page, "Decided")) : [])];
}

/** "2 proposed · 1 accepted": a page's (or the whole list's) counts, the ones not zero. */
export function statusText(counts = {}) {
  const parts = [
    counts.proposed && `${formatCount(counts.proposed)} proposed`,
    counts.accepted && `${formatCount(counts.accepted)} accepted`,
    counts.rejected && `${formatCount(counts.rejected)} rejected`,
  ].filter(Boolean);
  return parts.join(" · ") || "no fix";
}

/** {proposed, accepted, rejected}: how many fixes of a page (GET /fixes/page) are in each. */
export function pageCounts(page) {
  const counts = { proposed: 0, accepted: 0, rejected: 0 };
  for (const fix of page?.fixes ?? []) counts[fix.status] = (counts[fix.status] ?? 0) + 1;
  return counts;
}

/** What the Fixes list says in one line when no page waits, else null. */
export function emptyText(list) {
  if (!list) return null;
  if (!list.exists) return "No fixes: neither step 8 nor step 9 has proposed any yet.";
  if (list.pages_waiting === 0) return "No fix waits: every proposed fix is accepted or rejected.";
  return null;
}

/** How many still-proposed fixes "Accept all" takes on a page (all of them). */
export function acceptAllCount(page) {
  return pageCounts(page).proposed;
}

/** "3 pages wait · 5 proposed · 2 accepted". */
export function listSummary(list) {
  return `${countText(list?.pages_waiting ?? 0, "page")} wait · ${statusText(list?.counts)}`;
}

/** The page with waiting fixes `step` places after (1) or before (-1) `pageId` in the list's
 *  order (a page that no longer waits keeps its place), or null. */
export function waitingPage(list, pageId, step) {
  const pages = list?.pages ?? [];
  const index = pages.findIndex((page) => page.page_id === pageId);
  if (index < 0) return step > 0 ? (pages.find((page) => !page.done)?.page_id ?? null) : null;
  for (let at = index + step; at >= 0 && at < pages.length; at += step) {
    if (!pages[at].done) return pages[at].page_id;
  }
  return null;
}

/** The page to show after a decision on `pageId`: itself while a fix of it still waits, else
 *  the next waiting page, else the one before, else null. */
export function pageAfterDecision(list, pageId) {
  const page = (list?.pages ?? []).find((item) => item.page_id === pageId);
  if (page && !page.done) return pageId;
  return waitingPage(list, pageId, 1) ?? waitingPage(list, pageId, -1);
}

/** The still-proposed fix to select after `fixId` was decided: the next one in the page's
 *  order, else the one before, else null. */
export function fixAfterDecision(page, fixId) {
  const fixes = page?.fixes ?? [];
  const index = fixes.findIndex((fix) => fix.id === fixId);
  const waiting = (fix) => fix.status === PROPOSED;
  const after = fixes.slice(index + 1).find(waiting);
  const before = [...fixes.slice(0, Math.max(index, 0))].reverse().find(waiting);
  return (after ?? before ?? (index < 0 ? fixes.find(waiting) : null))?.id ?? null;
}

/** The selected fix as shown: `fixId` while the page has it, else its first proposed fix,
 *  else its first fix (null: no page). */
export function shownFix(page, fixId) {
  const fixes = page?.fixes ?? [];
  if (fixes.some((fix) => fix.id === fixId)) return fixId;
  return (fixes.find((fix) => fix.status === PROPOSED) ?? fixes[0])?.id ?? null;
}

/**
 * A fix's claim accounting as lines, short ids kept apart from the Hebrew statement:
 * {kind: "join", claim, to} | {kind: "point", pointKind, statement, claims} | {kind:
 * "left_out", claim, reason}.
 */
export function accountingLines(fix) {
  return [
    ...(fix.joins ?? []).map((join) => ({ kind: "join", claim: join.claim, to: join.to })),
    ...(fix.points ?? []).map((point) => ({ kind: "point", pointKind: point.kind, statement: point.statement, claims: point.claims })),
    ...(fix.left_out ?? []).map((entry) => ({ kind: "left_out", claim: entry.claim, reason: entry.reason })),
  ];
}

/** What code did to a page before it was asked (GET /fixes/page `code`), as lines: {kind,
 *  text, claims}; none when it did nothing. */
export function codeLines(code) {
  const lines = [];
  if (code?.deleted) {
    lines.push({ kind: "withheld", text: `${countText(code.deleted, "sentence")} deleted: they rested on claims no page may tell:`, claims: code.withheld ?? [] });
  }
  if (code?.orphaned?.length) lines.push({ kind: "orphaned", text: "Claims whose only reference went with a deleted sentence (asked about as new):", claims: code.orphaned });
  if (code?.stripped?.length) lines.push({ kind: "stripped", text: "Reference marks taken out (the claims left the page; every word stays):", claims: code.stripped });
  return lines;
}

/** The new claims of the page (GET /fixes/page `new_claims`) that would be left off it if the
 *  still-proposed fixes `fixIds` (null: all of them) were rejected: those they name and that
 *  no accepted fix and no other proposed fix names. */
export function claimsLeftOff(page, fixIds = null) {
  const fixes = page?.fixes ?? [];
  const rejected = fixes.filter((fix) => fix.status === PROPOSED && (fixIds === null || fixIds.includes(fix.id)));
  const others = fixes.filter((fix) => fix.status !== "rejected" && !rejected.includes(fix));
  const named = (list) => new Set(list.flatMap((fix) => [...(fix.joins ?? []).map((join) => join.claim), ...(fix.points ?? []).flatMap((point) => point.claims), ...(fix.left_out ?? []).map((entry) => entry.claim)]));
  const byRejected = named(rejected);
  const byOthers = named(others);
  return (page?.new_claims ?? []).filter((claim) => byRejected.has(claim) && !byOthers.has(claim));
}

/** What the confirmation of "Accept all" / "Reject all" says: {title, text, claims}. */
export function confirmText(route, page) {
  const count = pageCounts(page).proposed;
  const fixes = countText(count, "fix", formatCount, "fixes");
  if (route === "accept") {
    return { title: `Accept ${fixes}?`, text: `Each fix that still fits the page is applied, in order; one that does not stays proposed. "Undo the last accept" puts the page back.`, claims: [] };
  }
  const claims = claimsLeftOff(page);
  return {
    title: `Reject ${fixes}?`,
    text: `A reject cannot be undone: the ${count === 1 ? "fix is" : "fixes are"} decided for good.`,
    claims,
  };
}

/** "Section › Sub-section": where a passage stands (GET /fixes/page `where`, the headings it
 *  stands under), or "Opening" before the page's first heading. */
export function whereText(where) {
  return where?.length ? where.join(" › ") : "Opening";
}

/**
 * How a fix is drawn: {passages: [{where, opening, parts: [{kind, text}]}], edits: [{old, new,
 * note, decided}]}. A proposed fix: its passages in page order (the server marked the changed
 * paragraphs and gave the unchanged ones around them as CONTEXT), then each edit that cannot
 * be drawn in place, old and new with why. A decided fix: each edit as it was proposed.
 */
export function fixDrawing(fix) {
  if (fix.status !== PROPOSED) {
    return { passages: [], edits: (fix.edits ?? []).map((edit) => ({ old: edit.old, new: edit.new, note: "The edit as it was proposed:", decided: true })) };
  }
  return {
    passages: (fix.passages ?? []).map((passage) => ({ where: whereText(passage.where), opening: !passage.where?.length, parts: passage.parts ?? [] })),
    edits: (fix.undrawn ?? []).map((edit) => ({
      old: edit.old,
      new: edit.new,
      note: edit.found ? "This edit cannot be drawn in place:" : "This edit's text is not on the page as it stands:",
      decided: false,
    })),
  };
}

/** The legend's counts of a page's fixes: the marks of their changed paragraphs
 *  (changes.legendCounts), and the text taken out and put in by each edit shown as old and
 *  new. */
export function fixLegendCounts(page) {
  const drawn = (page?.fixes ?? []).map(fixDrawing);
  const parts = drawn.flatMap((drawing) => drawing.passages.flatMap((passage) => passage.parts.filter((part) => part.kind === CHANGED)));
  const counts = legendCounts({ fixes: parts });
  const edits = drawn.flatMap((drawing) => drawing.edits);
  return { ...counts, removed: counts.removed + edits.filter((edit) => edit.old).length, added: counts.added + edits.filter((edit) => edit.new).length };
}

/** The body of POST /fixes/accept or /fixes/reject: one fix (`fixId`), or every still-proposed
 *  fix of the page (`fixId` null), with the digest the screen was loaded with. */
export function decisionBody(page, fixId = null) {
  return { page_id: page.page_id, fix_ids: fixId ? [fixId] : null, digest: page.digest };
}

/** What a decision's answer says in a toast. */
export function decisionText(route, result) {
  const fixes = (count) => countText(count, "fix", formatCount, "fixes");
  if (route === "reject") return `${fixes(result.rejected.length)} rejected`;
  const refused = Object.keys(result.refused ?? {}).length;
  const accepted = `${fixes(result.accepted.length)} accepted`;
  return refused ? `${accepted}; ${formatCount(refused)} could not be applied (see why on each)` : accepted;
}

// What the Fixes view says and where it asks: its routes (GET /fixes, /fixes/page, POST
// /fixes/accept | reject | undo), its words, and the keys its choices are remembered under.
export const FIXES_KIND = {
  route: "/fixes",
  title: "Proposed fixes",
  tab: "Fixes",
  waitingSection: "Fixes to decide",
  waitingTitle: "Pages whose fixes wait for a decision",
  rowTitle: "Fixes that wait for a decision",
  overview:
    "Step 8 proposes fixes to a page when its claims change; step 9 proposes them when a move touches it (after moving, run step 9 again). Nothing reaches a page until you accept a fix; each one is checked again on the page as it stands.",
  openLabel: "Open the first page with fixes to decide",
  plainNote:
    "Grey text is the page as it stands around a change: the nearest paragraph before and after, and the headings between. A line at the side marks each paragraph the fix changes; the line above a passage says which section it is in.",
  stored: { page: "fixPage", item: "fix", doneOpen: "fixesDoneOpen" },
  emptyText,
  kindLabel,
  confirmText,
  decisionText,
  acceptAllCount,
};
