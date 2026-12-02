// Pure helpers of the plan tool's "Suggested moves" (no React): the list row, a group's moves
// by what they are now, the suggestions to leave a claim on no page (which the view can hide),
// the saves of "Move all as suggested" and the paths and texts of a dismissal. The server works out what every move is now (GET /move-suggestions); accepting a
// move is the tool's ordinary claim move (POST /assignments/edit), so its undo is the tool's.

export const SUGGESTIONS_ID = "__move_suggestions";
export const MOVE_STATES = ["waiting", "moved", "placed", "dismissed", "unusable"];

/** The list row: only when the file has a group, or cannot be read (then it says so). */
export function suggestionRows(listing) {
  if (!listing?.groups?.length && !listing?.problem) return [];
  return [{ id: SUGGESTIONS_ID, kind: "move_suggestions", waiting: listing.waiting ?? 0, problem: Boolean(listing.problem) }];
}

/** A group's moves by what they are now: `{waiting, moved, placed, dismissed, unusable}`, file order kept. */
export function movesByState(group) {
  const by = Object.fromEntries(MOVE_STATES.map((state) => [state, []]));
  for (const move of group?.moves ?? []) (by[move.status] ?? by.waiting).push(move);
  return by;
}

/** Whether the suggestion is to leave the claim on no page (there is nothing to accept). */
export function leavesOut(move) {
  return !move.page_id;
}

/**
 * A group's moves that are still to decide (waiting, then the ones that cannot be used), as
 * `{shown, hidden}`: with `hideLeaveOut` the waiting suggestions to leave a claim on no page
 * are counted in `hidden` and not shown.
 */
export function openMoves(group, hideLeaveOut) {
  const by = movesByState(group);
  const waiting = hideLeaveOut ? by.waiting.filter((move) => !leavesOut(move)) : by.waiting;
  return { shown: [...waiting, ...by.unusable], hidden: by.waiting.length - waiting.length };
}

/** How many waiting suggestions of the whole listing are to leave a claim on no page. */
export function leaveOutCount(listing) {
  return (listing?.groups ?? []).reduce((total, group) => total + movesByState(group).waiting.filter(leavesOut).length, 0);
}

/** Whether a move can be accepted as suggested: it waits and names a page of the plan. */
export function canMoveThere(move) {
  return move.status === "waiting" && Boolean(move.page);
}

/**
 * The saves of "Move all as suggested": one per target page, `[{pageId, claims}]`, for the
 * group's waiting moves that name a page, in the order the pages first appear.
 */
export function savesByPage(group) {
  const byPage = new Map();
  for (const move of (group?.moves ?? []).filter(canMoveThere)) {
    if (!byPage.has(move.page.id)) byPage.set(move.page.id, []);
    byPage.get(move.page.id).push(move.claim);
  }
  return [...byPage].map(([pageId, claims]) => ({ pageId, claims }));
}

/** The changes of the claim move that accepts a suggestion of `pageId` (POST /assignments/edit). */
export function acceptChanges(pageId) {
  return [{ action: "set_primary", page_id: pageId }];
}

/** How many claims "Move all as suggested" moves. */
export function savedClaimCount(saves) {
  return saves.reduce((total, save) => total + save.claims.length, 0);
}

/** The path of a dismissal or a restore. */
export function decisionPath(groupId, claim, action) {
  return `/move-suggestions/${encodeURIComponent(groupId)}/${encodeURIComponent(claim)}/${action}`;
}

/** The toast after a dismissal or a restore. */
export function decisionText(claim, action) {
  return action === "dismiss" ? `Dismissed the suggested move of the claim ${claim}` : `Restored the suggested move of the claim ${claim}`;
}
