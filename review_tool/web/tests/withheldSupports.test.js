import assert from "node:assert/strict";
import { test } from "node:test";
import { cutMiddle, disputeLine, missingNote, REACTION_MARKS, shownClaimIds, shownMessages, supportLine } from "../src/tools/withheld/withheld.js";

// A synthetic answer in the shape GET /api/withheld/supports gives for one claim (its line).
const line = { supporters: 2, wrote: 1, reacted: [{ emoji: "👍", people: 1 }], opposers: 1, opposers_wrote: 1, opposers_reacted: [] };

test("the line adds up to the card's number, by who wrote and who reacted", () => {
  assert.equal(supportLine(line), "Backed by 2 people: 1 wrote, 1 reacted 👍");
  assert.equal(supportLine({ ...line, supporters: 1, reacted: [] }), "Backed by 1 person: its author. No one else wrote or reacted in support.");
  assert.equal(supportLine({ supporters: 1, wrote: 0, reacted: [{ emoji: "", people: 1 }] }), "Backed by 1 person: 1 reacted");
  assert.equal(disputeLine(line), "Disputed by 1 person: 1 wrote");
  assert.equal(disputeLine({ ...line, opposers: 0 }), null);
});

test("a counted reaction is told apart, for and against", () => {
  assert.equal(REACTION_MARKS.support.label, "counts");
  assert.equal(REACTION_MARKS.oppose.label, "against");
  assert.notEqual(REACTION_MARKS.support.badge, REACTION_MARKS.oppose.badge);
});

test("a card shows the first messages and N more", () => {
  const messages = ["a", "b", "c", "d", "e"].map((id) => ({ id }));
  assert.deepEqual(shownMessages(messages, 3), { shown: messages.slice(0, 3), more: 2 });
  assert.deepEqual(shownMessages(messages, 3, true), { shown: messages, more: 0 });
  assert.equal(shownMessages(messages.slice(0, 4), 3).more, 0); // one more is shown, not folded
});

test("a long chat around is cut in the middle, and opens whole", () => {
  const messages = Array.from({ length: 20 }, (_, n) => ({ id: `m${n}` }));
  const cut = cutMiddle(messages, 12);
  assert.equal(cut.head.length, 6);
  assert.equal(cut.tail.length, 6);
  assert.equal(cut.hidden, 8);
  assert.equal(cut.tail[0].id, "m14");
  assert.deepEqual(cutMiddle(messages, 12, true), { head: messages, hidden: 0, tail: [] });
  assert.equal(cutMiddle(messages.slice(0, 13), 12).hidden, 0);
});

test("the supports are asked for the claims the main panel shows", () => {
  const claim = { short_id: "g-1" };
  assert.deepEqual(shownClaimIds("withheld", claim, null), ["g-1"]);
  const entity = { groups: [{ claims: [{ short_id: "g-2" }, { short_id: "g-3" }] }, { claims: [{ short_id: "g-2" }] }] };
  assert.deepEqual(shownClaimIds("released", null, entity), ["g-2", "g-3"]);
  assert.deepEqual(shownClaimIds("released", null, { by_you: [{ short_id: "g-4" }] }), ["g-4"]);
  assert.deepEqual(shownClaimIds("released", null, null), []);
});

test("a message no conversation holds is said plainly", () => {
  assert.match(missingNote(["m-gone"]), /^1 message this claim rests on is in no conversation now/);
  assert.equal(missingNote([]), null);
});
