import assert from "node:assert/strict";
import { test } from "node:test";
import {
  BY_YOU_KEY,
  byEntity,
  claimState,
  conversationParams,
  countsText,
  entitySections,
  groupPeopleText,
  keepSelection,
  keepToast,
  listsWarning,
  monthDate,
  peopleText,
  piecesNote,
  piecesOnly,
  publishedNow,
  reasonCounts,
  releaseToast,
  shownClaims,
  STATUS,
  UPDATE_BADGES,
  whyText,
  WHY_LABELS,
} from "../src/tools/withheld/withheld.js";
import { releasedRows, rowKey } from "../src/tools/withheld/groups.js";
import { updateBadges } from "@shell";

test("people are counted, never named", () => {
  assert.equal(peopleText(1), "backed by 1 person");
  assert.equal(peopleText(3), "backed by 3 people");
  assert.equal(groupPeopleText({ people: 3, people_unmarked: 3 }, 2), "3 people back these claims");
  assert.equal(
    groupPeopleText({ people: 1, people_unmarked: 2 }, 2),
    "1 person backs these claims (2 before the claims you kept withheld): fewer than 2, so nothing is released"
  );
});

test("every reason the server gives has a label and a sentence", () => {
  for (const why of ["kept", "waiting", "unusable", "short", "same_person", "unmatched", "alone"]) {
    assert.ok(WHY_LABELS[why], why);
    assert.notEqual(whyText(why), why);
  }
  assert.match(whyText("waiting"), /python -m step_5_same_complaint\.run/);
  assert.match(whyText("short", 3), /fewer than 3 people/);
  assert.match(whyText("same_person", 3), /same member made both.*3 different people/);
});

test("the toolbar counts and the warning about lists the check has not answered", () => {
  assert.equal(
    countsText({ withheld: 391, released: 12, released_by_you: 5, still_withheld: 374, kept: 1 }),
    "391 withheld by the rule · 374 withheld now · 12 released by the check · 5 released by you · 1 kept withheld by you"
  );
  assert.equal(countsText(undefined), "");
  assert.equal(listsWarning({ answered: 4, waiting: 0, unusable: 0 }), null);
  assert.match(listsWarning({ answered: 0, waiting: 1, unusable: 0 }), /^1 entity waits for the check/);
  assert.equal(
    listsWarning({ answered: 0, waiting: 2, unusable: 1 }),
    "2 entities wait for the check (run python -m step_5_same_complaint.run): until it answers, only what their earlier answer grouped is released; the answer about 1 entity was unusable: nothing of it is released."
  );
  assert.equal(
    listsWarning({ answered: 0, waiting: 0, unusable: 2 }),
    "the answer about 2 entities was unusable: nothing of them is released."
  );
});

test("months, toasts and the selection after a change", () => {
  assert.equal(monthDate("2024-03"), "2024-03-15");
  assert.equal(monthDate(null), null);
  assert.match(keepToast(true), /will not release/);
  assert.match(keepToast(false), /may release/);
  const items = [{ id: "a" }, { id: "b" }];
  const key = (item) => item.id;
  assert.equal(keepSelection(items, key, "b"), "b");
  assert.equal(keepSelection(items, key, "z"), "a");
  assert.equal(keepSelection([], key, "a"), null);
});

test("a claim released in the view keeps its place until the view is loaded again", () => {
  const items = [
    { short_id: "g-a", withheld: true },
    { short_id: "g-b", withheld: false, hand_released: true },
    { short_id: "g-c", withheld: true },
    { short_id: "g-d", withheld: false, hand_released: false },
  ];
  assert.deepEqual(
    shownClaims(items, new Set()).map((claim) => claim.short_id),
    ["g-a", "g-c"]
  );
  assert.deepEqual(
    shownClaims(items, new Set(["g-b", "g-d"])).map((claim) => claim.short_id),
    ["g-a", "g-b", "g-c", "g-d"]
  );
  assert.deepEqual(items.map(claimState), ["withheld", "by_you", "withheld", "released"]);
  for (const state of ["by_you", "released"]) assert.ok(STATUS[state].label, state);
  assert.equal(STATUS.by_you.label, "Released by you");
});

