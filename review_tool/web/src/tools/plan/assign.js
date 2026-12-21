// Pure helpers for the assignment views of the plan tool (no React): the extra rows of the
// list column, the list query, the page picker's choices, the pages closest to a claim on no
// page, how many claims are on a page, the label changes of a bulk edit, the proposal forms
// and the label findings. The server decides what is allowed; these only
// shape requests and texts. Functions that write numbers take the shell's `formatCount` as
// `format` (this file is tested with only the shell's pure helpers: scripts/shell-alias.mjs).

import { claimCount, quote, textToAliases, titleOf } from "@shell";
import { percent } from "./plan.js";

export const UNPLACED_ID = "__unplaced";
export const WAITING_ID = "__waiting";
export const PROPOSALS_ID = "__proposals";
const PROPOSAL_PREFIX = "__proposal:";
export const ASSIGNMENTS_KEY = "assignments";
export const DETAILS_TAB = "details";
export const CLAIMS_TAB = "claims";

export const SORT_OPTIONS = [
  { value: "uncertain", label: "Least certain first" },
  { value: "certain", label: "Most certain first" },
  { value: "date", label: "Newest first" },
  { value: "support", label: "Most supporters first" },
];
export const ROLE_OPTIONS = [
  { value: "all", label: "All claims" },
  { value: "primary", label: "Primary on this page" },
  { value: "mention", label: "Only mention this page" },
];
// How many of the pages the classifier found closest a claim on no page names.
const CLOSEST_PAGES = 2;
export const DEFAULT_CLAIM_VIEW = { sort: "uncertain", role: "all", q: "" };
export const PROPOSAL_KINDS = { page: "New page", label: "New label", scope: "Wider scope" };
export const STATUS_LABELS = { pending: "Pending", accepted: "Accepted", rejected: "Rejected" };

/** The list row of one proposal of the assignment step. */
export function proposalRowId(proposalId) {
  return `${PROPOSAL_PREFIX}${proposalId}`;
}

export function isProposalRow(id) {
  return Boolean(id?.startsWith(PROPOSAL_PREFIX));
}

/** The proposal a list row stands for (null for any other row). */
export function proposalOfRow(proposals, rowId) {
  if (!isProposalRow(rowId)) return null;
  return proposals.find((proposal) => proposalRowId(proposal.id) === rowId) ?? null;
}

/**
 * The rows the tree list shows above the tree: claims on no page, waiting (only when some
 * wait), the proposals, and under them each proposal still to decide.
 */
export function assignmentRows(overview, proposals = []) {
  const summary = overview?.assignments;
  const rows = [{ id: UNPLACED_ID, kind: "unplaced" }];
  if (summary?.counts?.waiting > 0) rows.push({ id: WAITING_ID, kind: "waiting" });
  rows.push({ id: PROPOSALS_ID, kind: "proposals" });
  for (const proposal of proposals) {
    if (proposal.status === "pending") rows.push({ id: proposalRowId(proposal.id), kind: "proposal", proposal });
  }
  return rows;
}

export function isAssignmentRow(id) {
  return id === UNPLACED_ID || id === WAITING_ID || id === PROPOSALS_ID || isProposalRow(id);
}

/** The row to show after deciding on `proposalId`: the next one to decide, else the list. */
export function nextProposalRow(proposals, proposalId) {
  const pending = proposals.filter((proposal) => proposal.status === "pending");
  const index = pending.findIndex((proposal) => proposal.id === proposalId);
  const next = pending[index + 1] ?? pending[index - 1];
  return next && next.id !== proposalId ? proposalRowId(next.id) : PROPOSALS_ID;
}

/** The query of GET /assignments/claims (unset values left out by the api client). */
export function claimsQuery(scope, itemId, view, offset, updated = false) {
  return { scope, id: itemId ?? undefined, role: scope === "page" ? view.role : undefined, sort: view.sort, q: view.q.trim() || undefined, offset, ...(updated ? { updated: "true" } : {}) };
}

/** Page ids in tree order. */
export function pageIdsInOrder(overview) {
  return (overview?.nodes ?? []).filter((node) => node.kind === "page").map((node) => node.id);
}

/**
 * The page picker's choices for the picked rows: `considered` = the pages the classifier
 * gave some probability to (p ≥ the kept floor) for any of them, most probable first, with
 * the mean probability over the picked rows and how many of them considered the page; then
 * `others` = every other page in tree order. `query` filters both by title, id or path.
 */
