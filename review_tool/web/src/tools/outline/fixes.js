// Pure helpers of the Outline tool's Fixes list (no React): what is particular to the fixes the
// update call proposes (the short word of each kind, the claims a reject would leave off the
// page, what the list and its confirmations say, the reviews of a fix: who said what, the
// versions the reviewers proposed, the fixes sound for every reviewer), gathered in FIXES_KIND. The list itself, a
// page of fixes and the decisions are the shell's code for every kind of proposal
// (proposals.js, ProposalsPanel.jsx, ProposalsList.jsx, useProposals.js); the Proofreading tool
// draws the language edits with the same code and its own words.

import { accountingLines, countText, formatCount, listSummary, pageCounts, PROPOSED, REJECT } from "@shell";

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

// A review's verdict (GET /fixes/page `reviews.shown[].verdict`): its word and its chip.
export const VERDICTS = {
  sound: { label: "Sound", badge: "badge-emerald" },
  minor: { label: "Small flaw", badge: "badge-amber" },
  fault: { label: "Fault", badge: "badge-rose" },
};
// The route of "Accept this version" and of "Accept all sound" (POST /fixes/<route>).
export const ACCEPT_VERSION = "accept_version";
export const ACCEPT_SOUND = "accept_sound";

/** "Orchestrator", "Reader 2": who wrote a review (`by`). */
export function reviewerName(by) {
  if (by === "orchestrator") return "Orchestrator";
  const reader = /^reader-(\d+)$/.exec(by ?? "");
  return reader ? `Reader ${reader[1]}` : by;
}

/** "Reader 1", "Reader 1 and Reader 2", "Orchestrator, Reader 1 and Reader 2". */
export function namesText(names) {
  const shown = names.map(reviewerName);
  return shown.length < 2 ? (shown[0] ?? "") : `${shown.slice(0, -1).join(", ")} and ${shown[shown.length - 1]}`;
}

/** A value as JSON with its keys in order: equal values give equal text. */
function canonical(value) {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (value && typeof value === "object") return `{${Object.keys(value).sort().map((key) => `${JSON.stringify(key)}:${canonical(value[key])}`).join(",")}}`;
  return JSON.stringify(value);
}

/** The versions the reviewers of a fix proposed, each once with every reviewer who proposed the
 *  same change (its `why` aside): [{key, by: [by], suggestion}] in the reviews' order. */
export function suggestionGroups(fix) {
  const groups = new Map();
  for (const review of fix.reviews?.shown ?? []) {
    const { suggestion } = review;
    if (!suggestion) continue;
    const key = canonical([suggestion.edits, suggestion.joins, suggestion.points, suggestion.left_out]);
    if (groups.has(key)) groups.get(key).by.push(review.by);
    else groups.set(key, { key, by: [review.by], suggestion });
  }
  return [...groups.values()];
}

/** A claim line as compared between versions: what it does, not the words on why (`why`). */
function lineKey({ why: _why, ...line }) {
  return canonical(line);
}

/** How a reviewer's version (`suggestion`) differs from the model's fix (`model`; both with a
 *  fix's fields): `sameText` when its edits are the model's; its claim lines
 *  (proposals.accountingLines), each with `differs` when the model's fix has no line of the
 *  same whole content; the model's lines it does not have (`dropped`); and whether any of
 *  its claim lines differs (`claimsDiffer`). */
export function versionDifferences(model, suggestion) {
  const modelLines = accountingLines(model);
  const versionLines = accountingLines(suggestion);
  const ours = new Set(modelLines.map(lineKey));
  const theirs = new Set(versionLines.map(lineKey));
  const lines = versionLines.map((line) => ({ ...line, differs: !ours.has(lineKey(line)) }));
  const dropped = modelLines.filter((line) => !theirs.has(lineKey(line)));
  return {
    sameText: canonical(model.edits ?? []) === canonical(suggestion.edits ?? []),
    claimsDiffer: dropped.length > 0 || lines.some((line) => line.differs),
    lines,
    dropped,
  };
}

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

/** The badges of a page in the list (GET /fixes `pages[].reviews`): how many of its waiting
 *  fixes are sound for every reviewer, carry a reviewer's version, have a "Fault", have no
 *  review yet. */
export function reviewBadges(page) {
  const counts = page.reviews ?? {};
  return [
    counts.sound > 0 && { key: "sound", text: `${formatCount(counts.sound)} sound`, title: "Sound for every reviewer", tone: "badge-emerald" },
    counts.suggestion > 0 && { key: "suggestion", text: `${formatCount(counts.suggestion)} with a version`, title: "A reviewer proposed another version", tone: "badge-sky" },
    counts.fault > 0 && { key: "fault", text: `${formatCount(counts.fault)} fault`, title: "A reviewer found a fault", tone: "badge-rose" },
    counts.unreviewed > 0 && { key: "unreviewed", text: `${formatCount(counts.unreviewed)} not reviewed`, title: "No review yet", tone: "badge-slate" },
  ].filter(Boolean);
}

/** The notes above a page's fixes: the reviews file's problem, and how many fixes are sound
 *  (`nouns`: what a proposal is called, FIX_NOUNS). */
export function pageNotes(page, nouns = FIX_NOUNS) {
  const notes = page.reviews_problem ? [{ tone: "warning", text: `The reviews cannot be shown: ${page.reviews_problem}` }] : [];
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
// fix are drawn by FixReviews.jsx (the tool adds it as `FixExtra`).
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
