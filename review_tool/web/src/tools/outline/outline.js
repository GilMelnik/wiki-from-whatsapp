// Pure helpers of the Outline tool (no React): the title filter of the pages, the
// headings around a unit, the places a section can go on a target page,
// a section's paragraphs with the suggestions that name them, the request bodies of a preview
// and a move, and the wording of counts and of a preview. The server (step 9's section move)
// decides every move; these only shape requests and texts.

import { countText, formatCount } from "@shell";

export const TOOL_ID = "outline";
export const LEAD = "__lead";
// A paragraph arrives as a section without sub-sections: every place is open to it.
export const AS_PARAGRAPH = { level: 3, subsections: 0 };

/** "1,234 words · 5 claims". */
export function countsText({ words = 0, claims = 0 } = {}) {
  return `${countText(words, "word")} · ${countText(claims, "claim")}`;
}

/** The key of one unit of one page (the lead: heading null). */
export function unitKey(pageId, heading = null, parent = null) {
  return JSON.stringify([pageId, heading, parent]);
}

/** A section's marks that name the whole section (`unit`) and those that name one of its
 *  paragraphs (`paragraph`: the mark has `blocks`). */
export function splitMarks(marks = []) {
  return { unit: marks.filter((mark) => !mark.blocks), paragraph: marks.filter((mark) => mark.blocks) };
}

/** Whether a section (the /unit answer) is shown paragraph by paragraph, each movable alone:
 *  not when its one paragraph is all its text (moving it is moving the section). */
export function readsByParagraph(unit) {
  return Boolean(unit?.paragraphs?.length > 1 || (unit?.paragraphs?.length === 1 && unit.after));
}

/** The paragraphs of a section as runs to show: [{mark, rows: [{paragraph, index}]}]; `mark`
 *  is the waiting paragraph suggestion whose blocks the run is (null: one paragraph no
 *  suggestion names). */
export function paragraphRuns(paragraphs = [], marks = []) {
  const ids = paragraphs.map((paragraph) => paragraph.id);
  const owner = new Map();
  for (const mark of marks) {
    const first = ids.indexOf(mark.blocks?.[0]);
    if (first < 0 || mark.blocks.some((id, offset) => ids[first + offset] !== id)) continue;
    mark.blocks.forEach((id, offset) => owner.set(first + offset, mark));
  }
  const runs = [];
  paragraphs.forEach((paragraph, index) => {
    const mark = owner.get(index) ?? null;
    const last = runs[runs.length - 1];
    if (mark && last?.mark === mark) last.rows.push({ paragraph, index });
    else runs.push({ mark, rows: [{ paragraph, index }] });
  });
  return runs;
}

/** Where a paragraph move starts and how many blocks it takes: a suggestion's run (from its
 *  first block), else the paragraph whose block id is `blockId`, alone; null when the
 *  section no longer holds that block (the section changed since it was chosen). */
export function paragraphRun(paragraphs, blockId, suggestion = null) {
  const first = paragraphs.findIndex((paragraph) => paragraph.id === (suggestion?.blocks?.[0] ?? blockId));
  if (first < 0) return null;
  return { index: first, count: suggestion?.blocks?.length ?? 1 };
}

/** Whether a typed heading has something to read: a letter or a digit (the server refuses a
 *  heading of only spaces, marks of direction or zero-width characters). */
export function headingHasText(text) {
  return /[\p{L}\p{N}]/u.test(text ?? "");
}

/** The request's paragraph: the ids of `count` blocks from `index`, and the heading as typed
 *  (trimmed). */
export function paragraphBody(paragraphs, index, count, heading) {
  return { blocks: paragraphs.slice(index, index + count).map((paragraph) => paragraph.id), heading: heading.trim() };
}

/** The pages whose title, id or a heading holds `query`. */
export function shownPages(pages, { query = "" } = {}) {
  const wanted = query.trim().toLowerCase();
  if (!wanted) return pages;
  return pages.filter((page) => [page.title, page.id, ...page.sections.map((section) => section.heading)].some((text) => text.toLowerCase().includes(wanted)));
}

/** The units right before and after a unit of a page's outline (`sections`, in order): the
 *  headings around it. After a ## comes the next unit outside its sub-sections. */
export function neighbours(sections, heading, parent = null) {
  const index = sections.findIndex((section) => section.heading === heading && (section.parent ?? null) === (parent ?? null));
  if (index < 0) return { before: null, after: null };
  const unit = sections[index];
  const after = sections.slice(index + 1).find((section) => !(unit.level === 2 && section.level === 3 && section.parent === unit.heading));
  return { before: sections[index - 1] ?? null, after: after ?? null };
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

/** The body of POST /preview and /move; `paragraph` ({blocks, heading}): move only that
 *  paragraph of the section, as a new section with that heading. */
export function moveBody(unit, targetId, place, paragraph = null) {
  return {
    source: unit.page_id,
    heading: unit.heading,
    parent: unit.parent ?? null,
    target: targetId,
    place,
    ...(paragraph ? { paragraph } : {}),
    accept_problems: false,
  };
}

/** What a tick of "Move anyway" was given for: this request and these new problems. A new
 *  plan of the same request with other problems (a preview again after a refused move) does
 *  not carry the tick. */
export function acceptKey(bodyKey, plan) {
  return `${bodyKey}|${JSON.stringify(plan?.new_problems ?? {})}`;
}

/** The body of POST /move: the previewed move, with the preview's digest. */
export function storeBody(body, plan, acceptProblems) {
  return { ...body, digest: plan.digest, accept_problems: acceptProblems };
}

/** What a move request moves, in English: "section" or "paragraph". */
export function movedKind(request) {
  return request?.paragraph ? "paragraph" : "section";
}

/** The lines that say what a preview will do, in English. */
export function previewLines(plan) {
  const bare = plan.sentences.filter((change) => change.unreferenced).length;
  const kind = movedKind(plan.request);
  const lines = [`${countText(plan.claims.length, "claim")} and ${countText(plan.points.length, "point")} move with the ${kind}.`];
  if (plan.sentences.length) {
    lines.push(`Outside the ${kind}, on the page it leaves, every word stays: ${countText(plan.sentences.length, "sentence")} lose${plan.sentences.length === 1 ? "s" : ""} a reference, ${formatCount(bare)} of them left without any.`);
  }
  if (plan.split_points.length) lines.push(`${countText(plan.split_points.length, "point")} with claims on both sides: each page keeps its own share of it.`);
  if (plan.unlinked) lines.push(`${countText(plan.unlinked, "link")} to the target page became plain text.`);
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

/** How many fixes and suggested moves are of the last update (GET /outline's suggestions and
 * GET /fixes), for the filter's count; null before either is loaded. */
export function updatedCount(outline, fixes) {
  if (!outline && !fixes) return null;
  return (outline?.suggestions?.updated ?? 0) + (fixes?.updated ?? 0);
}
