import { useState, type CSSProperties } from "react";
import { useNavigate } from "react-router-dom";
import { Check, FileText, Github, Landmark, ShieldCheck } from "lucide-react";
import { apiFetch } from "../../api/client";
import { useAuth } from "../../app/AuthContext";

const DEMO_EMAIL = "ca@demo.munimai.local";
const DEMO_PASSWORD = "demo-ca-pass";
const REPO_URL = "https://github.com/teaminnovationirl/MunimAI";

type Target = { path: string } | { tab: string };

/** What the seeded month shows, straight from the golden-scenario tests (Section 16). */
const LEDGER: { date: string; what: string; amount: string; tone: "risk" | "ok" | "plain" }[] = [
  { date: "12 Nov", what: "Cement bill charged 28% GST where 18% applies since 22 Sep 2025", amount: "₹3,400 overcharge flagged", tone: "risk" },
  { date: "14 Nov", what: "Blurry photo refused before any AI call; the retake was saved", amount: "", tone: "plain" },
  { date: "18 Nov", what: "Wrong lorry number caught; e-way bill issued in the sandbox, valid till 19 Nov 23:59", amount: "", tone: "plain" },
  { date: "8 Dec", what: "Three suppliers had not uploaded their bills before the GSTR-1 date", amount: "₹34,200 credit at risk", tone: "risk" },
  { date: "10 Dec", what: "Owner approved one reminder in Kannada; the supplier uploaded", amount: "₹21,600 credit kept", tone: "ok" },
  { date: "15 Dec", what: "GSTR-3B drafted with Rule 88A set-off; accountant filed in the sandbox", amount: "Cash tax ₹19,010, not ₹40,610", tone: "ok" },
];

const SCREENS: { label: string; note: string; target: Target }[] = [
  { label: "Clients by urgency", note: "The accountant's morning view across all clients", target: { path: "/app" } },
  { label: "Owner chat", note: "Send a sample bill, or your own photo, as the shop owner", target: { path: "/app/simulator" } },
  { label: "Reconciliation", note: "Books against IMS and GSTR-2B, rupees at risk by reason", target: { tab: "recon" } },
  { label: "E-way bills", note: "Checks, NIC-shaped JSON and the sandbox bill number", target: { tab: "eway" } },
  { label: "Returns", note: "GSTR-1 and GSTR-3B drafts, set-off matrix, typed filing", target: { tab: "returns" } },
  { label: "Rules Q&A and audit", note: "Cited answers by date, and the hash-chained audit trail", target: { tab: "rules" } },
];

const GUARANTEES = [
  "Every number is computed by code in paise; AI only reads fields and drafts words.",
  "Nothing reaches a supplier, transporter or the tax portal without a person's approval.",
  "Every rule flag cites an official notification, or MunimAI stays silent and asks the accountant.",
  "Every action lands in an append-only, hash-chained audit log.",
];

const step = (ms: number): CSSProperties => ({ animationDelay: `${ms}ms` });

