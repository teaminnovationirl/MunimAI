import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { NavLink, useParams } from "react-router-dom";
import {
  Check,
  FileText,
  Plus,
  RotateCw,
  Upload,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { apiFetch } from "../../api/client";
import { CitationPopover, MoneyCell, StatusBadge } from "../../components/Badges";
import { formatDateDisplay, formatDateTimeIst, isValidGstin } from "../../lib/format";
import { AuditTab } from "../audit/AuditTab";
import { EwayTab } from "../eway/EwayTab";
import { ReconTab } from "../recon/ReconTab";
import { ReturnsTab } from "../returns/ReturnsTab";
import { RulesTab } from "../rules/RulesTab";

interface BusinessDetail {
  id: string;
  legal_name: string;
  trade_name: string;
  gstin: string;
  state_code: string;
  city: string | null;
  filing_frequency: string;
}

interface OverviewData {
  business_id: string;
  period: string;
  clock_ist: string;
  kpis: {
    purchase_count: number;
    purchase_total_paise: number;
    sales_count: number;
    sales_total_paise: number;
    open_findings: number;
    active_eways: number;
    itc_at_risk_paise: number;
    itc_claimable_paise: number;
  };
  due_dates: {
    gstr1: string;
    gstr2b: string;
    gstr3b: string;
  };
  recent_events: Array<{
    id: number;
    at: string;
    actor_type: string;
    action: string;
    entity_type: string;
    entity_id: string;
    data: Record<string, unknown>;
  }>;
}

interface FindingItem {
  id: string;
  code: string;
  severity: string;
  params: Record<string, unknown>;
  status: string;
  rule_verified: boolean;
  doc_key: string | null;
  doc_number: string | null;
}

interface InvoiceLineItem {
  id: string;
  line_no: number;
  description: string;
  hsn_sac: string | null;
  qty: string | null;
  uqc: string | null;
  taxable_paise: number;
  rate_bp: number;
  cgst_paise: number;
  sgst_paise: number;
  igst_paise: number;
}

interface InvoiceItem {
  id: string;
  document_id: string | null;
  direction: string;
  doc_type: string;
  counterparty_name: string | null;
  supplier_gstin: string | null;
  buyer_gstin: string | null;
  invoice_no: string;
  invoice_date: string;
  period: string;
  place_of_supply: string | null;
  supply_type: string | null;
  taxable_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  igst_paise: number;
  total_paise: number;
  status: string;
  open_findings_count: number;
  findings: FindingItem[];
  lines?: InvoiceLineItem[];
}

const TABS = [
  { id: "overview", label: "Overview" },
  { id: "bills", label: "Bills" },
  { id: "recon", label: "Reconciliation" },
  { id: "eway", label: "E-Way Bills" },
  { id: "returns", label: "Returns" },
  { id: "rules", label: "Rules Q&A" },
  { id: "audit", label: "Audit Chain" },
] as const;

export function ClientWorkspacePage() {
  const { businessId = "", tab = "overview" } = useParams();
  const queryClient = useQueryClient();

  const { data: biz } = useQuery({
    queryKey: ["business", businessId],
    queryFn: () => apiFetch<BusinessDetail>(`/api/v1/businesses/${businessId}`),
    enabled: Boolean(businessId),
  });

  const { data: overview } = useQuery({
    queryKey: ["overview", businessId],
    queryFn: () => apiFetch<OverviewData>(`/api/v1/businesses/${businessId}/overview`),
    enabled: Boolean(businessId),
  });

  return (
    <div className="space-y-5">
      <div className="bg-white rounded-xl border border-gray-200 p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="font-heading text-xl font-bold text-[#6E1A26]">
            {biz?.legal_name ?? "Client Workspace"}
          </h1>
          <div className="text-xs text-[#5B6470] mt-1 flex flex-wrap gap-3">
            <span>
              GSTIN: <strong className="font-mono text-gray-800">{biz?.gstin ?? "..."}</strong>
            </span>
            <span>Period: {overview?.period ?? "2026-11"}</span>
            {overview && <span>Demo Clock (IST): {formatDateTimeIst(overview.clock_ist)}</span>}
          </div>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {TABS.map((t) => (
            <NavLink
              key={t.id}
              to={`/app/clients/${businessId}/${t.id}`}
              className={({ isActive }) =>
                `rounded-md px-3 py-1.5 text-xs font-semibold transition-colors ${
                  isActive
                    ? "bg-[#6E1A26] text-white"
                    : "bg-gray-100 text-gray-700 hover:bg-gray-200"
                }`
              }
            >
              {t.label}
            </NavLink>
          ))}
        </div>
      </div>

      {tab === "overview" && overview && <OverviewTab overview={overview} />}
      {tab === "bills" && (
        <BillsTab
          businessId={businessId}
          defaultPeriod={overview?.period ?? "2026-11"}
          onChanged={() => {
            void queryClient.invalidateQueries({ queryKey: ["invoices", businessId] });
            void queryClient.invalidateQueries({ queryKey: ["overview", businessId] });
          }}
        />
      )}
      {tab === "recon" && (
        <ReconTab businessId={businessId} period={overview?.period ?? "2026-11"} />
      )}
      {tab === "eway" && <EwayTab businessId={businessId} />}
      {tab === "returns" && (
        <ReturnsTab businessId={businessId} period={overview?.period ?? "2026-11"} />
      )}
      {tab === "rules" && <RulesTab businessId={businessId} />}
      {tab === "audit" && <AuditTab businessId={businessId} />}
      {!["overview", "bills", "recon", "eway", "returns", "rules", "audit"].includes(tab) && (
        <div className="rounded-xl border border-gray-200 bg-white p-8 text-center text-sm text-[#5B6470]">
          {TABS.find((t) => t.id === tab)?.label ?? tab} module coming online in the next phase.
        </div>
      )}
    </div>
  );
}

function OverviewTab({ overview }: { overview: OverviewData }) {
  const k = overview.kpis;
  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="rounded-xl border border-gray-200 bg-white p-4">
          <div className="text-xs text-[#5B6470]">Purchases ({k.purchase_count} bills)</div>
          <div className="mt-1 text-xl font-bold text-gray-900">
            <MoneyCell paise={k.purchase_total_paise} />
          </div>
        </div>
        <div className="rounded-xl border border-gray-200 bg-white p-4">
          <div className="text-xs text-[#5B6470]">Sales ({k.sales_count} bills)</div>
          <div className="mt-1 text-xl font-bold text-gray-900">
            <MoneyCell paise={k.sales_total_paise} />
          </div>
        </div>
        <div className="rounded-xl border border-gray-200 bg-white p-4">
          <div className="text-xs text-[#5B6470]">ITC at Risk</div>
          <div className="mt-1 text-xl font-bold text-[#C2410C]">
            <MoneyCell paise={k.itc_at_risk_paise} />
          </div>
        </div>
        <div className="rounded-xl border border-gray-200 bg-white p-4">
          <div className="text-xs text-[#5B6470]">Open Findings · Active EWBs</div>
          <div className="mt-1 text-xl font-bold text-gray-900 tabular-nums">
            {k.open_findings} · {k.active_eways}
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="rounded-xl border border-gray-200 bg-white p-5 space-y-2">
          <h2 className="font-heading text-sm font-bold text-[#6E1A26]">Compliance Due Dates</h2>
          <div className="text-sm flex justify-between">
            <span className="text-[#5B6470]">GSTR-1</span>
            <span className="font-medium">{formatDateDisplay(overview.due_dates.gstr1)}</span>
          </div>
          <div className="text-sm flex justify-between">
            <span className="text-[#5B6470]">GSTR-2B Gen</span>
            <span className="font-medium">{formatDateDisplay(overview.due_dates.gstr2b)}</span>
          </div>
          <div className="text-sm flex justify-between">
            <span className="text-[#5B6470]">GSTR-3B</span>
            <span className="font-medium">{formatDateDisplay(overview.due_dates.gstr3b)}</span>
          </div>
        </div>

        <div className="lg:col-span-2 rounded-xl border border-gray-200 bg-white p-5">
          <h2 className="font-heading text-sm font-bold text-[#6E1A26] mb-3">
            Recent Agent &amp; Audit Events
          </h2>
          {overview.recent_events.length === 0 ? (
            <p className="text-xs text-[#5B6470]">No events recorded yet.</p>
          ) : (
            <ul className="divide-y divide-gray-100 text-xs">
              {overview.recent_events.map((ev) => (
                <li key={ev.id} className="py-2 flex items-center justify-between gap-3">
                  <div>
                    <span className="font-semibold text-gray-900">{ev.action}</span>{" "}
                    <span className="text-[#5B6470]">
                      ({ev.entity_type} · {ev.actor_type})
                    </span>
                  </div>
                  <span className="text-[#5B6470] shrink-0">{formatDateTimeIst(ev.at)}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}

function BillsTab({
  businessId,
  defaultPeriod,
  onChanged,
}: {
  businessId: string;
  defaultPeriod: string;
  onChanged: () => void;
}) {
  const [dirFilter, setDirFilter] = useState<string>("");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [showB2c, setShowB2c] = useState(false);

  const { data, isLoading } = useQuery({
    queryKey: ["invoices", businessId, dirFilter, statusFilter],
    queryFn: () => {
      const qs = new URLSearchParams();
      if (dirFilter) qs.set("direction", dirFilter);
      if (statusFilter) qs.set("status", statusFilter);
      return apiFetch<{ items: InvoiceItem[] }>(
        `/api/v1/businesses/${businessId}/invoices?${qs.toString()}`,
      );
    },
  });

  const uploadMutation = useMutation({
    mutationFn: async (file: File) => {
      const form = new FormData();
      form.append("file", file);
      return apiFetch(`/api/v1/businesses/${businessId}/documents`, {
        method: "POST",
        body: form,
        isMutation: true,
      });
    },
    onSuccess: () => onChanged(),
  });

  const invoices = data?.items ?? [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 bg-white rounded-xl border border-gray-200 p-4">
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Filter direction"
            value={dirFilter}
            onChange={(e) => setDirFilter(e.target.value)}
            className="rounded-md border border-gray-300 px-2.5 py-1.5 text-xs"
          >
            <option value="">All Directions</option>
            <option value="PURCHASE">Purchases</option>
            <option value="SALE">Sales</option>
          </select>
          <select
            aria-label="Filter status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-md border border-gray-300 px-2.5 py-1.5 text-xs"
          >
            <option value="">All Statuses</option>
            <option value="NEEDS_REVIEW">NEEDS_REVIEW</option>
            <option value="VERIFIED">VERIFIED</option>
            <option value="REJECTED">REJECTED</option>
          </select>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setShowB2c((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-md border border-gray-300 px-3 py-1.5 text-xs font-semibold text-gray-800 hover:bg-gray-50"
          >
            <Plus className="w-3.5 h-3.5" />
            Add B2C Summary
          </button>
          <label className="inline-flex items-center gap-1.5 rounded-md bg-[#6E1A26] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#58131d] cursor-pointer">
            <Upload className="w-3.5 h-3.5" />
            Upload Bill
            <input
              type="file"
              accept="image/*,application/pdf"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) uploadMutation.mutate(f);
              }}
            />
          </label>
        </div>
      </div>

      {showB2c && (
        <B2cForm
          businessId={businessId}
          defaultPeriod={defaultPeriod}
          onSaved={() => {
            setShowB2c(false);
            onChanged();
          }}
        />
      )}

      {isLoading ? (
        <div className="p-8 text-center text-sm text-[#5B6470]">Loading bills...</div>
      ) : invoices.length === 0 ? (
        <div className="rounded-xl border border-gray-200 bg-white p-8 text-center text-sm text-[#5B6470]">
          No captured bills yet. Send a bill in the Chat Simulator or upload one above.
        </div>
      ) : (
        <div className="overflow-hidden rounded-xl border border-gray-200 bg-white">
          <table className="min-w-full divide-y divide-gray-200 text-sm">
            <thead className="bg-gray-50 text-left text-xs font-semibold uppercase tracking-wider text-[#5B6470]">
              <tr>
                <th className="px-4 py-3">Invoice</th>
                <th className="px-4 py-3">Party</th>
                <th className="px-4 py-3">Date</th>
                <th className="px-4 py-3">Dir</th>
                <th className="px-4 py-3 text-right">Taxable</th>
                <th className="px-4 py-3 text-right">Total</th>
                <th className="px-4 py-3">Findings</th>
                <th className="px-4 py-3">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {invoices.map((inv) => (
                <tr
                  key={inv.id}
                  onClick={() => setSelectedId(inv.id)}
                  className="hover:bg-gray-50 cursor-pointer"
                >
                  <td className="px-4 py-3 font-medium text-[#6E1A26]">{inv.invoice_no}</td>
                  <td className="px-4 py-3 text-gray-800">
                    <div>{inv.counterparty_name ?? "Counter Sales"}</div>
                    <div className="text-xs font-mono text-[#5B6470]">
                      {inv.direction === "PURCHASE" ? inv.supplier_gstin : inv.buyer_gstin}
                    </div>
                  </td>
                  <td className="px-4 py-3 text-xs text-gray-700">
                    {formatDateDisplay(inv.invoice_date)}
                  </td>
                  <td className="px-4 py-3 text-xs font-semibold">{inv.direction}</td>
                  <td className="px-4 py-3 text-right">
                    <MoneyCell paise={inv.taxable_paise} />
                  </td>
                  <td className="px-4 py-3 text-right">
                    <MoneyCell paise={inv.total_paise} />
                  </td>
                  <td className="px-4 py-3 text-xs">
                    {inv.open_findings_count > 0 ? (
                      <span className="rounded bg-[#C2410C]/10 px-2 py-0.5 font-semibold text-[#C2410C]">
                        {inv.open_findings_count} open
                      </span>
                    ) : (
                      <span className="text-[#5B6470]">—</span>
                    )}
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge status={inv.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {selectedId && (
        <BillReviewDrawer
          businessId={businessId}
          invoiceId={selectedId}
          onClose={() => setSelectedId(null)}
          onUpdated={onChanged}
        />
      )}
    </div>
  );
}

function B2cForm({
  businessId,
  defaultPeriod,
  onSaved,
}: {
  businessId: string;
  defaultPeriod: string;
  onSaved: () => void;
}) {
  const [period, setPeriod] = useState(defaultPeriod);
  const [desc, setDesc] = useState("OPC 53 grade cement (counter sales)");
  const [hsn, setHsn] = useState("2523");
  const [taxableRupees, setTaxableRupees] = useState("150000");
  const [ratePct, setRatePct] = useState("18");

  const mut = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/businesses/${businessId}/b2c-summaries`, {
        method: "POST",
        isMutation: true,
        body: JSON.stringify({
          period,
          pos: "29",
          lines: [
            {
              description: desc,
              hsn_sac: hsn,
              taxable_paise: Math.round(Number(taxableRupees) * 100),
              rate_bp: Math.round(Number(ratePct) * 100),
            },
          ],
        }),
      }),
    onSuccess: () => onSaved(),
  });

  return (
    <div className="rounded-xl border border-gray-200 bg-white p-4 space-y-3">
      <div className="font-heading text-sm font-bold text-[#6E1A26]">
        Record Monthly B2C Summary
      </div>
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3 text-xs">
        <input
          value={period}
          onChange={(e) => setPeriod(e.target.value)}
          placeholder="YYYY-MM"
          className="rounded border border-gray-300 px-2.5 py-1.5"
        />
        <input
          value={desc}
          onChange={(e) => setDesc(e.target.value)}
          placeholder="Description"
          className="rounded border border-gray-300 px-2.5 py-1.5 col-span-2"
        />
        <input
          value={hsn}
          onChange={(e) => setHsn(e.target.value)}
          placeholder="HSN"
          className="rounded border border-gray-300 px-2.5 py-1.5"
        />
        <input
          value={taxableRupees}
          onChange={(e) => setTaxableRupees(e.target.value)}
          placeholder="Taxable (Rs)"
          className="rounded border border-gray-300 px-2.5 py-1.5"
        />
      </div>
      <div className="flex items-center gap-3">
        <label className="text-xs text-[#5B6470]">
          Rate %:
          <input
            value={ratePct}
            onChange={(e) => setRatePct(e.target.value)}
            className="ml-2 w-16 rounded border border-gray-300 px-2 py-1 text-xs"
          />
        </label>
        <button
          type="button"
          onClick={() => mut.mutate()}
          disabled={mut.isPending}
          className="rounded-md bg-[#1B7A68] px-3 py-1.5 text-xs font-semibold text-white"
        >
          Save B2C Summary
        </button>
      </div>
    </div>
  );
}

function BillReviewDrawer({
  businessId,
  invoiceId,
  onClose,
  onUpdated,
}: {
  businessId: string;
  invoiceId: string;
  onClose: () => void;
  onUpdated: () => void;
}) {
  const [zoom, setZoom] = useState(1);
  const [rotate, setRotate] = useState(0);
  const [supplierGstin, setSupplierGstin] = useState<string | null>(null);
  const [invoiceNo, setInvoiceNo] = useState<string | null>(null);

  const { data: inv, refetch } = useQuery({
    queryKey: ["invoice", businessId, invoiceId],
    queryFn: () =>
      apiFetch<InvoiceItem>(`/api/v1/businesses/${businessId}/invoices/${invoiceId}`),
  });

  const saveMut = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/businesses/${businessId}/invoices/${invoiceId}`, {
        method: "PATCH",
        isMutation: true,
        body: JSON.stringify({
          supplier_gstin: supplierGstin ?? inv?.supplier_gstin,
          invoice_no: invoiceNo ?? inv?.invoice_no,
        }),
      }),
    onSuccess: () => {
      void refetch();
      onUpdated();
    },
  });

  const verifyMut = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/businesses/${businessId}/invoices/${invoiceId}/verify`, {
        method: "POST",
        isMutation: true,
      }),
    onSuccess: () => {
      void refetch();
      onUpdated();
    },
  });

  const rejectMut = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/businesses/${businessId}/invoices/${invoiceId}/reject`, {
        method: "POST",
        isMutation: true,
      }),
    onSuccess: () => {
      void refetch();
      onUpdated();
    },
  });

  const curGstin = supplierGstin ?? inv?.supplier_gstin ?? "";
  const gstinOk = !curGstin || isValidGstin(curGstin);

  return (
    <div className="fixed inset-0 z-40 bg-black/40 flex justify-end">
      <div className="w-full max-w-5xl bg-white h-full overflow-y-auto shadow-2xl flex flex-col">
        <div className="px-6 py-4 border-b border-gray-200 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <FileText className="w-5 h-5 text-[#6E1A26]" />
            <h2 className="font-heading text-lg font-bold text-gray-900">
              {inv?.invoice_no ?? "Bill Review"}
            </h2>
            {inv && <StatusBadge status={inv.status} />}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close review drawer"
            className="rounded-md p-1.5 hover:bg-gray-100"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {inv && (
          <div className="flex-1 grid grid-cols-1 lg:grid-cols-2 gap-6 p-6">
            <div className="border border-gray-200 rounded-xl bg-gray-100 p-3 flex flex-col">
              <div className="flex items-center justify-between mb-2">
                <span className="text-xs font-semibold text-[#5B6470]">Bill Document</span>
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    aria-label="Zoom out"
                    onClick={() => setZoom((z) => Math.max(0.5, z - 0.25))}
                    className="rounded bg-white p-1 border border-gray-300"
                  >
                    <ZoomOut className="w-3.5 h-3.5" />
                  </button>
                  <button
                    type="button"
                    aria-label="Zoom in"
                    onClick={() => setZoom((z) => Math.min(2.5, z + 0.25))}
                    className="rounded bg-white p-1 border border-gray-300"
                  >
                    <ZoomIn className="w-3.5 h-3.5" />
                  </button>
                  <button
                    type="button"
                    aria-label="Rotate"
                    onClick={() => setRotate((r) => (r + 90) % 360)}
                    className="rounded bg-white p-1 border border-gray-300"
                  >
                    <RotateCw className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
              <div className="flex-1 overflow-auto flex items-center justify-center min-h-[360px]">
                {inv.document_id ? (
                  <img
                    src={`/api/v1/businesses/${businessId}/documents/${inv.document_id}/media`}
                    alt={`Bill ${inv.invoice_no}`}
                    style={{
                      transform: `scale(${zoom}) rotate(${rotate}deg)`,
                      transformOrigin: "center",
                    }}
                    className="max-w-full transition-transform"
                  />
                ) : (
                  <span className="text-xs text-[#5B6470]">No media attachment (summary entry)</span>
                )}
              </div>
            </div>

            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-3 text-sm">
                <div>
                  <label className="block text-xs text-[#5B6470] mb-1">Invoice Number</label>
                  <input
                    value={invoiceNo ?? inv.invoice_no}
                    onChange={(e) => setInvoiceNo(e.target.value)}
                    className="w-full rounded border border-gray-300 px-2.5 py-1.5 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs text-[#5B6470] mb-1">
                    Supplier GSTIN {!gstinOk && <span className="text-[#C2410C]">(Invalid)</span>}
                  </label>
                  <input
                    value={curGstin}
                    onChange={(e) => setSupplierGstin(e.target.value)}
                    className={`w-full rounded border px-2.5 py-1.5 font-mono text-xs ${
                      gstinOk ? "border-gray-300" : "border-[#C2410C] bg-orange-50"
                    }`}
                  />
                </div>
              </div>

              <div className="rounded-lg border border-gray-200 p-3 bg-gray-50 grid grid-cols-2 gap-2 text-xs">
                <div>
                  Taxable: <MoneyCell paise={inv.taxable_paise} />
                </div>
                <div>
                  CGST: <MoneyCell paise={inv.cgst_paise} />
                </div>
                <div>
                  SGST: <MoneyCell paise={inv.sgst_paise} />
                </div>
                <div>
                  IGST: <MoneyCell paise={inv.igst_paise} />
                </div>
                <div className="col-span-2 font-bold text-sm pt-1 border-t border-gray-200 flex justify-between">
                  <span>Grand Total</span>
                  <MoneyCell paise={inv.total_paise} />
                </div>
              </div>

              <div>
                <h3 className="text-xs font-semibold uppercase text-[#5B6470] mb-2">Line Items</h3>
                <div className="border border-gray-200 rounded-lg overflow-hidden">
                  <table className="w-full text-xs">
                    <thead className="bg-gray-50 text-[#5B6470]">
                      <tr>
                        <th className="p-2 text-left">Item</th>
                        <th className="p-2 text-left">HSN</th>
                        <th className="p-2 text-right">Rate</th>
                        <th className="p-2 text-right">Taxable</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-100">
                      {(inv.lines ?? []).map((ln) => (
                        <tr key={ln.id}>
                          <td className="p-2">{ln.description}</td>
                          <td className="p-2 font-mono">{ln.hsn_sac ?? "—"}</td>
                          <td className="p-2 text-right tabular-nums">
                            {(ln.rate_bp / 100).toFixed(0)}%
                          </td>
                          <td className="p-2 text-right">
                            <MoneyCell paise={ln.taxable_paise} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              <div>
                <h3 className="text-xs font-semibold uppercase text-[#5B6470] mb-2">
                  Findings ({inv.findings.length})
                </h3>
                {inv.findings.length === 0 ? (
                  <p className="text-xs text-[#1B7A68]">No validation findings.</p>
                ) : (
                  <ul className="space-y-2">
                    {inv.findings.map((f) => (
                      <li
                        key={f.id}
                        className="rounded-lg border border-gray-200 p-2.5 text-xs space-y-1"
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-semibold text-gray-900">{f.code}</span>
                          <StatusBadge status={f.severity} />
                        </div>
                        <div className="text-[#5B6470]">{JSON.stringify(f.params)}</div>
                        <CitationPopover
                          docKey={f.doc_key}
                          docNumber={f.doc_number}
                          verified={f.rule_verified}
                        />
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="flex flex-wrap gap-2 pt-2 border-t border-gray-200">
                <button
                  type="button"
                  onClick={() => saveMut.mutate()}
                  className="rounded-md border border-gray-300 px-3 py-1.5 text-xs font-semibold hover:bg-gray-50"
                >
                  Save Edits
                </button>
                <button
                  type="button"
                  onClick={() => verifyMut.mutate()}
                  className="inline-flex items-center gap-1 rounded-md bg-[#1B7A68] px-3 py-1.5 text-xs font-semibold text-white"
                >
                  <Check className="w-3.5 h-3.5" />
                  Verify
                </button>
                <button
                  type="button"
                  onClick={() => rejectMut.mutate()}
                  className="rounded-md bg-[#C2410C] px-3 py-1.5 text-xs font-semibold text-white"
                >
                  Reject
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
