import assert from "node:assert/strict";
import { test } from "node:test";
import { legendCounts } from "../src/shell/changes.js";
import { CHANGE_CLOSE, CHANGE_OPEN, inline } from "../src/shell/markdown.js";
import {
  accountingLines,
  codeLines,
  decisionBody,
  DONE_FOLD,
  fixAfterDecision,
  fixDrawing,
  fixLegendCounts,
  fixRows,
  listSummary,
  pageAfterDecision,
  pageCounts,
  shownFix,
  statusText,
  waitingPage,
  whereText,
} from "../src/shell/proposals.js";
import { claimsLeftOff, decisionText, emptyText, FIXES_KIND, fixPageActions, fixSections, kindLabel, rejectConfirm, soundConfirm } from "../src/tools/outline/fixes.js";
import { DETAIL_SCREEN, FIXES_VIEW, LIST_SCREEN, shownScreen } from "../src/tools/outline/selection.js";

// Synthetic answers of GET /fixes and GET /fixes/page (the Outline tool's Fixes view).
const page = (id, proposed, accepted = 0, rejected = 0) => ({ page_id: id, title: `דף ${id}`, proposed, accepted, rejected, done: proposed === 0 });
const LIST = {
  exists: true,
  counts: { proposed: 3, accepted: 2, rejected: 1 },
  pages_waiting: 2,
  pages: [page("a", 2), page("b", 0, 2, 1), page("c", 1)],
  last_accept: null,
};
const marked = (letter, text) => `${CHANGE_OPEN}${letter}${text}${CHANGE_CLOSE}`;
const fix = (id, status, extra = {}) => ({ id, status, kind: "repeat", why: "w", edits: [], joins: [], points: [], left_out: [], passages: [], ...extra });
const PAGE = {
  page_id: "a",
  digest: "d1",
  fixes: [
    fix("a:1.1", "accepted"),
    fix("a:1.2", "proposed", {
      edits: [{ old: "ישן", new: "חדש" }, { old: "אין", new: "" }, { old: "פעמיים", new: "פעם" }],
      passages: [
        {
          where: ["סעיף", "תת סעיף"],
          parts: [
            { kind: "context", text: "פסקה קודמת.\n\n### תת סעיף" },
            { kind: "changed", text: `לפני ${marked("R", "ישן")}${marked("A", "חדש")} אחרי.` },
            { kind: "context", text: "פסקה אחרי." },
          ],
        },
        { where: [], parts: [{ kind: "changed", text: `פתיח ${marked("A", "נוסף")}.` }] },
      ],
      undrawn: [
        { old: "אין", new: "", found: false },
        { old: "פעמיים", new: "פעם", found: true },
      ],
    }),
    fix("a:1.3", "rejected", { edits: [{ old: "ישן", new: "" }], passages: [], undrawn: [] }),
    fix("a:1.4", "proposed", { left_out: [{ claim: "g-12345678", reason: "trivial" }] }),
  ],
};

test("the list shows the pages that wait first and folds the decided ones away", () => {
  const rows = fixRows(LIST);
  assert.deepEqual(rows.map((row) => row.key), ["a", "c", DONE_FOLD]);
  assert.equal(rows[0].section, "Fixes to decide");
  assert.equal(rows[2].count, 1);
  assert.deepEqual(fixRows(LIST, true).map((row) => row.key), ["a", "c", DONE_FOLD, "b"]);
  assert.deepEqual(fixRows({ pages: [page("a", 1)] }).map((row) => row.key), ["a"]);
  assert.deepEqual(fixRows(null), []);
});

test("the list says in one line when nothing waits", () => {
  assert.equal(emptyText(null), null);
  assert.equal(emptyText({ exists: false, pages: [], pages_waiting: 0 }), "No fixes: neither step 8 nor step 9 has proposed any yet.");
  assert.equal(emptyText({ exists: true, pages: [page("b", 0, 1)], pages_waiting: 0 }), "No fix waits: every proposed fix is accepted or rejected.");
  assert.equal(emptyText(LIST), null);
  assert.equal(listSummary(LIST), "2 pages wait · 3 proposed · 2 accepted · 1 rejected");
  assert.equal(statusText({ proposed: 0, accepted: 1, rejected: 0 }), "1 accepted");
  assert.equal(statusText({}), "no fix");
  assert.deepEqual(pageCounts(PAGE), { proposed: 2, accepted: 1, rejected: 1 });
});

