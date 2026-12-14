import assert from "node:assert/strict";
import { test } from "node:test";
import {
  claimTip,
  colour,
  contactRows,
  contactsChanged,
  contactsToForm,
  FLAG_FILTERS,
  formToContacts,
  moreShown,
  NOTHING_PICKED,
  pickedFor,
  phoneScreen,
  sectionsFor,
  segments,
  statusOf,
  togglePicked,
  UPDATE_BADGES,
} from "../src/tools/entities/entities.js";
import { lastUpdateText, updateBadges } from "@shell";

test("a claim text is cut around its highlights", () => {
  const text = "Alpha works with Beta";
  const self = { start: 0, end: 5, kind: "self" };
  const other = { start: 17, end: 21, kind: "other" };
  assert.deepEqual(segments(text, [self, other]), [
    { text: "Alpha", highlight: self },
    { text: " works with " },
    { text: "Beta", highlight: other },
  ]);
  assert.deepEqual(segments(text, []), [{ text }]);
  // Overlapping or out-of-range spans are skipped instead of garbling the text.
  const overlapping = { start: 3, end: 8, kind: "other" };
  const beyond = { start: 18, end: 40, kind: "other" };
  assert.equal(segments(text, [self, overlapping, beyond]).map((p) => p.text).join(""), text);
});

test("picked claims belong to one entity", () => {
  let picked = togglePicked(NOTHING_PICKED, "e1", "Alpha", { claim_id: "c1", claim_text: "one" });
  picked = togglePicked(picked, "e1", "Alfa", { claim_id: "c2", claim_text: "two" });
  picked = togglePicked(picked, "e1", "Alfa", { claim_id: "c1", claim_text: "one" });
  assert.deepEqual(pickedFor(picked, "e1"), { Alpha: ["c1"], Alfa: ["c2", "c1"] });
  picked = togglePicked(picked, "e1", "Alpha", { claim_id: "c1", claim_text: "one" });
  assert.deepEqual(pickedFor(picked, "e1"), { Alfa: ["c2", "c1"] });
  assert.deepEqual(pickedFor(picked, "e2"), {});
  // Picking in another entity starts over.
  const other = togglePicked(picked, "e2", "Beta", { claim_id: "c9", claim_text: "nine" });
  assert.deepEqual(other.byName, { Beta: ["c9"] });
});

test("contacts go to and from one-value-per-line fields", () => {
  const contacts = { email: ["a@x.example", "b@x.example"], phone: [], website: ["x.example"] };
  const form = contactsToForm(contacts);
  assert.deepEqual(form, { email: "a@x.example\nb@x.example", phone: "", website: "x.example" });
  assert.equal(contactsChanged(contacts, form), false);
  assert.equal(contactsChanged(contacts, { ...form, email: " a@x.example \n\nb@x.example" }), false);
  assert.equal(contactsChanged(contacts, { ...form, phone: "03-1234567" }), true);
  assert.deepEqual(formToContacts({ ...form, phone: " 03-1234567 \n" }).phone, ["03-1234567"]);
});

test("statuses and colours have fallbacks", () => {
  assert.equal(statusOf("accepted").label, "Accepted");
  assert.equal(statusOf("unknown"), statusOf("suggested"));
  assert.equal(colour(0), colour(8));
  assert.equal(colour(-1), colour(7));
  assert.equal(colour(null), colour(0));
});


test("the review order is cut into sections; other orders are not", () => {
  const sectionOf = sectionsFor({ sort: "review" });
  assert.equal(sectionOf({ section: "review" }), "Needs review");
  assert.equal(sectionOf({ section: "several" }), "Several names");
  assert.equal(sectionOf({ section: "accepted" }), "Accepted");
  assert.equal(sectionsFor({ sort: "count" }), undefined);
});

test("a claim's ids go to its tooltip", () => {
  assert.equal(claimTip({ claim_id: "t-1-abc", thread_id: "t-1" }), "Claim t-1-abc · conversation t-1");
  assert.equal(claimTip({ claim_id: "c9" }), "Claim c9");
});

test("show more adds claims up to the name's count", () => {
  assert.equal(moreShown(3, 40), 15);
  assert.equal(moreShown(3, 7), 7);
  assert.equal(moreShown(15, 40, 5), 20);
});

test("every contact is listed with its state and the claim it came from", () => {
  const entity = {
    contacts: { email: ["a@x.example"], phone: [], website: [] },
    contacts_uncertain: { phone: ["050"] },
    contacts_rejected: { website: ["x.example"] },
    contact_sources: [{ kind: "email", value: "a@x.example", claim_id: "c1", claim_text: "mail a@x.example", name: "X" }],
  };
  const rows = contactRows(entity);
  assert.deepEqual(rows.map((row) => [row.state, row.kind, row.value]), [
    ["contact", "email", "a@x.example"],
    ["uncertain", "phone", "050"],
    ["rejected", "website", "x.example"],
  ]);
  assert.equal(rows[0].source.claim_id, "c1");
  assert.equal(rows[1].source, null); // typed by hand, or its claim is gone
  assert.deepEqual(contactRows({}), []);
});

test("the flag filter offers what the last update changed first after all", () => {
  assert.deepEqual(FLAG_FILTERS.slice(0, 2), [
    { value: "all", label: "All" },
    { value: "updated", label: "Changed by the last update" },
  ]);
});

test("the last update's reasons become badges in the server's order", () => {
  assert.deepEqual(
    updateBadges({ update: ["new", "name", "look_alike"] }, UPDATE_BADGES).map((badge) => badge.label),
    ["New", "New name", "New look-alike"]
  );
  assert.deepEqual(updateBadges({ update: ["look_alike"] }, UPDATE_BADGES), [{ reason: "look_alike", label: "New look-alike", badge: "badge-sky" }]);
  assert.deepEqual(updateBadges({ update: [] }, UPDATE_BADGES), []);
  assert.deepEqual(updateBadges({}, UPDATE_BADGES), []); // an older server sends no reasons
  assert.deepEqual(updateBadges({ update: ["bogus"] }, UPDATE_BADGES), []);
});

test("a phone shows the chosen entity only when one is chosen", () => {
  assert.equal(phoneScreen("detail", "e0001"), "detail");
  assert.equal(phoneScreen("detail", null), "list");
  assert.equal(phoneScreen("list", "e0001"), "list");
});

test("the filter says which update it means", () => {
  assert.equal(lastUpdateText({ chat_until: "2026-12-11" }), "The update of the chat until 11 Dec 2026");
  assert.equal(lastUpdateText(null), "No update recorded yet");
});
