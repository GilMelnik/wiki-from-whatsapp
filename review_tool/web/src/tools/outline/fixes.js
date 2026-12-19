// Pure helpers of the Outline tool's Fixes list (no React): what is particular to the fixes the
// update call proposes (the short word of each kind, the claims a reject would leave off the
// page, what the list and its confirmations say, the fixes sound for every reviewer and their
// accept), gathered in FIXES_KIND. The list itself, a page of fixes, the decisions and the
// reviews of a proposal (who said what, the versions the reviewers proposed) are the shell's
// code for every kind of proposal (proposals.js, reviews.js, ProposalsPanel.jsx,
// FixReviews.jsx, ProposalsList.jsx, useProposals.js); the Proofreading tool draws the
// language edits with the same code and its own words.

import { countText, formatCount, listSummary, pageCounts, PROPOSED, REJECT, reviewBadges, reviewsProblemNotes } from "@shell";

// What a proposal is called in the counts and confirmations of a kind: the fixes', and the
// refined sections' (refine.js).
export const FIX_NOUNS = { one: "fix", many: "fixes" };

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

// The route of "Accept all sound" (POST /fixes/accept_sound).
export const ACCEPT_SOUND = "accept_sound";

/** A proposed fix that every reviewer called sound (enough of them) and that fits the page now. */
export function isSound(fix) {
  return fix.status === PROPOSED && Boolean(fix.acceptable) && Boolean(fix.reviews?.sound);
}

/** The fixes "Accept all sound" takes on a page (GET /fixes/page), in its order. */
export function soundIds(page) {
  return (page?.fixes ?? []).filter(isSound).map((fix) => fix.id);
}

/** A proposed fix the owner should look at: not sound for every reviewer, or without enough
 *  reviews, or that does not fit the page now. */
export function needsLook(fix) {
  return fix.status === PROPOSED && !isSound(fix);
}

export const FIX_FILTERS = [
  { id: "all", label: "All", keep: () => true },
  { id: "look", label: "Needs a look", keep: needsLook },
];

/** The notes above a page's fixes: the reviews file's problem, and how many fixes are sound
 *  (`nouns`: what a proposal is called, FIX_NOUNS). */
export function pageNotes(page, nouns = FIX_NOUNS) {
  const notes = reviewsProblemNotes(page);
  const waiting = pageCounts(page).proposed;
  if (!waiting) return notes;
  const sound = soundIds(page).length;
  const needs = page.sound_needs ?? 0;
  return [...notes, { tone: "plain", text: `Sound for every reviewer: ${formatCount(sound)} of ${countText(waiting, `waiting ${nouns.one}`, formatCount, `waiting ${nouns.many}`)} (at least ${formatCount(needs)} reviews, all “Sound”, and the ${nouns.one} fits the page).` }];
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

/** What the confirmation of "Reject all" says: {title, text, claims}. */
export function rejectConfirm(page, nouns = FIX_NOUNS) {
  const count = pageCounts(page).proposed;
  return {
    title: `Reject ${countText(count, nouns.one, formatCount, nouns.many)}?`,
    text: `A reject cannot be undone: the ${count === 1 ? `${nouns.one} is` : `${nouns.many} are`} decided for good.`,
    claims: claimsLeftOff(page),
  };
}

/** What the confirmation of "Accept all sound" says: {title, text, claims}. */
export function soundConfirm(page, nouns = FIX_NOUNS) {
  const count = soundIds(page).length;
  return {
    title: `Accept ${countText(count, `sound ${nouns.one}`, formatCount, `sound ${nouns.many}`)}?`,
    text: `This takes ${countText(count, nouns.one, formatCount, nouns.many)} of this page that every reviewer called sound (at least ${formatCount(page.sound_needs ?? 0)} reviews) and that fit the page now, in order; one that no longer fits after the others stays waiting. Every other ${nouns.one} stays waiting. "Undo the last accept" puts the page back.`,
    claims: [],
  };
}

/** What a decision's answer says in a toast. */
export function decisionText(route, result, nouns = FIX_NOUNS) {
  const fixes = (count) => countText(count, nouns.one, formatCount, nouns.many);
  if (route === REJECT) return `${fixes(result.rejected.length)} rejected`;
  const refused = Object.keys(result.refused ?? {}).length;
  const accepted = `${fixes(result.accepted.length)} accepted`;
  return refused ? `${accepted}; ${formatCount(refused)} could not be applied (see why on each)` : accepted;
}

/** The page's fixes in one list, with no heading of their own. */
export function fixSections(page) {
  return [{ id: "all", heading: null, fixes: page?.fixes ?? [], actions: [] }];
}

/** "Accept all sound (N)": the page's fixes sound for every reviewer; "Reject all": every
 *  still-proposed fix of the page. No bulk action accepts a fix a reviewer did not call sound. */
export function fixPageActions(page, nouns = FIX_NOUNS) {
  const sound = soundIds(page);
  return [
    { id: ACCEPT_SOUND, route: ACCEPT_SOUND, group: null, fixIds: sound, label: `Accept all sound (${formatCount(sound.length)})`, count: sound.length, primary: true, confirm: soundConfirm(page, nouns) },
    { id: REJECT, route: REJECT, group: null, label: "Reject all", count: pageCounts(page).proposed, primary: false, confirm: rejectConfirm(page, nouns) },
  ];
}

const ROW_TITLE = "Fixes that wait for a decision";

/** The badges of a page's row in a list of proposals: how many wait (`title`: what they are),
 *  then its review badges. */
export function rowBadges(page, title = ROW_TITLE) {
  return page.proposed > 0 ? [{ key: PROPOSED, text: formatCount(page.proposed), title, tone: "badge-amber" }, ...reviewBadges(page)] : [];
}

// What the Fixes view says and where it asks: its routes (GET /fixes, /fixes/page, POST
// /fixes/accept | reject | undo | accept_version | accept_sound), its words, the keys its
// choices are remembered under, its filter ("Needs a look") and its notes. The reviews of each
// fix are drawn by the shell's FixReviews.jsx (the tool adds it as `FixExtra`).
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
  rowBadges,
  kindLabel,
  sections: fixSections,
  pageActions: fixPageActions,
  decisionText,
  filters: FIX_FILTERS,
  pageNotes,
};
