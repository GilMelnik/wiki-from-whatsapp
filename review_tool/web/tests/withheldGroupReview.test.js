import assert from "node:assert/strict";
import { test } from "node:test";
import {
  changedByChoice,
  CHOICES,
  choiceOf,
  choiceText,
  groupFacts,
  groupMarksText,
  groupUpdate,
  heldBack,
  releasedRows,
  releasedSection,
  rowKey,
  statusesOf,
} from "../src/tools/withheld/groups.js";
import { BY_YOU_KEY, RELEASED_VIEW, tabCounts, WITHHELD_VIEW } from "../src/tools/withheld/withheld.js";

// Synthetic groups in the shape GET /released gives them (task 113b): made-up ids and names.
const claim = (id, status, more = {}) => ({ short_id: id, status, supporter_count: 1, kept: status === "kept", update: [], ...more });
const entity = (groups) => ({ entity_id: "e-1", entity_name: "סוכנות לדוגמה", released: 2, groups });

test("each tab counts its own kind, of all claims or of the last update's", () => {
  const tabs = { released: { all: 17, updated: 3 }, withheld: { all: 29, updated: 5 } };
  assert.deepEqual(tabCounts(tabs), { [RELEASED_VIEW]: 17, [WITHHELD_VIEW]: 29 });
  assert.deepEqual(tabCounts(tabs, true), { [RELEASED_VIEW]: 3, [WITHHELD_VIEW]: 5 });
  assert.deepEqual(tabCounts(undefined), {});
});

test("the group rows sit under their entity's name", () => {
  const group = { key: "e-1/g-1", label: "did not return the deposit", people: 2, people_unmarked: 2, claims: [claim("g-1", "released"), claim("g-2", "released")] };
  const rows = releasedRows([entity([group])], []);
  assert.deepEqual(rows.map(rowKey), [BY_YOU_KEY, "e-1/g-1"]);
  assert.equal(releasedSection(rows[0]), null);
  assert.equal(releasedSection(rows[1], String), "“⁨סוכנות לדוגמה⁩” · 2 released");
  assert.equal(groupFacts(rows[1]), "2 claims · 2 people");
  assert.equal(groupMarksText(rows[1]), null);
  assert.equal(heldBack(rows[1]), false);
});

test("a group row says what your marks changed, and when they hold it all back", () => {
  const marked = { people: 1, people_unmarked: 3, claims: [claim("g-1", "kept"), claim("g-2", "by_you"), claim("g-3", "published", { supporter_count: 2 })] };
  assert.equal(groupFacts(marked), "3 claims · 1 person (3 without your marks)");
  assert.equal(groupMarksText(marked), "1 kept withheld by you · 1 released by you");
  assert.equal(heldBack(marked), false);
  const all = { people: 0, people_unmarked: 2, claims: [claim("g-1", "kept"), claim("g-2", "kept")] };
  assert.equal(heldBack(all), true);
  assert.equal(groupMarksText(all), "2 kept withheld by you");
  const updates = { claims: [claim("g-1", "released", { update: ["new"] }), claim("g-2", "kept", { update: ["new"] }), claim("g-3", "released")] };
  assert.deepEqual(groupUpdate(updates), { update: ["new"] });
});

test("each choice writes one mark through one route", () => {
  const [released, withheld] = CHOICES;
  assert.deepEqual([released.label, released.route, released.body], ["Released", "release", { release: true }]);
  assert.deepEqual([withheld.label, withheld.route, withheld.body], ["Withheld", "keep", { keep: true }]);
  assert.match(released.toast, /^Released/);
  assert.match(withheld.toast, /^Kept withheld/);
});

test("where each claim of a group stands, and what its card says", () => {
  const cases = [
    // released by the check: "Withheld" would keep it back
    ["released", "released", "Released by the check."],
    // kept withheld by you: "Released" takes the mark away (and releases by hand if the group falls short)
    ["kept", "withheld", "Withheld by you: it stays off every page, and it backs no other claim of this group."],
    // withheld because a claim you kept no longer backs it (or the same member made the rest): "Released" releases it by hand
    [
      "short",
      "withheld",
      "Withheld: without the claims you kept withheld, fewer than 2 different people back this group. Choose “Released” to release it by hand.",
    ],
    // released by your hand: "Withheld" takes the hand release away and keeps it withheld
    ["by_you", "released", "Released by you: the check alone would not release it now."],
  ];
  for (const [status, choice, text] of cases) {
    assert.equal(choiceOf(claim("g-1", status)), choice, status);
    assert.equal(choiceText(claim("g-1", status), 2), text, status);
  }
  // two people back it on its own: nothing to decide
  const published = claim("g-1", "published", { supporter_count: 2 });
  assert.equal(choiceOf(published), null);
  assert.equal(choiceText(published, 2), "Published anyway: 2 people back it on its own; nothing to decide.");
});

test("a choice that changes another claim of the group is told on that claim", () => {
  // before: both released; you keep g-1 withheld; g-2 loses its backing (same member left)
  const before = statusesOf({ claims: [claim("g-1", "released"), claim("g-2", "released"), claim("g-3", "published")] });
  const after = { claims: [claim("g-1", "kept"), claim("g-2", "short"), claim("g-3", "published")] };
  assert.deepEqual([...changedByChoice(before, after, "g-1")], ["g-2"]);
  // you release g-1 again: g-2 is released by the check again
  const back = { claims: [claim("g-1", "released"), claim("g-2", "released"), claim("g-3", "published")] };
  assert.deepEqual([...changedByChoice(statusesOf(after), back, "g-1")], ["g-2"]);
  // a claim you release by hand changes nobody else
  const byHand = { claims: [claim("g-1", "kept"), claim("g-2", "by_you"), claim("g-3", "published")] };
  assert.deepEqual([...changedByChoice(statusesOf(after), byHand, "g-2")], []);
});
