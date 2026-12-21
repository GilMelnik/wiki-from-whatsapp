import assert from "node:assert/strict";
import { test } from "node:test";
import { updatedList, updatedSections } from "@shell";
import { updatedCount } from "../src/tools/outline/outline.js";
import { updatedSuggestions } from "../src/tools/outline/selection.js";

// Synthetic answers in the shapes GET /api/outline/fixes, /fixes/page and /outline give.
const list = {
  pages: [
    { page_id: "clinics", update: ["asked"], update_count: 2 },
    { page_id: "costs", update: [], update_count: 0 },
  ],
  updated: 2,
};

test("under the filter the list keeps the pages the last update asked", () => {
  assert.deepEqual(updatedList(list, true).pages.map((page) => page.page_id), ["clinics"]);
  assert.equal(updatedList(list, false), list);
  assert.equal(updatedList(null, true), null);
});

test("under the filter a page shows the proposals of the last update's asks, proposed and decided", () => {
  const sections = [
    { id: "mistake", fixes: [{ id: "a", status: "proposed", update: ["new"] }, { id: "b", status: "rejected", update: [] }] },
    { id: "rewording", fixes: [{ id: "c", status: "accepted", update: ["new"] }] },
    { id: "other", fixes: [{ id: "d", update: [] }] },
  ];
  const shown = updatedSections(sections, true);
  assert.deepEqual(shown.map((section) => section.fixes.map((fix) => fix.id)), [["a"], ["c"]]);
  assert.equal(updatedSections(sections, false), sections);
});

test("under the filter the suggestions keep the moves step 9 added in the last update", () => {
  const suggestions = {
    exists: true,
    updated: 1,
    groups: [
      { id: "placement-high", items: [{ heading: "א", update: ["new"] }, { heading: "ב", update: [] }] },
      { id: "by-hand", items: [{ heading: "ג", update: [] }] },
    ],
  };
  const shown = updatedSuggestions(suggestions);
  assert.deepEqual(shown.groups.map((group) => group.items.map((item) => item.heading)), [["א"]]);
  assert.equal(updatedSuggestions(null), null);
  assert.equal(updatedCount({ suggestions }, list), 3);
  assert.equal(updatedCount(null, null), null);
});
