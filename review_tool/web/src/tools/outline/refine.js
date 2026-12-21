// Pure helpers of the Outline tool's Refining view (no React): the refined sections step 10
// proposes, a second kind of proposal on the Fixes view's own code (FIXES_KIND, FixReviews.jsx,
// the shell's ProposalsPanel): its route (GET /refine, /refine/page, POST /refine/accept |
// reject | undo | accept_version | accept_sound), its words, the keys its choices are
// remembered under, each section's heading on its card, the facts of the model's ask above a
// page and the counts and confirmations in sections. Each section is drawn whole by the server
// (the step's change in it, the paragraphs it does not touch in grey), the claims it leaves out
// with their texts (GET /refine/page `claims`).

import { countText, formatCount } from "@shell";
import { decisionText, FIX_FILTERS, FIXES_KIND, fixPageActions, pageNotes, rowBadges } from "./fixes.js";

export const REFINE_NOUNS = { one: "section", many: "sections" };
const ROW_TITLE = "Refined sections that wait for a decision";

/** A refined section's heading on its card: its `##` heading in Hebrew, or "Opening" for the
 *  text before the first heading (section 0), with its number as the server's problems name
 *  it ("accept section 2 first"). */
export function sectionHeading(fix) {
  const label = `Section ${fix.section}`;
  return fix.section === 0 || !fix.heading ? { text: "Opening", english: true, label } : { text: fix.heading, english: false, label };
}

/** What the list says in one line when no page waits, else null. */
export function refineEmptyText(list) {
  if (!list) return null;
  if (!list.exists || !(list.pages ?? []).length) return "No refined sections: step 10 has proposed none yet.";
  if (list.pages_waiting === 0) return "No refined section waits: every one is accepted or rejected.";
  return null;
}

/** The facts of the model's latest ask of a page (GET /refine/page `ask`) in one line: the
 *  model, the words now and the target, how many sections it changed and left unchanged, and
 *  the language edits it dropped (null: no ask). */
export function askFacts(ask) {
  if (!ask) return null;
  const sections = ask.sections ?? 0;
  const changed = ask.proposals ?? sections - (ask.unchanged ?? 0);
  const words = ask.words ?? {};
  const parts = [
    `Refined by ${ask.model}`,
    `${countText(words.now ?? 0, "word")} now, target ${formatCount(words.target ?? 0)}`,
    `${formatCount(changed)} of ${countText(sections, "section")} changed, ${formatCount(Math.max(sections - changed, 0))} left unchanged`,
    ask.dropped_language > 0 && `${countText(ask.dropped_language, "waiting language edit")} dropped`,
  ];
  return parts.filter(Boolean).join(" · ");
}

/** The notes above a page's refined sections: the facts of the ask, each odd thing the model's
 *  answer held, then the reviews' notes (fixes.pageNotes, in sections). */
export function refineNotes(page) {
  const facts = askFacts(page.ask);
  return [
    ...(facts ? [{ tone: "plain", text: facts }] : []),
    ...(page.ask?.odd ?? []).map((line) => ({ tone: "warning", text: `In the model's answer: ${line}` })),
    ...pageNotes(page, REFINE_NOUNS),
  ];
}

// What the Refining view says and where it asks; everything else is the Fixes view's.
export const REFINE_KIND = {
  ...FIXES_KIND,
  route: "/refine",
  title: "Refined sections",
  tab: "Refining",
  waitingSection: "Sections to decide",
  waitingTitle: "Pages whose refined sections wait for a decision",
  overview:
    "Step 10 proposes small edits that make a page shorter and less repetitive. The edits of one section are one proposal: the whole section, the words it takes out struck through in red where they stand and the words it puts in green where they go. Nothing reaches a page until you accept a section; each one is checked again on the page as it stands.",
  openLabel: "Open the first page with sections to decide",
  plainNote: "Grey text is a paragraph of the section that the step leaves as it is. A line at the side marks each paragraph it changes; the line above the text names the section.",
  stored: { page: "refinePage", item: "refineSection", doneOpen: "refineDoneOpen" },
  emptyText: refineEmptyText,
  rowBadges: (page) => rowBadges(page, ROW_TITLE),
  pageActions: (page) => fixPageActions(page, REFINE_NOUNS),
  decisionText: (route, result) => decisionText(route, result, REFINE_NOUNS),
  filters: FIX_FILTERS,
  pageNotes: refineNotes,
  cardHeading: sectionHeading,
  accountingTitle: "The claims it leaves out:",
};
