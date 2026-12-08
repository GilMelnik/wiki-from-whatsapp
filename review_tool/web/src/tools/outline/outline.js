// Pure helpers of the Outline tool (no React): the rows of the outline (category dividers and
// pages), the "only marked" and title filters, the places a section can go on a target page,
// the request bodies of a preview and a move, and the wording of counts and of a preview.
// The server (step 8's section move) decides every move; these only shape requests and texts.

import { countText, formatCount } from "@shell";

export const TOOL_ID = "outline";
export const LEAD = "__lead";

/** "1,234 words · 5 claims". */
export function countsText({ words = 0, claims = 0 } = {}) {
  return `${countText(words, "word")} · ${countText(claims, "claim")}`;
}

/** The key of one unit of one page (the lead: heading null). */
export function unitKey(pageId, heading = null, parent = null) {
  return JSON.stringify([pageId, heading, parent]);
}

/** Whether a page has a section with a suggestion mark. */
export function isMarked(page) {
  return page.sections.some((section) => section.marks.length > 0);
}

/** The pages to show: only those with a mark when `markedOnly`; whose title, id or a heading
 *  holds `query`. */
export function shownPages(pages, { markedOnly = false, query = "" } = {}) {
  const wanted = query.trim().toLowerCase();
  return pages.filter((page) => {
    if (markedOnly && !isMarked(page)) return false;
    if (!wanted) return true;
    const texts = [page.title, page.id, ...page.sections.map((section) => section.heading)];
    return texts.some((text) => text.toLowerCase().includes(wanted));
  });
}

/** The outline's rows: a divider (the category path) whenever it changes, then the page. */
export function outlineRows(pages) {
  const rows = [];
  let previous = null;
  for (const page of pages) {
    const path = page.path.join(" › ");
    if (path !== previous) rows.push({ kind: "divider", key: `divider:${page.id}`, path: page.path });
    rows.push({ kind: "page", key: page.id, page });
    previous = path;
  }
  return rows;
}

/** The target pages a section of `sourceId` can go to, matching `query` (title or id). */
export function targetPages(pages, sourceId, query = "") {
  const wanted = query.trim().toLowerCase();
  return pages.filter(
    (page) => page.id !== sourceId && page.written && (!wanted || page.title.toLowerCase().includes(wanted) || page.id.includes(wanted))
  );
}

const quoted = (text) => `“${text}”`;

/** The places a `unit` ({level, subsections}) can go on `target` (its sections): each
 *  {value, label, place}. A ## with sub-sections cannot become a ###. */
export function placeOptions(target, unit) {
  const tops = target.sections.filter((section) => section.level === 2);
  const subs = target.sections.filter((section) => section.level === 3);
  const options = [
    { label: "At the end of the page", place: { at: "last" } },
    { label: "First, right after the lead", place: { at: "first" } },
    ...tops.map((section) => ({ label: `After the section ${quoted(section.heading)}`, place: { at: "after", heading: section.heading, parent: null } })),
  ];
  if (unit.level === 3 || !unit.subsections) {
    for (const section of tops) {
      options.push({ label: `Inside ${quoted(section.heading)}, at its end`, place: { at: "end_of", heading: section.heading, parent: null } });
      options.push({ label: `Inside ${quoted(section.heading)}, at its start`, place: { at: "start_of", heading: section.heading, parent: null } });
    }
    for (const section of subs) {
      options.push({ label: `After the sub-section ${quoted(section.heading)}`, place: { at: "after", heading: section.heading, parent: section.parent } });
    }
  }
  return options.map((option) => ({ ...option, value: JSON.stringify(option.place) }));
}

/** The option of `options` that is `place` (a suggestion's), else the first. */
export function optionOf(options, place) {
  if (!place) return options[0];
  const wanted = JSON.stringify({ at: place.at, ...(place.at === "first" || place.at === "last" ? {} : { heading: place.heading, parent: place.parent ?? null }) });
  return options.find((option) => option.value === wanted) ?? options[0];
}

/** The body of POST /preview and /move. */
export function moveBody(unit, targetId, place, acceptProblems = false) {
  return { source: unit.page_id, heading: unit.heading, parent: unit.parent ?? null, target: targetId, place, accept_problems: acceptProblems };
}

/** The body that moves a stored move's unit back (its `reverse`). */
export function reverseBody(reverse) {
  return { source: reverse.source, heading: reverse.unit.heading, parent: reverse.unit.parent, target: reverse.target, place: reverse.place };
}

/** The lines that say what a preview will do, in English (`titles`: page id → title). */
export function previewLines(plan, titles = {}) {
  const dropped = plan.sentences.filter((change) => change.after === null).length;
  const changed = plan.sentences.length - dropped;
  const lines = [`${countText(plan.claims.length, "claim")} and ${countText(plan.points.length, "point")} move with the section.`];
  if (dropped || changed) {
    lines.push(`Outside the section, on the page it leaves: ${countText(dropped, "sentence")} dropped (they cite only claims that move), ${countText(changed, "sentence")} kept without the marks of the claims that move.`);
  }
  if (plan.split_points.length) lines.push(`${countText(plan.split_points.length, "point")} with claims on both sides: each page keeps its own share of it.`);
  if (plan.unlinked) lines.push(`${countText(plan.unlinked, "link")} to the target page became plain text.`);
  if (plan.others.length) lines.push(`Other pages that mention a claim that moves keep their text: ${plan.others.map((id) => titles[id] ?? id).join(", ")}.`);
  if (plan.cut) lines.push("Cut: the text goes nowhere; step 8 writes the target page with these claims (a paid call).");
  return lines;
}

/** The new problems of a preview, one line per page: [{pageId, problems}]. */
export function newProblems(plan) {
  return Object.entries(plan.new_problems ?? {}).map(([pageId, problems]) => ({ pageId, problems }));
}

/** "2 waiting · 1 moved · 1 dismissed · 0 cannot be used". */
export function suggestionCounts(counts = {}) {
  const parts = [
    `${formatCount(counts.waiting ?? 0)} waiting`,
    `${formatCount(counts.moved ?? 0)} moved`,
    `${formatCount(counts.dismissed ?? 0)} dismissed`,
  ];
  if (counts.unusable) parts.push(`${formatCount(counts.unusable)} cannot be used`);
  return parts.join(" · ");
}
