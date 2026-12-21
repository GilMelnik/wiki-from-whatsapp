import assert from "node:assert/strict";
import { test } from "node:test";
import { pickState, setPicked, togglePicked } from "../src/shell/picking.js";
import { assignmentLines, countText, claimCount, quote } from "../src/shell/planText.js";
import { stanceOf } from "../src/shell/stance.js";
import {
  assignmentRows,
  DEFAULT_CLAIM_VIEW,
  findingText,
  claimsQuery,
  closestPages,
  isAssignmentRow,
  labelChanges,
  labelShare,
  nextLabelTarget,
  pageChoices,
  placedCount,
  proposalForm,
  PROPOSALS_ID,
  SORT_OPTIONS,
  UNPLACED_ID,
  WAITING_ID,
} from "../src/tools/plan/assign.js";

// A synthetic overview in the shape GET /api/plan/plan answers (only what these helpers read).
const node = (id, kind, parent = null) => ({ id, kind, title_he: `כותרת ${id}`, parent_id: parent, children: [] });
const OVERVIEW = {
  nodes: [node("before", "category"), node("agencies", "page", "before"), node("costs", "page", "before"), node("during", "category"), node("clinics", "page", "during")],
  pages: { agencies: { title_he: "סוכנויות" }, costs: { title_he: "עלויות" }, clinics: { title_he: "מרפאות" } },
  labels: { usa: { title_he: "ארה״ב", kind: "country" }, georgia: { title_he: "גאורגיה", kind: "country" } },
  assignments: { exists: true, counts: { waiting: 0 }, proposals: { pending: 2 } },
};
const row = (id, p, labels = []) => ({ short_id: id, record: true, p, labels });

test("multi-picking: toggle, pick or drop the visible rows, and the box state", () => {
  assert.deepEqual(togglePicked(["a"], "b"), ["a", "b"]);
  assert.deepEqual(togglePicked(["a", "b"], "a"), ["b"]);
  assert.deepEqual(setPicked(["x"], ["a", "b", "x"], true), ["x", "a", "b"]); // off-page picks stay
  assert.deepEqual(setPicked(["x", "a", "b"], ["a", "b"], false), ["x"]);
  assert.equal(pickState(["a", "b"], ["a", "b"]), "all");
  assert.equal(pickState(["a"], ["a", "b"]), "some");
  assert.equal(pickState(["z"], ["a", "b"]), "none");
  assert.equal(pickState([], []), "none");
});

test("stances read in English, unknown ones as themselves", () => {
  assert.deepEqual(stanceOf("negative"), { label: "Negative", badge: "badge-rose" });
  assert.equal(stanceOf("odd").label, "odd");
  assert.equal(stanceOf(undefined).label, "—");
});

test("the tree list gets the assignment rows; waiting only when some claims wait", () => {
  assert.deepEqual(assignmentRows(OVERVIEW).map((item) => item.id), [UNPLACED_ID, PROPOSALS_ID]);
  const waiting = { ...OVERVIEW, assignments: { ...OVERVIEW.assignments, counts: { waiting: 3 } } };
  assert.deepEqual(assignmentRows(waiting).map((item) => item.id), [UNPLACED_ID, WAITING_ID, PROPOSALS_ID]);
  assert.deepEqual(assignmentRows({}).map((item) => item.id), [UNPLACED_ID, PROPOSALS_ID]); // step 7 not run
  assert.ok(isAssignmentRow(PROPOSALS_ID) && !isAssignmentRow("costs"));
});

test("the list query sends the role only for a page and leaves out an empty filter", () => {
  assert.deepEqual(claimsQuery("page", "costs", { ...DEFAULT_CLAIM_VIEW, role: "mention" }, 50), {
    scope: "page", id: "costs", role: "mention", sort: "uncertain", q: undefined, offset: 50,
  });
  assert.ok(SORT_OPTIONS.some((option) => option.value === "certain"));
  assert.equal(SORT_OPTIONS[0].value, DEFAULT_CLAIM_VIEW.sort); // the default order stays first
  assert.deepEqual(claimsQuery("unplaced", null, { sort: "date", role: "primary", q: "  x " }, 0), {
    scope: "unplaced", id: undefined, role: undefined, sort: "date", q: "x", offset: 0,
  });
});

test("the page picker lists the pages the classifier considered first, by mean probability", () => {
  const rows = [row("g1", [["costs", 0.6], ["agencies", 0.3]]), row("g2", [["costs", 0.2], ["gone", 0.5]])];
  const { considered, others } = pageChoices(OVERVIEW, rows);
  assert.deepEqual(considered, [
    { id: "costs", mean: 0.4, count: 2 },
    { id: "agencies", mean: 0.15, count: 1 },
  ]); // "gone" is no page of today's plan
  assert.deepEqual(others, ["clinics"]);
  const searched = pageChoices(OVERVIEW, rows, "מרפ");
  assert.deepEqual([searched.considered, searched.others], [[], ["clinics"]]);
  const byPath = pageChoices(OVERVIEW, [], "before", (id) => (id === "clinics" ? "during" : "before"));
  assert.deepEqual(byPath.others, ["agencies", "costs"]);
});

