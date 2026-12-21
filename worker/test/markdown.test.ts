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

  it("keeps a text in square brackets that is no tag", () => {
    const plain = toPlainText("הערה [לא מאומת] ושנה [2024] ותאריך [5/2024 בערך] ושבר [1/2].");
    for (const kept of ["[לא מאומת]", "[2024]", "[5/2024 בערך]", "[1/2]"]) expect(plain).toContain(kept);
  });
});