test("after a decision the next waiting fix, then the next waiting page, is chosen", () => {
  assert.equal(fixAfterDecision(PAGE, "a:1.2"), "a:1.4");
  assert.equal(fixAfterDecision(PAGE, "a:1.4"), "a:1.2");
  const decided = { ...PAGE, fixes: PAGE.fixes.map((item) => ({ ...item, status: item.status === "proposed" ? "accepted" : item.status })) };
  assert.equal(fixAfterDecision(decided, "a:1.4"), null);
  assert.equal(fixAfterDecision(PAGE, null), "a:1.2");
  assert.equal(shownFix(PAGE, "a:1.3"), "a:1.3");
  assert.equal(shownFix(PAGE, "gone"), "a:1.2");
  assert.equal(shownFix(null, "x"), null);
  // a page still waiting stays; a page now decided gives way to the next, else the one before
  assert.equal(pageAfterDecision(LIST, "a"), "a");
  const aDone = { ...LIST, pages: [page("a", 0, 2), page("b", 0, 2, 1), page("c", 1)] };
  assert.equal(pageAfterDecision(aDone, "a"), "c");
  const cDone = { ...LIST, pages: [page("a", 2), page("b", 0, 2, 1), page("c", 0, 1)] };
  assert.equal(pageAfterDecision(cDone, "c"), "a");
  assert.equal(waitingPage(LIST, null, 1), "a");
  assert.equal(waitingPage(LIST, "a", 1), "c");
  assert.equal(waitingPage(LIST, "a", -1), null);
});

test("a fix's kind is a short word and its claims show by short id", () => {
  assert.equal(kindLabel("pointer_out"), "Pointer out");
  assert.equal(kindLabel("conflict"), "Conflict");
  assert.equal(kindLabel("unknown_kind"), "unknown_kind");
  const lines = accountingLines({
    joins: [{ claim: "g-1", to: "g-2" }],
    points: [{ kind: "fact", statement: "נקודה", claims: ["g-3"] }],
    left_out: [{ claim: "g-4", reason: "trivial" }],
  });
  assert.deepEqual(lines, [
    { kind: "join", claim: "g-1", to: "g-2" },
    { kind: "point", pointKind: "fact", statement: "נקודה", claims: ["g-3"] },
    { kind: "left_out", claim: "g-4", reason: "trivial" },
  ]);
  assert.deepEqual(accountingLines(PAGE.fixes[3]), [{ kind: "left_out", claim: "g-12345678", reason: "trivial" }]);
});

test("a passage's marks read as text taken out and put in, and the legend counts them", () => {
  const pieces = inline(PAGE.fixes[1].passages[0].parts[1].text);
  assert.deepEqual(
    pieces.map((piece) => [piece.text, piece.changes ?? []]),
    [["לפני ", []], ["ישן", ["removed"]], ["חדש", ["added"]], [" אחרי.", []]]
  );
  // marked: 1 taken out, 2 put in; shown as old and new: the two edits not drawn (2 old, 1
  // new) and the rejected fix's edit (1 old)
  const counts = fixLegendCounts(PAGE);
  assert.equal(counts.removed, 1 + 2 + 1);
  assert.equal(counts.added, 2 + 1);
  assert.equal(counts.leaves, 0);
  assert.equal(legendCounts({}).removed, 0);
  assert.deepEqual(fixLegendCounts({ fixes: [] }).removed, 0);
});

test("a proposed fix is drawn as its passages, each under where it stands, then the edits not drawn", () => {
  const drawing = fixDrawing(PAGE.fixes[1]);
  assert.deepEqual(
    drawing.passages.map((passage) => [passage.where, passage.opening, passage.parts.map((part) => part.kind)]),
    [
      ["סעיף › תת סעיף", false, ["context", "changed", "context"]],
      ["Opening", true, ["changed"]],
    ]
  );
  assert.deepEqual(
    drawing.edits.map((edit) => [edit.old, edit.new, edit.note, edit.decided]),
    [
      ["אין", "", "This edit's text is not on the page as it stands:", false],
      ["פעמיים", "פעם", "This edit cannot be drawn in place:", false],
    ]
  );
  // a decided fix: each edit as it was proposed, nothing drawn in place
  const decided = fixDrawing(PAGE.fixes[2]);
  assert.deepEqual(decided.passages, []);
  assert.deepEqual(decided.edits, [{ old: "ישן", new: "", note: "The edit as it was proposed:", decided: true }]);
  // a fix with no text change, and an answer without the lists
  assert.deepEqual(fixDrawing(PAGE.fixes[3]), { passages: [], edits: [] });
  assert.deepEqual(fixDrawing({ status: "proposed" }), { passages: [], edits: [] });
  assert.equal(whereText(["סעיף"]), "סעיף");
  assert.equal(whereText([]), "Opening");
  assert.equal(whereText(undefined), "Opening");
});

