import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Check, Download, FileCheck2, RefreshCw, ShieldCheck } from "lucide-react";
import { apiFetch, ApiProblemError } from "../../api/client";
import { MoneyCell, SandboxBadge, StatusBadge } from "../../components/Badges";
import { formatDateTimeIst } from "../../lib/format";

interface PendingImsItem {
  case_key: string;
  category: string;
  portal_itc_paise: number;
  recommended_ims_action: string;
}

interface HsnSummaryRow {
  segment: string;
  hsn_sc: string;
  uqc: string;
  qty: string;
  txval_paise: number;
  iamt_paise: number;
  camt_paise: number;
  samt_paise: number;
}

interface ReturnComputation {
  b2b_taxable_paise?: number;
  b2cs_taxable_paise?: number;
  total_taxable_paise?: number;
  total_value_paise?: number;
  hsn_rows?: HsnSummaryRow[];
  table_3_1_a?: {
    igst_paise: number;
    cgst_paise: number;
    sgst_paise: number;
  };
  table_4_a_5?: {
    igst_paise: number;
    cgst_paise: number;
    sgst_paise: number;
    total_paise: number;
  };
  portal_2b?: {
    total_paise: number;
    difference_paise: number;
    pending_ims_items?: PendingImsItem[];
  };
  setoff?: {
    cash_igst_paise: number;
    cash_cgst_paise: number;
    cash_sgst_paise: number;
    total_cash_payable_paise: number;
  };
  counterfactual?: {
    cash_without_nudge_paise: number;
    savings_paise: number;
  };
}

interface ReturnDraftRow {
  id: string;
  business_id: string;
  return_type: "GSTR1" | "GSTR3B" | string;
  period: string;
  version: number;
  status: string;
  is_stale: boolean;
  payload: Record<string, unknown>;
  computation: ReturnComputation;
  approved_at: string | null;
  filed_at: string | null;
  sandbox_arn: string | null;
}

