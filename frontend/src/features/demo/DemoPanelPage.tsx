import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Clock, Cpu, Database, FastForward, RotateCcw, Upload } from "lucide-react";
import { apiFetch, ApiProblemError } from "../../api/client";
import { StatusBadge } from "../../components/Badges";
import { formatDateTimeIst } from "../../lib/format";

interface PendingUpload {
  recipient_gstin: string;
  supplier_gstin: string;
  supplier_name: string;
  invoice_no: string;
  period: string;
}

interface DeadJobItem {
  id: string;
  kind: string;
  last_error: string | null;
  attempts: number;
  updated_at: string;
}

interface DemoStateResponse {
  clock_ist: string;
  llm_mode: string;
  speech_provider: string;
  channels_enabled: string;
  job_counts: Record<string, number>;
  dead_jobs: DeadJobItem[];
  pending_supplier_uploads: PendingUpload[];
}

const PRESETS = [
  { label: "Day 1 (Nov 1)", target_iso: "2026-11-01T09:00:00+05:30" },
  { label: "Mid-month (Nov 19)", target_iso: "2026-11-19T12:00:00+05:30" },
  { label: "Dec 8 (Nudges)", target_iso: "2026-12-08T10:00:00+05:30" },
  { label: "Dec 10 (Upload P2)", target_iso: "2026-12-10T11:30:00+05:30" },
  { label: "Dec 14 (GSTR-2B)", target_iso: "2026-12-14T10:30:00+05:30" },
  { label: "Dec 18 (Filing Window)", target_iso: "2026-12-18T11:00:00+05:30" },
  { label: "Month End (Dec 20)", target_iso: "2026-12-20T18:00:00+05:30" },
];