test("the Released view lists your own releases first, then one row per group", () => {
  const byYou = [{ short_id: "g-b" }];
  const entity = { entity_id: "e0001", entity_name: "Agency", released: 1, groups: [{ key: "e0001/g-a", claims: [] }, { key: "e0001/g-c", claims: [] }] };
  const rows = releasedRows([entity], byYou);
  assert.deepEqual(rows.map(rowKey), [BY_YOU_KEY, "e0001/g-a", "e0001/g-c"]);
  assert.equal(rows[0].by_you, byYou);
  assert.equal(rows[1].entity_name, "Agency");
  assert.equal(releasedRows([], []).length, 1);
});

test("the release toasts and the conversation link", () => {
  assert.match(releaseToast(true), /^Released/);
  assert.match(releaseToast(false), /^Withheld again/);
  assert.deepEqual(conversationParams({ thread_id: "t-1" }), { thread: "t-1" });
  assert.deepEqual(conversationParams({ thread_id: "t-1", message_ids: [] }), { thread: "t-1" });
});

test("the conversation opens at the first message the claim rests on, with all of them marked", () => {
  assert.deepEqual(conversationParams({ thread_id: "t-1", message_ids: ["m4", "m9"] }), { thread: "t-1", message: "m4", marked: "m4,m9" });
});

test("a withheld claim that is one piece of a published message can be picked out", () => {
  const claims = [
    { short_id: "g-1", published_siblings: 0 },
    { short_id: "g-2", published_siblings: 1 },
    { short_id: "g-3", published_siblings: 4 },
  ];
  assert.deepEqual(piecesOnly(claims).map((claim) => claim.short_id), ["g-2", "g-3"]);
  assert.equal(piecesNote(claims[0], String), null);
  assert.equal(piecesNote({}, String), null);
  assert.match(piecesNote(claims[1], String), /^One piece of a longer message: 1 published claim rests on the same message\./);
  assert.match(piecesNote(claims[2], String), /4 published claims rest on the same message/);
});

test("the withheld claims are listed by entity, the most talked-about entity first", () => {
  const claim = (short_id, filed_under, filed_under_claims, withheld = true, why = "unmatched") => ({
    short_id, filed_under, filed_under_claims, withheld, why: withheld ? why : null,
  });
  const claims = [
    claim("g-1", "Small clinic", 3, true, "alone"),
    claim("g-2", "A country", 1464),
    claim("g-3", "Agency", 77),
    claim("g-4", "A country", 1464, false),
    claim("g-5", "Another agency", 77),
    claim("g-6", "A country", 1464),
  ];
  const listed = byEntity(claims);
  // a country first, the smallest provider last; inside an entity the order they came in
  assert.deepEqual(listed.map((item) => item.short_id), ["g-2", "g-4", "g-6", "g-3", "g-5", "g-1"]);
  assert.deepEqual(claims.map((item) => item.short_id), ["g-1", "g-2", "g-3", "g-4", "g-5", "g-6"]);
  const heading = entitySections(listed, String);
  // a claim released in the view keeps its row, and is no longer counted as withheld
  assert.equal(heading(listed[0]), "“\u2068A country\u2069” · 2 withheld · named by 1464 claims");
  assert.equal(heading(listed[1]), heading(listed[0]));
  assert.equal(heading(listed[5]), "“\u2068Small clinic\u2069” · 1 withheld · named by 3 claims");
  assert.equal(reasonCounts(listed, String), "No same complaint 4 · Only complaint 1");
  assert.equal(reasonCounts([], String), "");
});