export function ReturnsTab({
  businessId,
  period = "2026-11",
}: {
  businessId: string;
  period?: string;
}) {
  const queryClient = useQueryClient();
  const [activeType, setActiveType] = useState<"GSTR3B" | "GSTR1">("GSTR3B");
  const [fileModalType, setFileModalType] = useState<"GSTR3B" | "GSTR1" | null>(null);
  const [confirmInput, setConfirmInput] = useState("");
  const [feedback, setFeedback] = useState("");

  const { data, isLoading } = useQuery({
    queryKey: ["returns", businessId, period],
    queryFn: () =>
      apiFetch<{ items: ReturnDraftRow[] }>(
        `/api/v1/businesses/${businessId}/returns?period=${encodeURIComponent(period)}`,
      ),
    enabled: Boolean(businessId),
  });

  const buildMutation = useMutation({
    mutationFn: (rtype: string) =>
      apiFetch<ReturnDraftRow>(
        `/api/v1/businesses/${businessId}/returns/${rtype}/${period}/build?force=true`,
        { method: "POST", isMutation: true },
      ),
    onSuccess: (d) => {
      setFeedback(`Rebuilt ${d.return_type} v${d.version} (${d.status}).`);
      void queryClient.invalidateQueries({ queryKey: ["returns", businessId, period] });
    },
    onError: (err) => setFeedback(err instanceof ApiProblemError ? err.message : "Build failed"),
  });

  const approveMutation = useMutation({
    mutationFn: (rtype: string) =>
      apiFetch<ReturnDraftRow>(
        `/api/v1/businesses/${businessId}/returns/${rtype}/${period}/approve`,
        {
          method: "POST",
          body: JSON.stringify({ note: "Approved in accountant returns workspace" }),
        },
      ),
    onSuccess: (d) => {
      setFeedback(`Approved ${d.return_type} v${d.version}. Ready for sandbox filing.`);
      void queryClient.invalidateQueries({ queryKey: ["returns", businessId, period] });
    },
    onError: (err) => setFeedback(err instanceof ApiProblemError ? err.message : "Approve failed"),
  });

  const fileMutation = useMutation({
    mutationFn: ({ rtype, confirmation }: { rtype: string; confirmation: string }) =>
      apiFetch<ReturnDraftRow>(
        `/api/v1/businesses/${businessId}/returns/${rtype}/${period}/file`,
        {
          method: "POST",
          body: JSON.stringify({ confirmation }),
        },
      ),
    onSuccess: (d) => {
      setFileModalType(null);
      setConfirmInput("");
      setFeedback(`Filed ${d.return_type} in SANDBOX · ARN: ${d.sandbox_arn}`);
      void queryClient.invalidateQueries({ queryKey: ["returns", businessId, period] });
      void queryClient.invalidateQueries({ queryKey: ["overview", businessId] });
      void queryClient.invalidateQueries({ queryKey: ["sim-threads"] });
    },
    onError: (err) => setFeedback(err instanceof ApiProblemError ? err.message : "Filing failed"),
  });

  const drafts = data?.items ?? [];
  const d3 = drafts.find((d) => d.return_type === "GSTR3B");
  const d1 = drafts.find((d) => d.return_type === "GSTR1");
  const current = activeType === "GSTR3B" ? d3 : d1;
  const comp: ReturnComputation = current?.computation ?? {};

  const downloadExport = (rtype: string, format: string) => {
    window.open(
      `/api/v1/businesses/${businessId}/returns/${rtype}/${period}/export?format=${format}`,
      "_blank",
    );
  };

  return (
    <div className="space-y-6">
      <div className="rounded-lg border border-dashed border-[#2E4A7D]/40 bg-[#2E4A7D]/5 px-4 py-2 text-xs text-[#2E4A7D] flex flex-wrap items-center justify-between gap-2">
        <span className="font-semibold">
          Draft prepared by MunimAI for review. Not filed to production GSTN.
        </span>
        <SandboxBadge />
      </div>

      <div className="bg-white rounded-xl border border-gray-200 p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          {(["GSTR3B", "GSTR1"] as const).map((t) => (
            <button
              key={t}
              type="button"
              onClick={() => setActiveType(t)}
              className={`rounded-md px-3.5 py-1.5 text-xs font-semibold ${
                activeType === t
                  ? "bg-[#6E1A26] text-white"
                  : "bg-gray-100 text-gray-700 hover:bg-gray-200"
              }`}
            >
              {t} ({period})
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={buildMutation.isPending}
            onClick={() => buildMutation.mutate(activeType)}
            className="inline-flex items-center gap-1 rounded-md border border-gray-300 px-3 py-1.5 text-xs font-semibold hover:bg-gray-50"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Rebuild Drafts
          </button>
          <button
            type="button"
            onClick={() => downloadExport(activeType, "json")}
            className="inline-flex items-center gap-1 rounded-md border border-gray-300 px-3 py-1.5 text-xs font-semibold hover:bg-gray-50"
          >
            <Download className="w-3.5 h-3.5" />
            JSON
          </button>
          <button
            type="button"
            onClick={() => downloadExport(activeType, "sales_csv")}
            className="inline-flex items-center gap-1 rounded-md border border-gray-300 px-2.5 py-1.5 text-xs font-semibold hover:bg-gray-50"
          >
            Sales CSV
          </button>
          <button
            type="button"
            onClick={() => downloadExport(activeType, "purchases_csv")}
            className="inline-flex items-center gap-1 rounded-md border border-gray-300 px-2.5 py-1.5 text-xs font-semibold hover:bg-gray-50"
          >
            Purchases CSV
          </button>
          <button
            type="button"
            onClick={() => downloadExport(activeType, "exceptions_csv")}
            className="inline-flex items-center gap-1 rounded-md border border-gray-300 px-2.5 py-1.5 text-xs font-semibold hover:bg-gray-50"
          >
            ITC Exceptions CSV
          </button>
        </div>
      </div>

      {feedback && (
        <div className="rounded-lg border border-[#1B7A68]/30 bg-[#1B7A68]/10 px-4 py-2 text-xs text-[#1B7A68]">
          {feedback}
        </div>
      )}

      {isLoading && (
        <div className="bg-white rounded-xl border border-gray-200 p-8 text-center text-sm text-[#5B6470]">
          Loading returns drafts...
        </div>
      )}

      {!isLoading && !current && (
        <div className="bg-white rounded-xl border border-gray-200 p-8 text-center text-sm text-[#5B6470]">
          No {activeType} draft built for {period} yet. Click “Rebuild Drafts” above to generate.
        </div>
      )}

      {current && (
        <div className="space-y-5">
          <div className="bg-white rounded-xl border border-gray-200 p-5 flex flex-wrap items-center justify-between gap-4">
            <div className="space-y-1">
              <div className="flex items-center gap-2">
                <h2 className="font-heading text-base font-bold text-[#6E1A26]">
                  {current.return_type} Draft v{current.version}
                </h2>
                <StatusBadge status={current.status} />
                {current.sandbox_arn && (
                  <span className="inline-flex items-center gap-1 rounded bg-[#1B7A68]/10 px-2 py-0.5 text-xs font-mono font-semibold text-[#1B7A68]">
                    ARN: {current.sandbox_arn}
                  </span>
                )}
              </div>
              {current.is_stale && (
                <div className="flex items-center gap-1.5 text-xs font-semibold text-[#C2410C]">
                  <AlertTriangle className="w-3.5 h-3.5" />
                  Approved/review draft is stale — rebuild before filing.
                </div>
              )}
              {current.filed_at && (
                <div className="text-xs text-[#5B6470]">
                  Filed in Sandbox at {formatDateTimeIst(current.filed_at)}
                </div>
              )}
            </div>

            <div className="flex items-center gap-2">
              {current.status === "IN_REVIEW" && !current.is_stale && (
                <button
                  type="button"
                  disabled={approveMutation.isPending}
                  onClick={() => approveMutation.mutate(current.return_type)}
                  className="inline-flex items-center gap-1.5 rounded-md bg-[#1B7A68] px-3.5 py-2 text-xs font-semibold text-white hover:bg-[#156052]"
                >
                  <Check className="w-3.5 h-3.5" />
                  Approve {current.return_type}
                </button>
              )}
              {current.status === "APPROVED" && !current.is_stale && (
                <button
                  type="button"
                  onClick={() => {
                    setFileModalType(current.return_type as "GSTR3B" | "GSTR1");
                    setConfirmInput("");
                  }}
                  className="inline-flex items-center gap-1.5 rounded-md bg-[#6E1A26] px-3.5 py-2 text-xs font-semibold text-white hover:bg-[#57141E]"
                >
                  <FileCheck2 className="w-3.5 h-3.5" />
                  File in Sandbox
                </button>
              )}
            </div>
          </div>

          {current.return_type === "GSTR3B" && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
              <div className="bg-white rounded-xl border border-gray-200 p-5 space-y-3">
                <h3 className="font-heading text-sm font-bold text-[#6E1A26]">
                  GSTR-3B Summary &amp; Rule 88A Set-Off
                </h3>
                <table className="min-w-full text-xs">
                  <thead className="bg-gray-50 text-[#5B6470]">
                    <tr>
                      <th className="px-3 py-2 text-left">Table</th>
                      <th className="px-3 py-2 text-right">IGST</th>
                      <th className="px-3 py-2 text-right">CGST</th>
                      <th className="px-3 py-2 text-right">SGST</th>
                      <th className="px-3 py-2 text-right">Total</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-100">
                    <tr>
                      <td className="px-3 py-2 font-medium">3.1(a) Outward Tax</td>
                      <td className="px-3 py-2 text-right">
                        <MoneyCell paise={comp.table_3_1_a?.igst_paise ?? 0} />
                      </td>
                      <td className="px-3 py-2 text-right">
                        <MoneyCell paise={comp.table_3_1_a?.cgst_paise ?? 0} />
                      </td>
                      <td className="px-3 py-2 text-right">
                        <MoneyCell paise={comp.table_3_1_a?.sgst_paise ?? 0} />
                      </td>
                      <td className="px-3 py-2 text-right">
                        <MoneyCell
                          paise={
                            (comp.table_3_1_a?.igst_paise ?? 0) +
                            (comp.table_3_1_a?.cgst_paise ?? 0) +
                            (comp.table_3_1_a?.sgst_paise ?? 0)
                          }
                        />
                      </td>
                    </tr>
                    <tr>
                      <td className="px-3 py-2 font-medium">4(A)(5) Claimable ITC</td>
                      <td className="px-3 py-2 text-right">
                        <MoneyCell paise={comp.table_4_a_5?.igst_paise ?? 0} />
                      </td>
                      <td className="px-3 py-2 text-right">
                        <MoneyCell paise={comp.table_4_a_5?.cgst_paise ?? 0} />
                      </td>
                      <td className="px-3 py-2 text-right">
                        <MoneyCell paise={comp.table_4_a_5?.sgst_paise ?? 0} />
                      </td>
                      <td className="px-3 py-2 text-right text-[#1B7A68]">
                        <MoneyCell paise={comp.table_4_a_5?.total_paise ?? 0} />
                      </td>
                    </tr>
                    <tr className="bg-gray-50 font-semibold">
                      <td className="px-3 py-2">6.1 Cash Payable</td>
                      <td className="px-3 py-2 text-right">
                        <MoneyCell paise={comp.setoff?.cash_igst_paise ?? 0} />
                      </td>
                      <td className="px-3 py-2 text-right">
                        <MoneyCell paise={comp.setoff?.cash_cgst_paise ?? 0} />
                      </td>
                      <td className="px-3 py-2 text-right">
                        <MoneyCell paise={comp.setoff?.cash_sgst_paise ?? 0} />
                      </td>
                      <td className="px-3 py-2 text-right text-[#6E1A26]">
                        <MoneyCell paise={comp.setoff?.total_cash_payable_paise ?? 0} />
                      </td>
                    </tr>
                  </tbody>
                </table>

                <div className="rounded-lg border border-[#1B7A68]/30 bg-[#1B7A68]/5 p-3 text-xs flex items-center justify-between">
                  <div>
                    <div className="font-semibold text-[#1B7A68]">Early Nudge Impact</div>
                    <div className="text-[#5B6470]">
                      Cash without supplier follow-up:{" "}
                      <MoneyCell paise={comp.counterfactual?.cash_without_nudge_paise ?? 0} />
                    </div>
                  </div>
                  <div className="text-right">
                    <div className="text-[11px] text-[#5B6470]">Cash Saved</div>
                    <MoneyCell
                      paise={comp.counterfactual?.savings_paise ?? 0}
                      className="text-sm font-bold text-[#1B7A68]"
                    />
                  </div>
                </div>
              </div>

              <div className="bg-white rounded-xl border border-gray-200 p-5 space-y-3">
                <h3 className="font-heading text-sm font-bold text-[#2E4A7D]">
                  GSTR-2B Portal vs Draft Variance
                </h3>
                <div className="grid grid-cols-3 gap-3 text-xs">
                  <div className="rounded border border-gray-200 p-2.5">
                    <div className="text-[#5B6470]">2B Auto-Populated</div>
                    <MoneyCell paise={comp.portal_2b?.total_paise ?? 0} className="text-sm font-bold" />
                  </div>
                  <div className="rounded border border-gray-200 p-2.5">
                    <div className="text-[#5B6470]">Draft Claiming</div>
                    <MoneyCell paise={comp.table_4_a_5?.total_paise ?? 0} className="text-sm font-bold" />
                  </div>
                  <div className="rounded border border-[#C2410C]/40 bg-[#C2410C]/5 p-2.5">
                    <div className="text-[#C2410C]">Difference</div>
                    <MoneyCell
                      paise={comp.portal_2b?.difference_paise ?? 0}
                      className="text-sm font-bold text-[#C2410C]"
                    />
                  </div>
                </div>

                <div className="text-xs font-semibold text-gray-700 pt-1">
                  Recommended IMS PENDING Actions Explaining Variance
                </div>
                <div className="divide-y divide-gray-100 text-xs">
                  {(comp.portal_2b?.pending_ims_items ?? []).map((it) => (
                    <div key={it.case_key} className="py-2 flex items-center justify-between">
                      <div>
                        <span className="font-mono font-medium">{it.case_key}</span>
                        <span className="ml-2 text-[#5B6470]">{it.category}</span>
                      </div>
                      <div className="flex items-center gap-2">
                        <MoneyCell paise={it.portal_itc_paise} />
                        <span className="rounded bg-[#E8971A]/20 px-1.5 py-0.5 font-mono text-[11px]">
                          {it.recommended_ims_action}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {current.return_type === "GSTR1" && (
            <div className="bg-white rounded-xl border border-gray-200 p-5 space-y-4">
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
                <div className="rounded border border-gray-200 p-3">
                  <div className="text-[#5B6470]">B2B Taxable</div>
                  <MoneyCell paise={comp.b2b_taxable_paise ?? 0} className="text-base font-bold" />
                </div>
                <div className="rounded border border-gray-200 p-3">
                  <div className="text-[#5B6470]">B2CS Taxable</div>
                  <MoneyCell paise={comp.b2cs_taxable_paise ?? 0} className="text-base font-bold" />
                </div>
                <div className="rounded border border-gray-200 p-3">
                  <div className="text-[#5B6470]">Total Outward Taxable</div>
                  <MoneyCell paise={comp.total_taxable_paise ?? 0} className="text-base font-bold" />
                </div>
                <div className="rounded border border-gray-200 p-3">
                  <div className="text-[#5B6470]">Total Invoice Value</div>
                  <MoneyCell paise={comp.total_value_paise ?? 0} className="text-base font-bold" />
                </div>
              </div>

              <h3 className="font-heading text-sm font-bold text-[#6E1A26]">
                HSN Summary (B2B &amp; B2C Split)
              </h3>
              <div className="overflow-x-auto">
                <table className="min-w-full text-xs divide-y divide-gray-200">
                  <thead className="bg-gray-50 text-[#5B6470]">
                    <tr>
                      <th className="px-3 py-2 text-left">Segment</th>
                      <th className="px-3 py-2 text-left">HSN</th>
                      <th className="px-3 py-2 text-left">UQC</th>
                      <th className="px-3 py-2 text-right">Qty</th>
                      <th className="px-3 py-2 text-right">Taxable</th>
                      <th className="px-3 py-2 text-right">IGST</th>
                      <th className="px-3 py-2 text-right">CGST</th>
                      <th className="px-3 py-2 text-right">SGST</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-100">
                    {(comp.hsn_rows ?? []).map((r, idx) => (
                      <tr key={idx}>
                        <td className="px-3 py-2 font-semibold">{r.segment}</td>
                        <td className="px-3 py-2 font-mono">{r.hsn_sc}</td>
                        <td className="px-3 py-2">{r.uqc}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{r.qty}</td>
                        <td className="px-3 py-2 text-right">
                          <MoneyCell paise={r.txval_paise} />
                        </td>
                        <td className="px-3 py-2 text-right">
                          <MoneyCell paise={r.iamt_paise} />
                        </td>
                        <td className="px-3 py-2 text-right">
                          <MoneyCell paise={r.camt_paise} />
                        </td>
                        <td className="px-3 py-2 text-right">
                          <MoneyCell paise={r.samt_paise} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {fileModalType && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="file-dialog-title"
          className="fixed inset-0 z-40 flex items-center justify-center bg-black/40 p-4"
        >
          <div className="w-full max-w-md rounded-xl bg-white p-6 shadow-xl space-y-4">
            <div className="flex items-center justify-between">
              <h3 id="file-dialog-title" className="font-heading text-base font-bold text-[#6E1A26]">
                Confirm Sandbox Filing
              </h3>
              <SandboxBadge />
            </div>
            <p className="text-xs text-gray-700">
              Type <strong className="font-mono">FILE {fileModalType} {period}</strong> below to submit
              this return draft to the simulated GSTN sandbox.
            </p>
            <input
              aria-label="Typed filing confirmation"
              value={confirmInput}
              onChange={(e) => setConfirmInput(e.target.value)}
              placeholder={`FILE ${fileModalType} ${period}`}
              className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm font-mono"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setFileModalType(null)}
                className="rounded-md border border-gray-300 px-3 py-1.5 text-xs font-semibold text-gray-700 hover:bg-gray-50"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={
                  fileMutation.isPending ||
                  confirmInput.trim() !== `FILE ${fileModalType} ${period}`
                }
                onClick={() =>
                  fileMutation.mutate({ rtype: fileModalType, confirmation: confirmInput })
                }
                className="inline-flex items-center gap-1 rounded-md bg-[#6E1A26] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#57141E] disabled:opacity-50"
              >
                <ShieldCheck className="w-3.5 h-3.5" />
                Submit to Sandbox
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
