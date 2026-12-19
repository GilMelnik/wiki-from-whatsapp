// Pure helpers of the Editor (no React): the owner edits a written page's text and deletes its
// references, then saves; the server (GET /pages, GET /page, POST /check, /save, /undo) checks
// and stores each save as the owner's own edit (backed up, undoable, restorable).
//
// A page (GET /page) comes as its sections (`{index, heading, text}`: the opening, then one per
// `##` heading; their texts joined are the page's body). The screen keeps the owner's DRAFTS by
// section index: a draft is the section's markdown as the owner typed it, or as it is once a
// reference was removed. `editedBody` joins the sections back with the drafts in place, so the
// server gets the whole new body and works out the differences itself. A section keeps the
// blank lines around it as they were; a draft left empty deletes the section.
//
// Each reference mark of a section is drawn as a chip numbered by its claim (`numberedMarks`
// tags every mark with its place in the section, `markAt` reads the tag back, `withoutMark`
// takes that one mark out).

import { countText, fixDrawing, fixLegendCounts, formatCount, PROPOSED } from "@shell";

export const TOOL_ID = "editor";
// What the Editor says once, quietly, about where a saved change goes.
export const BUILD_NOTE = "A saved change reaches the public site and the AI agents' copy of it at the next build of the site.";

const TAG = "~";
const MARK = /\[\^([^\]\s~]+)\]/g;

/** The pages whose title, id or place in the wiki holds `query` (all of them for an empty one). */
export function matchingPages(pages = [], query = "") {
  const words = query.trim().toLowerCase();
  if (!words) return pages;
  return pages.filter((page) => [page.title, page.page_id, ...(page.path ?? [])].some((text) => String(text ?? "").toLowerCase().includes(words)));
}

/** "312 words · 2 saves · 1 waiting proposal": a page's line in the list. */
export function pageLine(page) {
  return [
    countText(page.words ?? 0, "word"),
    page.saves ? countText(page.saves, "save") : null,
    page.waiting ? `${countText(page.waiting, "waiting proposal")}` : null,
    page.editable === false ? "cannot be edited now" : null,
  ]
    .filter(Boolean)
    .join(" · ");
}

/** The section's text with every mark tagged with its place among the section's marks
 *  (`[^g-1]` → `[^g-1~0]`), so a chip knows which mark it is. */
export function numberedMarks(text) {
  let index = 0;
  return String(text ?? "").replace(MARK, (match, id) => `[^${id}${TAG}${index++}]`);
}

/** A tagged mark's claim and place: {id, index}. */
export function markAt(tagged) {
  const at = tagged.lastIndexOf(TAG);
  return at < 0 ? { id: tagged, index: null } : { id: tagged.slice(0, at), index: Number(tagged.slice(at + 1)) };
}

/** `text` without its mark number `index` (in order, from 0); a space before it goes with it
 *  when punctuation, a space or the line's end follows. */
export function withoutMark(text, index) {
  const source = String(text ?? "");
  const match = [...source.matchAll(MARK)][index];
  if (!match) return source;
  const end = match.index + match[0].length;
  const start = source[match.index - 1] === " " && /^(?:[ .,;:!?)\]\n]|$)/.test(source.slice(end)) ? match.index - 1 : match.index;
  return source.slice(0, start) + source.slice(end);
}

/** The body of the page (`sections` of GET /page) with the `drafts` ({index: text}) in place;
 *  a draft keeps its section's blank lines around it, an empty one deletes the section. */
export function editedBody(sections = [], drafts = {}) {
  return sections
    .map((section) => {
      const draft = drafts[section.index];
      if (draft === undefined) return section.text;
      if (!draft.trim()) return "";
      const lead = section.text.match(/^\s*/)[0];
      const trail = section.text.match(/\s*$/)[0];
      return `${lead}${draft.trim()}${trail}`;
    })
    .join("");
}

/** The indexes of the sections whose draft differs from their text. */
export function changedSections(sections = [], drafts = {}) {
  return sections.filter((section) => drafts[section.index] !== undefined && drafts[section.index].trim() !== section.text.trim()).map((section) => section.index);
}

/** The drafts the browser kept for a page (`stored`: {pageId: {digest, drafts}}), only when they
 *  were made on the page as it is (its digest); else none. */
export function draftsFor(stored, page) {
  const kept = stored?.[page?.page_id];
  return kept && kept.digest === page.digest ? kept.drafts : {};
}

/** A change (POST /check, or a save of the history) as the shell draws a proposed fix:
 *  {passages, edits} (fixDrawing). */
export function changeDrawing(change) {
  return fixDrawing({ status: PROPOSED, passages: change?.passages ?? [], undrawn: change?.undrawn ?? [] });
}

/** The legend's counts of a change (the shell's fixLegendCounts). */
export function changeLegend(change) {
  return fixLegendCounts({ fixes: [{ status: PROPOSED, passages: change?.passages ?? [], undrawn: change?.undrawn ?? [] }] });
}

/** The save button's words for a checked change: none when it is refused, "Save anyway" when
 *  it has warnings. */
export function saveLabel(check, restore = false) {
  if (!check || check.refused?.length) return null;
  const word = restore ? "Restore" : "Save";
  return check.warnings?.length ? `${word} anyway` : word;
}

/** What happens to a claim a change takes off the page or brings back (POST /check `leaving`,
 *  `returning`). */
export function leavingText(move) {
  if (move.mark === "back") return "Its reference comes back, and the claim goes back to its point.";
  if (move.mark === "told") return "Its point is told again: the claim goes back to it.";
  if (move.mark === "untold") return "No sentence tells its point any more: left out of the page, by your decision.";
  if (move.role === "main") return "Its last reference goes: left out of the page, by your decision.";
  return "Its last reference on this page goes (it is told on its own page).";
}

/** "Section › Sub-section" of each place a warning names, or nothing. */
export function warningPlaces(warning) {
  return (warning.where ?? []).map((where) => (where.length ? where.join(" › ") : "Opening"));
}

/** What a save's answer says in a toast. */
export function savedText(result) {
  const leaving = result.leaving?.length ?? 0;
  return [result.save ? `Saved (${result.save})` : "Saved", leaving && `${countText(leaving, "claim")} left the page`].filter(Boolean).join("; ");
}

/** The line under a save of the history: when, and what it was. */
export function historyLine(entry, when) {
  const parts = [when, entry.kind === "restore" ? `restores ${entry.restores}` : null, countText(entry.edits?.length ?? 0, "change")];
  if (entry.status === "undone") parts.push("undone");
  return parts.filter(Boolean).join(" · ");
}

/** The claims a save of the history took off the page, each with its statement (`claims`: GET
 *  /page `claims`). */
export function tookOff(entry, claims = {}) {
  return (entry.claims ?? []).filter((move) => move.mark === "gone" || move.mark === "untold").map((move) => ({ ...move, statement: claims[move.claim]?.statement ?? null }));
}

/** "3 sections changed" for the button that reviews the changes. */
export function changedText(count) {
  return `${formatCount(count)} ${count === 1 ? "section" : "sections"} changed`;
}
