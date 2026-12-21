import assert from "node:assert/strict";
import { test } from "node:test";
import { accountingLines } from "../src/shell/proposals.js";
import { versionDifferences } from "../src/shell/reviews.js";
import { FIX_FILTERS, FIXES_KIND } from "../src/tools/outline/fixes.js";
import { askFacts, REFINE_KIND, refineEmptyText, refineNotes, sectionHeading } from "../src/tools/outline/refine.js";
import { DETAIL_SCREEN, LIST_SCREEN, REFINE_VIEW, shownScreen, VIEWS } from "../src/tools/outline/selection.js";

// Synthetic answers of GET /refine and GET /refine/page (task 121): made-up Hebrew, no real names.
const review = (by, verdict = "sound", suggestion = null) => ({ by, verdict, note: "A note.", suggestion });
const reviewed = (shown, sound = false) => ({ shown, stale: 0, sound });
const left = (claim, reason = "repeats", why = "said in the next section") => ({ claim, reason, why });
const section = (id, number, extra = {}) => ({
  id,
  section: number,
  heading: number ? `חלק ${number}` : "",
  kind: "refine",
  status: "proposed",
  why: "shorter",
  edits: [{ old: "ישן", new: "חדש" }],
  joins: [],
  points: [],
  left_out: [],
  warnings: [],
  acceptable: true,
  problem: "",
  passages: [],
  undrawn: [],
  reviews: reviewed([]),
  ...extra,
});
const ASK = { at: "2026-12-15T10:00:00Z", model: "claude-fable-5-2", sections: 5, proposals: 3, unchanged: 1, words: { now: 1240, target: 800 }, dropped_language: 0, odd: [] };
const PAGE = {
  page_id: "p",
  digest: "d",
  sound_needs: 2,
  reviews_problem: null,
  ask: ASK,
  claims: { "g-1": "טענה ראשונה על הסוכנות." },
  fixes: [
    section("p:R1.1", 0, { reviews: reviewed([review("orchestrator"), review("reader-1")], true) }),
    section("p:R1.2", 1, { left_out: [left("g-1")], reviews: reviewed([review("orchestrator"), review("reader-1", "minor")]) }),
    section("p:R1.3", 3, { acceptable: false, problem: "It takes out the last mark of claims it does not leave out: g-2 (its mark stands in the new text of section 1: accept section 1 first)." }),
  ],
};

test("a refined section's card is headed by its own heading, the opening in English", () => {
  assert.deepEqual(sectionHeading(PAGE.fixes[0]), { text: "Opening", english: true, label: "Section 0" });
  assert.deepEqual(sectionHeading(PAGE.fixes[1]), { text: "חלק 1", english: false, label: "Section 1" });
  assert.equal(REFINE_KIND.cardHeading, sectionHeading);
  assert.equal(FIXES_KIND.cardHeading, undefined);
});

test("the facts of the model's ask in one line", () => {
  assert.equal(askFacts(null), null);
  assert.equal(askFacts(ASK), "Refined by claude-fable-5-2 · 1,240 words now, target 800 · 3 of 5 sections changed, 2 left unchanged");
  assert.match(askFacts({ ...ASK, dropped_language: 2 }), / · 2 waiting language edits dropped$/);
  // an ask stored before `proposals` was served: the sections the model gave back unchanged
  assert.match(askFacts({ ...ASK, proposals: undefined }), /4 of 5 sections changed, 1 left unchanged/);
});

test("the notes of a page: the facts, the odd lines, the sound count in sections", () => {
  const notes = refineNotes({ ...PAGE, ask: { ...ASK, odd: ["section 9 is given twice; the first is kept"] } });
  assert.deepEqual(
    notes.map((note) => note.tone),
    ["plain", "warning", "plain"]
  );
  assert.equal(notes[1].text, "In the model's answer: section 9 is given twice; the first is kept");
  assert.match(notes[2].text, /^Sound for every reviewer: 1 of 3 waiting sections .* and the section fits the page\)\.$/);
  assert.deepEqual(refineNotes({ ...PAGE, ask: null, fixes: [] }), []);
});

