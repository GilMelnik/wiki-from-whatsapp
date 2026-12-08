import assert from "node:assert/strict";
import { test } from "node:test";
import { blocks, inline } from "../src/tools/outline/markdown.js";
import {
  countsText,
  headingHasText,
  movedKind,
  acceptKey,
  moveBody,
  newProblems,
  optionOf,
  paragraphBody,
  paragraphRuns,
  paragraphRun,
  placeOptions,
  readsByParagraph,
  previewLines,
  shownPages,
  splitMarks,
  storeBody,
  suggestionCounts,
  targetPages,
  unitKey,
} from "../src/tools/outline/outline.js";

const section = (heading, level = 2, parent = null, marks = []) => ({ heading, level, parent, marks, words: 10, claims: 1, subsections: 0 });
const PAGES = [
  { id: "a", title: "סוכנויות", path: ["לפני", "בחירה"], written: true, due: false, sections: [section("פרק", 2, null, [{ target_page_id: "b" }]), section("תת", 3, "פרק")] },
  { id: "b", title: "עלויות", path: ["לפני", "בחירה"], written: true, due: false, sections: [section("מחירים")] },
  { id: "c", title: "מרפאות", path: ["במהלך", "רפואי"], written: false, due: false, sections: [] },
];

test("pages are found by title, id or heading", () => {
  assert.deepEqual(shownPages(PAGES, { query: "מחיר" }).map((page) => page.id), ["b"]);
  assert.deepEqual(shownPages(PAGES, { query: "C" }).map((page) => page.id), ["c"]);
  assert.equal(shownPages(PAGES, { query: " " }), PAGES);
});

test("a section can move to any other written page", () => {
  assert.deepEqual(targetPages(PAGES, "a").map((page) => page.id), ["b"]);
  assert.deepEqual(targetPages(PAGES, "b", "סוכ").map((page) => page.id), ["a"]);
});

test("the places on a target follow the level of the section", () => {
  const sub = placeOptions(PAGES[0], { level: 3, subsections: 0 }).map((option) => option.place);
  assert.deepEqual(sub, [
    { at: "last" },
    { at: "first" },
    { at: "after", heading: "פרק", parent: null },
    { at: "end_of", heading: "פרק", parent: null },
    { at: "start_of", heading: "פרק", parent: null },
    { at: "after", heading: "תת", parent: "פרק" },
  ]);
  // a ## with sub-sections stays a ##
  assert.deepEqual(
    placeOptions(PAGES[0], { level: 2, subsections: 2 }).map((option) => option.place.at),
    ["last", "first", "after"]
  );
  const options = placeOptions(PAGES[0], { level: 3, subsections: 0 });
  assert.equal(optionOf(options, { at: "end_of", heading: "פרק" }).place.at, "end_of");
  assert.equal(optionOf(options, { at: "after", heading: "אין" }), options[0]);
  assert.equal(optionOf(options, null), options[0]);
});

test("the request bodies of a preview and of the previewed move", () => {
  const unit = { page_id: "a", heading: "תת", parent: "פרק" };
  assert.deepEqual(moveBody(unit, "b", { at: "last" }), {
    source: "a", heading: "תת", parent: "פרק", target: "b", place: { at: "last" }, accept_problems: false,
  });
  assert.deepEqual(storeBody({ source: "a" }, { digest: "d1" }, true), { source: "a", digest: "d1", accept_problems: true });
  assert.equal(unitKey("a", "תת", "פרק"), '["a","תת","פרק"]');
});

test("a paragraph move names its blocks and the heading as typed", () => {
  const unit = { page_id: "a", heading: "פרק", parent: null };
  const paragraphs = [{ id: "p-1" }, { id: "p-2" }, { id: "p-3" }];
  const paragraph = paragraphBody(paragraphs, 1, 2, "  כותרת חדשה ");
  assert.deepEqual(paragraph, { blocks: ["p-2", "p-3"], heading: "כותרת חדשה" });
  assert.deepEqual(moveBody(unit, "b", { at: "first" }, paragraph), {
    source: "a", heading: "פרק", parent: null, target: "b", place: { at: "first" }, paragraph, accept_problems: false,
  });
  assert.equal("paragraph" in moveBody(unit, "b", { at: "first" }), false);
  assert.equal(movedKind({ paragraph }), "paragraph");
  assert.equal(headingHasText("כותרת"), true);
  assert.equal(headingHasText("2025"), true);
  assert.equal(headingHasText("\u200b\u200f\ufeff  "), false);
  assert.equal(headingHasText(" - "), false);
  assert.equal(movedKind({ unit: {} }), "section");
  // a suggestion's run starts at its first block; a chosen paragraph is found by its block id
  assert.deepEqual(paragraphRun(paragraphs, null, { blocks: ["p-2", "p-3"] }), { index: 1, count: 2 });
  assert.deepEqual(paragraphRun(paragraphs, paragraphs[2].id, null), { index: 2, count: 1 });
  assert.deepEqual(paragraphRun(paragraphs, paragraphs[2].id, { target_page_id: "b" }), { index: 2, count: 1 });
  // a block the section no longer holds (another move changed it): nothing to start from
  assert.equal(paragraphRun(paragraphs, "p-gone", null), null);
  assert.equal(paragraphRun(paragraphs, null, { blocks: ["p-gone"] }), null);
});

