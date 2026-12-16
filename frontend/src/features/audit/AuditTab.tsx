import { useMutation, useQuery } from "@tanstack/react-query";
import { AlertOctagon, RefreshCw, ShieldCheck } from "lucide-react";
import { apiFetch } from "../../api/client";
import { formatDateTimeIst } from "../../lib/format";

interface AuditEntry {
  id: number;
  at: string;
  actor_type: string;
  actor_id: string | null;
  action: string;
  entity_type: string;
  entity_id: string;
  data: Record<string, unknown>;
  prev_hash: string;
  hash: string;
}

interface AuditResponse {
  chain_valid: boolean;
  checked_count: number;
  first_broken_id: number | null;
  reason: string | null;
  items: AuditEntry[];
}

export function AuditTab({ businessId }: { businessId: string }) {
  const { data, isLoading, refetch } = useQuery({
    queryKey: ["audit-chain", businessId],
    queryFn: () => apiFetch<AuditResponse>(`/api/v1/businesses/${businessId}/audit?limit=150`),
    enabled: Boolean(businessId),
  });

  const verifyMutation = useMutation({
    mutationFn: () =>
      apiFetch<{ valid: boolean; checked_count: number }>(
        `/api/v1/businesses/${businessId}/audit/verify`,
        { method: "POST", isMutation: true },
      ),
    onSuccess: () => {
      void refetch();
    },
  });

  return (
    <div className="space-y-5">
      <div className="bg-white rounded-xl border border-gray-200 p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="font-heading text-base font-bold text-[#6E1A26]">
            Append-Only Cryptographic Audit Chain (INV-09)
          </h2>
          <p className="text-xs text-[#5B6470]">
            Every bill edit, approval decision, E-Way dispatch, and return filing is SHA-256 hash
            chained in the database.
          </p>
        </div>

        <div className="flex items-center gap-3">
          {data && (
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold ${
                data.chain_valid
                  ? "border-[#1B7A68]/40 bg-[#1B7A68]/10 text-[#1B7A68]"
                  : "border-[#C2410C]/40 bg-[#C2410C]/10 text-[#C2410C]"
              }`}
            >
              {data.chain_valid ? (
                <ShieldCheck className="w-4 h-4" />
              ) : (
                <AlertOctagon className="w-4 h-4" />
              )}
              {data.chain_valid
                ? `Chain Verified (${data.checked_count} entries)`
                : `Chain Broken at #${data.first_broken_id}`}
            </span>
          )}
          <button
            type="button"
            disabled={verifyMutation.isPending}
            onClick={() => verifyMutation.mutate()}
            className="inline-flex items-center gap-1 rounded-md border border-gray-300 px-3 py-1.5 text-xs font-semibold hover:bg-gray-50"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Re-Verify
          </button>
        </div>
      </div>

      <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-200 text-xs">
            <thead className="bg-gray-50 text-left text-[#5B6470] font-semibold">
              <tr>
                <th className="px-4 py-2.5">ID</th>
                <th className="px-4 py-2.5">Timestamp (IST)</th>
                <th className="px-4 py-2.5">Actor</th>
                <th className="px-4 py-2.5">Action</th>
                <th className="px-4 py-2.5">Entity</th>
                <th className="px-4 py-2.5">SHA-256 Digest</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {isLoading && (
                <tr>
                  <td colSpan={6} className="px-4 py-6 text-center text-[#5B6470]">
                    Loading audit chain...
                  </td>
                </tr>
              )}
              {(data?.items ?? []).map((row) => (
                <tr key={row.id} className="hover:bg-gray-50">
                  <td className="px-4 py-2 font-mono text-gray-700">#{row.id}</td>
                  <td className="px-4 py-2 whitespace-nowrap text-gray-700">
                    {formatDateTimeIst(row.at)}
                  </td>
                  <td className="px-4 py-2">{row.actor_type}</td>
                  <td className="px-4 py-2 font-semibold text-gray-900">{row.action}</td>
                  <td className="px-4 py-2 font-mono text-[#5B6470]">
                    {row.entity_type} · {row.entity_id.slice(0, 8)}
                  </td>
                  <td className="px-4 py-2 font-mono text-[11px] text-[#2E4A7D]">
                    {row.hash.slice(0, 14)}…
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