function HeroChat() {
  return (
    <figure
      aria-label="Example: the owner forwards a cement bill and MunimAI replies in Kannada"
      className="rounded-[22px] bg-[#EFE9E3] p-4 sm:p-5 shadow-[0_30px_60px_-30px_rgba(110,26,38,0.45)] ring-1 ring-black/5"
    >
      <div className="flex items-center gap-2.5 border-b border-black/10 pb-3">
        <span className="flex h-9 w-9 items-center justify-center rounded-full bg-[#6E1A26] font-heading text-sm font-bold text-white">M</span>
        <div className="leading-tight">
          <div className="text-sm font-semibold text-gray-900">MunimAI</div>
          <div className="text-xs text-[#5B6470]">Kittur Cement and Hardware, Hubballi</div>
        </div>
      </div>

      <div className="space-y-3 pt-4">
        <div className="ml-auto w-fit max-w-[78%] animate-rise rounded-2xl rounded-tr-md bg-[#6E1A26] p-2 text-white motion-reduce:animate-none" style={step(150)}>
          <div className="w-44 rounded-lg bg-white p-2.5 text-[9px] leading-tight text-gray-500" aria-hidden="true">
            <div className="font-semibold text-gray-800">Malaprabha Cement Distributors</div>
            <div className="mt-1">MCD/26-27/1302 · 12-11-2026</div>
            <div className="mt-2 flex justify-between border-t border-dashed border-gray-300 pt-1.5"><span>OPC 53 cement ×100</span><span>34,000</span></div>
            <div className="flex justify-between"><span>CGST 14% + SGST 14%</span><span>9,520</span></div>
            <div className="mt-1 flex justify-between font-semibold text-gray-800"><span>Total</span><span>43,520</span></div>
          </div>
          <p className="px-1 pt-1.5 text-sm" lang="kn">ಈ ಸಿಮೆಂಟ್ ಬಿಲ್ ಉಳಿಸಿ</p>
          <p className="px-1 text-right text-[11px] text-white/70">11:00</p>
        </div>

        <div className="w-fit max-w-[88%] animate-rise rounded-2xl rounded-tl-md bg-white p-3 text-[15px] leading-relaxed text-gray-900 motion-reduce:animate-none" style={step(900)}>
          <p lang="kn">
            Malaprabha Cement ಅವರಿಂದ Purchase ಬಿಲ್: ₹43,520, GST ₹9,520. ಉಳಿಸಲಾಗಿದೆ. ಎಚ್ಚರಿಕೆ: HSN 2523 ಗೆ 22 Sep 2025 ರಿಂದ
            18% GST ಇದೆ, ಆದರೆ ಈ ಬಿಲ್‌ನಲ್ಲಿ 28% ಹಾಕಲಾಗಿದೆ. ನೀವು <strong>₹3,400</strong> ಹೆಚ್ಚುವರಿ ಪಾವತಿಸುತ್ತಿರಬಹುದು. ಸರಿಪಡಿಸಿದ ಬಿಲ್ ಕೇಳಿ.
          </p>
          <p className="mt-2 border-t border-gray-100 pt-2 text-[13px] leading-snug text-[#5B6470]">
            Saved. Cement is 18% GST since 22 Sep 2025, but this bill charges 28%. You may be paying ₹3,400 extra. Ask for a
            corrected bill.
          </p>
          <p className="mt-2 inline-flex items-center gap-1.5 rounded-md bg-[#2E4A7D]/10 px-2 py-1 text-xs font-semibold text-[#2E4A7D]">
            <FileText className="h-3.5 w-3.5" aria-hidden="true" />
            Source: Notification 9/2025-Central Tax (Rate)
          </p>
        </div>

        <ol className="animate-rise space-y-1 pl-1 text-xs text-[#5B6470] motion-reduce:animate-none" style={step(1600)} aria-label="What MunimAI did">
          {["Photo sharp enough to read", "Read 1 line item, re-checked every number in code", "Rate checked against the dated HSN table"].map((s) => (
            <li key={s} className="flex items-center gap-1.5">
              <Check className="h-3.5 w-3.5 text-[#1B7A68]" aria-hidden="true" />
              {s}
            </li>
          ))}
        </ol>
      </div>
    </figure>
  );
}

