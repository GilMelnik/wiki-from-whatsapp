import assert from "node:assert/strict";
import { test } from "node:test";
import {
  checkReleaseText,
  claimsBelow,
  groupPeopleText,
  keptReleaseText,
  partnerCount,
  partnerGroups,
  releasedByGroupText,
  shownClaimIds,
  supportLine,
  whyText,
} from "../src/tools/withheld/withheld.js";

// Synthetic groups in the shape a claim's `groups` has (GET /withheld, task 113): the group's
// OTHER claims with where each stands.
const partner = (id, more = {}) => ({ short_id: id, status: "short", kept: false, supporter_count: 1, ...more });
const group = (claims, people, peopleUnmarked = people, more = {}) => ({
  entity_id: "e-1",
  entity_name: "סוכנות לדוגמה",
  label: "did not return the deposit",
  people,
  people_unmarked: peopleUnmarked,
  claims,
  ...more,
});

test("a kept claim says the check would release it without the mark, and through which claims", () => {
  const groups = [group([partner("g-2")], 1, 2)];
  assert.equal(
    whyText("kept", 2, groups),
    "You marked it “keep withheld”: the check never releases it. Without the mark, the check would release it: it grouped it with the claim below, and together they are backed by 2 different people."
  );
  assert.equal(
    keptReleaseText([group([partner("g-2"), partner("g-3")], 1, 3)], 2),
    "Without the mark, the check would release it: it grouped it with the 2 claims below, and together they are backed by 3 different people."
  );
  // the partner is kept too: only both marks away release it
  assert.equal(
    keptReleaseText([group([partner("g-2", { kept: true, status: "kept" })], 0, 2)], 2),
    "Without your “keep withheld” marks on it and on the claims below you kept withheld, the check would release it: it grouped it with the claim below, and together they are backed by 2 different people."
  );
  // a group of the same person releases nothing: the sentence stays as it was
  assert.equal(keptReleaseText([group([partner("g-2")], 1, 1)], 2), null);
  assert.equal(whyText("kept", 2, []), "You marked it “keep withheld”: the check never releases it.");
});

test("a claim in two groups names the group, or counts the groups", () => {
  const two = [group([partner("g-2")], 1, 2), group([partner("g-3")], 1, 1, { entity_id: "e-2", label: "lost the papers" })];
  assert.match(keptReleaseText(two, 2), /with the claim below under “did not return the deposit”, and together they are backed by 2 different people\.$/);
  const both = [group([partner("g-2")], 1, 2), group([partner("g-3")], 1, 3, { entity_id: "e-2" })];
  assert.match(keptReleaseText(both, 2), /with the claims below in 2 groups, and in each group together they are backed by at least 2 different people\.$/);
});

test("short and same person name the claims shown below", () => {
  const kept = [group([partner("g-2", { kept: true, status: "kept" })], 1, 2)];
  assert.equal(
    whyText("short", 2, kept),
    "The check grouped it with the same complaint in the claim below, but without the claims you kept withheld (marked “Kept withheld” below) fewer than 2 people back the group."
  );
  const twice = [group([partner("g-2"), partner("g-3")], 1, 1)];
  assert.equal(
    whyText("same_person", 2, twice),
    "The check found the same complaint in the 2 claims below, but the same member made them all: one person who says a thing twice still counts as one, and the rule asks for 2 different people."
  );
  assert.match(whyText("same_person", 2, [group([partner("g-2")], 1, 1)]), /in the claim below, but the same member made both/);
});

test("a claim the check releases says which claims back it", () => {
  assert.equal(
    checkReleaseText([group([partner("g-2", { status: "published", supporter_count: 2 })], 3)], 2),
    "The check releases it: it grouped it with the claim below, and together they are backed by 3 different people."
  );
  assert.equal(
    checkReleaseText([group([partner("g-2"), partner("g-3", { kept: true, status: "kept" })], 2, 3)], 2),
    "The check releases it: it grouped it with the 2 claims below, and without the ones you kept withheld together they are backed by 2 different people."
  );
  assert.equal(checkReleaseText([], 2), "The check releases it.");
});

test("a card of the Released view says when its group, not its own count, releases it", () => {
  const released = { short_id: "g-1", status: "released", supporter_count: 1, kept: false };
  const shown = group([released, partner("g-2", { status: "released" })], 3);
  assert.equal(
    releasedByGroupText(released, shown, 2),
    "On its own it is backed by 1 person. It is released because the claims of this group together are backed by 3 different people (the other claims of the group are on this screen)."
  );
  const withKept = group([released, partner("g-2", { kept: true, status: "kept" })], 2, 3);
  assert.match(releasedByGroupText(released, withKept, 2), /the claims of this group you did not keep withheld together are backed by 2 different people/);
  // this group is short (a claim kept withheld): another group of another entity releases it
  assert.match(releasedByGroupText(released, group([released], 1, 2), 2), /^On its own it is backed by 1 person\. It is released by another group it is in/);
  for (const status of ["kept", "by_you", "short", "published"]) assert.equal(releasedByGroupText({ ...released, status }, shown, 2), null);
});

test("the group's people under a claim name this claim and the claims below it", () => {
  assert.equal(
    groupPeopleText(group([partner("g-2")], 3), 2, `this claim and ${claimsBelow(1)}`),
    "3 people back this claim and the claim below"
  );
  assert.equal(
    groupPeopleText(group([partner("g-2"), partner("g-3")], 1, 2), 2, `this claim and ${claimsBelow(2)}`),
    "1 person backs this claim and the 2 claims below (2 before the claims you kept withheld): fewer than 2, so nothing is released"
  );
});

test("a group with no other claim is not shown, and a partner counts once", () => {
  const groups = [group([], 1), group([partner("g-2")], 2), group([partner("g-2")], 2, 2, { entity_id: "e-2" })];
  assert.equal(partnerGroups(groups).length, 2);
  assert.equal(partnerCount(groups), 1);
  assert.deepEqual(partnerGroups(undefined), []);
});

test("a lone author's line says so plainly; every other line still adds up", () => {
  assert.equal(supportLine({ supporters: 1, wrote: 1, reacted: [] }), "Backed by 1 person: its author. No one else wrote or reacted in support.");
  assert.equal(supportLine({ supporters: 1, wrote: 0, reacted: [{ emoji: "👍", people: 1 }] }), "Backed by 1 person: 1 reacted 👍");
  assert.equal(supportLine({ supporters: 2, wrote: 2, reacted: [] }), "Backed by 2 people: 2 wrote");
  assert.equal(supportLine({ supporters: 0, wrote: 0, reacted: [] }), "Backed by 0 people");
});

test("the supports are asked for the other claims of a claim's groups too", () => {
  const claim = { short_id: "g-1", groups: [group([partner("g-2")], 2), group([partner("g-2"), partner("g-3")], 2, 2, { entity_id: "e-2" })] };
  assert.deepEqual(shownClaimIds("withheld", claim, null), ["g-1", "g-2", "g-3"]);
  assert.deepEqual(shownClaimIds("released", null, { by_you: [claim, { short_id: "g-4", groups: [] }] }), ["g-1", "g-2", "g-3", "g-4"]);
});
