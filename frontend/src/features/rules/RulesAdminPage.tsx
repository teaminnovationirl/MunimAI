import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, CheckCircle2, RefreshCw } from "lucide-react";
import { apiFetch } from "../../api/client";
import { UnverifiedRuleBadge } from "../../components/Badges";
import { formatDateDisplay } from "../../lib/format";

interface RulesDocItem {
  id: string;
  doc_key: string;
  doc_type: string;
  number: string | null;
  title: string;
  effective_from: string;
  effective_to: string | null;
  verified: boolean;
  verified_by: string | null;
}

interface HsnRateItem {
  id: string;
  hsn_prefix: string;
  description: string;
  rate_bp: number;
  effective_from: string;
  effective_to: string | null;
  doc_key: string | null;
  verified: boolean;
}

export function RulesAdminPage() {
  const queryClient = useQueryClient();
  const [notice, setNotice] = useState("");

  const { data: docsData } = useQuery({
    queryKey: ["rules-docs"],
    queryFn: () => apiFetch<{ items: RulesDocItem[] }>("/api/v1/rules/docs"),
  });

  const { data: hsnData } = useQuery({
    queryKey: ["rules-hsn-rates"],
    queryFn: () => apiFetch<{ items: HsnRateItem[] }>("/api/v1/rules/hsn-rates"),
  });

  const verifyMutation = useMutation({
    mutationFn: (docId: string) =>
      apiFetch<{ doc_key: string }>(`/api/v1/rules/docs/${docId}/verify`, {
        method: "POST",
        body: JSON.stringify({ verification_note: "Verified in Admin Rules console" }),
      }),
    onSuccess: (res) => {
      setNotice(`Verified rule document ${res.doc_key}.`);
      void queryClient.invalidateQueries({ queryKey: ["rules-docs"] });
    },
  });

  const ingestMutation = useMutation({
    mutationFn: (docId: string) =>
      apiFetch<{ doc_key: string; chunks_written: number }>(
        `/api/v1/rules/docs/${docId}/ingest?sync=true`,
        { method: "POST", isMutation: true },
      ),
    onSuccess: (res) => {
      setNotice(`Re-indexed ${res.doc_key}: ${res.chunks_written} chunk(s).`);
    },
  });

  return (
    <div className="space-y-6">
      <div className="bg-white rounded-xl border border-gray-200 p-5">
        <h1 className="font-heading text-xl font-bold text-[#6E1A26] flex items-center gap-2">
          <BookOpen className="w-5 h-5" />
          Rules Corpus &amp; Effective-Dated Rate Tables
        </h1>
        <p className="text-xs text-[#5B6470] mt-1">
          Verify rules documents before removing the Unverified badge (INV-05).
        </p>
      </div>

      {notice && (
        <div className="rounded-lg border border-[#1B7A68]/30 bg-[#1B7A68]/10 px-4 py-2 text-xs text-[#1B7A68]">
          {notice}
        </div>
      )}

      <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
        <div className="px-4 py-3 border-b border-gray-200 font-heading text-sm font-bold text-[#6E1A26]">
          Rules Corpus Documents ({docsData?.items.length ?? 0})
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-200 text-xs">
            <thead className="bg-gray-50 text-left text-[#5B6470]">
              <tr>
                <th className="px-4 py-2.5">Doc Key</th>
                <th className="px-4 py-2.5">Title</th>
                <th className="px-4 py-2.5">Effective Window</th>
                <th className="px-4 py-2.5">Status</th>
                <th className="px-4 py-2.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {(docsData?.items ?? []).map((d) => (
                <tr key={d.id}>
                  <td className="px-4 py-2.5 font-mono font-semibold text-[#2E4A7D]">
                    {d.doc_key}
                  </td>
                  <td className="px-4 py-2.5 text-gray-800">{d.title}</td>
                  <td className="px-4 py-2.5 text-[#5B6470]">
                    {formatDateDisplay(d.effective_from)} –{" "}
                    {d.effective_to ? formatDateDisplay(d.effective_to) : "Active"}
                  </td>
                  <td className="px-4 py-2.5">
                    {d.verified ? (
                      <span className="inline-flex items-center gap-1 text-[#1B7A68] font-semibold">
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        Verified
                      </span>
                    ) : (
                      <UnverifiedRuleBadge />
                    )}
                  </td>
                  <td className="px-4 py-2.5 text-right space-x-2">
                    <button
                      type="button"
                      onClick={() => ingestMutation.mutate(d.id)}
                      className="inline-flex items-center gap-1 rounded border border-gray-300 px-2.5 py-1 hover:bg-gray-50"
                    >
                      <RefreshCw className="w-3 h-3" />
                      Re-chunk
                    </button>
                    {!d.verified && (
                      <button
                        type="button"
                        onClick={() => verifyMutation.mutate(d.id)}
                        className="rounded bg-[#1B7A68] px-2.5 py-1 font-semibold text-white hover:bg-[#156052]"
                      >
                        Mark Verified
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
        <div className="px-4 py-3 border-b border-gray-200 font-heading text-sm font-bold text-[#6E1A26]">
          HSN Effective Rates ({hsnData?.items.length ?? 0})
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-200 text-xs">
            <thead className="bg-gray-50 text-left text-[#5B6470]">
              <tr>
                <th className="px-4 py-2.5">HSN Prefix</th>
                <th className="px-4 py-2.5">Description</th>
                <th className="px-4 py-2.5">Rate</th>
                <th className="px-4 py-2.5">Window</th>
                <th className="px-4 py-2.5">Citation</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {(hsnData?.items ?? []).map((r) => (
                <tr key={r.id}>
                  <td className="px-4 py-2 font-mono font-semibold">{r.hsn_prefix}</td>
                  <td className="px-4 py-2">{r.description}</td>
                  <td className="px-4 py-2 font-semibold">{(r.rate_bp / 100).toFixed(0)}%</td>
                  <td className="px-4 py-2 text-[#5B6470]">
                    {formatDateDisplay(r.effective_from)} –{" "}
                    {r.effective_to ? formatDateDisplay(r.effective_to) : "Active"}
                  </td>
                  <td className="px-4 py-2 flex items-center gap-2">
                    <span className="font-mono text-[#2E4A7D]">{r.doc_key}</span>
                    {!r.verified && <UnverifiedRuleBadge />}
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
