import assert from "node:assert/strict";
import { test } from "node:test";
import { fixDrawing, fixRows, FIXES_KIND, listSummary, pageCounts } from "../src/tools/outline/fixes.js";
import {
  LANGUAGE_KIND,
  languageAcceptAllCount,
  languageConfirmText,
  languageDecisionText,
  languageEmptyText,
  languageKindLabel,
  warnedCount,
  warningLines,
} from "../src/tools/outline/language.js";
import { CHANGE_CLOSE, CHANGE_OPEN } from "../src/tools/outline/markdown.js";
import { DETAIL_SCREEN, LANGUAGE_VIEW, LIST_SCREEN, shownScreen } from "../src/tools/outline/selection.js";

// Synthetic answers of GET /language and GET /language/page (the Outline tool's Language view):
// each edit comes in the shape of a fix of one edit, its paragraph alone.
const page = (id, proposed, accepted = 0, rejected = 0) => ({ page_id: id, title: `דף ${id}`, proposed, accepted, rejected, done: proposed === 0 });
const LIST = { exists: true, counts: { proposed: 4, accepted: 1, rejected: 0 }, pages_waiting: 2, pages: [page("a", 3, 1), page("b", 0, 0, 2), page("c", 1)], last_accept: null };
const marked = (letter, text) => `${CHANGE_OPEN}${letter}${text}${CHANGE_CLOSE}`;
const edit = (id, status, extra = {}) => ({ id, status, kind: "calque", why: "reads better", old: "ישן", new: "חדש", edits: [{ old: "ישן", new: "חדש" }], warning: null, passages: [], undrawn: [], ...extra });
const PAGE = {
  page_id: "a",
  digest: "d1",
  fixes: [
    edit("a:L1.1", "proposed", { passages: [{ where: ["סעיף"], parts: [{ kind: "changed", text: `לפני ${marked("R", "ישן")}${marked("A", "חדש")} אחרי.` }] }] }),
    edit("a:L1.2", "proposed", { warning: { old: ["5000", "הראשונה", "3000"], new: ["3000", "הראשונה", "5000"] } }),
    edit("a:L1.3", "proposed", { kind: "heavy" }),
    edit("a:L1.4", "accepted"),
  ],
};

test("the Language list is the Fixes list's rows with its own words", () => {
  const rows = fixRows(LIST, false, LANGUAGE_KIND.waitingSection);
  assert.deepEqual(rows.map((row) => row.key), ["a", "c", "fold:done"]);
  assert.equal(rows[0].section, "Edits to decide");
  assert.equal(listSummary(LIST), "2 pages wait · 4 proposed · 1 accepted");
  assert.equal(languageEmptyText(null), null);
  assert.equal(languageEmptyText({ exists: false, pages: [], pages_waiting: 0 }), "No language edits: step 10 has proposed none yet.");
  assert.equal(languageEmptyText({ exists: true, pages: [page("b", 0, 1)], pages_waiting: 0 }), "No language edit waits: every proposed edit is accepted or rejected.");
  assert.equal(languageEmptyText(LIST), null);
  assert.deepEqual(pageCounts(PAGE), { proposed: 3, accepted: 1, rejected: 0 });
  // each kind keeps its routes and its remembered choices apart
  assert.equal(LANGUAGE_KIND.route, "/language");
  assert.equal(FIXES_KIND.route, "/fixes");
  assert.notDeepEqual(LANGUAGE_KIND.stored, FIXES_KIND.stored);
});

test("an edit's kind is a short word and it is drawn in its paragraph as a fix is", () => {
  assert.equal(languageKindLabel("calque"), "Calque");
  assert.equal(languageKindLabel("heavy"), "Heavy phrasing");
  assert.equal(languageKindLabel("new_kind"), "new_kind");
  const drawing = fixDrawing(PAGE.fixes[0]);
  assert.deepEqual(drawing.passages, [{ where: "סעיף", opening: false, parts: PAGE.fixes[0].passages[0].parts }]);
  assert.equal(drawing.passages[0].parts.length, 1); // the paragraph alone, no context around it
  assert.deepEqual(fixDrawing(PAGE.fixes[3]).edits, [{ old: "ישן", new: "חדש", note: "The edit as it was proposed:", decided: true }]);
});

test("accept all leaves the edits with a warning and says so", () => {
  assert.equal(warnedCount(PAGE), 1);
  assert.equal(languageAcceptAllCount(PAGE), 2);
  const accept = languageConfirmText("accept", PAGE);
  assert.equal(accept.title, "Accept 2 edits on this page?");
  assert.match(accept.text, /1 edit with a warning about numbers is left for you to decide one by one\.$/);
  const reject = languageConfirmText("reject", PAGE);
  assert.equal(reject.title, "Reject 3 edits on this page?");
  assert.match(reject.text, /cannot be undone/);
  assert.deepEqual(warningLines(PAGE.fixes[1].warning), { old: "5000 · הראשונה · 3000", new: "3000 · הראשונה · 5000" });
  assert.equal(languageDecisionText("accept", { accepted: ["x", "y"], refused: { z: "why" }, left: ["w"] }), "2 edits accepted; 1 could not be made (see why on each); 1 with a warning left for you to decide one by one");
  assert.equal(languageDecisionText("accept", { accepted: ["x"], refused: {}, left: [] }), "1 edit accepted");
  assert.equal(languageDecisionText("reject", { rejected: ["x", "y"] }), "2 edits rejected");
});

test("a phone shows a page's language edits only while the list still has the page", () => {
  const args = { screen: DETAIL_SCREEN, view: LANGUAGE_VIEW, suggestions: null, selectedKey: null, pages: [], pageId: null, language: LIST };
  assert.equal(shownScreen({ ...args, languagePageId: "a" }), DETAIL_SCREEN);
  assert.equal(shownScreen({ ...args, languagePageId: "gone" }), LIST_SCREEN);
});
