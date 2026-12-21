import assert from "node:assert/strict";
import { test } from "node:test";
import { CHANGE_CLOSE, CHANGE_OPEN, inline } from "../src/shell/markdown.js";
import { filteredSections, fixLegendCounts } from "../src/shell/proposals.js";
import { namesText, reviewBadges, reviewerName, suggestionGroups, versionDifferences } from "../src/shell/reviews.js";
import { FIX_FILTERS, FIXES_KIND, fixPageActions, fixSections, isSound, needsLook, pageNotes, soundConfirm, soundIds } from "../src/tools/outline/fixes.js";

// Synthetic answers of GET /fixes/page with the reviews of each fix (task 116).
const review = (by, verdict = "sound", suggestion = null) => ({ by, verdict, note: "A note.", suggestion });
const version = (newText, why = "w") => ({ why, edits: [{ old: "ישן", new: newText }], joins: [], points: [], left_out: [], acceptable: true, problem: "", passages: [], undrawn: [] });
const fix = (id, extra = {}) => ({ id, status: "proposed", kind: "repeat", why: "w", edits: [], joins: [], points: [], left_out: [], passages: [], acceptable: true, reviews: { shown: [], stale: 0, sound: false }, ...extra });
const reviewed = (shown, sound = false) => ({ shown, stale: 0, sound });
const PAGE = {
  page_id: "p",
  digest: "d",
  sound_needs: 2,
  reviews_problem: null,
  fixes: [
    fix("p:1.1", { reviews: reviewed([review("orchestrator"), review("reader-1")], true) }),
    fix("p:1.2", { reviews: reviewed([review("orchestrator"), review("reader-1", "minor", version("חדש"))]) }),
    fix("p:1.3", { acceptable: false, reviews: reviewed([review("orchestrator"), review("reader-2")], true) }),
    fix("p:1.4"),
    fix("p:1.5", { status: "accepted", reviews: reviewed([review("orchestrator"), review("reader-1")], true) }),
    fix("p:1.6", { reviews: reviewed([review("orchestrator"), review("reader-3")], true) }),
  ],
};

test("a reviewer is named in words", () => {
  assert.equal(reviewerName("orchestrator"), "Orchestrator");
  assert.equal(reviewerName("reader-12"), "Reader 12");
  assert.equal(reviewerName("someone"), "someone");
  assert.equal(namesText(["reader-1"]), "Reader 1");
  assert.equal(namesText(["reader-1", "reader-2"]), "Reader 1 and Reader 2");
  assert.equal(namesText(["orchestrator", "reader-1", "reader-2"]), "Orchestrator, Reader 1 and Reader 2");
});

test("the sound set: proposed, sound for every reviewer, and fitting the page now", () => {
  assert.deepEqual(soundIds(PAGE), ["p:1.1", "p:1.6"]);
  assert.equal(isSound(PAGE.fixes[2]), false); // sound reviews, but code finds a problem
  assert.equal(isSound(PAGE.fixes[4]), false); // already accepted
  assert.deepEqual(soundIds(null), []);
  const [accept] = fixPageActions(PAGE);
  assert.deepEqual([accept.label, accept.count, accept.fixIds, accept.route], ["Accept all sound (2)", 2, ["p:1.1", "p:1.6"], "accept_sound"]);
  assert.equal(soundConfirm(PAGE).title, "Accept 2 sound fixes?");
  assert.match(soundConfirm(PAGE).text, /at least 2 reviews/);
});

test("equal versions show once with every reviewer who proposed them", () => {
  const same = { ...version("חדש", "Another reason."), edits: [{ new: "חדש", old: "ישן" }] };
  const groups = suggestionGroups(fix("x", { reviews: reviewed([review("orchestrator"), review("reader-1", "minor", version("חדש")), review("reader-2", "minor", same), review("reader-3", "fault", version("אחר"))]) }));
  assert.deepEqual(groups.map((group) => group.by), [["reader-1", "reader-2"], ["reader-3"]]);
  assert.equal(groups[0].suggestion.why, "w"); // the first reviewer's words
  assert.deepEqual(suggestionGroups(fix("y")), []);
  assert.deepEqual(suggestionGroups({ id: "z" }), []);
});

test("the filter keeps what needs a look: proposed and not in the sound set", () => {
  assert.deepEqual(FIX_FILTERS.map((filter) => filter.label), ["All", "Needs a look"]);
  assert.equal(FIXES_KIND.filters, FIX_FILTERS);
  const look = FIX_FILTERS[1].keep;
  assert.equal(look, needsLook);
  const [section] = filteredSections(fixSections(PAGE), look);
  assert.deepEqual(section.fixes.map((item) => item.id), ["p:1.2", "p:1.3", "p:1.4"]);
  const [all] = filteredSections(fixSections(PAGE), FIX_FILTERS[0].keep);
  assert.equal(all.fixes.length, PAGE.fixes.length);
  const [none] = filteredSections(fixSections({ fixes: [PAGE.fixes[0]] }), look);
  assert.deepEqual(none.fixes, []);
});

