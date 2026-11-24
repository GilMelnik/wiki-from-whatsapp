import assert from "node:assert/strict";
import { test } from "node:test";
import {
  affectedStages,
  CHANGE_SETS_ID,
  changeSetRowId,
  changeSetRows,
  isChangeSetRow,
  linkedRow,
  nextPendingRow,
  orderState,
  placeText,
  referenceText,
  setIdOfRow,
  splitPageCards,
  visibleRows,
  waitsForText,
} from "../src/tools/plan/changeSets.js";
import { listDiff, tokenize, wordDiff } from "../src/tools/plan/wordDiff.js";

// Synthetic texts and server answers only (the shapes GET /api/plan/change-sets and
// GET /api/plan/change-sets/{id} answer).

const joined = (segments, types) => segments.filter((segment) => types.includes(segment.type)).map((segment) => segment.text).join("");
const words = (segments, type) => segments.filter((segment) => segment.type === type).map((segment) => segment.text.trim());

test("words keep gershayim, geresh and inner quotes; punctuation stands alone", () => {
  assert.deepEqual(tokenize("עלויות בחו״ל, תמ״ל ו־ארה\"ב (ראו ״צפון קפריסין״).").map((token) => token.word), [
    "עלויות", "בחו״ל", ",", "תמ״ל", "ו־ארה\"ב", "(", "ראו", "״", "צפון", "קפריסין", "״", ")", ".",
  ]);
  assert.deepEqual(tokenize("עלות 1,500.5 דולר").map((token) => token.word), ["עלות", "1,500.5", "דולר"]);
  assert.deepEqual(tokenize("ג׳ורג׳יה").map((token) => token.word), ["ג׳ורג׳יה"]);
});

test("the word diff marks deleted and added words in Hebrew and rebuilds both texts", () => {
  const before = "סוכנויות בחו״ל (ראו ״צפון קפריסין״), בלי עלויות.";
  const after = "סוכנויות בארה״ב ובחו״ל (ראו ״קפריסין: סוכנויות״), בלי עלויות.";
  const segments = wordDiff(before, after);
  assert.equal(joined(segments, ["same", "add"]), after);
  assert.equal(joined(segments, ["same", "del"]), before);
  // "ובחו״ל" is another word than "בחו״ל" (the prefix ו); "קפריסין" stays.
  assert.deepEqual(words(segments, "add"), ["בארה״ב ובחו״ל", ": סוכנויות"]);
  assert.deepEqual(words(segments, "del"), ["בחו״ל", "צפון"]);
  assert.ok(segments.some((segment) => segment.type === "same" && segment.text.includes("קפריסין")));
});

test("a changed abbreviation is one word, and identical texts have no change", () => {
  const segments = wordDiff("טיפולי תמ״ל בחו״ל", "טיפולי תמ״א בחו״ל");
  assert.deepEqual(words(segments, "del"), ["תמ״ל"]);
  assert.deepEqual(words(segments, "add"), ["תמ״א"]);
  assert.deepEqual(wordDiff("אותו טקסט.", "אותו טקסט."), [{ type: "same", text: "אותו טקסט." }]);
  assert.deepEqual(wordDiff("", "חדש"), [{ type: "add", text: "חדש" }]);
});

test("a deletion keeps the space the kept word before it lost", () => {
  const segments = wordDiff("לידה בארה״ב: בית חולים", "לידה");
  assert.deepEqual(segments, [{ type: "same", text: "לידה" }, { type: "del", text: " בארה״ב: בית חולים" }]);
});

test("a moved sentence shows as deleted in one place and added in another", () => {
  const segments = wordDiff("א ב. ג ד.", "ג ד. א ב.");
  assert.equal(joined(segments, ["same", "add"]), "ג ד. א ב.");
  assert.ok(segments.some((segment) => segment.type === "del") && segments.some((segment) => segment.type === "add"));
});

test("aliases are compared as items", () => {
  assert.deepEqual(listDiff(["ארה״ב", "אמריקה"], ["ארה״ב", "ארצות הברית"]), [
    { type: "same", text: "ארה״ב" },
    { type: "del", text: "אמריקה" },
    { type: "add", text: "ארצות הברית" },
  ]);
  assert.deepEqual(listDiff(undefined, ["חדש"]), [{ type: "add", text: "חדש" }]);
});

const LISTING = {
  pending: 2,
  items: [
    { id: "cs-01", title: "Split costs", status: "applied" },
    { id: "cs-02", title: "Merge clinics", status: "pending" },
    { id: "cs-03", title: "Rename", status: "skipped" },
    { id: "cs-04", title: "Move", status: "pending" },
  ],
};