test("the bulk actions, confirmations and toasts speak of sections", () => {
  const [accept, reject] = REFINE_KIND.pageActions(PAGE);
  assert.deepEqual([accept.label, accept.fixIds, accept.route], ["Accept all sound (1)", ["p:R1.1"], "accept_sound"]);
  assert.equal(accept.confirm.title, "Accept 1 sound section?");
  assert.match(accept.confirm.text, /Every other section stays waiting/);
  assert.equal(reject.confirm.title, "Reject 3 sections?");
  assert.equal(reject.confirm.text, "A reject cannot be undone: the sections are decided for good.");
  assert.deepEqual(reject.confirm.claims, []);
  assert.equal(REFINE_KIND.decisionText("accept", { accepted: ["a", "b"], refused: { c: "why" } }), "2 sections accepted; 1 could not be applied (see why on each)");
  assert.equal(REFINE_KIND.decisionText("reject", { rejected: ["a"] }), "1 section rejected");
  assert.equal(FIXES_KIND.decisionText("reject", { rejected: ["a"] }), "1 fix rejected");
  assert.equal(REFINE_KIND.filters, FIX_FILTERS);
});

test("the list: its own route, keys, words and badges", () => {
  assert.equal(REFINE_KIND.route, "/refine");
  assert.notDeepEqual(REFINE_KIND.stored, FIXES_KIND.stored);
  assert.equal(REFINE_KIND.tab, "Refining");
  assert.equal(refineEmptyText(null), null);
  assert.equal(refineEmptyText({ exists: true, pages: [], pages_waiting: 0 }), "No refined sections: step 10 has proposed none yet.");
  assert.equal(refineEmptyText({ exists: true, pages: [{ page_id: "p" }], pages_waiting: 0 }), "No refined section waits: every one is accepted or rejected.");
  assert.equal(refineEmptyText({ exists: true, pages: [{ page_id: "p" }], pages_waiting: 1 }), null);
  const row = { proposed: 3, reviews: { sound: 1, suggestion: 1, fault: 0, unreviewed: 1 } };
  const badges = REFINE_KIND.rowBadges(row);
  assert.deepEqual(badges.map((badge) => badge.key), ["proposed", "sound", "suggestion", "unreviewed"]);
  assert.equal(badges[0].title, "Refined sections that wait for a decision");
  assert.equal(FIXES_KIND.rowBadges(row)[0].title, "Fixes that wait for a decision");
});

test("a left-out claim keeps the model's why, and a version is not different for its why alone", () => {
  assert.deepEqual(accountingLines(PAGE.fixes[1]), [{ kind: "left_out", claim: "g-1", reason: "repeats", why: "said in the next section" }]);
  const model = PAGE.fixes[1];
  const same = versionDifferences(model, { ...model, left_out: [left("g-1", "repeats", "other words")] });
  assert.equal(same.claimsDiffer, false);
  const other = versionDifferences(model, { ...model, left_out: [left("g-1", "trivial")] });
  assert.equal(other.claimsDiffer, true);
  assert.deepEqual(other.lines.map((line) => line.differs), [true]);
  assert.equal(other.dropped.length, 1);
});

test("a phone shows a page of refined sections only while the list still has it", () => {
  assert.ok(VIEWS.includes(REFINE_VIEW));
  const list = { pages: [{ page_id: "p" }] };
  const args = { screen: DETAIL_SCREEN, view: REFINE_VIEW, suggestions: null, selectedKey: null, pages: [], pageId: null, fixes: list };
  assert.equal(shownScreen({ ...args, fixPageId: "p" }), DETAIL_SCREEN);
  assert.equal(shownScreen({ ...args, fixPageId: "gone" }), LIST_SCREEN);
});
