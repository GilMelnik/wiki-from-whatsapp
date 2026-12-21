// Pure helpers of the Proofreading tool (no React): the language edits step 11 proposes, drawn
// and decided by the shell's code for every list of proposals (proposals.js, ProposalsPanel.jsx)
// with these words, in two groups. The server (GET /edits, GET /edits/page) gives each edit in
// the shape of a fix of one edit, its paragraph with the start of what follows, its `group` ("mistake" or "rewording":
// the server decides it from the edit's kind; this code never lists the kinds of a group),
// whether it can be accepted now and, when the numbers it keeps stand in another order, its
// `warning`. A page's edits show under two headings, the mistakes first; "Accept all mistakes"
// takes the waiting mistakes but those with a warning (the owner decides those one by one),
// "Reject all rewordings" every waiting rewording. Nothing takes both groups at once. Under
// each edit, the reviews the orchestrator and the readers wrote of it (the shell's reviews.js
// and FixReviews.jsx, as the Outline's fixes have them; GET /edits/page `reviews`), each
// reviewer's version drawn over the model's change with "Accept this version" (POST
// /edits/accept_version); the list's rows carry the review badges. No button accepts the edits
// every reviewer called sound: the orchestrator accepts those before the owner opens the tab.

import { ACCEPT, countText, formatCount, PROPOSED, REJECT, reviewBadges, reviewsProblemNotes, statusText } from "@shell";

export const TOOL_ID = "proofreading";
// The two screens of a phone: the list of pages, or the one page chosen.
export const LIST_SCREEN = "list";
export const DETAIL_SCREEN = "detail";
// The groups the server sends with each edit, in the order a page shows them.
export const MISTAKE = "mistake";
export const REWORDING = "rewording";

const KIND_LABELS = {
  calque: "Calque",
  loanword: "Loanword",
  grammar: "Grammar",
  heavy: "Heavy phrasing",
  other: "Other",
};

const GROUP_WORDS = {
  [MISTAKE]: { one: "mistake", heading: "Mistakes", rowTitle: "Mistakes that wait for a decision", tone: "badge-amber" },
  [REWORDING]: { one: "rewording", heading: "Rewordings", rowTitle: "Rewordings that wait for a decision", tone: "badge-sky" },
};

/** The short word of a language edit's kind (its own name when the tool does not know it). */
export function languageKindLabel(kind) {
  return KIND_LABELS[kind] ?? kind;
}

/** "3 mistakes", "1 rewording". */
function groupCount(group, count) {
  return countText(count, GROUP_WORDS[group].one);
}

/** What the list says in one line when no page waits, else null. */
export function languageEmptyText(list) {
  if (!list) return null;
  if (!list.exists) return "No language edits: step 11 has proposed none yet.";
  if (list.pages_waiting === 0) return "No language edit waits: every proposed edit is accepted or rejected.";
  return null;
}

/** "2 pages wait · 3 mistakes and 1 rewording waiting · 4 accepted": the tab's summary, with
 *  the two groups' totals (GET /edits `waiting`). */
export function languageSummary(list) {
  const waiting = list?.waiting ?? {};
  const decided = statusText({ accepted: list?.counts?.accepted, rejected: list?.counts?.rejected });
  return [
    `${countText(list?.pages_waiting ?? 0, "page")} wait`,
    `${groupCount(MISTAKE, waiting[MISTAKE] ?? 0)} and ${groupCount(REWORDING, waiting[REWORDING] ?? 0)} waiting`,
    list?.counts?.accepted || list?.counts?.rejected ? decided : null,
  ]
    .filter(Boolean)
    .join(" · ");
}

/** A page's row badges in the list: how many mistakes and how many rewordings wait. */
export function languageRowBadges(page) {
  return [MISTAKE, REWORDING]
    .filter((group) => (page.waiting?.[group] ?? 0) > 0)
    .map((group) => ({ key: group, text: groupCount(group, page.waiting[group]), title: GROUP_WORDS[group].rowTitle, tone: GROUP_WORDS[group].tone }));
}

/** Whether an edit (of GET /edits/page `fixes`) shows its reviews: not before the readers ran
 *  (no reviews file), unless it was accepted in a reviewer's version. */
export function showsReviews(page, edit) {
  return page?.reviews_file !== false || Boolean(edit.model);
}

/** The still-proposed edits of a page (GET /edits/page) in `group`. */
function waitingIn(page, group) {
  return (page?.fixes ?? []).filter((edit) => edit.status === PROPOSED && edit.group === group);
}

/** How many still-proposed edits of a page (GET /edits/page) carry a warning (of `group` only,
 *  when one is named). */
