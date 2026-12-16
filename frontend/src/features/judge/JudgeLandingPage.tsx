import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight, CheckCircle2, FileText, MessageSquare, ShieldAlert, Truck } from "lucide-react";
import { useAuth } from "../../app/AuthContext";
import { SandboxBadge } from "../../components/Badges";

const TOUR_STEPS = [
  {
    title: "1. Accountant Clients Overview",
    desc: "See all MSME clients sorted by urgency — ITC at risk, open rate findings, and pending approvals.",
    target: "/app",
    icon: CheckCircle2,
  },
  {
    title: "2. Bill Capture & HSN Rate Catch",
    desc: "Synthetic cement invoice P6 charges 28% instead of 18% effective 22 Sep 2025 — catching ₹3,400 excess tax automatically.",
    target: "/app/simulator",
    icon: FileText,
  },
  {
    title: "3. E-Way Bill Readiness (SANDBOX)",
    desc: "Sales bill S2 checks ₹50,000 INTRA:29 threshold, fixes vehicle KA25AB1234, computes 100 km SEED distance, and issues sandbox EWB 9...",
    target: "/app",
    icon: Truck,
  },
  {
    title: "4. Continuous IMS & GSTR-2B Reconciliation",
    desc: "Matches book purchases vs portal records, identifies P2 missing bill, drafts owner-approved supplier nudge saving ₹21,600 cash.",
    target: "/app",
    icon: ShieldAlert,
  },
  {
    title: "5. GSTR-1 / GSTR-3B Set-Off & Typed Filing",
    desc: "Rule 88A optimal utilization drops cash tax from ₹40,610 to ₹19,010. Typed confirmation files cleanly in sandbox with ARN.",
    target: "/app",
    icon: CheckCircle2,
  },
  {
    title: "6. Vernacular Simulator & Cited Rules Q&A",
    desc: "Send bills or ask GST rate questions by date in Kannada, Hindi, or English — zero ungrounded numbers.",
    target: "/app/simulator",
    icon: MessageSquare,
  },
];

export function JudgeLandingPage() {
  const { user, login } = useAuth();
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);

  const handleOpenTourTarget = async (target: string) => {
    if (user) {
      navigate(target);
      return;
    }
    setBusy(true);
    try {
      await login("ca@demo.munimai.local", "demo-ca-pass");
      navigate(target);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#F3F4F6] text-gray-900">
      <div className="bg-[#2E4A7D] text-white text-xs px-6 py-2 flex flex-wrap items-center justify-between gap-2">
        <span className="font-medium">
          DEMO INSTANCE · Synthetic MSME businesses &amp; simulated GSTN/NIC sandbox (no real portal submissions)
        </span>
        <SandboxBadge />
      </div>

      <main className="max-w-5xl mx-auto px-6 py-12 space-y-10">
        <div className="bg-white rounded-2xl border border-gray-200 p-8 shadow-sm space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              <span className="inline-flex h-11 w-11 items-center justify-center rounded-xl bg-[#6E1A26] text-white font-heading text-xl font-bold">
                M
              </span>
              <div>
                <h1 className="font-heading text-2xl font-bold text-[#6E1A26]">
                  MunimAI — Agentic GST, ITC &amp; E-Way Copilot
                </h1>
                <p className="text-sm text-[#5B6470]">
                  MunimAI prepares. The business owner decides. The accountant files.
                </p>
              </div>
            </div>

            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleOpenTourTarget("/app")}
                className="inline-flex items-center gap-2 rounded-lg bg-[#6E1A26] px-5 py-2.5 text-sm font-semibold text-white hover:bg-[#57141E] disabled:opacity-60"
              >
                {user ? "Open Workspace" : "Launch Demo Accountant Workspace"}
                <ArrowRight className="w-4 h-4" />
              </button>
              <button
                type="button"
                onClick={() => navigate("/login")}
                className="rounded-lg border border-gray-300 px-4 py-2.5 text-sm font-semibold text-gray-700 hover:bg-gray-50"
              >
                Manual Login
              </button>
            </div>
          </div>

          <div className="rounded-xl border border-[#E8971A]/50 bg-[#E8971A]/10 p-4 text-xs text-gray-800 flex flex-wrap items-center justify-between gap-4">
            <div>
              <strong className="font-semibold">Demo Credentials (Month-End Seeded State):</strong>{" "}
              <span className="font-mono">ca@demo.munimai.local</span> /{" "}
              <span className="font-mono">demo-ca-pass</span> · Business:{" "}
              <strong>Kittur Cement &amp; Hardware (Hubballi, Karnataka)</strong>
            </div>
            <span className="text-[#5B6470]">
              Shared month-end snapshot · Live bill uploads &amp; rules Q&amp;A enabled
            </span>
          </div>
        </div>

        <section className="space-y-4">
          <h2 className="font-heading text-lg font-bold text-[#6E1A26]">6-Step Guided Tour</h2>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {TOUR_STEPS.map((step) => {
              const Icon = step.icon;
              return (
                <div
                  key={step.title}
                  className="bg-white rounded-xl border border-gray-200 p-5 flex flex-col justify-between gap-4 hover:border-[#6E1A26]/40 transition-colors"
                >
                  <div className="space-y-2">
                    <div className="flex items-center gap-2 text-[#6E1A26]">
                      <Icon className="w-4 h-4" />
                      <h3 className="font-heading text-sm font-bold">{step.title}</h3>
                    </div>
                    <p className="text-xs text-[#5B6470] leading-relaxed">{step.desc}</p>
                  </div>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleOpenTourTarget(step.target)}
                    className="inline-flex items-center gap-1 text-xs font-semibold text-[#2E4A7D] hover:underline"
                  >
                    Open in App <ArrowRight className="w-3.5 h-3.5" />
                  </button>
                </div>
              );
            })}
          </div>
        </section>
      </main>
    </div>
  );
}