test("the list counts a page's reviews as badges", () => {
  const row = { page_id: "p", proposed: 7, reviews: { sound: 3, suggestion: 2, fault: 1, unreviewed: 4 } };
  assert.deepEqual(reviewBadges(row).map((badge) => badge.text), ["3 sound", "2 with a version", "1 fault", "4 not reviewed"]);
  assert.deepEqual(reviewBadges({ reviews: { sound: 0, suggestion: 0, fault: 0, unreviewed: 0 } }), []);
  assert.deepEqual(reviewBadges({}), []);
  assert.deepEqual(FIXES_KIND.rowBadges(row).map((badge) => badge.key), ["proposed", "sound", "suggestion", "fault", "unreviewed"]);
});

test("the page says how many fixes are sound, and why reviews cannot be shown", () => {
  assert.deepEqual(pageNotes(PAGE).map((note) => note.tone), ["plain"]);
  assert.match(pageNotes(PAGE)[0].text, /2 of 5 waiting fixes/);
  const broken = { ...PAGE, reviews_problem: "fix_reviews.json is not valid JSON" };
  assert.deepEqual(pageNotes(broken).map((note) => note.tone), ["warning", "plain"]);
  assert.deepEqual(pageNotes({ fixes: [PAGE.fixes[4]] }), []);
});

test("the legend counts what the reviewers' versions put in apart from the model's", () => {
  const added = `${CHANGE_OPEN}Aחדש${CHANGE_CLOSE}`;
  const passages = [{ where: [], parts: [{ kind: "changed", text: `טקסט ${added} ו${added}` }] }];
  const page = { fixes: [fix("p:2.1", { passages, reviews: reviewed([review("reader-1", "minor", { ...version("חדש"), passages })]) })] };
  const counts = fixLegendCounts(page);
  assert.equal(counts.added, 2);
  assert.equal(counts.versionAdded, 2);
  assert.equal(fixLegendCounts({ fixes: [] }).versionAdded, 0);
});

// A reviewer's version drawn over the model's fix (task 117).
const mark = (letter, text) => `${CHANGE_OPEN}${letter}${text}${CHANGE_CLOSE}`;

test("the kinds of a version over the model's fix are read from their letters", () => {
  const text = `${mark("A", "פסקה ")}${mark("O", "חדשה")}${mark("V", "ישנה")} ${mark("D", "מילה")} ${mark("K", "נשארת")}${mark("V", "[^g-00000001]")}`;
  assert.deepEqual(
    inline(text).map((piece) => [piece.type, piece.text ?? piece.id, piece.changes]),
    [
      ["text", "פסקה ", ["added"]],
      ["text", "חדשה", ["modelLeftOut"]],
      ["text", "ישנה", ["versionAdded"]],
      ["text", " ", undefined],
      ["text", "מילה", ["pageLeftOut"]],
      ["text", " ", undefined],
      ["text", "נשארת", ["kept"]],
      ["mark", "g-00000001", ["versionAdded"]],
    ]
  );
});

test("the legend counts what a version over the model's fix changes in it, apart from the model's", () => {
  const changed = `${mark("A", "פסקה ")}${mark("O", "חדשה")}${mark("V", "ישנה")} ${mark("D", "מילה")} ${mark("K", "נשארת")}`;
  const passages = [{ where: [], parts: [{ kind: "changed", text: changed }] }];
  const over = { ...version("ישנה"), passages, against_model: true };
  const alone = { ...version("אחרת"), passages: [{ where: [], parts: [{ kind: "changed", text: mark("A", "אחרת") }] }], against_model: false };
  const page = { fixes: [fix("p:3.1", { reviews: reviewed([review("reader-1", "minor", over), review("reader-2", "minor", alone)]) })] };
  const counts = fixLegendCounts(page);
  assert.equal(counts.added, 0); // the model's own drawing has no passage here
  assert.deepEqual([counts.versionAdded, counts.versionLeftOut, counts.versionKept, counts.versionsOverModel], [2, 2, 1, 1]);
  const decided = { fixes: [{ ...page.fixes[0], status: "accepted" }] };
  assert.deepEqual([fixLegendCounts(decided).versionLeftOut, fixLegendCounts(decided).versionsOverModel], [0, 0]);
});

test("a version's claim lines are compared with the model's by their whole content", () => {
  const model = {
    edits: [{ old: "ישן", new: "חדש" }],
    joins: [{ claim: "g-1", to: "g-2" }],
    points: [{ kind: "repeat", statement: "טענה", claims: ["g-3"] }],
    left_out: [{ claim: "g-4", reason: "Off topic." }],
  };
  const same = versionDifferences(model, { ...model, why: "other" });
  assert.deepEqual([same.sameText, same.claimsDiffer, same.dropped], [true, false, []]);
  const other = versionDifferences(model, { ...model, points: [{ kind: "repeat", statement: "טענה אחרת", claims: ["g-3"] }], left_out: [] });
  assert.equal(other.sameText, true);
  assert.equal(other.claimsDiffer, true);
  assert.deepEqual(
    other.lines.map((line) => [line.kind, line.differs]),
    [
      ["join", false],
      ["point", true],
    ]
  );
  assert.deepEqual(
    other.dropped.map((line) => line.kind),
    ["point", "left_out"]
  );
  assert.equal(versionDifferences(model, { ...model, edits: [{ old: "ישן", new: "אחר" }] }).sameText, false);
});
