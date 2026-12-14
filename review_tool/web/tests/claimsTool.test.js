import assert from "node:assert/strict";
import { test } from "node:test";
import { addressOf, EMPTY_ADDRESS, missingText, PAGE_SIZE, readAddress, resultText, searchParams, showsList, shownClaim, UPDATE_BADGES } from "../src/tools/claims/claims.js";
import { updateBadges } from "@shell";

// Synthetic answers in the shape GET /api/claims/search gives (only what the helpers read).
const row = (shortId) => ({ short_id: shortId, claim_text: "טענה לדוגמה", stance: "positive" });
const byId = (items, missing = []) => ({ query: "x", by_id: true, items: items.map(row), missing, total: items.length });
const byText = (items, total = items.length) => ({ query: "x", by_id: false, items: items.map(row), missing: [], total });

test("the address holds the search and the chosen claim, and reads back", () => {
  const address = { q: "g-1a2b3c4d, g-5e6f7a8b", claim: "g-5e6f7a8b" };
  const url = addressOf(address);
  assert.equal(url, "/claims?q=g-1a2b3c4d%2C+g-5e6f7a8b&claim=g-5e6f7a8b");
  assert.deepEqual(readAddress(url.slice(url.indexOf("?"))), address);
  assert.equal(addressOf(EMPTY_ADDRESS), "/claims");
  assert.equal(addressOf({ q: "סוכנות", claim: null }), `/claims?q=${encodeURIComponent("סוכנות").replace(/%20/g, "+")}`);
  assert.deepEqual(readAddress(""), EMPTY_ADDRESS);
  assert.deepEqual(readAddress("?q=abc&claim="), { q: "abc", claim: null });
});

test("one page of a search", () => {
  assert.deepEqual(searchParams("  g-1a2b3c4d \n", 50), { q: "g-1a2b3c4d", offset: "50", limit: String(PAGE_SIZE) });
});

test("which claim the page shows", () => {
  assert.equal(shownClaim(undefined, null), null);
  // by ids: the first found, or the one picked
  assert.equal(shownClaim(byId(["g-1", "g-2"]), null), "g-1");
  assert.equal(shownClaim(byId(["g-1", "g-2"]), "g-2"), "g-2");
  // a pick that is not among the results does not count
  assert.equal(shownClaim(byId(["g-1", "g-2"]), "g-9"), "g-1");
  // a text search: the only result, else wait for a pick
  assert.equal(shownClaim(byText(["g-1"]), null), "g-1");
  assert.equal(shownClaim(byText(["g-1", "g-2"]), null), null);
  assert.equal(shownClaim(byText(["g-1", "g-2"]), "g-2"), "g-2");
  assert.equal(shownClaim(byId([], ["g-00000000"]), null), null);
});

test("the list shows only when more than one claim was found", () => {
  assert.equal(showsList(byId(["g-1"])), false);
  assert.equal(showsList(byId(["g-1", "g-2"])), true);
  assert.equal(showsList(byText(["g-1"], 51)), true);  // the next page holds more
  assert.equal(showsList(null), false);
});

test("the words of what was found", () => {
  assert.equal(resultText(null), "");
  assert.equal(resultText({ ...byId([]), query: "" }), "");
  assert.equal(resultText(byId(["g-1", "g-2"])), "2 claims found");
  assert.equal(resultText(byId(["g-1"])), "1 claim found");
  assert.equal(resultText(byId([], ["g-1"])), "No claim has this id");
  assert.equal(resultText(byId([], ["g-1", "g-2"])), "No claim has any of these ids");
  assert.equal(resultText(byText(["g-1"])), "1 claim matches");
  assert.equal(resultText(byText(["g-1"], 1234)), "1,234 claims match");
  assert.equal(resultText(byText([])), "No claim matches");
});

test("the note on ids no claim has", () => {
  assert.equal(missingText([]), null);
  assert.equal(missingText(undefined), null);
  assert.equal(missingText(["g-00000000"]), "No claim has the id g-00000000: mistyped, or no longer in the claims file.");
  assert.equal(missingText(["g-1", "g-2"]), "No claim has the ids g-1, g-2: mistyped, or no longer in the claims file.");
});

test("the claims of the last update: the request, the words and the badge", () => {
  assert.deepEqual(searchParams("", 0, true), { q: "", offset: "0", limit: String(PAGE_SIZE), updated: "true" });
  assert.equal(resultText({ query: "", updated: true, total: 445 }), "445 claims of the last update");
  assert.equal(resultText({ query: "", updated: true, total: 0 }), "No claim of the last update");
  assert.equal(resultText({ query: "", updated: false, total: 0 }), "");
  assert.deepEqual(updateBadges({ update: ["new"] }, UPDATE_BADGES).map((badge) => badge.label), ["New"]);
});
