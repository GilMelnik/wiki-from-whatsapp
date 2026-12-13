// Pure helpers of the Outline tool's Language list (no React): the language edits step 10
// proposes, each drawn by the Fixes list's code (fixes.js, FixesPanel.jsx) with these words.
// The server (GET /language, GET /language/page) gives each edit in the shape of a fix of one
// edit, its paragraph alone, whether it can be accepted now and, when the numbers it keeps
// stand in another order, its `warning`; "Accept all" leaves the edits with a warning for the
// owner to decide one by one.

import { countText, formatCount } from "@shell";
import { pageCounts, PROPOSED } from "./fixes.js";

const KIND_LABELS = {
  calque: "Calque",
  loanword: "Loanword",
  grammar: "Grammar",
  heavy: "Heavy phrasing",
  other: "Other",
};

/** The short word of a language edit's kind (its own name when the tool does not know it). */
export function languageKindLabel(kind) {
  return KIND_LABELS[kind] ?? kind;
}

/** What the Language list says in one line when no page waits, else null. */
export function languageEmptyText(list) {
  if (!list) return null;
  if (!list.exists) return "No language edits: step 10 has proposed none yet.";
  if (list.pages_waiting === 0) return "No language edit waits: every proposed edit is accepted or rejected.";
  return null;
}

/** How many still-proposed edits of a page (GET /language/page) carry a warning. */
export function warnedCount(page) {
  return (page?.fixes ?? []).filter((edit) => edit.status === PROPOSED && edit.warning).length;
}

/** How many still-proposed edits "Accept all" takes on a page: those with no warning. */
export function languageAcceptAllCount(page) {
  return pageCounts(page).proposed - warnedCount(page);
}

/** The numbers of an edit's warning in their old and new order, as two lines of text. */
export function warningLines(warning) {
  return { old: (warning?.old ?? []).join(" · "), new: (warning?.new ?? []).join(" · ") };
}

/** What the confirmation of "Accept all" / "Reject all" says: {title, text, claims}. */
export function languageConfirmText(route, page) {
  const proposed = pageCounts(page).proposed;
  const edits = (count) => countText(count, "edit");
  if (route === "accept") {
    const warned = warnedCount(page);
    const left = warned
      ? ` ${edits(warned)} with a warning about numbers ${warned === 1 ? "is" : "are"} left for you to decide one by one.`
      : "";
    return {
      title: `Accept ${edits(proposed - warned)} on this page?`,
      text: `Each edit that still fits the page is made, in order; one that does not stays proposed. "Undo the last accept" puts the page back.${left}`,
      claims: [],
    };
  }
  return {
    title: `Reject ${edits(proposed)} on this page?`,
    text: `A reject cannot be undone: the sentences stay as they are, and ${proposed === 1 ? "this edit is" : "these edits are"} not proposed again.`,
    claims: [],
  };
}

/** What a decision's answer says in a toast. */
export function languageDecisionText(route, result) {
  const edits = (count) => countText(count, "edit");
  if (route === "reject") return `${edits(result.rejected.length)} rejected`;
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

// What the Language view says and where it asks (GET /language, /language/page, POST
// /language/accept | reject | undo); the Fixes view's own words are fixes.js's FIXES_KIND.
export const LANGUAGE_KIND = {
  route: "/language",
  title: "Language edits",
  tab: "Language",
  waitingSection: "Edits to decide",
  waitingTitle: "Pages whose language edits wait for a decision",
  rowTitle: "Language edits that wait for a decision",
  overview:
    "Step 10 reads the text that was never proofread and proposes language edits; it changes no text. Each edit is checked again on the page as it stands when you accept it. A rejected edit leaves its sentence as it is and is not proposed again.",
  openLabel: "Open the first page with edits to decide",
  plainNote: "Each edit shows the paragraph it stands in, under the section it is in; a line at the side marks it.",
  stored: { page: "languagePage", item: "languageEdit", doneOpen: "languageDoneOpen" },
  emptyText: languageEmptyText,
  kindLabel: languageKindLabel,
  confirmText: languageConfirmText,
  decisionText: languageDecisionText,
  acceptAllCount: languageAcceptAllCount,
};
