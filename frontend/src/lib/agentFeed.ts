import { formatDateTimeIst, formatInr } from "./format";

/** Visual tone of an agent-feed entry: what the accountant should feel at a glance. */
export type FeedTone = "risk" | "ok" | "agent" | "sandbox" | "neutral";

export interface DescribedEvent {
  title: string;
  detail?: string;
  facts: string[];
  tone: FeedTone;
}

type Data = Record<string, unknown>;

const str = (d: Data, k: string): string => {
  const v = d[k];
  return typeof v === "string" || typeof v === "number" ? String(v) : "";
};
const num = (d: Data, k: string): number | null => (typeof d[k] === "number" ? (d[k] as number) : null);
const money = (d: Data, k: string, label: string): string[] => {
  const v = num(d, k);
  return v === null ? [] : [`${label} ${formatInr(v)}`];
};

const REASONS: Record<string, string> = {
  BLURRY: "blurry",
  LOW_LIGHT: "too dark",
  TOO_SMALL: "too small",
  CUT_OFF: "cut off",
  GLARE: "glare",
};

const KIND: Record<string, string> = {
  SUPPLIER_NUDGE: "supplier reminder",
  EWAY_GENERATE: "e-way bill",
  TRANSPORTER_NOTICE: "transporter message",
  RETURN_FILE: "return filing",
};

const humanise = (action: string): string => {
  const s = action.toLowerCase().replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
};