export function pageChoices(overview, rows, query = "", pathOf = () => "") {
  const totals = {};
  for (const row of rows) {
    for (const [pageId, probability] of row.p ?? []) {
      if (!overview.pages[pageId]) continue;
      totals[pageId] ??= { sum: 0, count: 0 };
      totals[pageId].sum += probability;
      totals[pageId].count += 1;
    }
  }
  const needle = query.trim().toLowerCase();
  const fits = (id) =>
    !needle || [titleOf(overview, id), id, pathOf(id)].some((text) => text.toLowerCase().includes(needle));
  const considered = Object.entries(totals)
    .map(([id, { sum, count }]) => ({ id, mean: sum / Math.max(rows.length, 1), count }))
    .sort((a, b) => b.mean - a.mean)
    .filter(({ id }) => fits(id));
  const seen = new Set(Object.keys(totals));
  const others = pageIdsInOrder(overview).filter((id) => !seen.has(id) && fits(id));
  return { considered, others };
}

/**
 * The pages the classifier found closest to a claim (its kept probabilities, highest first),
 * only pages in today's plan: `[{id, probability}]`, at most `count` (empty: no page came close).
 */
export function closestPages(overview, row, count = CLOSEST_PAGES) {
  return (row.p ?? [])
    .filter(([pageId]) => overview.pages[pageId])
    .slice(0, count)
    .map(([id, probability]) => ({ id, probability }));
}

/** How many of the claim rows are on a page now. */
export function placedCount(rows) {
  return rows.filter((row) => row.record && (row.pages ?? []).length > 0).length;
}

/** "all" | "some" | "none": how many of the rows carry the label. */
export function labelShare(rows, labelId) {
  const count = rows.filter((row) => (row.labels ?? []).includes(labelId)).length;
  if (count === 0) return "none";
  return count === rows.length ? "all" : "some";
}

/** The label a click in the labels dialog sets: what is fully on goes off, anything else on. */
export function nextLabelTarget(initial, target) {
  const shown = target ?? initial;
  return shown === "all" ? "none" : "all";
}

/** The changes for POST /assignments/edit from `{labelId: "all" | "none"}` targets. */
export function labelChanges(initial, targets) {
  return Object.entries(targets)
    .filter(([labelId, target]) => target !== initial[labelId])
    .map(([labelId, target]) => ({ action: target === "all" ? "add_label" : "remove_label", label_id: labelId }));
}

/** The categories a new page can go in, as plan rows (tree order). */
export function categoryIds(overview) {
  return (overview?.nodes ?? []).filter((node) => node.kind === "category").map((node) => node.id);
}

/** Initial form values of the dialog that accepts `proposal` (the owner corrects them). */
export function proposalForm(proposal, overview) {
  const categories = categoryIds(overview);
  return {
    id: proposal.target_id ?? "",
    title: proposal.title_he ?? "",
    description: proposal.description ?? "",
    scope: proposal.scope ?? "",
    parentId: categories.includes(proposal.parent_id) ? proposal.parent_id : (categories[0] ?? null),
    kind: proposal.label_kind ?? "",
  };
}

/**
 * The plan operation a proposal stands for, as accepting it unchanged would send it (the
 * dry run shown next to the proposal): a new page, a new label, or the wider scope of a
 * page. Null when there is nothing to run (a scope proposal whose page left the plan).
 */
export function proposalOperation(proposal, overview) {
  const form = proposalForm(proposal, overview);
  if (proposal.kind === "page") {
    const aliases = { he: textToAliases(""), en: textToAliases("") };
    return { op: "add_page", page_id: form.id, parent_id: form.parentId, title_he: form.title, description: form.description, scope: form.scope, aliases, position: null };
  }
  if (proposal.kind === "label") {
    return { op: "add_label", label_id: form.id, title_he: form.title, description: form.description, kind: form.kind };
  }
  const pageId = proposal.target?.page_id;
  return pageId ? { op: "edit", item_id: pageId, changes: { scope: form.scope } } : null;
}

/** A label that attaches to very few claims or to a very large share, in words. */
export function findingText(finding, overview, format = String) {
  const title = quote(titleOf(overview, finding.label_id));
  if (finding.finding === "large") {
    return `The label ${title} is attached to ${percent(finding.share)} of the claims (${format(finding.count)}): as a filter it hardly narrows anything.`;
  }
  return `The label ${title} is attached to only ${claimCount(finding.count, format)}: maybe it is too narrow, or its description is unclear to the classifier.`;
}
