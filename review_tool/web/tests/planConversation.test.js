import assert from "node:assert/strict";
import { test } from "node:test";
import {
  conversationLink,
  conversationPath,
  elsewhereText,
  evidenceOf,
  excerptItems,
  gapText,
  markOf,
  OPPOSES_LABEL,
  placement,
  RESTS_ON_LABEL,
} from "../src/tools/plan/claimConversation.js";

// Synthetic messages and a claim in the shape GET /api/plan/claims/<id>/conversation answers.
const messages = (count) => Array.from({ length: count }, (_, n) => ({ id: `m${n}`, datetime: "2024-03-01T10:00:00", sender: "Avi", content: `message ${n}` }));
const EXCERPT = { long_messages: 20, around_messages: 3 };
const CLAIM = { thread_id: "t-1", supporting_message_ids: ["m10", "m12"], opposing_message_ids: ["m25"] };

const shown = (items) => items.map((item) => (item.kind === "gap" ? `gap ${item.count}` : item.message.id));

test("the path names the claim by its short id", () => {
  assert.equal(conversationPath("g-1a2b3c4d"), "/claims/g-1a2b3c4d/conversation");
});

test("messages the claim rests on and those that oppose it carry their own mark", () => {
  const evidence = evidenceOf(CLAIM);
  assert.equal(markOf(evidence, "m10"), RESTS_ON_LABEL);
  assert.equal(markOf(evidence, "m25"), OPPOSES_LABEL);
  assert.equal(markOf(evidence, "m11"), null);
  assert.equal(markOf(evidenceOf({}), "m10"), null);
});

test("a short conversation shows whole", () => {
  assert.deepEqual(shown(excerptItems(messages(20), evidenceOf(CLAIM), EXCERPT)), messages(20).map((m) => m.id));
});

test("a long one opens on the claim's messages with a few around each, gaps counted", () => {
  const items = excerptItems(messages(40), evidenceOf(CLAIM), EXCERPT);
  assert.deepEqual(shown(items), [
    "gap 7", "m7", "m8", "m9", "m10", "m11", "m12", "m13", "m14", "m15",
    "gap 6", "m22", "m23", "m24", "m25", "m26", "m27", "m28", "gap 11",
  ]);
  assert.equal(shown(excerptItems(messages(40), evidenceOf(CLAIM), EXCERPT, true)).length, 40);
});

test("a long conversation without the claim's messages shows whole", () => {
  assert.equal(excerptItems(messages(40), evidenceOf({ supporting_message_ids: ["x"] }), EXCERPT).length, 40);
});

test("the gap says how many messages are left out", () => {
  assert.equal(gapText(1), "1 message of this conversation not shown");
  assert.equal(gapText(12), "12 messages of this conversation not shown");
});

test("where a claim is now", () => {
  assert.deepEqual(placement({ record: false }), { text: "Not assigned yet", pages: [] });
  assert.deepEqual(placement({ record: true, pages: [] }), { text: "On no page", pages: [] });
  assert.deepEqual(placement({ record: true, pages: ["costs", "agencies"] }), { text: null, pages: ["costs", "agencies"] });
});

test("the Conversations link opens at the first message the claim rests on, all of them marked", () => {
  assert.deepEqual(conversationLink(CLAIM), { thread: "t-1", message: "m10", marked: "m10,m12" });
  assert.deepEqual(conversationLink({ thread_id: "t-1", supporting_message_ids: [], opposing_message_ids: ["m25"] }), { thread: "t-1", message: "m25" });
  assert.deepEqual(conversationLink({ thread_id: "t-1" }), { thread: "t-1" });
});

test("the note on messages the conversation no longer holds", () => {
  assert.equal(elsewhereText([]), null);
  assert.equal(
    elsewhereText([{ id: "m40", thread_id: "t-2" }]),
    "1 message of this claim is not in this conversation: 1 is in another conversation now. The split was changed after step 3 wrote the claim."
  );
  assert.equal(
    elsewhereText([{ id: "m40", thread_id: "t-2" }, { id: "m41", thread_id: null }, { id: "m42", thread_id: null }]),
    "3 messages of this claim are not in this conversation: 1 is in another conversation now, 2 are in no conversation. The split was changed after step 3 wrote the claim."
  );
});