/** Turn an audit-log row into one plain-language line for the "What MunimAI did" feed. */
export function describeAgentEvent(action: string, data: Data): DescribedEvent {
  const d = data ?? {};
  const kind = KIND[str(d, "kind")] ?? str(d, "kind").toLowerCase().replace(/_/g, " ");
  switch (action) {
    case "DOCUMENT_UPLOADED":
    case "SIMULATOR_INBOUND":
      return { title: "Received a message from the owner", facts: [], tone: "neutral" };
    case "QUALITY_GATE_FAILED": {
      const reasons = (Array.isArray(d.reasons) ? d.reasons : []).map((r) => REASONS[String(r)] ?? String(r).toLowerCase());
      const why = reasons.includes("blurry") ? "too blurry" : reasons.join(", ") || "unreadable";
      return {
        title: `Photo ${why} to read, asked owner for a retake`,
        detail: "No AI call made: the quality gate runs first, on the phone-sized image.",
        facts: [],
        tone: "risk",
      };
    }
    case "QUALITY_GATE_PASSED":
      return { title: "Photo is sharp enough to read", facts: [], tone: "ok" };
    case "INVOICE_FIELDS_EXTRACTED": {
      const live = str(d, "provider") && str(d, "provider") !== "mock";
      return {
        title: `Read bill ${str(d, "invoice_no") || ""}`.trim(),
        detail: live ? `Read live by ${str(d, "model")}; every number re-checked by code.` : "Fields extracted, then every number re-checked by code.",
        facts: num(d, "lines_count") !== null ? [`${num(d, "lines_count")} line item(s)`] : [],
        tone: "agent",
      };
    }
    case "INVOICE_CAPTURED": {
      const findings = Array.isArray(d.findings) ? d.findings.length : 0;
      const verified = str(d, "status") === "VERIFIED";
      return {
        title: `${str(d, "direction") === "SALE" ? "Sales" : "Purchase"} bill ${str(d, "invoice_no")} saved`,
        detail: findings > 0 ? `${findings} issue(s) flagged for the accountant with citations.` : verified ? "All checks passed." : undefined,
        facts: money(d, "total_paise", "Total"),
        tone: findings > 0 ? "risk" : "ok",
      };
    }
    case "INVOICE_VERIFIED":
      return { title: "Accountant verified a bill", facts: [], tone: "ok" };
    case "EXTRACTION_FAILED":
      return { title: "Could not read the bill; owner asked to resend", facts: [], tone: "risk" };
    case "DOCUMENT_NOT_AN_INVOICE":
      return { title: "Not a tax invoice (challan, estimate or cash memo), kept aside", facts: [], tone: "neutral" };
    case "DOCUMENT_SUPERSEDED_BY_RETAKE":
      return { title: "Blurry photo replaced by the owner's retake", facts: [], tone: "neutral" };
    case "RECON_COMPLETED": {
      const basis = str(d, "basis") === "GSTR2B" ? "GSTR-2B" : "IMS";
      const atRisk = num(d, "total_at_risk_paise") ?? 0;
      return {
        title: `Matched purchases with supplier filings (${basis}) for ${str(d, "period")}`,
        facts: [...money(d, "total_at_risk_paise", "At risk"), ...money(d, "total_claimable_paise", "Claimable")],
        tone: atRisk > 0 ? "risk" : "ok",
      };
    }
    case "NUDGE_DRAFTED":
      return {
        title: `Drafted a reminder to ${str(d, "supplier") || "a supplier"}`,
        detail: "Waiting for the owner's approval. Nothing is sent before that.",
        facts: [],
        tone: "agent",
      };
    case "NUDGE_RESOLVED":
      return { title: "Supplier uploaded the missing bill: credit is safe", facts: money(d, "saved_paise", "Saved"), tone: "ok" };
    case "APPROVAL_CREATED":
      return { title: `Asked for approval: ${kind}`, facts: [], tone: "agent" };
    case "APPROVAL_APPROVED":
      return { title: `Approved by a person: ${kind}`, detail: str(d, "via") ? `Via ${str(d, "via").toLowerCase()}` : undefined, facts: [], tone: "ok" };
    case "APPROVAL_REJECTED":
      return { title: `Rejected by a person: ${kind}`, facts: [], tone: "neutral" };
    case "APPROVAL_EXPIRED":
      return { title: `Approval expired unused: ${kind}`, facts: [], tone: "neutral" };
    case "APPROVAL_HASH_MISMATCH":
      return { title: "Blocked: the draft changed after approval", facts: [], tone: "risk" };
    case "APPROVAL_EXECUTED":
      return {
        title: `Carried out after approval: ${kind}`,
        facts: [str(d, "arn") && `ARN ${str(d, "arn")}`, str(d, "ewb_no") && `EWB ${str(d, "ewb_no")}`].filter(Boolean),
        tone: "sandbox",
      };
    case "EWAY_NOT_REQUIRED":
      return { title: "No e-way bill needed for this sale (below threshold)", facts: [], tone: "ok" };
    case "EWAY_DRAFT_READY":
      return {
        title: `E-way bill draft ready for ${str(d, "invoice_no")}`,
        facts: [
          str(d, "vehicle_no") && `Vehicle ${str(d, "vehicle_no")}`,
          num(d, "distance_km") !== null ? `${num(d, "distance_km")} km` : "",
          num(d, "validity_days") !== null ? `Valid ${num(d, "validity_days")} day(s)` : "",
        ].filter(Boolean),
        tone: "agent",
      };
    case "EWAY_GENERATED_SANDBOX":
      return {
        title: `E-way bill ${str(d, "ewb_no")} issued in the sandbox`,
        facts: str(d, "valid_upto") ? [`Valid till ${formatDateTimeIst(str(d, "valid_upto"))}`] : [],
        tone: "sandbox",
      };
    case "EWAY_DELIVERED":
      return { title: `Goods delivered on e-way bill ${str(d, "ewb_no")}`, facts: [], tone: "ok" };
    case "RETURNS_BUILT":
      return { title: `Prepared GSTR-1 and GSTR-3B drafts for ${str(d, "period")}`, detail: "Drafts only. The accountant reviews and files.", facts: [], tone: "agent" };
    case "RETURN_APPROVED":
      return { title: `Accountant approved ${str(d, "return_type")} for ${str(d, "period")}`, facts: [], tone: "ok" };
    case "RETURN_FILED_SANDBOX":
      return { title: `${str(d, "return_type")} filed in the sandbox`, facts: str(d, "arn") ? [`ARN ${str(d, "arn")}`] : [], tone: "sandbox" };
    case "RULE_ESCALATED_TO_ACCOUNTANT":
      return { title: "No official source found, question sent to the accountant", detail: "MunimAI stays silent rather than guess.", facts: [], tone: "risk" };
    case "CREDENTIAL_REDACTED":
      return { title: "Password or OTP detected and erased; owner warned", detail: "MunimAI never stores portal credentials.", facts: [], tone: "risk" };
    case "DEMO_TIMELINE_APPLIED":
      return { title: "Demo clock moved forward", facts: [], tone: "neutral" };
    case "BUSINESS_SEEDED":
      return { title: "Demo business loaded", facts: [], tone: "neutral" };
    default:
      return { title: humanise(action), facts: [], tone: "neutral" };
  }
}
