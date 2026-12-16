import { describe, expect, it } from "vitest";
import { describeAgentEvent } from "../src/lib/agentFeed";

describe("describeAgentEvent", () => {
  it("turns a blurry-photo rejection into a plain sentence with risk tone", () => {
    const ev = describeAgentEvent("QUALITY_GATE_FAILED", { reasons: ["BLURRY"], blur_var: 0.3 });
    expect(ev.title).toBe("Photo too blurry to read, asked owner for a retake");
    expect(ev.tone).toBe("risk");
    expect(ev.detail).toContain("No AI call made");
  });

  it("formats paise amounts from reconciliation as rupees", () => {
    const ev = describeAgentEvent("RECON_COMPLETED", {
      basis: "IMS_LIVE",
      period: "2026-11",
      total_at_risk_paise: 3420000,
      total_claimable_paise: 5821000,
    });
    expect(ev.title).toBe("Matched purchases with supplier filings (IMS) for 2026-11");
    expect(ev.facts).toContain("At risk ₹34,200.00");
    expect(ev.facts).toContain("Claimable ₹58,210.00");
    expect(ev.tone).toBe("risk");
  });

  it("marks sandbox government actions with sandbox tone", () => {
    const ev = describeAgentEvent("EWAY_GENERATED_SANDBOX", {
      ewb_no: "927141545156",
      valid_upto: "2026-11-19T23:59:59+05:30",
    });
    expect(ev.title).toBe("E-way bill 927141545156 issued in the sandbox");
    expect(ev.tone).toBe("sandbox");
  });

  it("falls back to a readable label for unknown actions without dumping JSON", () => {
    const ev = describeAgentEvent("SOMETHING_NEW_HAPPENED", { foo: "bar" });
    expect(ev.title).toBe("Something new happened");
    expect(ev.facts).toEqual([]);
  });
});
