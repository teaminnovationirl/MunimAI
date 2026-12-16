import { useState } from "react";
import { AlertTriangle, BookOpen, CheckCircle2, Info, ShieldCheck } from "lucide-react";
import { formatInr } from "../lib/format";

export function StatusBadge({ status }: { status: string }) {
  const s = status.toUpperCase();
  let cls = "bg-gray-100 text-gray-800 border-gray-300";
  if (
    ["VERIFIED", "APPROVED", "EXECUTED", "MATCHED", "RESOLVED", "DELIVERED", "FILED_SANDBOX", "SENT"].includes(
      s,
    )
  ) {
    cls = "bg-[#1B7A68]/10 text-[#1B7A68] border-[#1B7A68]/30";
  } else if (
    ["NEEDS_REVIEW", "PENDING", "IN_REVIEW", "AWAITING_APPROVAL", "VALUE_MISMATCH", "NOT_YET_UPLOADED", "MISSING_IN_BOOKS", "READY", "SUBMITTED", "NEEDS_INFO"].includes(
      s,
    )
  ) {
    cls = "bg-[#E8971A]/20 text-gray-900 border-[#E8971A]";
  } else if (
    ["ERROR", "REJECTED", "FAILED", "DEAD", "TAX_HEAD_MISMATCH", "GSTIN_MISMATCH", "MISSING_IN_2B", "EXPIRED", "NEEDS_RETAKE"].includes(
      s,
    )
  ) {
    cls = "bg-[#C2410C]/10 text-[#C2410C] border-[#C2410C]/40";
  }

  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium ${cls}`}
    >
      {s === "VERIFIED" || s === "APPROVED" ? (
        <CheckCircle2 className="w-3 h-3" />
      ) : s === "ERROR" || s === "NEEDS_REVIEW" ? (
        <AlertTriangle className="w-3 h-3" />
      ) : (
        <Info className="w-3 h-3" />
      )}
      {status}
    </span>
  );
}

export function SandboxBadge({ label = "SANDBOX" }: { label?: string }) {
  return (
    <span className="inline-flex items-center gap-1 rounded border border-[#2E4A7D] bg-[#2E4A7D]/5 px-1.5 py-0.5 text-[11px] font-semibold tracking-wide text-[#2E4A7D]">
      <ShieldCheck className="w-3 h-3" />
      {label}
    </span>
  );
}

export function UnverifiedRuleBadge() {
  return (
    <span className="inline-flex items-center gap-1 rounded border border-dashed border-[#E8971A] bg-[#E8971A]/15 px-1.5 py-0.5 text-[11px] font-medium text-gray-900">
      Unverified rule
    </span>
  );
}

export function MoneyCell({ paise, className = "" }: { paise: number; className?: string }) {
  return <span className={`tabular-nums text-right font-medium ${className}`}>{formatInr(paise)}</span>;
}

export function CitationPopover({
  docKey,
  docNumber,
  verified,
}: {
  docKey: string | null | undefined;
  docNumber?: string | null;
  verified: boolean;
}) {
  const [open, setOpen] = useState(false);
  if (!docKey) return null;

  return (
    <span className="relative inline-flex items-center gap-1.5">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        className="inline-flex items-center gap-1 rounded bg-[#2E4A7D]/10 px-2 py-0.5 text-xs font-medium text-[#2E4A7D] hover:bg-[#2E4A7D]/20"
      >
        <BookOpen className="w-3 h-3" />
        {docNumber || docKey}
      </button>
      {!verified && <UnverifiedRuleBadge />}
      {open && (
        <div className="absolute left-0 top-full z-20 mt-1 w-64 rounded-md border border-gray-200 bg-white p-3 shadow-lg text-xs text-gray-700">
          <div className="font-semibold text-[#2E4A7D]">{docKey}</div>
          {docNumber && <div className="text-gray-600 mt-0.5">{docNumber}</div>}
          <div className="mt-1.5 text-[11px] text-[#5B6470]">
            {verified
              ? "Verified against official corpus."
              : "Unverified rule row — confirm with official notification."}
          </div>
        </div>
      )}
    </span>
  );
}
