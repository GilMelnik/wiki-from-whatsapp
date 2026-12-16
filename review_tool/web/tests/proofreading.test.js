import assert from "node:assert/strict";
import { test } from "node:test";
import { CHANGE_CLOSE, CHANGE_OPEN } from "../src/shell/markdown.js";
import { decisionBody, fixAfterDecision, fixDrawing, fixRows, pageCounts, shownFix, shownOrder, warningLines } from "../src/shell/proposals.js";
import { FIXES_KIND } from "../src/tools/outline/fixes.js";
import {
  acceptMistakes,
  DETAIL_SCREEN,
  LANGUAGE_KIND,
  languageDecisionText,
  languageEmptyText,
  languageKindLabel,
  languageRowBadges,
  languageSections,
  languageSummary,
  LIST_SCREEN,
  MISTAKE,
  phoneScreen,
  rejectRewordings,
  REWORDING,
  warnedCount,
} from "../src/tools/proofreading/proofreading.js";

// Synthetic answers of GET /edits and GET /edits/page (the Proofreading tool): each edit comes
// in the shape of a fix of one edit, its paragraph and the start of what follows, with the
// group the server gave it.
const page = (id, proposed, waiting, accepted = 0, rejected = 0) => ({ page_id: id, title: `דף ${id}`, proposed, accepted, rejected, done: proposed === 0, waiting });
const LIST = {
  exists: true,
  counts: { proposed: 5, accepted: 1, rejected: 2 },
  waiting: { mistake: 3, rewording: 2 },
  pages_waiting: 2,
  pages: [page("a", 4, { mistake: 2, rewording: 2 }, 1), page("b", 0, { mistake: 0, rewording: 0 }, 0, 2), page("c", 1, { mistake: 1, rewording: 0 })],
  last_accept: null,
};
const marked = (letter, text) => `${CHANGE_OPEN}${letter}${text}${CHANGE_CLOSE}`;
const edit = (id, status, group, extra = {}) => ({ id, status, group, kind: group === MISTAKE ? "grammar" : "calque", why: "reads better", old: "ישן", new: "חדש", edits: [{ old: "ישן", new: "חדש" }], warning: null, passages: [], undrawn: [], ...extra });
// In page order: a rewording, a mistake, a mistake with a warning, a rewording, an accepted mistake.
const PAGE = {
  page_id: "a",
  digest: "d1",
  fixes: [
    edit("a:L1.1", "proposed", REWORDING, { passages: [{ where: ["סעיף"], parts: [{ kind: "changed", text: `לפני ${marked("R", "ישן")}${marked("A", "חדש")} אחרי.` }, { kind: "context", text: "המשפט הבא …" }] }] }),
    edit("a:L1.2", "proposed", MISTAKE),
    edit("a:L1.3", "proposed", MISTAKE, { kind: "other", warning: { old: ["5000", "הראשונה", "3000"], new: ["3000", "הראשונה", "5000"] } }),
    edit("a:L1.4", "proposed", REWORDING, { kind: "heavy" }),
    edit("a:L1.5", "accepted", MISTAKE),
  ],
};

test("the list is the shell's list of proposals with the Proofreading words and two numbers a page", () => {
  const rows = fixRows(LIST, false, LANGUAGE_KIND.waitingSection);
  assert.deepEqual(rows.map((row) => row.key), ["a", "c", "fold:done"]);
  assert.equal(rows[0].section, "Edits to decide");
  assert.equal(languageSummary(LIST), "2 pages wait · 3 mistakes and 2 rewordings waiting · 1 accepted · 2 rejected");
  assert.equal(languageSummary({ ...LIST, counts: { proposed: 5, accepted: 0, rejected: 0 } }), "2 pages wait · 3 mistakes and 2 rewordings waiting");
  assert.deepEqual(languageRowBadges(LIST.pages[0]).map((badge) => [badge.key, badge.text]), [[MISTAKE, "2 mistakes"], [REWORDING, "2 rewordings"]]);
  assert.deepEqual(languageRowBadges(LIST.pages[2]).map((badge) => badge.text), ["1 mistake"]); // a group with none has no badge
  assert.deepEqual(languageRowBadges(LIST.pages[1]), []);
  assert.equal(languageEmptyText(null), null);
  assert.equal(languageEmptyText({ exists: false, pages: [], pages_waiting: 0 }), "No language edits: step 11 has proposed none yet.");
  assert.equal(languageEmptyText({ exists: true, pages: [page("b", 0, {}, 1)], pages_waiting: 0 }), "No language edit waits: every proposed edit is accepted or rejected.");
  assert.equal(languageEmptyText(LIST), null);
  assert.deepEqual(pageCounts(PAGE), { proposed: 4, accepted: 1, rejected: 0 });
  // each kind keeps its routes and its remembered choices apart
  assert.equal(LANGUAGE_KIND.route, "/edits");
  assert.equal(FIXES_KIND.route, "/fixes");
});