export function JudgeLandingPage() {
  const { user, login } = useAuth();
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const open = async (target: Target) => {
    setBusy(true);
    setError(null);
    try {
      if (!user) await login(DEMO_EMAIL, DEMO_PASSWORD);
      if ("path" in target) {
        navigate(target.path);
        return;
      }
      const businesses = await apiFetch<{ id: string; legal_name: string }[]>("/api/v1/businesses");
      const kittur = businesses.find((b) => b.legal_name.startsWith("Kittur")) ?? businesses[0];
      navigate(kittur ? `/app/clients/${kittur.id}/${target.tab}` : "/app");
    } catch {
      setError("The demo login did not go through. Refresh the page, or sign in with the demo details below.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen bg-white text-gray-900">
      <div className="bg-[#2E4A7D] px-5 py-2 text-center text-xs font-medium text-white sm:text-left">
        Demo instance with synthetic businesses. GST and e-way bill systems are simulated; nothing is filed for real.
      </div>

      <header className="mx-auto flex max-w-6xl items-center justify-between px-5 py-5">
        <div className="flex items-center gap-2.5">
          <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-[#6E1A26] font-heading text-base font-bold text-white">M</span>
          <span className="font-heading text-lg font-bold text-[#6E1A26]">MunimAI</span>
        </div>
        <nav className="flex items-center gap-1 text-sm">
          <a href={REPO_URL} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 rounded-md px-3 py-2 font-medium text-[#5B6470] hover:bg-gray-100 hover:text-gray-900">
            <Github className="h-4 w-4" aria-hidden="true" />
            Source
          </a>
          <button type="button" onClick={() => navigate("/login")} className="rounded-md px-3 py-2 font-medium text-[#5B6470] hover:bg-gray-100 hover:text-gray-900">
            Sign in
          </button>
        </nav>
      </header>

      <main>
        <section className="mx-auto grid max-w-6xl items-center gap-12 px-5 pb-16 pt-6 lg:grid-cols-[1.15fr_0.85fr] lg:pt-12">
          <div>
            <h1 className="font-heading text-[2.4rem] font-bold leading-[1.08] tracking-[-0.02em] sm:text-5xl xl:text-[3.4rem]">
              <span className="block text-[#6E1A26]">MunimAI prepares.</span>
              <span className="block text-gray-900">The owner decides.</span>
              <span className="block text-[#2E4A7D]">The accountant files.</span>
            </h1>
            <p className="mt-6 max-w-[34rem] text-lg leading-relaxed text-[#4A525C]">
              A GST copilot for India's small shops. Owners forward bill photos and voice notes on chat, in Kannada, Hindi or English.
              MunimAI checks every rupee against cited rules, chases suppliers only with the owner's OK, and hands the accountant a
              return that is ready to file.
            </p>
            <div className="mt-8 flex flex-wrap items-center gap-3">
              <button
                type="button"
                disabled={busy}
                onClick={() => void open({ path: "/app" })}
                className="rounded-lg bg-[#6E1A26] px-6 py-3.5 text-base font-semibold text-white shadow-sm hover:bg-[#57141E] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#6E1A26] disabled:opacity-60"
              >
                {busy ? "Opening the demo..." : user ? "Open the workspace" : "Open the live demo"}
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void open({ path: "/app/simulator" })}
                className="rounded-lg px-4 py-3.5 text-base font-semibold text-[#6E1A26] ring-1 ring-[#6E1A26]/25 hover:bg-[#6E1A26]/5 focus-visible:outline focus-visible:outline-2 focus-visible:outline-[#6E1A26] disabled:opacity-60"
              >
                Try it as the shop owner
              </button>
            </div>
            {error && (
              <p role="alert" className="mt-3 text-sm font-medium text-[#C2410C]">
                {error}
              </p>
            )}
            <p className="mt-5 text-sm text-[#5B6470]">
              One click signs you in as the demo accountant. To sign in by hand, use {DEMO_EMAIL} with password {DEMO_PASSWORD}.
            </p>
          </div>
          <HeroChat />
        </section>

        <section className="border-t border-gray-200 bg-[#FAFAF9]">
          <div className="mx-auto max-w-6xl px-5 py-14">
            <h2 className="font-heading text-2xl font-bold text-gray-900">One month at Kittur Cement and Hardware</h2>
            <p className="mt-2 max-w-[40rem] text-[#5B6470]">
              The demo business is fictional, but every figure below is computed by the product and pinned by our end-to-end tests.
            </p>
            <table className="mt-8 w-full border-collapse text-left">
              <caption className="sr-only">Events in the demo month and their effect in rupees</caption>
              <thead>
                <tr className="border-b-2 border-[#6E1A26] text-sm text-[#5B6470]">
                  <th scope="col" className="w-20 py-2 pr-4 font-semibold">Date</th>
                  <th scope="col" className="py-2 pr-4 font-semibold">What MunimAI did</th>
                  <th scope="col" className="py-2 text-right font-semibold">Effect</th>
                </tr>
              </thead>
              <tbody>
                {LEDGER.map((row) => (
                  <tr key={row.date} className="border-b border-gray-200 align-top">
                    <td className="py-3.5 pr-4 text-sm font-semibold tabular-nums text-gray-900">{row.date}</td>
                    <td className="py-3.5 pr-4 text-[15px] leading-snug text-gray-800">{row.what}</td>
                    <td
                      className={`py-3.5 text-right text-[15px] font-semibold tabular-nums ${
                        row.tone === "risk" ? "text-[#C2410C]" : row.tone === "ok" ? "text-[#1B7A68]" : "text-[#5B6470]"
                      }`}
                    >
                      {row.amount}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="mx-auto grid max-w-6xl gap-12 px-5 py-14 lg:grid-cols-[1.2fr_0.8fr]">
          <div>
            <h2 className="font-heading text-2xl font-bold text-gray-900">Go straight to a screen</h2>
            <ul className="mt-6 divide-y divide-gray-200 border-y border-gray-200">
              {SCREENS.map((s) => (
                <li key={s.label} className="flex items-center justify-between gap-4 py-3.5">
                  <div>
                    <div className="font-semibold text-gray-900">{s.label}</div>
                    <div className="text-sm text-[#5B6470]">{s.note}</div>
                  </div>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void open(s.target)}
                    className="shrink-0 rounded-md px-3 py-1.5 text-sm font-semibold text-[#2E4A7D] ring-1 ring-[#2E4A7D]/25 hover:bg-[#2E4A7D]/5 focus-visible:outline focus-visible:outline-2 focus-visible:outline-[#2E4A7D] disabled:opacity-60"
                  >
                    Open
                  </button>
                </li>
              ))}
            </ul>
          </div>
          <div>
            <h2 className="font-heading text-2xl font-bold text-gray-900">Built so a person decides</h2>
            <ul className="mt-6 space-y-4">
              {GUARANTEES.map((g, i) => {
                const Icon = i === 1 ? ShieldCheck : i === 2 ? Landmark : Check;
                return (
                  <li key={g} className="flex gap-3 text-[15px] leading-snug text-gray-800">
                    <Icon className="mt-0.5 h-5 w-5 shrink-0 text-[#1B7A68]" aria-hidden="true" />
                    {g}
                  </li>
                );
              })}
            </ul>
          </div>
        </section>
      </main>

      <footer className="border-t border-gray-200">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-5 py-6 text-sm text-[#5B6470]">
          <span>Team InnovationIRL, KLE Technological University, Hubballi. Tech4Bharat 2026, problem statement 3.1.</span>
          <span>Not legal or tax advice. The accountant decides.</span>
        </div>
      </footer>
    </div>
  );
}
