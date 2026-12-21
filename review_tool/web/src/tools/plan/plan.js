// Pure helpers of the plan tool (no React): list items and the operations the buttons send.
// Titles, ids and the wording of what a change means downstream are the shell's
// (`shell/planText.js`), shared with the suggestions tool. The server decides what is allowed
// (every operation is validated there); these only shape requests and texts.

export const TOOL_ID = "plan";
// The same-complaint check's answers and the owner's "keep withheld" marks (artifact keys):
// optional files that decide which claims the rows mark as withheld from the wiki.
export const WITHHELD_KEYS = ["same_complaint", "withheld_vetoes"];
export const OVERVIEW_ID = "__overview";
export const TREE_VIEW = "tree";
export const LABELS_VIEW = "labels";

export const KIND_LABELS = { page: "page", category: "category", label: "label" };

// "Changed by the last update" (the server's `assignments.update`, and a row's or a proposal's
// `update`): the badges.
export const CLAIM_UPDATE_BADGES = { new: "New" };
export const PROPOSAL_UPDATE_BADGES = { new_claims: "Names claims of the last update" };

/** How many claims of the last update the page or label got (0 when none, or no update). */
export function updateCount(overview, id) {
  const update = overview?.assignments?.update;
  return update?.pages?.[id] ?? update?.labels?.[id] ?? 0;
}

/**
 * The list under "Changed by the last update": the rows that are not plan items stay (the
 * claims on no page come first already), a proposal row only when it names a claim of the
 * update; of the tree, the pages and labels that got such a claim, with the categories above
 * them.
 */
export function updatedItems(items, overview) {
  const parents = new Map((overview?.nodes ?? []).map((node) => [node.id, node.parent_id]));
  const kept = new Set();
  for (const item of items) {
    if ((item.kind === "page" || item.kind === "label") && updateCount(overview, item.id) > 0) {
      for (let id = item.id; id && !kept.has(id); id = parents.get(id)) kept.add(id);
    }
  }
  const shown = items.filter((item) => {
    if (item.kind === "proposal") return (item.proposal.update ?? []).length > 0;
    if (item.kind === "page" || item.kind === "category" || item.kind === "label") return kept.has(item.id);
    return true;
  });
  // A label's kind heads the first label of that kind that is still listed.
  const headed = new Set();
  return shown.map((item) => {
    if (item.kind !== "label") return item;
    const first = !headed.has(item.labelKind);
    headed.add(item.labelKind);
    return { ...item, first };
  });
}
/** The rows of the tree list: the overview row, then every node in display order. */
export function treeItems(overview) {
  return [{ id: OVERVIEW_ID, kind: "overview" }, ...(overview?.nodes ?? [])];
}

/** The move that swaps a node with its neighbour (`step` -1 = up, +1 = down), or null. */
export function reorderOp(node, step) {
  if (!node) return null;
  const position = node.index + step;
  if (position < 0 || position >= node.siblings) return null;
  return { op: "move", item_id: node.id, parent_id: node.parent_id, position };
}

/** "new" | [changed field names] | undefined: what changed since the model's proposal. */
export function changeOf(overview, id) {
  return overview?.changes?.items?.[id];
}

export function warningsFor(overview, id) {
  return (overview?.warnings ?? []).filter((warning) => warning.ids.includes(id));
}

export function aliasesToText(aliases) {
  return (aliases ?? []).join("\n");
}

/** The share 0..1 as a whole percent ("94%"). */
export function percent(share) {
  return share === null || share === undefined ? "—" : `${Math.round(share * 100)}%`;
}
