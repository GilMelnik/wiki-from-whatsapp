import assert from "node:assert/strict";
import { test } from "node:test";
import { legendCounts, shownParts } from "../src/tools/outline/changes.js";
import { blocks, CHANGE_CLOSE, CHANGE_OPEN, inline, unmarked } from "../src/tools/outline/markdown.js";
import { neighbours } from "../src/tools/outline/outline.js";
import {
  findItem,
  foldOf,
  foldText,
  initialView,
  itemKey,
  nextAfterDecision,
  pageMarkCount,
  pageSizeText,
  shownScreen,
  suggestionRows,
  toggledFolds,
  waitingNeighbour,
} from "../src/tools/outline/selection.js";

// Synthetic suggestions: two groups, waiting and decided items mixed in file order.
const item = (heading, state, extra = {}) => ({ page_id: "a", heading, parent: null, target_page_id: "b", state, ...extra });
const SUGGESTIONS = {
  exists: true,
  counts: { waiting: 3, moved: 1, dismissed: 1, unusable: 0 },
  groups: [
    { id: "ss-01", title: "First", why: "w", items: [item("א", "moved"), item("ב", "waiting"), item("ג", "dismissed"), item("ד", "waiting", { blocks: ["p-1"], new_heading: "חדש" })] },
    { id: "ss-02", title: "Second", why: "w", items: [item("ה", "waiting")] },
  ],
};
const key = (heading, blocks = null) => itemKey({ page_id: "a", heading, parent: null, blocks });

test("an item's key names its unit and, for a paragraph, its blocks", () => {
  assert.equal(key("ב"), JSON.stringify(["a", "ב", null, null]));
  assert.equal(itemKey({ page_id: "a", heading: "ד", blocks: ["p-1"] }), JSON.stringify(["a", "ד", null, ["p-1"]]));
  assert.equal(findItem(SUGGESTIONS, key("ה")).group.id, "ss-02");
  assert.equal(findItem(SUGGESTIONS, "nothing"), null);
});

test("the list shows each group's waiting items first and folds the others away", () => {
  const rows = suggestionRows(SUGGESTIONS);
  assert.deepEqual(
    rows.map((row) => (row.kind === "fold" ? `fold ${row.count}` : row.item.heading)),
    ["ב", "ד", "fold 2", "ה"]
  );
  assert.equal(rows[0].section, "First · 2 waiting");
  assert.equal(rows[3].section, "Second · 1 waiting");
  assert.equal(foldText(SUGGESTIONS.groups[0]), "1 moved · 1 dismissed");
  const open = suggestionRows(SUGGESTIONS, ["ss-01"]);
  assert.deepEqual(
    open.map((row) => (row.kind === "fold" ? `fold ${row.open}` : row.item.heading)),
    ["ב", "ד", "fold true", "א", "ג", "ה"]
  );
  assert.equal(foldOf(rows[2].key), "ss-01");
  assert.equal(foldOf(key("ב")), null);
  assert.deepEqual(toggledFolds([], "ss-01"), ["ss-01"]);
  assert.deepEqual(toggledFolds(["ss-01", "ss-02"], "ss-01"), ["ss-02"]);
  assert.deepEqual(suggestionRows(null), []);
});

test("previous and next step through the waiting suggestions in file order", () => {
  assert.equal(waitingNeighbour(SUGGESTIONS, key("ב"), 1), key("ד", ["p-1"]));
  assert.equal(waitingNeighbour(SUGGESTIONS, key("ד", ["p-1"]), 1), key("ה"));
  assert.equal(waitingNeighbour(SUGGESTIONS, key("ה"), 1), null);
  assert.equal(waitingNeighbour(SUGGESTIONS, key("ב"), -1), null);
  // from a decided item, its place in the order still counts
  assert.equal(waitingNeighbour(SUGGESTIONS, key("ג"), -1), key("ב"));
  // no item chosen: the first waiting one
  assert.equal(waitingNeighbour(SUGGESTIONS, null, 1), key("ב"));
  assert.equal(waitingNeighbour(SUGGESTIONS, null, -1), null);
});

test("after a move or a dismissal the next waiting suggestion shows, else the one before", () => {
  const moved = structuredClone(SUGGESTIONS);
  moved.groups[0].items[1].state = "moved";
  assert.equal(nextAfterDecision(moved, key("ב")), key("ד", ["p-1"]));
  moved.groups[1].items[0].state = "dismissed";
  assert.equal(nextAfterDecision(moved, key("ה")), key("ד", ["p-1"]));
  moved.groups[0].items[3].state = "moved";
  assert.equal(nextAfterDecision(moved, key("ד", ["p-1"])), null);
});

test("the list opens on the suggestions while any waits, else on the pages", () => {
  assert.equal(initialView(SUGGESTIONS), "suggestions");
  assert.equal(initialView({ counts: { waiting: 0 } }), "pages");
  assert.equal(initialView(null), "pages");
});

