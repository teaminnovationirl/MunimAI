import { describe, expect, it } from "vitest";
import { formatDateDisplay, formatInr, isValidGstin } from "../src/lib/format";

describe("format utilities", () => {
  it("formats paise with Indian rupee grouping", () => {
    expect(formatInr(12980000)).toBe("₹1,29,800.00");
    expect(formatInr(531000)).toBe("₹5,310.00");
    expect(formatInr(0)).toBe("₹0.00");
  });

  it("validates GSTIN check character", () => {
    expect(isValidGstin("29ZZKPK4821M1Z5")).toBe(true);
    expect(isValidGstin("27AAPFU0939F1ZV")).toBe(true);
    expect(isValidGstin("27AAPFU0939F1ZX")).toBe(false);
  });

  it("formats dates cleanly", () => {
    expect(formatDateDisplay("2026-11-18")).toContain("2026");
    expect(formatDateDisplay(null)).toBe("—");
  });
});