test("a section's paragraphs carry the suggestion whose run holds them", () => {
  const whole = { target_page_id: "b" };
  const run = { blocks: ["p-2", "p-3"], new_heading: "כותרת" };
  const stale = { blocks: ["p-3", "p-1"] };
  assert.deepEqual(splitMarks([whole, run, stale]), { unit: [whole], paragraph: [run, stale] });
  const runs = paragraphRuns([{ id: "p-1" }, { id: "p-2" }, { id: "p-3" }, { id: "p-4" }], [run, stale]);
  assert.deepEqual(
    runs.map(({ mark, rows }) => [mark?.new_heading ?? null, rows.map((row) => row.index)]),
    [
      [null, [0]],
      ["כותרת", [1, 2]],
      [null, [3]],
    ]
  );
  assert.deepEqual(paragraphRuns(undefined, [run]), []);
  // a section whose one paragraph is all its text moves only whole
  assert.equal(readsByParagraph({ paragraphs: [{ id: "p-1" }], after: "" }), false);
  assert.equal(readsByParagraph({ paragraphs: [{ id: "p-1" }], after: "### תת\n" }), true);
  assert.equal(readsByParagraph({ paragraphs: [{ id: "p-1" }, { id: "p-2" }], after: "" }), true);
  assert.equal(readsByParagraph({ paragraphs: [], after: "" }), false);
  assert.equal(readsByParagraph(undefined), false);
});

test("the preview says what moves and what changes outside the section", () => {
  const plan = {
    claims: ["g-1", "g-2"], points: [{}], split_points: [{}], unlinked: 1, others: ["c"], cut: false,
    sentences: [{ before: "x", after: "x0", unreferenced: true }, { before: "y", after: "z", unreferenced: false }],
    new_problems: { b: ["one"] },
  };
  assert.deepEqual(previewLines(plan), [
    "2 claims and 1 point move with the section.",
    "Outside the section, on the page it leaves, every word stays: 2 sentences lose a reference, 1 of them left without any.",
    "1 point with claims on both sides: each page keeps its own share of it.",
    "1 link to the target page became plain text.",
  ]);
  assert.deepEqual(newProblems(plan), [{ pageId: "b", problems: ["one"] }]);
  assert.match(previewLines({ ...plan, sentences: [], split_points: [], unlinked: 0, others: [], cut: true }).at(-1), /Cut/);
  const paragraphPlan = { ...plan, request: { paragraph: { blocks: ["p-1"], heading: "כ" } } };
  assert.equal(previewLines(paragraphPlan)[0], "2 claims and 1 point move with the paragraph.");
  assert.match(previewLines(paragraphPlan)[1], /^Outside the paragraph, on the page it leaves/);
});

test("counts are worded", () => {
  assert.equal(countsText({ words: 1, claims: 2 }), "1 word · 2 claims");
  assert.equal(suggestionCounts({ waiting: 2, moved: 1, dismissed: 0, unusable: 0 }), "2 waiting · 1 moved · 0 dismissed");
  assert.equal(suggestionCounts({ unusable: 1 }), "0 waiting · 0 moved · 0 dismissed · 1 cannot be used");
});

test("a page's markdown becomes headings, paragraphs and lists", () => {
  const text = "פתיח.\nהמשך.\n\n## כותרת\n\n- אחד\n- שניים\n  עוד\n\n1. ראשון\n\n> ציטוט\n\n```\n## קוד\n```\n";
  assert.deepEqual(blocks(text), [
    { type: "paragraph", text: "פתיח. המשך." },
    { type: "heading", level: 2, text: "כותרת" },
    { type: "list", ordered: false, items: ["אחד", "שניים עוד"] },
    { type: "list", ordered: true, items: ["ראשון"] },
    { type: "quote", text: "ציטוט" },
    { type: "code", text: "## קוד" },
  ]);
});

test("marks, links and emphasis inside a line", () => {
  assert.deepEqual(inline("א.[^g-1a2b] ראו [[costs|עלויות]], [[costs]], [[label:usa]], [x](https://e.x), **ב** ו*ג*.", { costs: "כותרת" }), [
    { type: "text", text: "א." },
    { type: "mark", id: "g-1a2b" },
    { type: "text", text: " ראו " },
    { type: "link", kind: "page", target: "costs", text: "עלויות" },
    { type: "text", text: ", " },
    { type: "link", kind: "page", target: "costs", text: "כותרת" },
    { type: "text", text: ", " },
    { type: "link", kind: "label", target: "usa", text: "usa" },
    { type: "text", text: ", " },
    { type: "link", kind: "url", target: "https://e.x", text: "x" },
    { type: "text", text: ", " },
    { type: "bold", text: "ב" },
    { type: "text", text: " ו" },
    { type: "italic", text: "ג" },
    { type: "text", text: "." },
  ]);
});

test("a tick of Move anyway holds only for the problems it was given for", () => {
  const plan = { new_problems: { a: ["one"] } };
  assert.equal(acceptKey("body", plan), acceptKey("body", { new_problems: { a: ["one"] } }));
  assert.notEqual(acceptKey("body", plan), acceptKey("body", { new_problems: { a: ["two"] } }));
  assert.notEqual(acceptKey("body", plan), acceptKey("other", plan));
  assert.equal(acceptKey("body", null), acceptKey("body", { new_problems: {} }));
});