test("list rows, the address and moving on after a skip", () => {
  assert.deepEqual(changeSetRows(LISTING, "agencies"), [{ id: CHANGE_SETS_ID, kind: "change_sets", pending: 2 }]);
  const open = changeSetRows(LISTING, changeSetRowId("cs-02"));
  assert.deepEqual(open.map((row) => row.id), [CHANGE_SETS_ID, "__change_set:cs-01", "__change_set:cs-02", "__change_set:cs-03", "__change_set:cs-04"]);
  assert.equal(setIdOfRow(changeSetRowId("cs-02")), "cs-02");
  assert.equal(setIdOfRow(CHANGE_SETS_ID), null);
  assert.ok(isChangeSetRow(CHANGE_SETS_ID) && isChangeSetRow("__change_set:x") && !isChangeSetRow("agencies"));
  assert.equal(linkedRow(""), CHANGE_SETS_ID);
  assert.equal(linkedRow("cs-04"), changeSetRowId("cs-04"));
  assert.equal(nextPendingRow(LISTING.items, "cs-02"), changeSetRowId("cs-04"));
  assert.equal(nextPendingRow(LISTING.items, "cs-04"), changeSetRowId("cs-02"));
  assert.equal(nextPendingRow([{ id: "cs-02", status: "skipped" }], "cs-02"), CHANGE_SETS_ID);
  assert.deepEqual(changeSetRows(undefined, CHANGE_SETS_ID), [{ id: CHANGE_SETS_ID, kind: "change_sets", pending: 0 }]);
});

const menuRow = (id, depth, stage, extra = {}) => ({ id, depth, stage, status: "same", moved: null, renamed: null, reordered: false, ...extra });
const MENU = {
  before: [menuRow("before", 1, "before"), menuRow("choosing", 2, "before"), menuRow("during", 1, "during"), menuRow("medical", 2, "during", { moved: { from: "במהלך", to: "לפני" } }), menuRow("x", 1, "x"), menuRow("y", 2, "x")],
  after: [menuRow("before", 1, "before"), menuRow("medical", 2, "before", { moved: { from: "במהלך", to: "לפני" } }), menuRow("choosing", 2, "before"), menuRow("during", 1, "during"), menuRow("x", 1, "x"), menuRow("y", 2, "x")],
};

test("the menu opens the stages the change touches and folds the rest", () => {
  const open = affectedStages(MENU);
  assert.deepEqual([...open].sort(), ["before", "during"]);
  assert.deepEqual(visibleRows(MENU.after, open).map((row) => [row.id, row.folded]), [
    ["before", undefined], ["medical", undefined], ["choosing", undefined], ["during", undefined], ["x", 1],
  ]);
  assert.equal(visibleRows(MENU.after, open, true).length, 6);
});

test("where a set stands in the order", () => {
  const waiting = { status: "pending", fits: true, fits_now: false, waits_for: [{ id: "cs-01", title: "a" }, { id: "cs-02", title: "b" }] };
  assert.equal(orderState(waiting), "waits");
  assert.equal(waitsForText(waiting), "cs-01, cs-02");
  assert.equal(orderState({ status: "pending", fits: true, fits_now: true, waits_for: [] }), "ready");
  assert.equal(orderState({ status: "pending", fits: false, fits_now: true, waits_for: [] }), "ready");
  assert.equal(orderState({ status: "pending", fits: false, fits_now: false, waits_for: [] }), "conflict");
  assert.equal(orderState({ status: "pending", fits: null, fits_now: null, waits_for: [] }), null);
  assert.equal(orderState({ status: "applied", fits: null, fits_now: null, waits_for: [] }), null);
  assert.equal(waitsForText({ waits_for: [] }), "");
});

test("cards split by role; places and references in words", () => {
  const { main, pointing } = splitPageCards([{ id: "a", role: "main" }, { id: "b", role: "pointing" }, { id: "c", role: "main" }]);
  assert.deepEqual([main.map((card) => card.id), pointing.map((card) => card.id)], [["a", "c"], ["b"]]);
  assert.equal(placeText(["לפני", "בחירה"]), "לפני › בחירה");
  assert.equal(placeText([]), "the top level");
  const text = referenceText({ page_title: "סוכנויות", field: "scope", reference: "לידה בארה״ב", matched_before: [{ id: "hospital", title_he: "לידה בארה״ב: בית חולים" }] });
  assert.equal(text, "The scope of “⁨סוכנויות⁩” points to “⁨לידה בארה״ב⁩”, which named “⁨לידה בארה״ב: בית חולים⁩” before this change; after it, no page has that name.");
});
