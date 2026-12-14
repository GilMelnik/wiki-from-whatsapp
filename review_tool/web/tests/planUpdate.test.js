import assert from "node:assert/strict";
import { test } from "node:test";
import { updateBadges } from "@shell";
import { claimsQuery, DEFAULT_CLAIM_VIEW } from "../src/tools/plan/assign.js";
import { CLAIM_UPDATE_BADGES, PROPOSAL_UPDATE_BADGES, updateCount, updatedItems } from "../src/tools/plan/plan.js";

// A synthetic plan: category c1 holds pages p1 and p2, category c2 holds page p3; labels l1 and
// l2 of kind "country", l3 of kind "topic". The last update put claims on p2 and l2 (made up).
const overview = {
  nodes: [
    { id: "c1", kind: "category", parent_id: null },
    { id: "p1", kind: "page", parent_id: "c1" },
    { id: "p2", kind: "page", parent_id: "c1" },
    { id: "c2", kind: "category", parent_id: null },
    { id: "p3", kind: "page", parent_id: "c2" },
  ],
  assignments: { update: { claims: 4, unplaced: 1, pages: { p2: 3 }, labels: { l2: 1 }, proposals: 1 } },
};

test("under the filter the tree keeps the pages the update reached, with their categories", () => {
  const items = [
    { id: "__overview", kind: "overview" },
    { id: "__unplaced", kind: "unplaced" },
    { id: "__proposal:a", kind: "proposal", proposal: { update: ["new_claims"] } },
    { id: "__proposal:b", kind: "proposal", proposal: { update: [] } },
    ...overview.nodes,
  ];
  assert.deepEqual(updatedItems(items, overview).map((item) => item.id), ["__overview", "__unplaced", "__proposal:a", "c1", "p2"]);
  assert.equal(updateCount(overview, "p2"), 3);
  assert.equal(updateCount(overview, "p1"), 0);
  assert.equal(updateCount({}, "p1"), 0);
});

test("under the filter the labels keep the ones the update reached, each kind still headed", () => {
  const labels = [
    { id: "l1", kind: "label", labelKind: "country", first: true },
    { id: "l2", kind: "label", labelKind: "country", first: false },
    { id: "l3", kind: "label", labelKind: "topic", first: true },
  ];
  assert.deepEqual(updatedItems(labels, overview), [{ id: "l2", kind: "label", labelKind: "country", first: true }]);
});

test("the claim lists ask for the claims of the update; the badges", () => {
  assert.equal(claimsQuery("page", "p2", DEFAULT_CLAIM_VIEW, 0, true).updated, "true");
  assert.equal(claimsQuery("page", "p2", DEFAULT_CLAIM_VIEW, 0).updated, undefined);
  assert.deepEqual(updateBadges({ update: ["new"] }, CLAIM_UPDATE_BADGES).map((b) => b.label), ["New"]);
  assert.deepEqual(updateBadges({ update: ["new_claims"] }, PROPOSAL_UPDATE_BADGES).map((b) => b.label), ["Names claims of the last update"]);
});
