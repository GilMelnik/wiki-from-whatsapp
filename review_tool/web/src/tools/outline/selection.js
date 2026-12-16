// Pure helpers of the Outline tool's list (no React): the views of the list (the suggested
// moves, the pages, the proposed fixes: fixes.js, the refined sections: refine.js), the rows of each, which suggestion comes before and after the one shown,
// and what to show after a move or a dismissal. The server says what each suggestion is now
// (waiting, moved, dismissed, cannot be used); these only order and fold.

import { countText, formatCount } from "@shell";

export const SUGGESTIONS_VIEW = "suggestions";
export const PAGES_VIEW = "pages";
export const FIXES_VIEW = "fixes";
export const REFINE_VIEW = "refine";
// The views that are lists of proposals (the shell's useProposals).
export const PROPOSAL_VIEWS = [FIXES_VIEW, REFINE_VIEW];
// A view remembered in the browser that the list no longer has (the Language view, moved to the
// Proofreading tool) falls back to the view the list opens with.
export const VIEWS = [SUGGESTIONS_VIEW, PAGES_VIEW, ...PROPOSAL_VIEWS];
export const WAITING = "waiting";
// The two screens of a phone: the list, or the one item chosen.
export const LIST_SCREEN = "list";
export const DETAIL_SCREEN = "detail";
const FOLD_PREFIX = "fold:";

/** The key of one suggested move (one per item: a unit, or a paragraph of one). */
export function itemKey(item) {
  return JSON.stringify([item.page_id, item.heading, item.parent ?? null, item.blocks ?? null]);
}

/** Every item of every group in file order: [{key, item, group}]. */
export function allItems(suggestions) {
  return (suggestions?.groups ?? []).flatMap((group) => group.items.map((item) => ({ key: itemKey(item), item, group })));
}

/** The entry ({key, item, group}) of `key`, or null. */
export function findItem(suggestions, key) {
  return allItems(suggestions).find((entry) => entry.key === key) ?? null;
}

/** How many items wait in `group`. */
export function waitingCount(group) {
  return group.items.filter((item) => item.state === WAITING).length;
}

/** The view the list opens with: the suggestions while any waits, else the pages. */
export function initialView(suggestions) {
  return (suggestions?.counts?.waiting ?? 0) > 0 ? SUGGESTIONS_VIEW : PAGES_VIEW;
}

function groupSection(group) {
  return `${group.title} · ${formatCount(waitingCount(group))} waiting`;
}

/**
 * The rows of the Suggestions list, groups in file order: each group's waiting items, then one
 * row that folds away the others (moved, dismissed, cannot be used) and, when the group's id
 * is in `openFolds`, those items under it. Each row: {key, kind: "item" | "fold", group,
 * section (the group's heading), item | count + open}.
 */
/** The suggestions with only the items step 9 added in the last update (an item's `update`),
 * a group left with none left out. */
export function updatedSuggestions(suggestions) {
  if (!suggestions) return suggestions;
  const groups = (suggestions.groups ?? [])
    .map((group) => ({ ...group, items: group.items.filter((item) => (item.update ?? []).length > 0) }))
    .filter((group) => group.items.length > 0);
  return { ...suggestions, groups };
}

export function suggestionRows(suggestions, openFolds = []) {
  return (suggestions?.groups ?? []).flatMap((group) => {
    const section = groupSection(group);
    const row = (item) => ({ key: itemKey(item), kind: "item", item, group, section });
    const waiting = group.items.filter((item) => item.state === WAITING).map(row);
    const others = group.items.filter((item) => item.state !== WAITING);
    if (others.length === 0) return waiting;
    const open = openFolds.includes(group.id);
    const fold = { key: `${FOLD_PREFIX}${group.id}`, kind: "fold", group, section, count: others.length, open };
    return [...waiting, fold, ...(open ? others.map(row) : [])];
  });
}

/** The group id a fold row stands for (null for any other key). */
export function foldOf(key) {
  return key?.startsWith(FOLD_PREFIX) ? key.slice(FOLD_PREFIX.length) : null;
}

/** `openFolds` with the group `groupId` folded or unfolded. */
export function toggledFolds(openFolds, groupId) {
  return openFolds.includes(groupId) ? openFolds.filter((id) => id !== groupId) : [...openFolds, groupId];
}

/** What a fold row says: "3 decided or not usable", by state. */
export function foldText(group) {
  const others = group.items.filter((item) => item.state !== WAITING);
  const by = (state) => others.filter((item) => item.state === state).length;
  const parts = [
    by("moved") && `${formatCount(by("moved"))} moved`,
    by("dismissed") && `${formatCount(by("dismissed"))} dismissed`,
    by("unusable") && `${formatCount(by("unusable"))} cannot be used`,
  ].filter(Boolean);
  return parts.join(" · ");
}

/**
 * The waiting suggestion `step` places after (1) or before (-1) `key` in file order, or null.
 * `key` need not wait (it may have just been moved): its place in the order still counts.
 */
export function waitingNeighbour(suggestions, key, step) {
  const entries = allItems(suggestions);
  const index = entries.findIndex((entry) => entry.key === key);
  if (index < 0) return step > 0 ? (entries.find((entry) => entry.item.state === WAITING)?.key ?? null) : null;
  for (let at = index + step; at >= 0 && at < entries.length; at += step) {
    if (entries[at].item.state === WAITING) return entries[at].key;
  }
  return null;
}

/** The suggestion to show after `key` was moved or dismissed: the next waiting one, else the
 *  one before it, else none (null). */
export function nextAfterDecision(suggestions, key) {
  return waitingNeighbour(suggestions, key, 1) ?? waitingNeighbour(suggestions, key, -1);
}

/** "Section" or "Paragraph": what an item suggests moving. */
export function itemKind(item) {
  return item.blocks ? "Paragraph" : "Section";
}

/** How many waiting suggestions name a section of `page`. */
export function pageMarkCount(page) {
  return page.sections.reduce((sum, section) => sum + section.marks.length, 0);
}

/** "3 sections · 1,234 words": the size of a page in the Pages list. */
export function pageSizeText(page) {
  if (!page.written) return "Not written yet";
  return `${countText(page.sections.length, "section")} · ${countText(page.words, "word")}`;
}

/** The screen a phone shows for a page of a list of proposals: the page while the list still
 *  has it, else the list. */
export function listedScreen(list, pageId) {
  return (list?.pages ?? []).some((page) => page.page_id === pageId) ? DETAIL_SCREEN : LIST_SCREEN;
}

/**
 * The screen a phone shows: the chosen item only while it still exists. A remembered
 * suggestion gone from the file, a page gone from the plan (merged, deleted, renamed), or a
 * page of a list of proposals gone from that list (`fixes`: the list of the view shown,
 * `fixPageId`: its page) falls back to the list; so does a page view before the pages are read.
 */
export function shownScreen({ screen, view, suggestions, selectedKey, pages, pageId, fixes = null, fixPageId = null }) {
  if (screen !== DETAIL_SCREEN) return LIST_SCREEN;
  if (PROPOSAL_VIEWS.includes(view)) return listedScreen(fixes, fixPageId);
  if (view === SUGGESTIONS_VIEW) return selectedKey && !findItem(suggestions, selectedKey) ? LIST_SCREEN : DETAIL_SCREEN;
  return pages.some((page) => page.id === pageId) ? DETAIL_SCREEN : LIST_SCREEN;
}
