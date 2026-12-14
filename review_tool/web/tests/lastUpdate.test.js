import assert from "node:assert/strict";
import { test } from "node:test";
import { changedByUpdate, lastUpdateText, UPDATED_FILTER_LABEL, updateBadges } from "@shell";

test("every tab names the filter the same way and says which update it means", () => {
  assert.equal(UPDATED_FILTER_LABEL, "Changed by the last update");
  assert.equal(lastUpdateText({ chat_until: "2026-12-11" }), "The update of the chat until 11 Dec 2026");
  assert.equal(lastUpdateText(null), "No update recorded yet");
  assert.equal(lastUpdateText(undefined), "No update recorded yet");
  const problem = "The last update's list of messages is missing: 20261212-1000_new_messages.json";
  assert.equal(lastUpdateText({ chat_until: null, problem }), problem);
  assert.equal(lastUpdateText({ chat_until: "2026-12-11", problem: null }), "The update of the chat until 11 Dec 2026");
});

test("an item's badges follow the server's reasons, in its order, with a colour of their own", () => {
  const labels = { new: "New", grew: { label: "New messages", badge: "badge-amber" } };
  assert.deepEqual(updateBadges({ update: ["grew", "new", "bogus"] }, labels), [
    { reason: "grew", label: "New messages", badge: "badge-amber" },
    { reason: "new", label: "New", badge: "badge-sky" },
  ]);
  assert.deepEqual(updateBadges({}, labels), []);
  assert.deepEqual(updateBadges(null, labels), []);
});

test("an item the last update did not change has no reason", () => {
  assert.equal(changedByUpdate({ update: ["new"] }), true);
  assert.equal(changedByUpdate({ update: [] }), false);
  assert.equal(changedByUpdate({}), false);
});
