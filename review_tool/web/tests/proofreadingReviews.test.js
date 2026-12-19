import assert from "node:assert/strict";
import { test } from "node:test";
import { CHANGE_CLOSE, CHANGE_OPEN } from "../src/shell/markdown.js";
import { fixLegendCounts } from "../src/shell/proposals.js";
import { reviewsProblemNotes, suggestionGroups, versionDifferences } from "../src/shell/reviews.js";
import { LANGUAGE_KIND, MISTAKE, REWORDING, showsReviews } from "../src/tools/proofreading/proofreading.js";

// Synthetic answers of GET /edits and GET /edits/page with the reviews of each language edit
// (task 126): a version is another `new` for the same `old`, sent with its `edits` and `warning`.
const mark = (letter, text) => `${CHANGE_OPEN}${letter}${text}${CHANGE_CLOSE}`;
const review = (by, verdict = "sound", suggestion = null) => ({ by, verdict, note: "A note.", suggestion });
const version = (newText, why = "w", extra = {}) => ({ new: newText, why, edits: [{ old: "ישן", new: newText }], warning: null, acceptable: true, problem: "", passages: [], undrawn: [], against_model: true, ...extra });
const edit = (id, extra = {}) => ({ id, status: "proposed", group: MISTAKE, kind: "grammar", why: "w", old: "ישן", new: "חדש", edits: [{ old: "ישן", new: "חדש" }], warning: null, passages: [], undrawn: [], acceptable: true, reviews: { shown: [], stale: 0, sound: false }, ...extra });

test("a page's row carries its groups' counts, then the review badges", () => {
  const row = { page_id: "a", proposed: 3, waiting: { [MISTAKE]: 2, [REWORDING]: 1 }, reviews: { sound: 1, suggestion: 1, fault: 1, unreviewed: 0 } };
  assert.deepEqual(
    LANGUAGE_KIND.rowBadges(row).map((badge) => badge.text),
    ["2 mistakes", "1 rewording", "1 sound", "1 with a version", "1 fault"]
  );
  assert.deepEqual(LANGUAGE_KIND.rowBadges({ waiting: { [MISTAKE]: 0, [REWORDING]: 0 } }), []);
});

test("the page says why its reviews cannot be shown, and nothing else about them", () => {
  assert.deepEqual(LANGUAGE_KIND.pageNotes({ reviews_problem: null, fixes: [edit("a:L1.1")] }), []);
  const notes = LANGUAGE_KIND.pageNotes({ reviews_problem: "proofread_reviews.json is not valid JSON", fixes: [] });
  assert.deepEqual(notes, [{ tone: "warning", text: "The reviews cannot be shown: proofread_reviews.json is not valid JSON" }]);
  assert.equal(LANGUAGE_KIND.pageNotes, reviewsProblemNotes);
  assert.equal(LANGUAGE_KIND.noun, "edit");
  // no button of the page takes the edits every reviewer called sound
  assert.deepEqual(LANGUAGE_KIND.pageActions({ fixes: [edit("a:L1.1", { reviews: { shown: [], stale: 0, sound: true } })] }), []);
});

test("before the readers ran an edit shows no reviews, unless it was accepted in a version", () => {
  assert.equal(showsReviews({ reviews_file: true }, edit("a:L1.1")), true);
  assert.equal(showsReviews({ reviews_file: false }, edit("a:L1.1")), false);
  assert.equal(showsReviews({ reviews_file: false }, edit("a:L1.1", { status: "accepted", model: { old: "ישן", new: "חדש" } })), true);
  assert.equal(showsReviews({}, edit("a:L1.1")), true);
});

test("readers who propose the same new text show as one version", () => {
  const groups = suggestionGroups(edit("a:L1.1", { reviews: { shown: [review("orchestrator"), review("reader-1", "minor", version("אחר")), review("reader-2", "minor", version("אחר", "Other words.")), review("reader-3", "fault", version("שונה"))], stale: 0, sound: false } }));
  assert.deepEqual(groups.map((group) => group.by), [["reader-1", "reader-2"], ["reader-3"]]);
  assert.equal(groups[0].suggestion.new, "אחר");
});

test("a version of an edit differs from the model's by its text alone", () => {
  const model = edit("a:L1.1");
  assert.deepEqual([versionDifferences(model, version("חדש")).sameText, versionDifferences(model, version("חדש")).claimsDiffer], [true, false]);
  assert.equal(versionDifferences(model, version("אחר")).sameText, false);
  assert.deepEqual(versionDifferences(model, version("אחר")).lines, []);
});

test("the legend counts what a version changes in the model's edit", () => {
  const passages = [{ where: [], parts: [{ kind: "changed", text: `משפט על ${mark("A", "ה")}${mark("O", "תורים")}${mark("V", "תורות")}.` }, { kind: "context", text: "הבא." }] }];
  const page = { fixes: [edit("a:L1.1", { reviews: { shown: [review("reader-1", "minor", version("התורות", "w", { passages }))], stale: 0, sound: false } })] };
  const counts = fixLegendCounts(page);
  assert.deepEqual([counts.versionAdded, counts.versionLeftOut, counts.versionsOverModel], [1, 1, 1]);
});
