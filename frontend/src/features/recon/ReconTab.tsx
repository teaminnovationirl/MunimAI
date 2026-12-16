import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Play, RefreshCw } from "lucide-react";
import { apiFetch } from "../../api/client";
import { MoneyCell, StatusBadge } from "../../components/Badges";
import { formatDateTimeIst } from "../../lib/format";

interface ReconSummary {
  total_books_itc_paise?: number;
  total_portal_itc_paise?: number;
  total_at_risk_paise?: number;
  total_unconfirmed_paise?: number;
  total_claimable_paise?: number;
  total_portal_2b_paise?: number;
  claimable_igst_paise?: number;
  claimable_cgst_paise?: number;
  claimable_sgst_paise?: number;
  counts_by_category?: Record<string, number>;
}

interface ReconRunItem {
  id: string;
  period: string;
  basis: string;
  as_of: string;
  status: string;
  summary: ReconSummary | null;
  triggered_by: string;
  finished_at: string | null;
}

interface ReconItemRow {
  id: string;
  case_key: string;
  invoice_id: string | null;
  portal_record_id: string | null;
  category: string;
  match_type: string;
  itc_books_paise: number;
  itc_portal_paise: number;
  itc_at_risk_paise: number;
  itc_claimable_paise: number;
  itc_unconfirmed_paise: number;
  recommended_ims_action: string | null;
  details: Record<string, unknown>;
}

interface ReconRunDetail extends ReconRunItem {
  items: ReconItemRow[];
}

interface NudgeRow {
  id: string;
  case_key: string;
  category: string;
  supplier_name: string;
  approval_id: string | null;
  status: string;
  draft_local: string;
  draft_en: string;
  lang: string;
  created_at: string;
}

