import assert from "node:assert/strict";
import { test } from "node:test";
import { steppedIndex } from "../src/shell/listSteps.js";

test("a keyboard step moves one row, and from nothing chosen to the first row", () => {
  assert.equal(steppedIndex(3, 0, 1), 1);
  assert.equal(steppedIndex(3, 1, -1), 0);
  assert.equal(steppedIndex(3, -1, 1), 0);
  assert.equal(steppedIndex(3, -1, -1), 0);
  assert.equal(steppedIndex(0, -1, 1), -1);
});

test("a step past either end says which end", () => {
  assert.equal(steppedIndex(3, 2, 1), "after");
  assert.equal(steppedIndex(3, 0, -1), "before");
});

test("a step passes over the rows named, both ways", () => {
  const folds = (at) => at === 1 || at === 2;
  assert.equal(steppedIndex(5, 0, 1, folds), 3);
  assert.equal(steppedIndex(5, 3, -1, folds), 0);
  assert.equal(steppedIndex(3, 0, 1, (at) => at > 0), "after");
  assert.equal(steppedIndex(3, -1, 1, (at) => at === 0), 1);
  assert.equal(steppedIndex(2, -1, 1, () => true), -1);
});
