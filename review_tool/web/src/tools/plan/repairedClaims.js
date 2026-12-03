// Pure helpers of the plan tool's "Repaired claims" (no React): the list row, the paths of a
// page of either list and of its actions, the fault filter, the filter of the rewrites that took
// a name off the claim, and the words of the faults. The
// server answers GET /api/plan/repaired (review_tool/tools/plan/repaired.py): the rewrites or
// the drops of the claim repair (step 3), one page at a time. Undo and Restore are the Privacy
// tool's routes (the claims file's one writer); both are final: no later repair run touches the
// claim again.
import { countText, formatCount } from "@shell";
import { restorePath, undoCorrectionPath } from "./claimConversation.js";

export const REPAIRED_ID = "__repaired_claims";
export const REWRITTEN = "rewritten";
export const DROPPED = "dropped";
export const LISTS = [
  { kind: REWRITTEN, label: "Rewritten" },
  { kind: DROPPED, label: "Dropped" },
];
export const ALL_FAULTS = "";
export const PAGE_SIZE = 50;

// The fault kinds of the repair's prompt (step_3_extract/repair_prompt.py), in its order.
export const FAULT_LABELS = {
  context_missing: "Context missing",
  provider_name_dropped: "Provider's name dropped",
  not_faithful: "Not faithful",
  dated: "Dated",
  irrelevant: "Irrelevant",
  empty: "Empty",
  thin: "Thin but true",
};

/** The words of a fault kind (an unknown one as it is). */
export function faultLabel(kind) {
  return FAULT_LABELS[kind] ?? kind;
}

/** The list row: only once the repair changed a claim. */
export function repairedRows(listing) {
  const counts = listing?.counts;
  if (!counts || counts.rewritten + counts.dropped === 0) return [];
  return [{ id: REPAIRED_ID, kind: "repaired_claims", rewritten: counts.rewritten, dropped: counts.dropped }];
}

/** The path of one page of a list, filtered by a fault ("" for all) and, for the rewrites, to
 *  those that took a name off the claim. */
export function listPath(kind, fault, offset, limit = PAGE_SIZE, nameRemoved = false) {
  const params = new URLSearchParams({ kind, offset: String(offset), limit: String(limit) });
  if (fault) params.set("fault", fault);
  if (nameRemoved && kind === REWRITTEN) params.set("name_removed", "true");
  return `/repaired?${params}`;
}

/** The words of the names filter: "A name was removed (163)". */
export function nameRemovedLabel(listing) {
  return `A name was removed (${formatCount(listing?.with_name_removed ?? 0)})`;
}

/** What a rewrite did to the claim's names, as lines to show; none when the names are the same. */
export function nameChanges(item) {
  return [
    { label: "Names removed", names: item.names_removed ?? [] },
    { label: "Names added", names: item.names_added ?? [] },
  ].filter((change) => change.names.length > 0);
}

/** The options of the fault filter: every fault of the list with its count, after "All". */
export function faultOptions(listing) {
  const faults = listing?.faults ?? {};
  const known = Object.keys(FAULT_LABELS).filter((kind) => kind in faults);
  const other = Object.keys(faults).filter((kind) => !(kind in FAULT_LABELS));
  return [
    { value: ALL_FAULTS, label: "All faults" },
    ...[...known, ...other].map((kind) => ({ value: kind, label: `${faultLabel(kind)} (${formatCount(faults[kind])})` })),
  ];
}

/** The tab's words: "Rewritten (1,234)". */
export function tabLabel(list, counts) {
  return `${list.label} (${formatCount(counts?.[list.kind] ?? 0)})`;
}

/** The Privacy tool's path that takes the repair back: undo a rewrite, restore a drop. */
export function revertPath(kind, claimId) {
  return kind === REWRITTEN ? undoCorrectionPath(claimId) : restorePath(claimId);
}

/** The toast after an undo or a restore. */
export function revertText(kind, shortId) {
  return kind === REWRITTEN ? `Undid the repair of the claim ${shortId}: step 3's wording is back for good` : `Restored the claim ${shortId}: it is back for good`;
}

/** The subtitle of the view: "1,500 rewritten · 600 dropped". */
export function subtitle(counts) {
  if (!counts) return null;
  return `${formatCount(counts.rewritten)} rewritten · ${formatCount(counts.dropped)} dropped`;
}

/** The words next to the filters: "12 claims with this fault that lost a name". */
export function totalText(total, fault, nameRemoved = false) {
  return `${countText(total, "claim", formatCount)}${fault ? " with this fault" : ""}${nameRemoved ? " that lost a name" : ""}`;
}
