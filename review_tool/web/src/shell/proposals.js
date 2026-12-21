// Pure helpers of a list of proposals (no React), shared by the tools that decide them: the
// Outline's fixes (its fixes.js gives their words, FIXES_KIND) and the Proofreading tool's
// language edits (its proofreading.js, LANGUAGE_KIND). The server (GET <route>, GET
// <route>/page) says what each proposal is now, whether it can be accepted and where its edits
// stand, marked; these order the list's rows (the pages whose proposals still wait first, the
// decided pages folded away), word the counts, choose the page and the proposal to show after
// a decision, say how a proposal's edits are drawn and shape a decision's request body.
//
// A kind (FIXES_KIND, LANGUAGE_KIND) gathers what differs: `route`; its words (`title`, `tab`,
// `waitingSection`, `waitingTitle`, `overview`, `openLabel`, `plainNote`); the keys its choices
// are remembered under (`stored`); and `emptyText(list)`, `summary(list)`, `rowBadges(page)`,
// `kindLabel(kind)`, `sections(page)` (the page's proposals under their headings, each with its
// bulk actions), `pageActions(page)` (the bulk actions of the whole page) and
// `decisionText(route, result)`; optionally `filters`, `pageNotes(page)`, `FixExtra`,
// `cardHeading(fix)` and `accountingTitle` (ProposalsPanel.jsx). A bulk action: {id, route:
// "accept" | "reject", group (null: no group), label, count (what it takes; 0: disabled),
// primary, confirm: {title, text, claims}}.

import { formatCount } from "./format.js";
import { countText } from "./planText.js";
import { legendCounts, markCount } from "./changes.js";

export const PROPOSED = "proposed";
export const ACCEPT = "accept";
export const REJECT = "reject";
// The kinds of a passage's parts (GET <route>/page): a paragraph the proposal changes, and the
// unchanged text around it.
export const CHANGED = "changed";
export const CONTEXT = "context";
// The artifact key of the fixes file (review_tool/artifacts.py), where every proposal is kept.
export const FIXES_ARTIFACT = "page_fixes";
export const DONE_FOLD = "fold:done";

/**
 * The rows of a list of proposals: a row per page whose proposals still wait ({key: page_id,
 * kind: "page", page, section}), in the list's order, then one row folding the decided pages
 * away ({key: DONE_FOLD, kind: "fold", count, open}) and, when `open`, those pages under it.
 */
/** The list (GET <route>) with only the pages the last update asked, when `updated` ("Changed by
 * the last update"; a page's `update`), else as it is. */
export function updatedList(list, updated) {
  if (!updated || !list) return list;
  return { ...list, pages: (list.pages ?? []).filter((page) => (page.update ?? []).length > 0) };
}

/** A page's sections (`kind.sections`) with only the proposals of the last update's asks, when
 * `updated`; a section left with none is left out. */
export function updatedSections(sections, updated) {
  if (!updated) return sections;
  return sections
    .map((section) => ({ ...section, fixes: section.fixes.filter((fix) => (fix.update ?? []).length > 0) }))
    .filter((section) => section.fixes.length > 0);
}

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

/** {proposed, accepted, rejected}: how many proposals of a page (GET <route>/page) are in each. */
export function pageCounts(page) {
  const counts = { proposed: 0, accepted: 0, rejected: 0 };
  for (const fix of page?.fixes ?? []) counts[fix.status] = (counts[fix.status] ?? 0) + 1;
  return counts;
}

/** "3 pages wait · 5 proposed · 2 accepted". */
export function listSummary(list) {
  return `${countText(list?.pages_waiting ?? 0, "page")} wait · ${statusText(list?.counts)}`;
}

/** The page with waiting proposals `step` places after (1) or before (-1) `pageId` in the
 *  list's order (a page that no longer waits keeps its place), or null. */
export function waitingPage(list, pageId, step) {
  const pages = list?.pages ?? [];
  const index = pages.findIndex((page) => page.page_id === pageId);
  if (index < 0) return step > 0 ? (pages.find((page) => !page.done)?.page_id ?? null) : null;
  for (let at = index + step; at >= 0 && at < pages.length; at += step) {
    if (!pages[at].done) return pages[at].page_id;
  }
  return null;
}

/** The page to show after a decision on `pageId`: itself while a proposal of it still waits,
 *  else the next waiting page, else the one before, else null. */
export function pageAfterDecision(list, pageId) {
  const page = (list?.pages ?? []).find((item) => item.page_id === pageId);
  if (page && !page.done) return pageId;
  return waitingPage(list, pageId, 1) ?? waitingPage(list, pageId, -1);
}

/** The still-proposed proposal to select after `fixId` was decided: the next one in the page's
 *  order, else the one before, else null. */
export function fixAfterDecision(page, fixId) {
  const fixes = page?.fixes ?? [];
  const index = fixes.findIndex((fix) => fix.id === fixId);
  const waiting = (fix) => fix.status === PROPOSED;
  const after = fixes.slice(index + 1).find(waiting);
  const before = [...fixes.slice(0, Math.max(index, 0))].reverse().find(waiting);
  return (after ?? before ?? (index < 0 ? fixes.find(waiting) : null))?.id ?? null;
}