export function ReconTab({
  businessId,
  period = "2026-11",
}: {
  businessId: string;
  period?: string;
}) {
  const queryClient = useQueryClient();
  const [selectedRunId, setSelectedRunId] = useState<string>("");
  const [categoryFilter, setCategoryFilter] = useState<string>("");
  const [message, setMessage] = useState<string>("");

  const { data: runsData, isLoading: runsLoading } = useQuery({
    queryKey: ["recon-runs", businessId, period],
    queryFn: () =>
      apiFetch<{ items: ReconRunItem[] }>(
        `/api/v1/businesses/${businessId}/recon-runs?period=${encodeURIComponent(period)}`,
      ),
    enabled: Boolean(businessId),
  });

  const runs = runsData?.items ?? [];
  const activeRunId = selectedRunId || runs[0]?.id || "";

  const { data: runDetail } = useQuery({
    queryKey: ["recon-run-detail", businessId, activeRunId],
    queryFn: () =>
      apiFetch<ReconRunDetail>(`/api/v1/businesses/${businessId}/recon-runs/${activeRunId}`),
    enabled: Boolean(businessId && activeRunId),
  });

  const { data: nudgesData } = useQuery({
    queryKey: ["nudges", businessId],
    queryFn: () => apiFetch<{ items: NudgeRow[] }>(`/api/v1/businesses/${businessId}/nudges`),
    enabled: Boolean(businessId),
  });

  const runMutation = useMutation({
    mutationFn: (basis: "IMS_LIVE" | "GSTR2B") =>
      apiFetch<{ run_id: string | null; status: string }>(
        `/api/v1/businesses/${businessId}/recon-runs`,
        {
          method: "POST",
          body: JSON.stringify({ period, basis, sync: true }),
        },
      ),
    onSuccess: (res, basis) => {
      setMessage(
        res.status === "NOT_AVAILABLE"
          ? `${basis} not yet available in sandbox for ${period}.`
          : `Completed ${basis} reconciliation for ${period}.`,
      );
      if (res.run_id) setSelectedRunId(res.run_id);
      void queryClient.invalidateQueries({ queryKey: ["recon-runs", businessId, period] });
      void queryClient.invalidateQueries({ queryKey: ["nudges", businessId] });
      void queryClient.invalidateQueries({ queryKey: ["overview", businessId] });
    },
  });

  const summary = runDetail?.summary ?? runs[0]?.summary ?? {};
  const items = (runDetail?.items ?? []).filter(
    (it) => !categoryFilter || it.category === categoryFilter,
  );
  const nudges = nudgesData?.items ?? [];

  return (
    <div className="space-y-6">
      <div className="bg-white rounded-xl border border-gray-200 p-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="font-heading text-base font-bold text-[#6E1A26]">
            ITC Reconciliation ({period})
          </h2>
          <p className="text-xs text-[#5B6470]">
            Continuous IMS matching before filing + GSTR-2B static claimable ITC computation.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={runMutation.isPending}
            onClick={() => runMutation.mutate("IMS_LIVE")}
            className="inline-flex items-center gap-1.5 rounded-md bg-[#6E1A26] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#57141E] disabled:opacity-60"
          >
            <Play className="w-3.5 h-3.5" />
            Run IMS_LIVE Recon
          </button>
          <button
            type="button"
            disabled={runMutation.isPending}
            onClick={() => runMutation.mutate("GSTR2B")}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#2E4A7D] bg-[#2E4A7D]/5 px-3 py-1.5 text-xs font-semibold text-[#2E4A7D] hover:bg-[#2E4A7D]/10 disabled:opacity-60"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Reconcile GSTR-2B
          </button>
        </div>
      </div>

      {message && (
        <div className="rounded-lg border border-[#1B7A68]/30 bg-[#1B7A68]/10 px-4 py-2 text-xs text-[#1B7A68]">
          {message}
        </div>
      )}

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="rounded-xl border border-gray-200 bg-white p-4">
          <div className="text-xs text-[#5B6470]">Claimable ITC</div>
          <div className="mt-1 text-xl font-bold text-[#1B7A68]">
            <MoneyCell paise={summary.total_claimable_paise ?? 0} />
          </div>
          <div className="text-[11px] text-[#5B6470] mt-1 tabular-nums">
            IGST {((summary.claimable_igst_paise ?? 0) / 100).toLocaleString("en-IN")} · CGST{" "}
            {((summary.claimable_cgst_paise ?? 0) / 100).toLocaleString("en-IN")} · SGST{" "}
            {((summary.claimable_sgst_paise ?? 0) / 100).toLocaleString("en-IN")}
          </div>
        </div>

        <div className="rounded-xl border border-gray-200 bg-white p-4">
          <div className="text-xs text-[#5B6470]">ITC at Risk</div>
          <div className="mt-1 text-xl font-bold text-[#C2410C]">
            <MoneyCell paise={summary.total_at_risk_paise ?? 0} />
          </div>
        </div>

        <div className="rounded-xl border border-gray-200 bg-white p-4">
          <div className="text-xs text-[#5B6470]">Unconfirmed (Pending Confirmation)</div>
          <div className="mt-1 text-xl font-bold text-gray-900">
            <MoneyCell paise={summary.total_unconfirmed_paise ?? 0} />
          </div>
        </div>

        <div className="rounded-xl border border-gray-200 bg-white p-4">
          <div className="text-xs text-[#5B6470]">Portal 2B Total</div>
          <div className="mt-1 text-xl font-bold text-[#2E4A7D]">
            <MoneyCell paise={summary.total_portal_2b_paise ?? summary.total_portal_itc_paise ?? 0} />
          </div>
        </div>
      </div>

      <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
        <div className="px-4 py-3 border-b border-gray-200 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <label className="text-xs font-semibold text-gray-700" htmlFor="run-select">
              Recon Run:
            </label>
            <select
              id="run-select"
              value={activeRunId}
              onChange={(e) => setSelectedRunId(e.target.value)}
              className="rounded-md border border-gray-300 px-2.5 py-1 text-xs"
            >
              {runs.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.basis} · {formatDateTimeIst(r.as_of)} ({r.triggered_by})
                </option>
              ))}
            </select>
          </div>
          <div className="flex items-center gap-2">
            <label className="text-xs font-semibold text-gray-700" htmlFor="cat-select">
              Category:
            </label>
            <select
              id="cat-select"
              value={categoryFilter}
              onChange={(e) => setCategoryFilter(e.target.value)}
              className="rounded-md border border-gray-300 px-2.5 py-1 text-xs"
            >
              <option value="">All Categories</option>
              <option value="MATCHED">MATCHED</option>
              <option value="NOT_YET_UPLOADED">NOT_YET_UPLOADED</option>
              <option value="VALUE_MISMATCH">VALUE_MISMATCH</option>
              <option value="TAX_HEAD_MISMATCH">TAX_HEAD_MISMATCH</option>
              <option value="ITC_UNAVAILABLE">ITC_UNAVAILABLE</option>
              <option value="REJECTED_IN_IMS">REJECTED_IN_IMS</option>
              <option value="GSTIN_MISMATCH">GSTIN_MISMATCH</option>
              <option value="MISSING_IN_BOOKS">MISSING_IN_BOOKS</option>
            </select>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-200 text-sm">
            <thead className="bg-gray-50 text-left text-xs font-semibold text-[#5B6470]">
              <tr>
                <th className="px-4 py-2.5">Case Key</th>
                <th className="px-4 py-2.5">Category</th>
                <th className="px-4 py-2.5">Match</th>
                <th className="px-4 py-2.5 text-right">Books ITC</th>
                <th className="px-4 py-2.5 text-right">Portal ITC</th>
                <th className="px-4 py-2.5 text-right">At Risk</th>
                <th className="px-4 py-2.5 text-right">Claimable</th>
                <th className="px-4 py-2.5">IMS Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {runsLoading && (
                <tr>
                  <td colSpan={8} className="px-4 py-6 text-center text-xs text-[#5B6470]">
                    Loading reconciliation items...
                  </td>
                </tr>
              )}
              {!runsLoading && items.length === 0 && (
                <tr>
                  <td colSpan={8} className="px-4 py-6 text-center text-xs text-[#5B6470]">
                    No reconciliation items found for this run.
                  </td>
                </tr>
              )}
              {items.map((it) => (
                <tr key={it.id} className="hover:bg-gray-50">
                  <td className="px-4 py-2.5">
                    <div className="font-mono text-xs text-gray-900">{it.case_key}</div>
                    {typeof it.details?.supplier_name === "string" && (
                      <div className="text-xs text-[#5B6470]">{it.details.supplier_name}</div>
                    )}
                  </td>
                  <td className="px-4 py-2.5">
                    <StatusBadge status={it.category} />
                  </td>
                  <td className="px-4 py-2.5 text-xs text-gray-700">{it.match_type}</td>
                  <td className="px-4 py-2.5 text-right">
                    <MoneyCell paise={it.itc_books_paise} />
                  </td>
                  <td className="px-4 py-2.5 text-right">
                    <MoneyCell paise={it.itc_portal_paise} />
                  </td>
                  <td className="px-4 py-2.5 text-right">
                    <MoneyCell
                      paise={it.itc_at_risk_paise}
                      className={it.itc_at_risk_paise > 0 ? "text-[#C2410C]" : ""}
                    />
                  </td>
                  <td className="px-4 py-2.5 text-right">
                    <MoneyCell
                      paise={it.itc_claimable_paise}
                      className={it.itc_claimable_paise > 0 ? "text-[#1B7A68]" : ""}
                    />
                  </td>
                  <td className="px-4 py-2.5 text-xs font-mono text-gray-700">
                    {it.recommended_ims_action ?? "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
        <div className="px-4 py-3 border-b border-gray-200 flex items-center justify-between">
          <h3 className="font-heading text-sm font-bold text-[#6E1A26]">
            Supplier Follow-Up Nudges ({nudges.length})
          </h3>
        </div>
        <div className="divide-y divide-gray-100">
          {nudges.length === 0 && (
            <div className="px-4 py-6 text-center text-xs text-[#5B6470]">
              No supplier nudges drafted yet.
            </div>
          )}
          {nudges.map((n) => (
            <div key={n.id} className="p-4 flex flex-col gap-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="font-semibold text-sm text-gray-900">{n.supplier_name}</span>
                  <span className="font-mono text-xs text-[#5B6470]">{n.case_key}</span>
                  <StatusBadge status={n.category} />
                  <StatusBadge status={n.status} />
                </div>
                <span className="text-xs text-[#5B6470]">Lang: {n.lang}</span>
              </div>
              <p className="text-sm text-gray-800 bg-gray-50 rounded-md p-2.5 border border-gray-200">
                {n.draft_local}
              </p>
              {n.draft_en && n.draft_en !== n.draft_local && (
                <p className="text-xs text-[#5B6470]">EN summary: {n.draft_en}</p>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
