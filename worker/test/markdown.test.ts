import { describe, expect, it } from "vitest";
import { toPlainText } from "../src/markdown";

const words = (markdown: string): string[] => toPlainText(markdown).trim().split(/\s+/);

describe("toPlainText", () => {
  it("drops the month-and-year tags of a page's text", () => {
    expect(words("ההמתנה היא כשנה.[5/2024] בבוגוטה[12/2023–2/2026] ובמדיין.")).toEqual([
      "ההמתנה",
      "היא",
      "כשנה.",
      "בבוגוטה",
      "ובמדיין.",
    ]);
  });

  it("drops a tag that stands right before a parenthesis, and a reference mark left inside code", () => {
    expect(words("שנה.[5/2024](הערה) המשך")).toEqual(["שנה.", "(הערה)", "המשך"]);
    expect(toPlainText("קוד `[^g-1a2b3c4d]` כאן")).not.toContain("1a2b3c4d");
  });

  it("keeps a text in square brackets that is no tag", () => {
    const plain = toPlainText("הערה [לא מאומת] ושנה [2024] ותאריך [5/2024 בערך] ושבר [1/2].");
    for (const kept of ["[לא מאומת]", "[2024]", "[5/2024 בערך]", "[1/2]"]) expect(plain).toContain(kept);
  });
});