test("a decision goes with the digest the page was loaded with", () => {
  assert.deepEqual(decisionBody(PAGE, "a:1.2"), { page_id: "a", fix_ids: ["a:1.2"], digest: "d1" });
  assert.deepEqual(decisionBody(PAGE), { page_id: "a", fix_ids: null, digest: "d1" });
  assert.deepEqual(decisionBody(PAGE, null, null, ["a:1.2", "a:1.4"]), { page_id: "a", fix_ids: ["a:1.2", "a:1.4"], digest: "d1" });
  assert.equal(decisionText("reject", { rejected: ["x"] }), "1 fix rejected");
  assert.equal(decisionText("accept", { accepted: ["x", "y"], refused: {} }), "2 fixes accepted");
  assert.equal(decisionText("accept", { accepted: ["x"], refused: { y: "why" } }), "1 fix accepted; 1 could not be applied (see why on each)");
});

test("the fixes stay in one list, with the page's Accept all sound and Reject all", () => {
  assert.deepEqual(
    fixSections(PAGE).map((section) => [section.heading, section.fixes.length, section.actions.length]),
    [[null, PAGE.fixes.length, 0]]
  );
  const [accept, reject] = fixPageActions(PAGE);
  // no fix of PAGE has reviews: nothing is sound, the button is disabled
  assert.deepEqual([accept.label, accept.route, accept.group, accept.count, accept.fixIds], ["Accept all sound (0)", "accept_sound", null, 0, []]);
  assert.deepEqual([reject.label, reject.route, reject.group, reject.count], ["Reject all", "reject", null, pageCounts(PAGE).proposed]);
  assert.deepEqual(accept.confirm, soundConfirm(PAGE));
  assert.deepEqual(reject.confirm, rejectConfirm(PAGE));
  assert.equal(FIXES_KIND.pageActions, fixPageActions);
  assert.equal(FIXES_KIND.rowBadges({ proposed: 0 }).length, 0);
  assert.equal(FIXES_KIND.rowBadges({ proposed: 3 })[0].text, "3");
});

test("a phone shows a page's fixes only while the list still has the page", () => {
  const args = { screen: DETAIL_SCREEN, view: FIXES_VIEW, suggestions: null, selectedKey: null, pages: [], pageId: null, fixes: LIST };
  assert.equal(shownScreen({ ...args, fixPageId: "a" }), DETAIL_SCREEN);
  assert.equal(shownScreen({ ...args, fixPageId: "gone" }), LIST_SCREEN);
  assert.equal(shownScreen({ ...args, screen: LIST_SCREEN, fixPageId: "a" }), LIST_SCREEN);
});

test("what code did before the ask shows as information", () => {
  assert.deepEqual(codeLines(null), []);
  assert.deepEqual(codeLines({ stripped: [], withheld: [], deleted: 0 }), []);
  const lines = codeLines({ stripped: ["g-1"], withheld: ["g-2"], deleted: 2 });
  assert.deepEqual(lines.map((line) => [line.kind, line.claims]), [["withheld", ["g-2"]], ["stripped", ["g-1"]]]);
  assert.match(lines[0].text, /^2 sentences deleted/);
});

test("rejecting all says which new claims would be left off the page", () => {
  const page = {
    new_claims: ["g-1", "g-2", "g-3"],
    fixes: [
      fix("p:1.1", "accepted", { points: [{ kind: "fact", statement: "א", claims: ["g-3"] }] }),
      fix("p:1.2", "proposed", { joins: [{ claim: "g-1", to: "g-9" }] }),
      fix("p:1.3", "proposed", { points: [{ kind: "fact", statement: "ב", claims: ["g-2", "g-3"] }] }),
      fix("p:1.4", "proposed", { left_out: [{ claim: "g-2", reason: "trivial" }] }),
    ],
  };
  assert.deepEqual(claimsLeftOff(page), ["g-1", "g-2"]);
  assert.deepEqual(claimsLeftOff(page, ["p:1.3"]), []); // g-2 is still told by p:1.4
  assert.deepEqual(claimsLeftOff(page, ["p:1.2"]), ["g-1"]);
  const reject = rejectConfirm(page);
  assert.equal(reject.title, "Reject 3 fixes?");
  assert.match(reject.text, /cannot be undone/);
  assert.deepEqual(reject.claims, ["g-1", "g-2"]);
  assert.deepEqual(codeLines({ orphaned: ["g-5"] }).map((line) => [line.kind, line.claims]), [["orphaned", ["g-5"]]]);
});
