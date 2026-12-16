import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { CitationPopover, SandboxBadge, UnverifiedRuleBadge } from "../src/components/Badges";
import { ReturnsTab } from "../src/features/returns/ReturnsTab";

describe("UI safety badges and citation popovers", () => {
  it("renders SANDBOX and Unverified rule badges and opens citation details", () => {
    render(
      <div>
        <SandboxBadge />
        <UnverifiedRuleBadge />
        <CitationPopover docKey="NOTIF-CT-RATE-09-2025" docNumber="09/2025-CT" verified={false} />
      </div>,
    );

    expect(screen.getByText("SANDBOX")).toBeInTheDocument();
    expect(screen.getAllByText("Unverified rule").length).toBeGreaterThanOrEqual(2);

    fireEvent.click(screen.getByRole("button", { name: /09\/2025-CT/i }));
    expect(screen.getByText(/Unverified rule row/i)).toBeInTheDocument();
  });
});

describe("ReturnsTab typed filing dialog", () => {
  it("requires exact typed confirmation FILE GSTR3B 2026-11 before enabling submit", async () => {
    const mockFetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({
        items: [
          {
            id: "r1",
            business_id: "b1",
            return_type: "GSTR3B",
            period: "2026-11",
            version: 1,
            status: "APPROVED",
            is_stale: false,
            payload: {},
            computation: {
              table_3_1_a: { taxable_paise: 42900000, igst_paise: 720000, cgst_paise: 3501000, sgst_paise: 3501000 },
              table_4_a_5: { igst_paise: 540000, cgst_paise: 2640500, sgst_paise: 2640500, total_paise: 5821000 },
              portal_2b: { total_paise: 6667000, difference_paise: 846000, pending_ims_items: [] },
              setoff: { cash_igst_paise: 180000, cash_cgst_paise: 860500, cash_sgst_paise: 860500, total_cash_payable_paise: 1901000 },
              counterfactual: { cash_without_nudge_paise: 4061000, savings_paise: 2160000 },
            },
            approved_at: "2026-12-15T04:00:00Z",
            filed_at: null,
            sandbox_arn: null,
          },
        ],
      }),
    });
    vi.stubGlobal("fetch", mockFetch);

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <ReturnsTab businessId="b1" period="2026-11" />
      </QueryClientProvider>,
    );

    const fileBtn = await screen.findByRole("button", { name: /File in Sandbox/i });
    fireEvent.click(fileBtn);

    const submitBtn = screen.getByRole("button", { name: /Submit to Sandbox/i });
    expect(submitBtn).toBeDisabled();

    const input = screen.getByLabelText("Typed filing confirmation");
    fireEvent.change(input, { target: { value: "FILE GSTR3B 2026-10" } });
    expect(submitBtn).toBeDisabled();

    fireEvent.change(input, { target: { value: "FILE GSTR3B 2026-11" } });
    expect(submitBtn).toBeEnabled();

    vi.unstubAllGlobals();
  });
});
