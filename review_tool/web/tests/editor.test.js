import assert from "node:assert/strict";
import { test } from "node:test";
import { CHANGE_CLOSE, CHANGE_OPEN } from "../src/shell/markdown.js";
import {
  changedSections,
  changeDrawing,
  changeLegend,
  draftsFor,
  editedBody,
  historyLine,
  leavingText,
  markAt,
  matchingPages,
  numberedMarks,
  pageLine,
  savedText,
  saveLabel,
  tookOff,
  warningPlaces,
  withoutMark,
} from "../src/tools/editor/editor.js";

// Synthetic answers of the Editor's routes (GET /pages, GET /page, POST /check): made-up Hebrew.
const SECTIONS = [
  { index: 0, heading: "", text: "פתיח על מרפאות.[^g-1]\n\n" },
  { index: 1, heading: "בדיקות", text: "## בדיקות\n\nמשפט על בדיקות.[^g-2] עוד משפט.[^g-1][^g-3]\n\n" },
  { index: 2, heading: "תורים", text: "## תורים\n\nמשפט על תורים.[^g-4]\n" },
];
const BODY = SECTIONS.map((section) => section.text).join("");
const marked = (letter, text) => `${CHANGE_OPEN}${letter}${text}${CHANGE_CLOSE}`;

test("the list's search and its line per page", () => {
  const pages = [
    { page_id: "clinics", title: "מרפאות", path: ["רפואה"], words: 120, saves: 2, waiting: 1, editable: true },
    { page_id: "costs", title: "עלויות", path: ["כסף"], words: 1, saves: 0, waiting: 0, editable: false },
  ];
  assert.deepEqual(matchingPages(pages, "  "), pages);
  assert.deepEqual(matchingPages(pages, "מרפ").map((page) => page.page_id), ["clinics"]);
  assert.deepEqual(matchingPages(pages, "COSTS").map((page) => page.page_id), ["costs"]);
  assert.deepEqual(matchingPages(pages, "כסף").map((page) => page.page_id), ["costs"]);
  assert.equal(pageLine(pages[0]), "120 words · 2 saves · 1 waiting proposal");
  assert.equal(pageLine(pages[1]), "1 word · cannot be edited now");
});

test("every mark of a section is tagged with its place, and one of them taken out", () => {
  const text = SECTIONS[1].text;
  const tagged = numberedMarks(text);
  assert.equal(tagged, "## בדיקות\n\nמשפט על בדיקות.[^g-2~0] עוד משפט.[^g-1~1][^g-3~2]\n\n");
  assert.deepEqual(markAt("g-1~1"), { id: "g-1", index: 1 });
  assert.deepEqual(markAt("g-1"), { id: "g-1", index: null });
  assert.equal(withoutMark(text, 1), "## בדיקות\n\nמשפט על בדיקות.[^g-2] עוד משפט.[^g-3]\n\n");
  assert.equal(withoutMark(text, 5), text);
  // a space before a mark goes with it when punctuation follows; else it stays
  assert.equal(withoutMark("משפט [^g-1]. אחר", 0), "משפט. אחר");
  assert.equal(withoutMark("משפט[^g-1] אחר", 0), "משפט אחר");
});

test("the body is the sections with the drafts in place, their blank lines kept", () => {
  assert.equal(editedBody(SECTIONS, {}), BODY);
  const drafts = { 1: "## בדיקות דם\n\nמשפט חדש.[^g-2]\n\n\n", 2: "   " };
  assert.equal(editedBody(SECTIONS, drafts), "פתיח על מרפאות.[^g-1]\n\n## בדיקות דם\n\nמשפט חדש.[^g-2]\n\n");
  assert.deepEqual(changedSections(SECTIONS, drafts), [1, 2]);
  assert.deepEqual(changedSections(SECTIONS, { 0: "פתיח על מרפאות.[^g-1]\n" }), []); // only its blank lines differ
});

test("the browser's drafts count only on the page they were made on", () => {
  const stored = { clinics: { digest: "d1", drafts: { 1: "טקסט" } } };
  assert.deepEqual(draftsFor(stored, { page_id: "clinics", digest: "d1" }), { 1: "טקסט" });
  assert.deepEqual(draftsFor(stored, { page_id: "clinics", digest: "d2" }), {});
  assert.deepEqual(draftsFor(stored, { page_id: "costs", digest: "d1" }), {});
});

test("a checked change is drawn as a proposed fix and named on its button", () => {
  const check = {
    edits: [{ old: "ישן", new: "חדש" }],
    passages: [{ where: ["תורים"], parts: [{ kind: "changed", text: `משפט ${marked("R", "ישן")}${marked("A", "חדש")} על תורים.` }] }],
    undrawn: [{ old: "א", new: "ב", found: true }],
    refused: [],
    warnings: [],
  };
  const drawing = changeDrawing(check);
  assert.equal(drawing.passages[0].where, "תורים");
  assert.deepEqual(drawing.edits.map((edit) => [edit.old, edit.new]), [["א", "ב"]]);
  const legend = changeLegend(check);
  assert.equal(legend.removed, 2);
  assert.equal(legend.added, 2);
  assert.equal(saveLabel(check), "Save");
  assert.equal(saveLabel(check, true), "Restore");
  assert.equal(saveLabel({ ...check, warnings: [{ text: "x", where: [] }] }), "Save anyway");
  assert.equal(saveLabel({ ...check, refused: ["The page's text may not be empty."] }), null);
  assert.equal(saveLabel(null), null);
});

test("what the review and the history say of the claims and the warnings", () => {
  assert.match(leavingText({ mark: "gone", role: "main" }), /left out of the page, by your decision/);
  assert.match(leavingText({ mark: "untold", role: "main" }), /No sentence tells its point/);
  assert.match(leavingText({ mark: "gone", role: "mention" }), /told on its own page/);
  assert.match(leavingText({ mark: "back", role: "main" }), /comes back/);
  assert.match(leavingText({ mark: "told", role: "main" }), /told again/);
  assert.deepEqual(warningPlaces({ text: "x", where: [[], ["בדיקות", "דם"]] }), ["Opening", "בדיקות › דם"]);
  assert.equal(savedText({ save: "clinics:E2", leaving: [{ claim: "g-1" }] }), "Saved (clinics:E2); 1 claim left the page");
  assert.equal(savedText({ save: "clinics:E1", leaving: [] }), "Saved (clinics:E1)");
  const entry = { kind: "restore", restores: "clinics:E1", edits: [{ old: "a", new: "b" }], status: "undone", claims: [
    { claim: "g-1", mark: "gone", role: "main" }, { claim: "g-2", mark: "back", role: "main" }] };
  assert.equal(historyLine(entry, "19 Dec"), "19 Dec · restores clinics:E1 · 1 change · undone");
  assert.deepEqual(tookOff(entry, { "g-1": { statement: "טענה" } }), [{ claim: "g-1", mark: "gone", role: "main", statement: "טענה" }]);
});
