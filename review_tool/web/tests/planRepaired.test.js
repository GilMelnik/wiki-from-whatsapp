import assert from "node:assert/strict";
import { test } from "node:test";
import { changedText, FAULT_LABELS, faultLabel, isRepair } from "@shell";
import { restorePath, undoCorrectionPath } from "../src/tools/plan/claimConversation.js";
import {
  ALL_FAULTS,
  DROPPED,
  faultOptions,
  LISTS,
  listPath,
  nameChanges,
  nameRemovedLabel,
  PAGE_SIZE,
  REPAIRED_ID,
  repairedRows,
  revertPath,
  revertText,
  REWRITTEN,
  subtitle,
  tabLabel,
  totalText,
} from "../src/tools/plan/repairedClaims.js";

// A synthetic answer in the shape GET /api/plan/repaired gives (only what the helpers read).
const LISTING = { kind: REWRITTEN, counts: { rewritten: 1500, dropped: 600 }, faults: { thin: 2, context_missing: 40, odd_kind: 1 }, total: 1500 };

test("the list row shows only once the repair changed a claim", () => {
  assert.deepEqual(repairedRows(null), []);
  assert.deepEqual(repairedRows({ counts: { rewritten: 0, dropped: 0 } }), []);
  assert.deepEqual(repairedRows(LISTING), [{ id: REPAIRED_ID, kind: "repaired_claims", rewritten: 1500, dropped: 600 }]);
});

test("a page of a list, filtered by a fault or not", () => {
  assert.equal(listPath(REWRITTEN, ALL_FAULTS, 0), `/repaired?kind=rewritten&offset=0&limit=${PAGE_SIZE}`);
  assert.equal(listPath(DROPPED, "dated", 100, 50), "/repaired?kind=dropped&offset=100&limit=50&fault=dated");
});

test("the rewrites that took a name off the claim: the path, the words and the lines of an item", () => {
  assert.equal(listPath(REWRITTEN, ALL_FAULTS, 50, 50, true), "/repaired?kind=rewritten&offset=50&limit=50&name_removed=true");
  assert.equal(listPath(DROPPED, ALL_FAULTS, 0, 50, true), "/repaired?kind=dropped&offset=0&limit=50"); // no names to compare there
  assert.equal(nameRemovedLabel({ with_name_removed: 1630 }), "A name was removed (1,630)");
  assert.equal(nameRemovedLabel(null), "A name was removed (0)");
  assert.deepEqual(nameChanges({ names_removed: ["Shop A"], names_added: [] }), [{ label: "Names removed", names: ["Shop A"] }]);
  assert.deepEqual(nameChanges({ names_removed: [], names_added: [] }), []);
  assert.deepEqual(nameChanges({}), []);
  assert.equal(totalText(12, "", true), "12 claims that lost a name");
  assert.equal(totalText(1, "thin", true), "1 claim with this fault that lost a name");
});

test("the fault filter lists the list's faults in the prompt's order, unknown ones last", () => {
  assert.deepEqual(faultOptions(LISTING), [
    { value: "", label: "All faults" },
    { value: "context_missing", label: "Context missing (40)" },
    { value: "thin", label: "Thin but true (2)" },
    { value: "odd_kind", label: "odd_kind (1)" },
  ]);
  assert.deepEqual(faultOptions(null), [{ value: "", label: "All faults" }]);
  assert.equal(faultLabel("provider_name_dropped"), "Provider's name dropped");
  assert.deepEqual(Object.keys(FAULT_LABELS), ["context_missing", "provider_name_dropped", "not_faithful", "dated", "irrelevant", "empty", "thin"]);
});

test("the words of the view", () => {
  assert.deepEqual(LISTS.map((list) => tabLabel(list, LISTING.counts)), ["Rewritten (1,500)", "Dropped (600)"]);
  assert.equal(subtitle(LISTING.counts), "1,500 rewritten · 600 dropped");
  assert.equal(subtitle(undefined), null);
  assert.equal(totalText(1, ""), "1 claim");
  assert.equal(totalText(12, "dated"), "12 claims with this fault");
});

test("undo takes a rewrite back and restore a drop, through the Privacy tool's routes", () => {
  assert.equal(revertPath(REWRITTEN, "t-1-ab"), undoCorrectionPath("t-1-ab"));
  assert.equal(revertPath(DROPPED, "t-1/ab"), "/corrections/t-1%2Fab/restore");
  assert.equal(restorePath("x"), "/corrections/x/restore");
  assert.match(revertText(REWRITTEN, "g-1"), /^Undid the repair of the claim g-1/);
  assert.match(revertText(DROPPED, "g-1"), /^Restored the claim g-1/);
});

test("the dialog says who changed a claim", () => {
  assert.equal(isRepair({ by: "repair" }), true);
  assert.equal(isRepair({ by: "owner" }), false);
  assert.equal(isRepair(null), false);
  assert.equal(changedText({ by: "repair" }, "today"), "Rewritten by the claim repair on today.");
  assert.equal(changedText({ by: "owner", after_repair: true }, "today"), "Corrected by hand on today, over the claim repair's rewrite.");
  assert.equal(changedText({}, "today"), "Corrected by hand on today.");
});