export function warnedCount(page, group = null) {
  return (page?.fixes ?? []).filter((edit) => edit.status === PROPOSED && edit.warning && (group === null || edit.group === group)).length;
}

/** "Accept all mistakes": the still-proposed mistakes but those with a warning. */
export function acceptMistakes(page) {
  const waiting = waitingIn(page, MISTAKE).length;
  const warned = warnedCount(page, MISTAKE);
  const left = warned ? ` ${groupCount(MISTAKE, warned)} with a warning about numbers ${warned === 1 ? "is" : "are"} left for you to decide one by one.` : "";
  return {
    id: `${ACCEPT}:${MISTAKE}`,
    route: ACCEPT,
    group: MISTAKE,
    label: "Accept all mistakes",
    count: waiting - warned,
    primary: true,
    confirm: {
      title: `Accept ${groupCount(MISTAKE, waiting - warned)} on this page?`,
      text: `Each edit that still fits the page is made, in order; one that does not stays proposed. The rewordings are not touched. "Undo the last accept" puts the page back.${left}`,
      claims: [],
    },
  };
}

/** "Reject all rewordings": every still-proposed rewording, so the page no longer waits for them. */
export function rejectRewordings(page) {
  const count = waitingIn(page, REWORDING).length;
  return {
    id: `${REJECT}:${REWORDING}`,
    route: REJECT,
    group: REWORDING,
    label: "Reject all rewordings",
    count,
    primary: false,
    confirm: {
      title: `Reject ${groupCount(REWORDING, count)} on this page?`,
      text: `A reject cannot be undone: the sentences stay as they are, and ${count === 1 ? "this rewording is" : "these rewordings are"} not proposed again. The mistakes are not touched.`,
      claims: [],
    },
  };
}

/** A page's edits under their two headings, the mistakes first, each with its waiting count and
 *  its bulk action; a group with no edit on the page is not shown. */
export function languageSections(page) {
  const actions = { [MISTAKE]: acceptMistakes, [REWORDING]: rejectRewordings };
  return [MISTAKE, REWORDING]
    .map((group) => ({
      id: group,
      heading: `${GROUP_WORDS[group].heading} (${formatCount(waitingIn(page, group).length)} waiting)`,
      fixes: (page?.fixes ?? []).filter((edit) => edit.group === group),
      actions: [actions[group](page)],
    }))
    .filter((section) => section.fixes.length > 0);
}

/** The screen a phone shows: the chosen page only while the list still has it (a page whose
 *  edits a new run of step 11 dropped falls back to the list). */
export function phoneScreen(screen, list, pageId) {
  return screen === DETAIL_SCREEN && (list?.pages ?? []).some((page) => page.page_id === pageId) ? DETAIL_SCREEN : LIST_SCREEN;
}

/** What a decision's answer says in a toast. */
export function languageDecisionText(route, result) {
  const edits = (count) => countText(count, "edit");
  if (route === REJECT) return `${edits(result.rejected.length)} rejected`;
  const refused = Object.keys(result.refused ?? {}).length;
  const left = result.left?.length ?? 0;
  return [
    `${edits(result.accepted.length)} accepted`,
    refused && `${formatCount(refused)} could not be made (see why on each)`,
    left && `${formatCount(left)} with a warning left for you to decide one by one`,
  ]
    .filter(Boolean)
    .join("; ");
}

// What the Proofreading tool says and where it asks (GET /edits, /edits/page, POST /edits/accept
// | reject | undo | accept_version). The tool adds the reviews under each edit (`FixExtra`).
export const LANGUAGE_KIND = {
  route: "/edits",
  title: "Language edits",
  tab: "Pages",
  waitingSection: "Edits to decide",
  waitingTitle: "Pages whose language edits wait for a decision",
  overview:
    "Step 11 reads the text that was never proofread and proposes language edits; it changes no text. Each page shows its mistakes first: skim them and accept them all at once. Then its rewordings: accept the ones you like one by one, and reject the rest at once. Under each edit, what the orchestrator and the readers said of it, and any version of it they proposed. Each edit is checked again on the page as it stands when you accept it. A rejected edit leaves its sentence as it is and is not proposed again.",
  openLabel: "Open the first page with edits to decide",
  plainNote: "Each edit shows the paragraph it stands in, under the section it is in; a line at the side marks it. The grey text after it is the start of what follows on the page.",
  stored: { page: "page", item: "edit", doneOpen: "doneOpen" },
  emptyText: languageEmptyText,
  summary: languageSummary,
  rowBadges: (page) => [...languageRowBadges(page), ...reviewBadges(page)],
  kindLabel: languageKindLabel,
  sections: languageSections,
  pageActions: () => [],
  decisionText: languageDecisionText,
  pageNotes: reviewsProblemNotes,
  noun: "edit",
};
