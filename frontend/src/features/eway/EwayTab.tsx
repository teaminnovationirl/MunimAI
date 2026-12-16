import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Download, Eye, Send, Truck } from "lucide-react";
import { apiFetch, ApiProblemError } from "../../api/client";
import { MoneyCell, SandboxBadge, StatusBadge } from "../../components/Badges";
import { formatDateDisplay, formatDateTimeIst } from "../../lib/format";

interface ValidationFinding {
  code?: string;
  field?: string;
  message?: string;
}

interface EwayDraftRow {
  id: string;
  invoice_id: string;
  invoice_no: string | null;
  invoice_date: string | null;
  customer_name: string | null;
  status: string;
  consignment_value_paise: number;
  supply_scope: string;
  threshold_paise: number;
  from_pincode: string | null;
  to_pincode: string | null;
  computed_distance_km: number | null;
  distance_source: string | null;
  entered_distance_km: number | null;
  trans_mode: string;
  vehicle_no: string | null;
  vehicle_type: string;
  payload: Record<string, unknown> | null;
  validation: {
    passed?: boolean;
    required?: boolean;
    errors?: ValidationFinding[];
    missing?: string[];
    distance_km?: number;
    validity_days?: number;
    preview_valid_upto_ist?: string;
    citation?: string;
  } | null;
  ewb_no: string | null;
  ewb_generated_at: string | null;
  valid_upto: string | null;
}