export function DemoPanelPage() {
  const queryClient = useQueryClient();
  const [notice, setNotice] = useState<string>("");

  const { data: state } = useQuery({
    queryKey: ["demo-state"],
    queryFn: () => apiFetch<DemoStateResponse>("/api/v1/demo/state"),
  });

  const invalidateAll = () => {
    void queryClient.invalidateQueries({ queryKey: ["demo-state"] });
    void queryClient.invalidateQueries({ queryKey: ["businesses"] });
    void queryClient.invalidateQueries({ queryKey: ["overview"] });
    void queryClient.invalidateQueries({ queryKey: ["recon-runs"] });
    void queryClient.invalidateQueries({ queryKey: ["approvals"] });
    void queryClient.invalidateQueries({ queryKey: ["sim-threads"] });
  };

  const clockMutation = useMutation({
    mutationFn: (payload: { target_iso?: string; delta_hours?: number; delta_days?: number }) =>
      apiFetch<{ clock_ist: string; applied_events: string[] }>("/api/v1/demo/clock", {
        method: "POST",
        body: JSON.stringify(payload),
      }),
    onSuccess: (res) => {
      setNotice(
        `Clock moved to ${formatDateTimeIst(res.clock_ist)}. Applied events: ${
          res.applied_events.length ? res.applied_events.join(", ") : "none"
        }`,
      );
      invalidateAll();
    },
    onError: (err) => setNotice(err instanceof ApiProblemError ? err.message : "Clock move failed"),
  });

  const resetMutation = useMutation({
    mutationFn: (stage: "start" | "mid_month" | "month_end") =>
      apiFetch<Record<string, unknown>>("/api/v1/demo/reset", {
        method: "POST",
        body: JSON.stringify({ stage }),
      }),
    onSuccess: (_res, stage) => {
      setNotice(`Demo data reset to stage: ${stage}.`);
      invalidateAll();
    },
  });

  const uploadMutation = useMutation({
    mutationFn: (u: PendingUpload) =>
      apiFetch<Record<string, unknown>>("/api/v1/demo/sandbox/supplier-upload", {
        method: "POST",
        body: JSON.stringify({ ...u, run_recon: true }),
      }),
    onSuccess: (_res, u) => {
      setNotice(`Simulated supplier upload for ${u.invoice_no} and re-ran reconciliation.`);
      invalidateAll();
    },
  });

  const gen2bMutation = useMutation({
    mutationFn: () =>
      apiFetch<{ generated: boolean }>("/api/v1/demo/sandbox/generate-2b", {
        method: "POST",
        body: JSON.stringify({ gstin: "29ZZKPK4821M1Z5", period: "2026-11" }),
      }),
    onSuccess: () => {
      setNotice("Generated sandbox GSTR-2B for 2026-11 and re-ran GSTR2B recon.");
      invalidateAll();
    },
  });

  const llmModeMutation = useMutation({
    mutationFn: (mode: string) =>
      apiFetch<{ llm_mode: string }>("/api/v1/demo/llm-mode", {
        method: "POST",
        body: JSON.stringify({ mode }),
      }),
    onSuccess: (res) => {
      setNotice(`LLM_MODE switched to ${res.llm_mode}.`);
      invalidateAll();
    },
    onError: (err) => setNotice(err instanceof ApiProblemError ? err.message : "Mode update failed"),
  });

  return (
    <div className="space-y-6">
      <div className="bg-white rounded-xl border border-gray-200 p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="font-heading text-xl font-bold text-[#6E1A26]">Demo Control Panel</h1>
          <p className="text-xs text-[#5B6470] mt-1">
            Admin-only time travel, autopilot timeline events, sandbox triggers, and job queue
            diagnostics.
          </p>
        </div>
        <div className="rounded-lg bg-[#2E4A7D]/10 px-4 py-2 text-right">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-[#2E4A7D]">
            Demo Clock (IST)
          </div>
          <div className="text-sm font-bold text-gray-900 tabular-nums">
            {state ? formatDateTimeIst(state.clock_ist) : "Loading..."}
          </div>
        </div>
      </div>

      {notice && (
        <div className="rounded-lg border border-[#1B7A68]/30 bg-[#1B7A68]/10 px-4 py-2.5 text-xs text-[#1B7A68]">
          {notice}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white rounded-xl border border-gray-200 p-5 space-y-4">
          <h2 className="font-heading text-sm font-bold text-[#6E1A26] flex items-center gap-2">
            <Clock className="w-4 h-4" />
            Time Travel &amp; Autopilot Presets
          </h2>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={clockMutation.isPending}
              onClick={() => clockMutation.mutate({ delta_hours: 1 })}
              className="inline-flex items-center gap-1 rounded-md border border-gray-300 px-3 py-1.5 text-xs font-semibold hover:bg-gray-50"
            >
              <FastForward className="w-3.5 h-3.5" />
              +1h
            </button>
            <button
              type="button"
              disabled={clockMutation.isPending}
              onClick={() => clockMutation.mutate({ delta_days: 1 })}
              className="inline-flex items-center gap-1 rounded-md border border-gray-300 px-3 py-1.5 text-xs font-semibold hover:bg-gray-50"
            >
              <FastForward className="w-3.5 h-3.5" />
              +1d
            </button>
          </div>
          <div className="flex flex-wrap gap-2">
            {PRESETS.map((p) => (
              <button
                key={p.label}
                type="button"
                disabled={clockMutation.isPending}
                onClick={() => clockMutation.mutate({ target_iso: p.target_iso })}
                className="rounded-md bg-gray-100 px-2.5 py-1.5 text-xs font-medium text-gray-800 hover:bg-[#6E1A26] hover:text-white transition-colors"
              >
                {p.label}
              </button>
            ))}
          </div>

          <hr className="border-gray-200" />
          <h3 className="text-xs font-semibold text-[#5B6470] uppercase tracking-wide flex items-center gap-1.5">
            <RotateCcw className="w-3.5 h-3.5" />
            Reset Seed Stage
          </h3>
          <div className="flex flex-wrap gap-2">
            {(["start", "mid_month", "month_end"] as const).map((stage) => (
              <button
                key={stage}
                type="button"
                disabled={resetMutation.isPending}
                onClick={() => resetMutation.mutate(stage)}
                className="rounded-md border border-[#C2410C]/40 bg-[#C2410C]/5 px-3 py-1.5 text-xs font-semibold text-[#C2410C] hover:bg-[#C2410C]/15"
              >
                Reset to {stage}
              </button>
            ))}
          </div>
        </div>

        <div className="bg-white rounded-xl border border-gray-200 p-5 space-y-4">
          <h2 className="font-heading text-sm font-bold text-[#6E1A26] flex items-center gap-2">
            <Upload className="w-4 h-4" />
            Sandbox Triggers &amp; LLM Mode
          </h2>

          <div className="space-y-2">
            <div className="text-xs font-semibold text-gray-700">Simulate Supplier Upload</div>
            {(state?.pending_supplier_uploads ?? []).map((u) => (
              <div
                key={u.invoice_no}
                className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-gray-200 bg-gray-50 p-3 text-xs"
              >
                <div>
                  <div className="font-semibold text-gray-900">{u.supplier_name}</div>
                  <div className="font-mono text-[#5B6470]">
                    {u.invoice_no} · {u.supplier_gstin}
                  </div>
                </div>
                <button
                  type="button"
                  disabled={uploadMutation.isPending}
                  onClick={() => uploadMutation.mutate(u)}
                  className="rounded-md bg-[#1B7A68] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#156052]"
                >
                  Upload &amp; Recon
                </button>
              </div>
            ))}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-gray-200 p-3">
            <div className="text-xs">
              <div className="font-semibold text-gray-900">Generate Sandbox GSTR-2B</div>
              <div className="text-[#5B6470]">29ZZKPK4821M1Z5 · 2026-11</div>
            </div>
            <button
              type="button"
              disabled={gen2bMutation.isPending}
              onClick={() => gen2bMutation.mutate()}
              className="rounded-md bg-[#2E4A7D] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#233961]"
            >
              Generate 2B
            </button>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-gray-200 p-3">
            <div className="flex items-center gap-2 text-xs">
              <Cpu className="w-4 h-4 text-[#6E1A26]" />
              <span className="font-semibold text-gray-900">LLM Mode:</span>
              <StatusBadge status={state?.llm_mode ?? "mock"} />
            </div>
            <select
              aria-label="LLM Mode"
              value={state?.llm_mode ?? "mock"}
              onChange={(e) => llmModeMutation.mutate(e.target.value)}
              className="rounded-md border border-gray-300 px-2.5 py-1 text-xs"
            >
              <option value="mock">mock</option>
              <option value="replay">replay</option>
              <option value="record">record</option>
              <option value="replay_then_live">replay_then_live</option>
              <option value="live">live</option>
            </select>
          </div>
        </div>
      </div>

      <div className="bg-white rounded-xl border border-gray-200 p-5 space-y-3">
        <h2 className="font-heading text-sm font-bold text-[#6E1A26] flex items-center gap-2">
          <Database className="w-4 h-4" />
          Job Queue Status &amp; DEAD Jobs
        </h2>
        <div className="flex flex-wrap gap-3">
          {Object.entries(state?.job_counts ?? {}).map(([k, v]) => (
            <div
              key={k}
              className="rounded-md border border-gray-200 bg-gray-50 px-3 py-2 text-xs"
            >
              <span className="font-semibold text-gray-700">{k}:</span>{" "}
              <span className="font-bold tabular-nums">{v}</span>
            </div>
          ))}
        </div>
        {(state?.dead_jobs ?? []).length > 0 && (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-gray-200 text-xs mt-2">
              <thead className="bg-gray-50 text-left text-[#5B6470]">
                <tr>
                  <th className="px-3 py-2">Job ID</th>
                  <th className="px-3 py-2">Kind</th>
                  <th className="px-3 py-2">Attempts</th>
                  <th className="px-3 py-2">Error</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {state?.dead_jobs.map((dj) => (
                  <tr key={dj.id}>
                    <td className="px-3 py-2 font-mono">{dj.id.slice(0, 8)}</td>
                    <td className="px-3 py-2">{dj.kind}</td>
                    <td className="px-3 py-2">{dj.attempts}</td>
                    <td className="px-3 py-2 text-[#C2410C]">{dj.last_error}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
