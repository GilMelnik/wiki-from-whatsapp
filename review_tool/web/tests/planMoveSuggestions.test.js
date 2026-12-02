import assert from "node:assert/strict";
import { test } from "node:test";
import {
  acceptChanges,
  canMoveThere,
  decisionPath,
  decisionText,
  leaveOutCount,
  leavesOut,
  movesByState,
  openMoves,
  savedClaimCount,
  savesByPage,
  SUGGESTIONS_ID,
  suggestionRows,
} from "../src/tools/plan/moveSuggestions.js";

// A synthetic group in the shape GET /api/plan/move-suggestions answers (only what the helpers read).
const move = (claim, status, pageId = "costs") => ({ claim, status, page_id: pageId, page: pageId ? { id: pageId, title_he: `כותרת ${pageId}` } : null });
const GROUP = {
  id: "ms-01",
  moves: [
    move("g-aaaaaaa1", "waiting", "costs"),
    move("g-aaaaaaa2", "waiting", "clinics"),
    move("g-aaaaaaa3", "waiting", null),
    move("g-aaaaaaa4", "moved", "costs"),
    move("g-aaaaaaa5", "waiting", "costs"),
    move("g-aaaaaaa6", "dismissed", "costs"),
    { ...move("g-aaaaaaa7", "unusable", "gone"), page: null },
    move("g-aaaaaaa8", "placed", "costs"),
    move("g-aaaaaaa9", "dismissed", null),
  ],
};

test("the list row shows only when the file has a group, or a problem", () => {
  assert.deepEqual(suggestionRows(undefined), []);
  assert.deepEqual(suggestionRows({ groups: [], problem: null, waiting: 0 }), []);
  assert.deepEqual(suggestionRows({ groups: [GROUP], problem: null, waiting: 3 }), [{ id: SUGGESTIONS_ID, kind: "move_suggestions", waiting: 3, problem: false }]);
  assert.deepEqual(suggestionRows({ groups: [], problem: "The suggested moves cannot be read: …", waiting: 0 }), [
    { id: SUGGESTIONS_ID, kind: "move_suggestions", waiting: 0, problem: true },
  ]);
});

test("a group's moves by what they are now, file order kept", () => {
  const by = movesByState(GROUP);
  assert.deepEqual(by.waiting.map((m) => m.claim), ["g-aaaaaaa1", "g-aaaaaaa2", "g-aaaaaaa3", "g-aaaaaaa5"]);
  assert.deepEqual(by.moved.map((m) => m.claim), ["g-aaaaaaa4"]);
  assert.deepEqual(by.placed.map((m) => m.claim), ["g-aaaaaaa8"]);
  assert.deepEqual(by.dismissed.map((m) => m.claim), ["g-aaaaaaa6", "g-aaaaaaa9"]);
  assert.deepEqual(by.unusable.map((m) => m.claim), ["g-aaaaaaa7"]);
  assert.deepEqual(movesByState({ moves: [] }), { waiting: [], moved: [], placed: [], dismissed: [], unusable: [] });
});

test("the moves still to decide, with the suggestions to leave a claim on no page hidden or not", () => {
  assert.deepEqual(GROUP.moves.filter(leavesOut).map((m) => m.claim), ["g-aaaaaaa3", "g-aaaaaaa9"]);
  const all = openMoves(GROUP, false);
  assert.deepEqual(all.shown.map((m) => m.claim), ["g-aaaaaaa1", "g-aaaaaaa2", "g-aaaaaaa3", "g-aaaaaaa5", "g-aaaaaaa7"]);
  assert.equal(all.hidden, 0);
  const some = openMoves(GROUP, true);
  assert.deepEqual(some.shown.map((m) => m.claim), ["g-aaaaaaa1", "g-aaaaaaa2", "g-aaaaaaa5", "g-aaaaaaa7"]);
  assert.equal(some.hidden, 1);
  assert.deepEqual(openMoves({ moves: [move("g-b", "waiting", null)] }, true), { shown: [], hidden: 1 });
  // Only the ones that wait count: a dismissed one is decided already.
  assert.equal(leaveOutCount({ groups: [GROUP, { moves: [move("g-c", "waiting", null)] }] }), 2);
  assert.equal(leaveOutCount(undefined), 0);
});

test("only a waiting move that names a page can be moved there", () => {
  assert.deepEqual(GROUP.moves.map(canMoveThere), [true, true, false, false, true, false, false, false, false]);
});

test("move all as suggested: one save per target page, the waiting moves that name a page", () => {
  const saves = savesByPage(GROUP);
  assert.deepEqual(saves, [
    { pageId: "costs", claims: ["g-aaaaaaa1", "g-aaaaaaa5"] },
    { pageId: "clinics", claims: ["g-aaaaaaa2"] },
  ]);
  assert.equal(savedClaimCount(saves), 3);
  assert.deepEqual(savesByPage({ moves: [move("g-b", "moved"), move("g-c", "waiting", null)] }), []);
  assert.equal(savedClaimCount([]), 0);
  assert.deepEqual(acceptChanges("costs"), [{ action: "set_primary", page_id: "costs" }]);
});

test("the path and the toast of a dismissal or a restore", () => {
  assert.equal(decisionPath("ms-01", "g-1a2b3c4d#2", "dismiss"), "/move-suggestions/ms-01/g-1a2b3c4d%232/dismiss");
  assert.equal(decisionText("g-1a2b3c4d", "dismiss"), "Dismissed the suggested move of the claim g-1a2b3c4d");
  assert.equal(decisionText("g-1a2b3c4d", "restore"), "Restored the suggested move of the claim g-1a2b3c4d");
});