test("every reason of the last update has its badge; a claim that leaves the wiki stands out", () => {
  const labels = ["new", "released", "withheld_again", "withheld"].map((reason) => updateBadges({ update: [reason] }, UPDATE_BADGES)[0]);
  assert.deepEqual(
    labels.map((badge) => badge.label),
    ["New", "Released by the last update", "Withheld again by the last update", "Withheld by the last update"]
  );
  assert.deepEqual(
    labels.map((badge) => badge.badge),
    ["badge-sky", "badge-sky", "badge-amber", "badge-amber"]
  );
});

test("the Still withheld view holds withheld claims only, with the filter or without", () => {
  const items = [
    { short_id: "g-a", withheld: true, update: ["new"] },
    { short_id: "g-b", withheld: false, update: ["released"] },
    { short_id: "g-c", withheld: true, update: [] },
    { short_id: "g-d", withheld: false, update: [] },
    { short_id: "g-e", withheld: false, update: ["new"], hand_released: true },
  ];
  const ids = (claims) => claims.map((claim) => claim.short_id);
  // a claim the update released is in the Released view, never here
  assert.deepEqual(ids(shownClaims(items, new Set(), { updated: true })), ["g-a"]);
  assert.deepEqual(ids(shownClaims(items, new Set())), ["g-a", "g-c"]);
  // released in this view since it was loaded: it keeps its place, with the filter too
  assert.deepEqual(ids(shownClaims(items, new Set(["g-e"]), { updated: true })), ["g-a", "g-e"]);
  // a search by short ids shows every claim found
  assert.deepEqual(ids(shownClaims(items, new Set(), { byId: true })), ["g-a", "g-b", "g-c", "g-d", "g-e"]);
  assert.deepEqual(ids(shownClaims(items, new Set(), { byId: true, updated: true })), ["g-a", "g-b", "g-c", "g-d", "g-e"]);
});

test("under the filter the Released view keeps only the groups and hand releases the update changed", () => {
  const changed = { short_id: "g-a", update: ["released"] };
  const quiet = { short_id: "g-b", update: [] };
  const entities = [
    { entity_id: "e1", entity_name: "One", released: 1, groups: [{ key: "e1/g-a", claims: [changed, quiet] }, { key: "e1/g-b", claims: [quiet] }] },
    { entity_id: "e2", entity_name: "Two", released: 1, groups: [{ key: "e2/g-b", claims: [quiet] }] },
  ];
  const byYou = [quiet, { short_id: "g-c", update: ["withheld_again"] }];
  const rows = releasedRows(entities, byYou, true);
  assert.deepEqual(rows.map(rowKey), [BY_YOU_KEY, "e1/g-a"]);
  assert.deepEqual(rows[0].by_you.map((claim) => claim.short_id), ["g-c"]);
  assert.deepEqual(releasedRows(entities, [quiet], true).map(rowKey), ["e1/g-a"]); // no hand release changed: no row
  assert.deepEqual(releasedRows(entities, byYou, false).map(rowKey), [BY_YOU_KEY, "e1/g-a", "e1/g-b", "e2/g-b"]);
});

test("a card's button follows where the claim stands", () => {
  assert.equal(publishedNow({ status: "by_you" }), true);
  assert.equal(publishedNow({ status: "released" }), true);
  assert.equal(publishedNow({ status: "short" }), false);
  assert.equal(publishedNow({ status: "kept" }), false);
});

test("a phone shows the chosen item only when one is chosen (the shell's two screens)", async () => {
  const { phoneScreen, DETAIL_SCREEN, LIST_SCREEN } = await import("@shell");
  assert.equal(phoneScreen(DETAIL_SCREEN, "g-1"), DETAIL_SCREEN);
  assert.equal(phoneScreen(DETAIL_SCREEN, null), LIST_SCREEN);
  assert.equal(phoneScreen(LIST_SCREEN, "g-1"), LIST_SCREEN);
});