test("a page row says its size and how many suggestions name it", () => {
  const page = { written: true, words: 1200, sections: [{ marks: [{}, {}] }, { marks: [] }] };
  assert.equal(pageMarkCount(page), 2);
  assert.equal(pageSizeText(page), "2 sections · 1,200 words");
  assert.equal(pageSizeText({ written: false, sections: [] }), "Not written yet");
});

test("the headings around a unit skip a section's own sub-sections", () => {
  const sections = [
    { level: 2, heading: "א", parent: null },
    { level: 3, heading: "א1", parent: "א" },
    { level: 2, heading: "ב", parent: null },
  ];
  assert.deepEqual(neighbours(sections, "א"), { before: null, after: sections[2] });
  assert.deepEqual(neighbours(sections, "א1", "א"), { before: sections[0], after: sections[2] });
  assert.deepEqual(neighbours(sections, "ב"), { before: sections[1], after: null });
  assert.deepEqual(neighbours(sections, "אין"), { before: null, after: null });
});

const marked = (letter, text) => `${CHANGE_OPEN}${letter}${text}${CHANGE_CLOSE}`;

test("the changes a preview marks are read as highlighted pieces with their words", () => {
  const sentence = marked("L", `משפט.${marked("G", "[^g-2]")}[^g-1]`);
  assert.deepEqual(inline(`לפני ${sentence} אחרי`), [
    { type: "text", text: "לפני " },
    { type: "text", text: "משפט.", changes: ["loses"] },
    { type: "mark", id: "g-2", changes: ["loses", "gone"] },
    { type: "mark", id: "g-1", changes: ["loses"] },
    { type: "label", change: "loses" },
    { type: "text", text: " אחרי" },
  ]);
  assert.deepEqual(inline(marked("B", "בלי.")).map((piece) => [piece.type, piece.changes ?? piece.change]), [
    ["text", ["bare"]],
    ["label", "bare"],
  ]);
  assert.deepEqual(inline(`ראו ${marked("U", "מרפאות")}.`)[1], { type: "text", text: "מרפאות", changes: ["unlinked"] });
  // the marks never break a list or a quote, and code shows none
  assert.deepEqual(blocks(`- ${marked("L", "פריט.[^g-1]")}\n> ${marked("B", "ציטוט.")}\n\n\`\`\`\n${marked("U", "x")}\n\`\`\`\n`).map((block) => block.type), ["list", "quote", "code"]);
  assert.equal(blocks(`\`\`\`\n${marked("U", "x")}\n\`\`\``)[0].text, "x");
  assert.equal(unmarked(sentence), "משפט.[^g-2][^g-1]");
});

test("unchanged parts are folded to their headings; the legend counts what shows", () => {
  const parts = [
    { kind: "same", text: "פתיח." },
    { kind: "same", text: "## א" },
    { kind: "changed", text: marked("L", "משפט.[^g-1]") },
    { kind: "leaves", text: "## ב\n\nטקסט." },
    { kind: "same", text: "### ג" },
  ];
  const shown = shownParts(parts);
  assert.deepEqual(
    shown.map((item) => item.kind),
    ["fold", "changed", "leaves", "fold"]
  );
  assert.deepEqual(shown[0].headings, [{ level: 2, text: "א" }]);
  assert.equal(shown[0].parts.length, 2);
  assert.deepEqual(shown[3].headings, [{ level: 3, text: "ג" }]);
  const target = [{ kind: "arrives", text: `## ד\n\n${marked("U", "קישור")} ${marked("U", "עוד")}` }];
  assert.deepEqual(legendCounts({ a: parts, b: target }), { leaves: 1, arrives: 1, loses: 1, bare: 0, unlinked: 2, removed: 0, added: 0 });
  assert.deepEqual(legendCounts(null), { leaves: 0, arrives: 0, loses: 0, bare: 0, unlinked: 0, removed: 0, added: 0 });
});

test("a phone shows the chosen item only while it still exists, else the list", () => {
  const pages = [{ id: "a" }];
  const base = { screen: "detail", suggestions: SUGGESTIONS, pages };
  assert.equal(shownScreen({ ...base, view: "pages", pageId: "a" }), "detail");
  assert.equal(shownScreen({ ...base, view: "pages", pageId: "merged-away" }), "list");
  assert.equal(shownScreen({ ...base, view: "pages", pageId: "a", pages: [] }), "list");
  assert.equal(shownScreen({ ...base, view: "suggestions", selectedKey: key("ב") }), "detail");
  assert.equal(shownScreen({ ...base, view: "suggestions", selectedKey: key("gone") }), "list");
  assert.equal(shownScreen({ ...base, view: "suggestions", selectedKey: null }), "detail"); // the overview
  assert.equal(shownScreen({ ...base, screen: "list", view: "pages", pageId: "a" }), "list");
});