test("a page shows its mistakes first, then its rewordings, each under its heading with its waiting count", () => {
  const sections = languageSections(PAGE);
  assert.deepEqual(
    sections.map((section) => [section.id, section.heading, section.fixes.map((fix) => fix.id)]),
    [
      [MISTAKE, "Mistakes (2 waiting)", ["a:L1.2", "a:L1.3", "a:L1.5"]],
      [REWORDING, "Rewordings (2 waiting)", ["a:L1.1", "a:L1.4"]],
    ]
  );
  // the selection follows the order shown: after the last mistake comes the first rewording
  const ordered = shownOrder(PAGE, sections);
  assert.equal(shownFix(ordered, null), "a:L1.2");
  assert.equal(fixAfterDecision(ordered, "a:L1.3"), "a:L1.1");
  // a group with no edit on the page is not shown
  const onlyMistakes = { ...PAGE, fixes: PAGE.fixes.filter((fix) => fix.group === MISTAKE) };
  assert.deepEqual(languageSections(onlyMistakes).map((section) => section.id), [MISTAKE]);
  // no button of the page takes both groups at once
  assert.deepEqual(LANGUAGE_KIND.pageActions(PAGE), []);
});

test("an edit's kind is a short word and it is drawn in its paragraph as a fix is", () => {
  assert.equal(languageKindLabel("calque"), "Calque");
  assert.equal(languageKindLabel("heavy"), "Heavy phrasing");
  assert.equal(languageKindLabel("new_kind"), "new_kind");
  const drawing = fixDrawing(PAGE.fixes[0]);
  assert.deepEqual(drawing.passages, [{ where: "סעיף", opening: false, parts: PAGE.fixes[0].passages[0].parts }]);
  // its paragraph, then the start of what follows as context
  assert.deepEqual(drawing.passages[0].parts.map((part) => part.kind), ["changed", "context"]);
  assert.deepEqual(fixDrawing(PAGE.fixes[4]).edits, [{ old: "ישן", new: "חדש", note: "The edit as it was proposed:", decided: true }]);
});

test("accept all mistakes takes the mistakes without a warning and says it leaves the others", () => {
  assert.equal(warnedCount(PAGE), 1);
  assert.equal(warnedCount(PAGE, REWORDING), 0);
  const accept = acceptMistakes(PAGE);
  assert.deepEqual([accept.label, accept.route, accept.group, accept.count, accept.primary], ["Accept all mistakes", "accept", MISTAKE, 1, true]);
  assert.equal(accept.confirm.title, "Accept 1 mistake on this page?");
  assert.match(accept.confirm.text, /The rewordings are not touched\./);
  assert.match(accept.confirm.text, /1 mistake with a warning about numbers is left for you to decide one by one\.$/);
  assert.deepEqual(languageSections(PAGE)[0].actions, [accept]);
  assert.deepEqual(decisionBody(PAGE, null, accept.group), { page_id: "a", fix_ids: null, digest: "d1", group: MISTAKE });
  assert.deepEqual(warningLines(PAGE.fixes[2].warning), { old: "5000 · הראשונה · 3000", new: "3000 · הראשונה · 5000" });
  assert.equal(languageDecisionText("accept", { accepted: ["x", "y"], refused: { z: "why" }, left: ["w"] }), "2 edits accepted; 1 could not be made (see why on each); 1 with a warning left for you to decide one by one");
  assert.equal(languageDecisionText("accept", { accepted: ["x"], refused: {}, left: [] }), "1 edit accepted");
  // a page whose only waiting mistake has a warning offers nothing to accept at once
  const warnedOnly = { ...PAGE, fixes: [PAGE.fixes[2]] };
  assert.equal(acceptMistakes(warnedOnly).count, 0);
});

test("reject all rewordings takes every waiting rewording and only them", () => {
  const reject = rejectRewordings(PAGE);
  assert.deepEqual([reject.label, reject.route, reject.group, reject.count, reject.primary], ["Reject all rewordings", "reject", REWORDING, 2, false]);
  assert.equal(reject.confirm.title, "Reject 2 rewordings on this page?");
  assert.match(reject.confirm.text, /cannot be undone/);
  assert.match(reject.confirm.text, /The mistakes are not touched\.$/);
  assert.deepEqual(languageSections(PAGE)[1].actions, [reject]);
  assert.equal(languageDecisionText("reject", { rejected: ["x", "y"] }), "2 edits rejected");
});

test("a phone shows a page's edits only while the list still has the page", () => {
  assert.equal(phoneScreen(DETAIL_SCREEN, LIST, "a"), DETAIL_SCREEN);
  assert.equal(phoneScreen(DETAIL_SCREEN, LIST, "gone"), LIST_SCREEN);
  assert.equal(phoneScreen(LIST_SCREEN, LIST, "a"), LIST_SCREEN);
});
