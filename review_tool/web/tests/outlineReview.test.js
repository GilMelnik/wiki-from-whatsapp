import assert from "node:assert/strict";
import { test } from "node:test";
import { blocks, inline } from "../src/tools/outline/markdown.js";
import {
  countsText,
  isMarked,
  moveBody,
  newProblems,
  optionOf,
  outlineRows,
  placeOptions,
  previewLines,
  reverseBody,
  shownPages,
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

test("the outline puts a category divider before each new category", () => {
  assert.deepEqual(
    outlineRows(PAGES).map((row) => (row.kind === "divider" ? row.path.join("/") : row.page.id)),
    ["לפני/בחירה", "a", "b", "במהלך/רפואי", "c"]
  );
});

test("only marked pages, and pages found by title, id or heading", () => {
  assert.equal(isMarked(PAGES[0]), true);
  assert.deepEqual(shownPages(PAGES, { markedOnly: true }).map((page) => page.id), ["a"]);
  assert.deepEqual(shownPages(PAGES, { query: "מחיר" }).map((page) => page.id), ["b"]);
  assert.deepEqual(shownPages(PAGES, { query: "C" }).map((page) => page.id), ["c"]);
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

test("the request bodies of a move and of moving it back", () => {
  const unit = { page_id: "a", heading: "תת", parent: "פרק" };
  assert.deepEqual(moveBody(unit, "b", { at: "last" }), {
    source: "a", heading: "תת", parent: "פרק", target: "b", place: { at: "last" }, accept_problems: false,
  });
  const reverse = { source: "b", unit: { heading: "תת", parent: null }, target: "a", place: { at: "start_of", heading: "פרק", parent: null } };
  assert.deepEqual(reverseBody(reverse), { source: "b", heading: "תת", parent: null, target: "a", place: reverse.place });
  assert.equal(unitKey("a", "תת", "פרק"), '["a","תת","פרק"]');
});

test("the preview says what moves and what changes outside the section", () => {
  const plan = {
    claims: ["g-1", "g-2"], points: [{}], split_points: [{}], unlinked: 1, others: ["c"], cut: false,
    sentences: [{ before: "x", after: null }, { before: "y", after: "z" }],
    new_problems: { b: ["one"] },
  };
  assert.deepEqual(previewLines(plan), [
    "2 claims and 1 point move with the section.",
    "Outside the section, on the page it leaves: 1 sentence dropped (they cite only claims that move), 1 sentence kept without the marks of the claims that move.",
    "1 point with claims on both sides: each page keeps its own share of it.",
    "1 link to the target page became plain text.",
    "Other pages that mention a claim that moves keep their text: c.",
  ]);
  assert.deepEqual(newProblems(plan), [{ pageId: "b", problems: ["one"] }]);
  assert.match(previewLines({ ...plan, sentences: [], split_points: [], unlinked: 0, others: [], cut: true }).at(-1), /Cut/);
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
