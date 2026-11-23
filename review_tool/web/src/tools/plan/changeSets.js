// Pure helpers of the plan tool's "Proposed changes" (no React): the list rows, the address,
// the menu's folding, the order and the texts. The server runs each pending set on the plan
// the earlier pending sets leave and answers the difference (GET /change-sets/{id}), and
// whether it fits the plan now; these only shape what the owner reads.

import { quote } from "@shell";

export const CHANGE_SETS_ID = "__change_sets";
const CHANGE_SET_PREFIX = "__change_set:";
// The address: /plan?changes opens the list, /plan?changes=<set id> one set.
export const LINK_PARAM = "changes";

// How an added and a deleted word look: bold green, red struck through (never colour alone).
export const ADDED_CLASS = "font-bold text-emerald-700 no-underline";
export const DELETED_CLASS = "text-rose-700 line-through decoration-2";

export const SET_STATUS_LABELS = { pending: "Pending", applied: "Applied", skipped: "Skipped" };
export const FIELD_LABELS = { title_he: "Title", description: "Short description", scope: "Scope", aliases: "Aliases", kind: "Kind" };

export function changeSetRowId(setId) {
  return `${CHANGE_SET_PREFIX}${setId}`;
}

/** The set id a list row stands for (null for any other row). */
export function setIdOfRow(rowId) {
  return rowId?.startsWith(CHANGE_SET_PREFIX) ? rowId.slice(CHANGE_SET_PREFIX.length) : null;
}

export function isChangeSetRow(rowId) {
  return rowId === CHANGE_SETS_ID || setIdOfRow(rowId) !== null;
}

/** The row an address parameter opens: the list for an empty value, else that set. */
export function linkedRow(param) {
  return param ? changeSetRowId(param) : CHANGE_SETS_ID;
}

/**
 * The rows the tree list shows for the proposed changes: one row with the number pending,
 * and while the list or a set is selected, every set under it in file order.
 */
export function changeSetRows(listing, selectedId) {
  const rows = [{ id: CHANGE_SETS_ID, kind: "change_sets", pending: listing?.pending ?? 0 }];
  if (!isChangeSetRow(selectedId)) return rows;
  return [...rows, ...(listing?.items ?? []).map((item) => ({ id: changeSetRowId(item.id), kind: "change_set", item }))];
}

/** Whether a menu row differs between before and after. */
export function rowChanged(row) {
  return row.status !== "same" || Boolean(row.moved || row.renamed || row.reordered);
}

/** The stages (top-level ids) that hold a row that differs, on either side. */
export function affectedStages(menu) {
  return new Set([...(menu?.before ?? []), ...(menu?.after ?? [])].filter(rowChanged).map((row) => row.stage));
}

/**
 * The rows of one side of the menu as shown: every stage, and the rows inside the open ones
 * (`all`: every row). A folded stage carries `folded` = how many rows it hides.
 */
export function visibleRows(rows, open, all = false) {
  if (all) return rows;
  return rows
    .filter((row) => row.depth === 1 || open.has(row.stage))
    .map((row) => (row.depth === 1 && !open.has(row.id) ? { ...row, folded: rows.filter((other) => other.stage === row.id).length - 1 } : row));
}

/**
 * Where a pending set stands in the order (`item`: a list item or a set's answer): "ready"
 * (it fits the plan now), "waits" (it fits once the earlier sets of `waits_for` are applied),
 * "conflict" (it fits neither way); null for a set that is not pending or not readable.
 */
export function orderState(item) {
  if (item?.status !== "pending" || item.fits_now === null || item.fits_now === undefined) return null;
  if (item.fits_now) return "ready";
  return item.fits ? "waits" : "conflict";
}

/** The ids of the sets to apply first, in words ("cs-01, cs-02"). */
export function waitsForText(item) {
  return (item?.waits_for ?? []).map((set) => set.id).join(", ");
}

/** The page cards split into those the set is about and the other pages whose text changes. */
export function splitPageCards(pages) {
  return { main: (pages ?? []).filter((card) => card.role !== "pointing"), pointing: (pages ?? []).filter((card) => card.role === "pointing") };
}

/** "Stage" / "Category" for a category card. */
export function categoryKind(card) {
  return card.stage ? "Stage" : "Category";
}

/** A place in the tree (titles, top level first) in words. */
export function placeText(titles) {
  if (titles === null || titles === undefined) return "";
  if (typeof titles === "string") return titles;
  return titles.length ? titles.join(" › ") : "the top level";
}

/** A reference the set leaves pointing nowhere, in words. */
export function referenceText(ref) {
  const field = ref.field === "scope" ? "scope" : "short description";
  const before = ref.matched_before.map((page) => quote(page.title_he)).join(", ");
  return `The ${field} of ${quote(ref.page_title)} points to ${quote(ref.reference)}, which named ${before} before this change; after it, no page has that name.`;
}

/** The set to show after `setId` is decided: the next pending one in file order, else the list. */
export function nextPendingRow(items, setId) {
  const index = items.findIndex((item) => item.id === setId);
  const next = [...items.slice(index + 1), ...items.slice(0, Math.max(index, 0))].find((item) => item.status === "pending" && item.id !== setId);
  return next ? changeSetRowId(next.id) : CHANGE_SETS_ID;
}
