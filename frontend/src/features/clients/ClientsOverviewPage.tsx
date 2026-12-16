import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { AlertCircle, ArrowRight, Building2 } from "lucide-react";
import { apiFetch } from "../../api/client";
import { MoneyCell } from "../../components/Badges";
import { formatDateDisplay } from "../../lib/format";

export interface BusinessSummary {
  id: string;
  legal_name: string;
  trade_name: string;
  gstin: string;
  state_code: string;
  city: string | null;
  pincode: string | null;
  filing_frequency: string;
  preferred_lang: string;
  is_demo: boolean;
  period: string;
  bills_to_review: number;
  itc_at_risk_paise: number;
  approvals_pending: number;
  next_due_date: string;
  days_left: number;
  urgency_score: number;
}

export function ClientsOverviewPage() {
  const { data, isLoading, error } = useQuery({
    queryKey: ["businesses"],
    queryFn: () => apiFetch<BusinessSummary[]>("/api/v1/businesses"),
  });

  if (isLoading) {
    return <div className="p-8 text-center text-sm text-[#5B6470]">Loading clients...</div>;
  }
  if (error) {
    return (
      <div className="rounded-lg border border-[#C2410C]/40 bg-orange-50 p-4 text-sm text-[#C2410C] flex items-center gap-2">
        <AlertCircle className="w-4 h-4" />
        {(error as Error).message}
      </div>
    );
  }

  const businesses = data ?? [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="font-heading text-2xl font-bold text-[#6E1A26]">Clients Overview</h1>
          <p className="text-sm text-[#5B6470]">
            Sorted by compliance urgency (due dates, ITC at risk, pending approvals, bills to
            review).
          </p>
        </div>
        <Link
          to="/app/simulator"
          className="rounded-md bg-[#6E1A26] px-4 py-2 text-sm font-semibold text-white hover:bg-[#58131d]"
        >
          Open Owner Chat Simulator
        </Link>
      </div>

      {businesses.length === 0 ? (
        <div className="rounded-lg border border-gray-200 bg-white p-8 text-center text-sm text-[#5B6470]">
          No client businesses assigned yet.
        </div>
      ) : (
        <div className="overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm">
          <table className="min-w-full divide-y divide-gray-200 text-sm">
            <thead className="bg-gray-50 text-left text-xs font-semibold uppercase tracking-wider text-[#5B6470]">
              <tr>
                <th className="px-4 py-3">Business</th>
                <th className="px-4 py-3">GSTIN</th>
                <th className="px-4 py-3">Period</th>
                <th className="px-4 py-3 text-right">Bills to Review</th>
                <th className="px-4 py-3 text-right">ITC at Risk</th>
                <th className="px-4 py-3 text-right">Pending Approvals</th>
                <th className="px-4 py-3">Next Due</th>
                <th className="px-4 py-3 text-right">Urgency</th>
                <th className="px-4 py-3"></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {businesses.map((b) => {
                const urgencyCls =
                  b.urgency_score >= 5
                    ? "bg-[#C2410C]/15 text-[#C2410C]"
                    : b.urgency_score >= 2
                      ? "bg-[#E8971A]/25 text-gray-900"
                      : "bg-[#1B7A68]/15 text-[#1B7A68]";
                return (
                  <tr key={b.id} className="hover:bg-gray-50">
                    <td className="px-4 py-3.5">
                      <div className="flex items-center gap-2.5">
                        <Building2 className="w-4 h-4 text-[#6E1A26] shrink-0" />
                        <div>
                          <Link
                            to={`/app/clients/${b.id}/overview`}
                            className="font-semibold text-gray-900 hover:text-[#6E1A26]"
                          >
                            {b.legal_name}
                          </Link>
                          <div className="text-xs text-[#5B6470]">
                            {b.city ?? "—"} · {b.filing_frequency} · Lang: {b.preferred_lang.toUpperCase()}
                          </div>
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-3.5 font-mono text-xs text-gray-700">{b.gstin}</td>
                    <td className="px-4 py-3.5 text-gray-700">{b.period}</td>
                    <td className="px-4 py-3.5 text-right tabular-nums font-medium">
                      {b.bills_to_review}
                    </td>
                    <td className="px-4 py-3.5 text-right">
                      <MoneyCell
                        paise={b.itc_at_risk_paise}
                        className={b.itc_at_risk_paise > 0 ? "text-[#C2410C]" : "text-gray-700"}
                      />
                    </td>
                    <td className="px-4 py-3.5 text-right tabular-nums font-medium">
                      {b.approvals_pending}
                    </td>
                    <td className="px-4 py-3.5 text-xs text-gray-700">
                      <div>{formatDateDisplay(b.next_due_date)}</div>
                      <div className="text-[#5B6470]">
                        {b.days_left >= 0 ? `${b.days_left}d left` : `${Math.abs(b.days_left)}d overdue`}
                      </div>
                    </td>
                    <td className="px-4 py-3.5 text-right">
                      <span
                        className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-bold tabular-nums ${urgencyCls}`}
                      >
                        {b.urgency_score}
                      </span>
                    </td>
                    <td className="px-4 py-3.5 text-right">
                      <Link
                        to={`/app/clients/${b.id}/overview`}
                        className="inline-flex items-center gap-1 text-xs font-semibold text-[#6E1A26] hover:underline"
                      >
                        Open
                        <ArrowRight className="w-3.5 h-3.5" />
                      </Link>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
