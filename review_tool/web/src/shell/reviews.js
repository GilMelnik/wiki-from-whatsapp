// Pure helpers of the reviews of a proposal (no React), shared by every list of proposals
// that has them (the Outline's fixes and refined sections, the Proofreading tool's language
// edits; FixReviews.jsx draws them): who said what, the versions the reviewers proposed, how a
// version differs from the model's proposal, the badges of a page in the list and the note a
// page shows when its reviews cannot be read.

import { formatCount } from "./format.js";
import { accountingLines } from "./proposals.js";

// A review's verdict (GET <route>/page `reviews.shown[].verdict`): its word and its chip.
export const VERDICTS = {
  sound: { label: "Sound", badge: "badge-emerald" },
  minor: { label: "Small flaw", badge: "badge-amber" },
  fault: { label: "Fault", badge: "badge-rose" },
};
// The route of "Accept this version" (POST <route>/accept_version).
export const ACCEPT_VERSION = "accept_version";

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

/** The versions the reviewers of a proposal proposed, each once with every reviewer who
 *  proposed the same change (its `why` aside; a language edit's version comes with its
 *  `edits` too): [{key, by: [by], suggestion}] in the reviews' order. */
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

/** How a reviewer's version (`suggestion`) differs from the model's proposal (`model`; both
 *  with a fix's fields): `sameText` when its edits are the model's; its claim lines
 *  (proposals.accountingLines), each with `differs` when the model's proposal has no line of
 *  the same whole content; the model's lines it does not have (`dropped`); and whether any of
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

/** The badges of a page in the list (GET <route> `pages[].reviews`): how many of its waiting
 *  proposals are sound for every reviewer, carry a reviewer's version, have a "Fault", have no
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

/** The note above a page's proposals when its reviews file cannot be read (GET <route>/page
 *  `reviews_problem`), else none. */
export function reviewsProblemNotes(page) {
  return page.reviews_problem ? [{ tone: "warning", text: `The reviews cannot be shown: ${page.reviews_problem}` }] : [];
}