/** The selected proposal as shown: `fixId` while the page has it, else its first proposed one,
 *  else its first one (null: no page). */
export function shownFix(page, fixId) {
  const fixes = page?.fixes ?? [];
  if (fixes.some((fix) => fix.id === fixId)) return fixId;
  return (fixes.find((fix) => fix.status === PROPOSED) ?? fixes[0])?.id ?? null;
}

/** A page (GET <route>/page) with its proposals in the order its kind shows them (`sections`). */
export function shownOrder(page, sections) {
  return page && { ...page, fixes: sections.flatMap((section) => section.fixes) };
}

/**
 * A fix's claim accounting as lines, short ids kept apart from the Hebrew statement:
 * {kind: "join", claim, to} | {kind: "point", pointKind, statement, claims} | {kind:
 * "left_out", claim, reason, why?} (`why`: the model's reason in words, a refined section's).
 */
export function accountingLines(fix) {
  return [
    ...(fix.joins ?? []).map((join) => ({ kind: "join", claim: join.claim, to: join.to })),
    ...(fix.points ?? []).map((point) => ({ kind: "point", pointKind: point.kind, statement: point.statement, claims: point.claims })),
    ...(fix.left_out ?? []).map((entry) => ({ kind: "left_out", claim: entry.claim, reason: entry.reason, ...(entry.why ? { why: entry.why } : {}) })),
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

/** The numbers of a language edit's warning in their old and new order, as two lines of text. */
export function warningLines(warning) {
  return { old: (warning?.old ?? []).join(" · "), new: (warning?.new ?? []).join(" · ") };
}

/** "Section › Sub-section": where a passage stands (GET <route>/page `where`, the headings it
 *  stands under), or "Opening" before the page's first heading. */
export function whereText(where) {
  return where?.length ? where.join(" › ") : "Opening";
}

/**
 * How a proposal is drawn: {passages: [{where, opening, parts: [{kind, text}]}], edits: [{old,
 * new, note, decided}]}. A proposed one: its passages in page order (the server marked the
 * changed paragraphs and gave the unchanged ones around them as CONTEXT), then each edit that
 * cannot be drawn in place, old and new with why. A decided one: each edit as it was proposed.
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

/** The legend's counts of a page's proposals: the marks of their changed paragraphs
 *  (changes.legendCounts), the text taken out and put in by each edit shown as old and new,
 *  and those of the reviewers' versions of a fix (GET /fixes/page `reviews`): a version drawn
 *  over the model's fix (`against_model`) counts what only it puts in (`versionAdded`), what it
 *  leaves out of the model's version (`versionLeftOut`) and what of the page it keeps that the
 *  model takes out (`versionKept`), and is counted in `versionsOverModel`; one drawn against the
 *  page alone counts all it puts in as `versionAdded`. */
export function fixLegendCounts(page) {
  const drawn = (page?.fixes ?? []).map(fixDrawing);
  const changed = (drawings) => drawings.flatMap((drawing) => drawing.passages.flatMap((passage) => passage.parts.filter((part) => part.kind === CHANGED)));
  const counts = legendCounts({ fixes: changed(drawn) });
  const versions = (page?.fixes ?? []).flatMap((fix) => (fix.reviews?.shown ?? []).filter((review) => review.suggestion).map((review) => ({ ...review.suggestion, status: fix.status })));
  const over = versions.filter((version) => version.against_model === true);
  const overParts = changed(over.map(fixDrawing));
  const aloneParts = changed(versions.filter((version) => version.against_model !== true).map(fixDrawing));
  const edits = drawn.flatMap((drawing) => drawing.edits);
  return {
    ...counts,
    removed: counts.removed + edits.filter((edit) => edit.old).length,
    added: counts.added + edits.filter((edit) => edit.new).length,
    versionAdded: markCount(aloneParts, "added") + markCount(overParts, "versionAdded"),
    versionLeftOut: markCount(overParts, "modelLeftOut") + markCount(overParts, "pageLeftOut"),
    versionKept: markCount(overParts, "kept"),
    versionsOverModel: over.filter((version) => fixDrawing(version).passages.length > 0).length,
  };
}

/** A page's sections (`kind.sections`) with only the proposals `keep(proposal)` keeps (a
 *  kind's filter); a section left with none stays, empty. */
export function filteredSections(sections, keep) {
  return sections.map((section) => ({ ...section, fixes: section.fixes.filter(keep) }));
}

/** The body of POST <route>/accept or /reject: one proposal (`fixId`), or every still-proposed
 *  one of the page (`fixId` null), of `group` when one is named, or the proposals a bulk action
 *  names (`fixIds`), with the digest the screen was loaded with. */
export function decisionBody(page, fixId = null, group = null, fixIds = null) {
  return { page_id: page.page_id, fix_ids: fixIds ?? (fixId ? [fixId] : null), digest: page.digest, ...(group ? { group } : {}) };
}
