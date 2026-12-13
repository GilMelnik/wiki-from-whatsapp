// Pure helpers of the Outline tool's Fixes list (no React): what is particular to the fixes the
// update call proposes (the short word of each kind, the claims a reject would leave off the
// page, what the list and its confirmations say), gathered in FIXES_KIND. The list itself, a
// page of fixes and the decisions are the shell's code for every kind of proposal
// (proposals.js, ProposalsPanel.jsx, ProposalsList.jsx, useProposals.js); the Proofreading tool
// draws the language edits with the same code and its own words.

import { ACCEPT, countText, formatCount, listSummary, pageCounts, PROPOSED, REJECT } from "@shell";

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
  if (route === ACCEPT) {
    return { title: `Accept ${fixes}?`, text: `Each fix that still fits the page is applied, in order; one that does not stays proposed. "Undo the last accept" puts the page back.`, claims: [] };
  }
  const claims = claimsLeftOff(page);
  return {
    title: `Reject ${fixes}?`,
    text: `A reject cannot be undone: the ${count === 1 ? "fix is" : "fixes are"} decided for good.`,
    claims,
  };
}

/** What a decision's answer says in a toast. */
export function decisionText(route, result) {
  const fixes = (count) => countText(count, "fix", formatCount, "fixes");
  if (route === REJECT) return `${fixes(result.rejected.length)} rejected`;
  const refused = Object.keys(result.refused ?? {}).length;
  const accepted = `${fixes(result.accepted.length)} accepted`;
  return refused ? `${accepted}; ${formatCount(refused)} could not be applied (see why on each)` : accepted;
}

/** The page's fixes in one list, with no heading of their own. */
export function fixSections(page) {
  return [{ id: "all", heading: null, fixes: page?.fixes ?? [], actions: [] }];
}

/** "Accept all" and "Reject all": every still-proposed fix of the page. */
export function fixPageActions(page) {
  return [
    { id: ACCEPT, route: ACCEPT, group: null, label: "Accept all", count: acceptAllCount(page), primary: true, confirm: confirmText(ACCEPT, page) },
    { id: REJECT, route: REJECT, group: null, label: "Reject all", count: pageCounts(page).proposed, primary: false, confirm: confirmText(REJECT, page) },
  ];
}

const ROW_TITLE = "Fixes that wait for a decision";

// What the Fixes view says and where it asks: its routes (GET /fixes, /fixes/page, POST
// /fixes/accept | reject | undo), its words, and the keys its choices are remembered under.
export const FIXES_KIND = {
  route: "/fixes",
  title: "Proposed fixes",
  tab: "Fixes",
  waitingSection: "Fixes to decide",
  waitingTitle: "Pages whose fixes wait for a decision",
  overview:
    "Step 8 proposes fixes to a page when its claims change; step 9 proposes them when a move touches it (after moving, run step 9 again). Nothing reaches a page until you accept a fix; each one is checked again on the page as it stands.",
  openLabel: "Open the first page with fixes to decide",
  plainNote:
    "Grey text is the page as it stands around a change: the nearest paragraph before and after, and the headings between. A line at the side marks each paragraph the fix changes; the line above a passage says which section it is in.",
  stored: { page: "fixPage", item: "fix", doneOpen: "fixesDoneOpen" },
  emptyText,
  summary: listSummary,
  rowBadges: (page) => (page.proposed > 0 ? [{ key: PROPOSED, text: formatCount(page.proposed), title: ROW_TITLE, tone: "badge-amber" }] : []),
  kindLabel,
  sections: fixSections,
  pageActions: fixPageActions,
  decisionText,
};