export function EwayTab({ businessId }: { businessId: string }) {
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<EwayDraftRow | null>(null);
  const [vehicleEdit, setVehicleEdit] = useState("");
  const [feedback, setFeedback] = useState("");

  const { data, isLoading } = useQuery({
    queryKey: ["eway-drafts", businessId],
    queryFn: () =>
      apiFetch<{ items: EwayDraftRow[] }>(`/api/v1/businesses/${businessId}/eway-drafts`),
    enabled: Boolean(businessId),
  });

  const patchMutation = useMutation({
    mutationFn: ({ eid, vehicle_no }: { eid: string; vehicle_no: string }) =>
      apiFetch<EwayDraftRow>(`/api/v1/businesses/${businessId}/eway-drafts/${eid}`, {
        method: "PATCH",
        body: JSON.stringify({ vehicle_no }),
      }),
    onSuccess: (updated) => {
      setSelected(updated);
      setFeedback(`Updated E-Way draft (${updated.status}).`);
      void queryClient.invalidateQueries({ queryKey: ["eway-drafts", businessId] });
    },
    onError: (err) => setFeedback(err instanceof ApiProblemError ? err.message : "Update failed"),
  });

  const reqApprovalMutation = useMutation({
    mutationFn: (eid: string) =>
      apiFetch<{ approval_id: string; status: string }>(
        `/api/v1/businesses/${businessId}/eway-drafts/${eid}/request-approval`,
        { method: "POST", isMutation: true },
      ),
    onSuccess: (res) => {
      setFeedback(`Sent E-Way approval request to owner (${res.approval_id.slice(0, 8)}).`);
      void queryClient.invalidateQueries({ queryKey: ["eway-drafts", businessId] });
      void queryClient.invalidateQueries({ queryKey: ["approvals"] });
    },
  });

  const deliveredMutation = useMutation({
    mutationFn: (eid: string) =>
      apiFetch<EwayDraftRow>(
        `/api/v1/businesses/${businessId}/eway-drafts/${eid}/mark-delivered`,
        { method: "POST", isMutation: true },
      ),
    onSuccess: (updated) => {
      setSelected(updated);
      setFeedback(`Marked EWB ${updated.ewb_no ?? updated.id} as DELIVERED.`);
      void queryClient.invalidateQueries({ queryKey: ["eway-drafts", businessId] });
      void queryClient.invalidateQueries({ queryKey: ["overview", businessId] });
    },
  });

  const handleDownloadJson = (draft: EwayDraftRow) => {
    if (!draft.payload) return;
    const blob = new Blob([JSON.stringify(draft.payload, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `ewb_${draft.invoice_no ?? draft.id}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const drafts = data?.items ?? [];

  return (
    <div className="space-y-6">
      <div className="bg-white rounded-xl border border-gray-200 p-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="font-heading text-base font-bold text-[#6E1A26] flex items-center gap-2">
            <Truck className="w-4 h-4" />
            E-Way Bills &amp; Dispatch Readiness
          </h2>
          <p className="text-xs text-[#5B6470]">
            Threshold checks (E001), vehicle &amp; distance validation (E002-E013), NIC-shaped JSON,
            and sandbox generation.
          </p>
        </div>
        <SandboxBadge label="SANDBOX NIC" />
      </div>

      {feedback && (
        <div className="rounded-lg border border-[#1B7A68]/30 bg-[#1B7A68]/10 px-4 py-2 text-xs text-[#1B7A68]">
          {feedback}
        </div>
      )}

      <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-200 text-sm">
            <thead className="bg-gray-50 text-left text-xs font-semibold text-[#5B6470]">
              <tr>
                <th className="px-4 py-2.5">Invoice</th>
                <th className="px-4 py-2.5">Customer</th>
                <th className="px-4 py-2.5 text-right">Value</th>
                <th className="px-4 py-2.5">Vehicle / Route</th>
                <th className="px-4 py-2.5">SANDBOX EWB</th>
                <th className="px-4 py-2.5">Status</th>
                <th className="px-4 py-2.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {isLoading && (
                <tr>
                  <td colSpan={7} className="px-4 py-6 text-center text-xs text-[#5B6470]">
                    Loading E-Way drafts...
                  </td>
                </tr>
              )}
              {!isLoading && drafts.length === 0 && (
                <tr>
                  <td colSpan={7} className="px-4 py-6 text-center text-xs text-[#5B6470]">
                    No E-Way bill drafts yet. Dispatch an eligible sales invoice from Simulator.
                  </td>
                </tr>
              )}
              {drafts.map((d) => (
                <tr key={d.id} className="hover:bg-gray-50">
                  <td className="px-4 py-2.5">
                    <div className="font-mono text-xs font-semibold text-gray-900">
                      {d.invoice_no ?? d.invoice_id.slice(0, 8)}
                    </div>
                    {d.invoice_date && (
                      <div className="text-xs text-[#5B6470]">
                        {formatDateDisplay(d.invoice_date)}
                      </div>
                    )}
                  </td>
                  <td className="px-4 py-2.5 text-xs text-gray-800">{d.customer_name ?? "—"}</td>
                  <td className="px-4 py-2.5 text-right">
                    <MoneyCell paise={d.consignment_value_paise} />
                    <div className="text-[11px] text-[#5B6470]">{d.supply_scope}</div>
                  </td>
                  <td className="px-4 py-2.5 text-xs">
                    <div className="font-mono text-gray-900">{d.vehicle_no ?? "Pending"}</div>
                    <div className="text-[#5B6470]">
                      {d.from_pincode ?? "?"} → {d.to_pincode ?? "?"}{" "}
                      {d.computed_distance_km != null &&
                        `(${d.computed_distance_km} km · ${d.distance_source})`}
                    </div>
                  </td>
                  <td className="px-4 py-2.5">
                    {d.ewb_no ? (
                      <div className="space-y-0.5">
                        <div className="flex items-center gap-1.5">
                          <span className="font-mono text-xs font-bold text-[#2E4A7D]">
                            {d.ewb_no}
                          </span>
                          <SandboxBadge />
                        </div>
                        {d.valid_upto && (
                          <div className="text-[11px] text-[#5B6470]">
                            Valid till {formatDateTimeIst(d.valid_upto)}
                          </div>
                        )}
                      </div>
                    ) : (
                      <span className="text-xs text-[#5B6470]">Not generated</span>
                    )}
                  </td>
                  <td className="px-4 py-2.5">
                    <StatusBadge status={d.status} />
                  </td>
                  <td className="px-4 py-2.5 text-right space-x-2">
                    <button
                      type="button"
                      onClick={() => {
                        setSelected(d);
                        setVehicleEdit(d.vehicle_no ?? "");
                      }}
                      className="inline-flex items-center gap-1 rounded border border-gray-300 px-2.5 py-1 text-xs font-medium hover:bg-gray-100"
                    >
                      <Eye className="w-3.5 h-3.5" />
                      Inspect
                    </button>
                    {d.status === "SUBMITTED" && (
                      <button
                        type="button"
                        disabled={deliveredMutation.isPending}
                        onClick={() => deliveredMutation.mutate(d.id)}
                        className="inline-flex items-center gap-1 rounded bg-[#1B7A68] px-2.5 py-1 text-xs font-semibold text-white hover:bg-[#156052]"
                      >
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        Mark Delivered
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {selected && (
        <div className="bg-white rounded-xl border border-gray-200 p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="font-heading text-sm font-bold text-[#6E1A26]">
                Draft Details · {selected.invoice_no}
              </h3>
              <p className="text-xs text-[#5B6470]">
                Threshold Citation: {selected.validation?.citation ?? "CGST-RULES-R138"}
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              {selected.payload && (
                <button
                  type="button"
                  onClick={() => handleDownloadJson(selected)}
                  className="inline-flex items-center gap-1 rounded-md border border-gray-300 px-3 py-1.5 text-xs font-semibold hover:bg-gray-50"
                >
                  <Download className="w-3.5 h-3.5" />
                  Download NIC JSON
                </button>
              )}
              {selected.status === "READY" && (
                <button
                  type="button"
                  disabled={reqApprovalMutation.isPending}
                  onClick={() => reqApprovalMutation.mutate(selected.id)}
                  className="inline-flex items-center gap-1 rounded-md bg-[#6E1A26] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#57141E]"
                >
                  <Send className="w-3.5 h-3.5" />
                  Request Owner Approval
                </button>
              )}
            </div>
          </div>

          {(selected.status === "NEEDS_INFO" || selected.status === "READY") && (
            <div className="flex flex-wrap items-end gap-2 bg-gray-50 p-3 rounded-lg border border-gray-200">
              <div>
                <label className="block text-xs font-medium text-gray-700" htmlFor="veh-input">
                  Vehicle Number
                </label>
                <input
                  id="veh-input"
                  value={vehicleEdit}
                  onChange={(e) => setVehicleEdit(e.target.value)}
                  placeholder="KA25AB1234"
                  className="mt-1 rounded-md border border-gray-300 px-3 py-1.5 text-xs font-mono uppercase"
                />
              </div>
              <button
                type="button"
                disabled={patchMutation.isPending}
                onClick={() =>
                  patchMutation.mutate({ eid: selected.id, vehicle_no: vehicleEdit })
                }
                className="rounded-md bg-[#2E4A7D] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#233961]"
              >
                Re-validate Draft
              </button>
            </div>
          )}

          {(selected.validation?.errors?.length ?? 0) > 0 && (
            <div className="rounded-md border border-[#C2410C]/40 bg-[#C2410C]/5 p-3 space-y-1 text-xs text-[#C2410C]">
              {selected.validation?.errors?.map((e, idx) => (
                <div key={idx}>
                  <strong>{e.code}</strong> ({e.field}): {e.message}
                </div>
              ))}
            </div>
          )}

          {selected.payload && (
            <div>
              <div className="text-xs font-semibold text-gray-700 mb-1">
                NIC-Shaped JSON Preview (Read-Only)
              </div>
              <pre className="rounded-lg bg-gray-900 text-gray-100 p-4 text-xs overflow-x-auto max-h-80">
                {JSON.stringify(selected.payload, null, 2)}
              </pre>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
