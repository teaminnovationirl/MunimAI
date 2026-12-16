import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Check, MessageSquare, X } from "lucide-react";
import { apiFetch, ApiProblemError } from "../../api/client";
import { StatusBadge } from "../../components/Badges";
import { formatDateTimeIst } from "../../lib/format";

interface ApprovalRow {
  id: string;
  business_id: string;
  business_name: string | null;
  kind: string;
  subject_type: string;
  subject_id: string;
  payload: Record<string, unknown>;
  requested_from_role: string;
  status: string;
  expires_at: string;
  decided_via: string | null;
  decided_at: string | null;
  executed_at: string | null;
  failure: string | null;
  created_at: string;
}

export function ApprovalsPage() {
  const queryClient = useQueryClient();
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [kindFilter, setKindFilter] = useState<string>("");
  const [feedback, setFeedback] = useState<string>("");

  const qs = new URLSearchParams();
  if (statusFilter) qs.set("status", statusFilter);
  if (kindFilter) qs.set("kind", kindFilter);

  const { data, isLoading } = useQuery({
    queryKey: ["approvals", statusFilter, kindFilter],
    queryFn: () =>
      apiFetch<{ items: ApprovalRow[] }>(`/api/v1/approvals?${qs.toString()}`),
  });

  const decideMutation = useMutation({
    mutationFn: ({
      businessId,
      approvalId,
      decision,
    }: {
      businessId: string;
      approvalId: string;
      decision: "APPROVE" | "REJECT";
    }) =>
      apiFetch<ApprovalRow>(
        `/api/v1/businesses/${businessId}/approvals/${approvalId}/decide`,
        {
          method: "POST",
          body: JSON.stringify({ decision }),
        },
      ),
    onSuccess: (updated) => {
      setFeedback(`Approval ${updated.id.slice(0, 8)} updated to ${updated.status}.`);
      void queryClient.invalidateQueries({ queryKey: ["approvals"] });
    },
    onError: (err) => {
      setFeedback(err instanceof ApiProblemError ? err.message : "Failed to submit decision.");
    },
  });

  const items = data?.items ?? [];

  return (
    <div className="space-y-5">
      <div className="bg-white rounded-xl border border-gray-200 p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="font-heading text-xl font-bold text-[#6E1A26]">Approvals Inbox</h1>
          <p className="text-xs text-[#5B6470] mt-1">
            Third-party supplier messages, E-Way submissions, and returns require explicit
            human approval (INV-02).
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <select
            aria-label="Filter status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-md border border-gray-300 px-3 py-1.5 text-xs"
          >
            <option value="">All Statuses</option>
            <option value="PENDING">PENDING</option>
            <option value="APPROVED">APPROVED</option>
            <option value="EXECUTED">EXECUTED</option>
            <option value="REJECTED">REJECTED</option>
            <option value="EXPIRED">EXPIRED</option>
            <option value="CANCELLED">CANCELLED</option>
          </select>
          <select
            aria-label="Filter kind"
            value={kindFilter}
            onChange={(e) => setKindFilter(e.target.value)}
            className="rounded-md border border-gray-300 px-3 py-1.5 text-xs"
          >
            <option value="">All Kinds</option>
            <option value="SUPPLIER_MESSAGE">SUPPLIER_MESSAGE</option>
            <option value="EWAY_SUBMIT">EWAY_SUBMIT</option>
            <option value="RETURN_FILE">RETURN_FILE</option>
          </select>
        </div>
      </div>

      {feedback && (
        <div className="rounded-lg border border-[#2E4A7D]/30 bg-[#2E4A7D]/5 px-4 py-2 text-xs text-[#2E4A7D]">
          {feedback}
        </div>
      )}

      <div className="space-y-3">
        {isLoading && (
          <div className="bg-white rounded-xl border border-gray-200 p-8 text-center text-sm text-[#5B6470]">
            Loading approvals...
          </div>
        )}
        {!isLoading && items.length === 0 && (
          <div className="bg-white rounded-xl border border-gray-200 p-8 text-center text-sm text-[#5B6470]">
            No approval requests match your filter.
          </div>
        )}
        {items.map((apr) => {
          const isOwnerGate = apr.requested_from_role === "OWNER";
          const bodyPreview =
            typeof apr.payload?.body_local === "string"
              ? apr.payload.body_local
              : JSON.stringify(apr.payload);

          return (
            <div
              key={apr.id}
              className="bg-white rounded-xl border border-gray-200 p-4 flex flex-col gap-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-sm text-gray-900">
                    {apr.business_name ?? apr.business_id}
                  </span>
                  <span className="rounded bg-gray-100 px-2 py-0.5 text-xs font-mono text-gray-700">
                    {apr.kind}
                  </span>
                  <span className="rounded bg-[#2E4A7D]/10 px-2 py-0.5 text-xs font-medium text-[#2E4A7D]">
                    {apr.requested_from_role}
                  </span>
                  <StatusBadge status={apr.status} />
                </div>
                <div className="text-xs text-[#5B6470]">
                  Created {formatDateTimeIst(apr.created_at)} · Expires{" "}
                  {formatDateTimeIst(apr.expires_at)}
                </div>
              </div>

              <div className="text-xs text-gray-800 bg-gray-50 border border-gray-200 rounded-md p-3 whitespace-pre-wrap">
                {bodyPreview}
              </div>

              {apr.failure && (
                <div className="text-xs text-[#C2410C] font-medium">
                  Failure: {apr.failure}
                </div>
              )}

              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-xs text-[#5B6470]">
                  {apr.decided_via && `Decided via ${apr.decided_via}`}
                  {apr.executed_at && ` · Executed ${formatDateTimeIst(apr.executed_at)}`}
                </div>

                {apr.status === "PENDING" && !isOwnerGate && (
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={decideMutation.isPending}
                      onClick={() =>
                        decideMutation.mutate({
                          businessId: apr.business_id,
                          approvalId: apr.id,
                          decision: "APPROVE",
                        })
                      }
                      className="inline-flex items-center gap-1 rounded-md bg-[#1B7A68] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#156052]"
                    >
                      <Check className="w-3.5 h-3.5" />
                      Approve
                    </button>
                    <button
                      type="button"
                      disabled={decideMutation.isPending}
                      onClick={() =>
                        decideMutation.mutate({
                          businessId: apr.business_id,
                          approvalId: apr.id,
                          decision: "REJECT",
                        })
                      }
                      className="inline-flex items-center gap-1 rounded-md border border-[#C2410C] px-3 py-1.5 text-xs font-semibold text-[#C2410C] hover:bg-[#C2410C]/10"
                    >
                      <X className="w-3.5 h-3.5" />
                      Reject
                    </button>
                  </div>
                )}

                {apr.status === "PENDING" && isOwnerGate && (
                  <Link
                    to="/app/simulator"
                    className="inline-flex items-center gap-1.5 rounded-md border border-[#6E1A26]/30 bg-[#6E1A26]/5 px-3 py-1.5 text-xs font-semibold text-[#6E1A26] hover:bg-[#6E1A26]/10"
                  >
                    <MessageSquare className="w-3.5 h-3.5" />
                    Owner approval required in Simulator
                  </Link>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