test("a claim on no page names the two closest pages of today's plan, or none", () => {
  const near = row("n1", [["gone", 0.7], ["costs", 0.46], ["clinics", 0.26], ["agencies", 0.1]]);
  assert.deepEqual(closestPages(OVERVIEW, near), [
    { id: "costs", probability: 0.46 },
    { id: "clinics", probability: 0.26 },
  ]); // "gone" is no page of today's plan
  assert.deepEqual(closestPages(OVERVIEW, near, 1), [{ id: "costs", probability: 0.46 }]);
  assert.deepEqual(closestPages(OVERVIEW, row("n2", [["gone", 0.3]])), []);
  assert.deepEqual(closestPages(OVERVIEW, { short_id: "n3", record: true }), []);
});

test("how many of a proposal's claims are on a page now", () => {
  const rows = [
    { ...row("c1", []), pages: ["costs"] },
    { ...row("c2", []), pages: [] },
    { short_id: "c3", record: false },
    { ...row("c4", []), pages: ["agencies", "clinics"] },
  ];
  assert.equal(placedCount(rows), 2);
  assert.equal(placedCount([]), 0);
});

test("labels of a bulk edit: what all / some / none carry, and only real changes are sent", () => {
  const rows = [row("g1", [], ["usa"]), row("g2", [], ["usa", "georgia"])];
  assert.equal(labelShare(rows, "usa"), "all");
  assert.equal(labelShare(rows, "georgia"), "some");
  assert.equal(labelShare(rows, "twins"), "none");
  assert.equal(nextLabelTarget("all", undefined), "none");
  assert.equal(nextLabelTarget("some", undefined), "all");
  assert.equal(nextLabelTarget("some", "all"), "none");
  const initial = { usa: "all", georgia: "some" };
  assert.deepEqual(labelChanges(initial, { usa: "all", georgia: "none" }), [{ action: "remove_label", label_id: "georgia" }]);
  assert.deepEqual(labelChanges(initial, { georgia: "all" }), [{ action: "add_label", label_id: "georgia" }]);
});

test("a proposal prefills its dialog; an unknown category falls back to the first one", () => {
  const page = { kind: "page", target_id: "fees", parent_id: "during", title_he: "דמי", description: "ת", scope: "ס" };
  assert.deepEqual(proposalForm(page, OVERVIEW), { id: "fees", title: "דמי", description: "ת", scope: "ס", parentId: "during", kind: "" });
  assert.equal(proposalForm({ ...page, parent_id: "invented" }, OVERVIEW).parentId, "before");
  assert.equal(proposalForm({ kind: "label", label_kind: "country" }, OVERVIEW).kind, "country");
});

test("what a plan change does to the claims, in words", () => {
  assert.deepEqual(assignmentLines(null, OVERVIEW), []);
  const none = { redirected: 0, reask: 0, screen_pages: [], changed_pages: [], after_plan_change: "all", asked_labels: [], pages_cleared: 0, labels_cleared: 0, manual_lost: 0, manual_reask: 0 };
  assert.deepEqual(assignmentLines(none, OVERVIEW), []);
  const lines = assignmentLines({ ...none, redirected: 1, reask: 12, screen_pages: ["costs"], changed_pages: ["costs"], manual_lost: 2, manual_reask: 1 }, OVERVIEW);
  assert.deepEqual(lines.map((line) => line.tone), ["info", "warning", "info", "danger", "info"]);
  assert.match(lines[0].text, /^The assignment of 1 claim will move/);
  assert.match(lines[1].text, /decide again the page of 12 claims \(paid\)/);
  assert.ok(lines[2].text.endsWith(`do they belong on ${quote("עלויות")}?`));
  assert.match(lines[3].text, /^The deleted page will also be taken off 2 claims you assigned by hand\. The manual assignment of 1 claim will be cancelled/);
  assert.equal(claimCount(3133, (n) => n.toLocaleString("en")), "3,133 claims");
});

test("in mode unplaced a new scope is asked only of the claims on no page", () => {
  const effect = { redirected: 0, reask: 3, screen_pages: [], changed_pages: ["costs"], after_plan_change: "unplaced", asked_labels: [], pages_cleared: 0, labels_cleared: 0, manual_lost: 0, manual_reask: 0 };
  const lines = assignmentLines(effect, OVERVIEW);
  assert.deepEqual(lines.map((line) => line.tone), ["warning", "warning", "info"]);
  assert.match(lines[0].text, /decide again the page of 3 claims that are on no page \(paid\)/);
  assert.ok(lines[1].text.startsWith(`Claims already on a page stay where they are: the next assignment run matches only the claims on no page against ${quote("עלויות")}.`));
  assert.match(lines[1].text, /--after-plan-change all\.$/);
  assert.ok(!lines.some((line) => line.text.includes("yes/no")));
});

test("counts and quoted titles read as English", () => {
  assert.equal(countText(1, "claim"), "1 claim");
  assert.equal(countText(0, "claim"), "0 claims");
  assert.equal(countText(2, "different person", String, "different people"), "2 different people");
  assert.equal(quote("עלויות"), "“\u2068עלויות\u2069”");
});

test("label findings say what to judge", () => {
  const large = findingText({ label_id: "usa", count: 913, share: 0.29, finding: "large" }, OVERVIEW);
  assert.ok(large.startsWith(`The label ${quote("ארה״ב")} is attached to 29% of the claims (913):`));
  assert.match(findingText({ label_id: "georgia", count: 4, share: 0.001, finding: "few" }, OVERVIEW), /attached to only 4 claims:/);
});
