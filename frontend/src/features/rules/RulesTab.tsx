import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { BookOpen, Search, Send } from "lucide-react";
import { apiFetch, ApiProblemError } from "../../api/client";
import { SandboxBadge, StatusBadge, UnverifiedRuleBadge } from "../../components/Badges";
import { formatDateDisplay, formatDateTimeIst } from "../../lib/format";

interface CitationItem {
  chunk_id?: string;
  doc_key: string;
  doc_number?: string | null;
  doc_title?: string | null;
  quote: string;
  verified: boolean;
  effective_from: string;
  effective_to?: string | null;
}

interface AskRuleResponse {
  status: string;
  answerable: boolean;
  rule_verified: boolean;
  as_of_date: string;
  answer: string;
  citations: CitationItem[];
  reason?: string;
}

interface EscalationRow {
  id: string;
  body: string;
  created_at: string;
}

export function RulesTab({ businessId }: { businessId: string }) {
  const [question, setQuestion] = useState("");
  const [asOfDate, setAsOfDate] = useState("");
  const [result, setResult] = useState<AskRuleResponse | null>(null);
  const [errMsg, setErrMsg] = useState("");

  const { data: escalations, refetch: refetchEscalations } = useQuery({
    queryKey: ["rule-escalations", businessId],
    queryFn: () =>
      apiFetch<{ items: EscalationRow[] }>(`/api/v1/rules/escalations/${businessId}`),
    enabled: Boolean(businessId),
  });

  const askMutation = useMutation({
    mutationFn: () =>
      apiFetch<AskRuleResponse>("/api/v1/rules/ask", {
        method: "POST",
        body: JSON.stringify({
          question: question.trim(),
          as_of_date: asOfDate || null,
          business_id: businessId,
          lang: "en",
        }),
      }),
    onSuccess: (res) => {
      setErrMsg("");
      setResult(res);
      void refetchEscalations();
    },
    onError: (err) => setErrMsg(err instanceof ApiProblemError ? err.message : "Query failed"),
  });

  const sampleQuestions = [
    "GST rate on cement, HSN 2523, on 15 Aug 2025",
    "GST rate on cement, HSN 2523, on 12 Nov 2026",
    "Can I claim ITC if my supplier has not uploaded the invoice?",
    "Do I need an e-way bill for ₹1,29,800 from Hubballi to Belagavi?",
    "What is the penalty for not displaying the GST registration board?",
  ];

  return (
    <div className="space-y-6">
      <div className="bg-white rounded-xl border border-gray-200 p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="font-heading text-base font-bold text-[#6E1A26] flex items-center gap-2">
              <BookOpen className="w-4 h-4" />
              Cited GST Rules &amp; Effective-Date Q&amp;A
            </h2>
            <p className="text-xs text-[#5B6470]">
              Every answer requires an exact verbatim quote or structured rule table citation
              (INV-05). Unsourced questions escalate to the accountant.
            </p>
          </div>
          <SandboxBadge label="CITED CORPUS" />
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (question.trim()) askMutation.mutate();
          }}
          className="grid grid-cols-1 md:grid-cols-4 gap-3"
        >
          <div className="md:col-span-3">
            <label htmlFor="rule-q" className="sr-only">
              GST Question
            </label>
            <input
              id="rule-q"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="Ask about HSN rates, ITC eligibility, e-way thresholds, due dates..."
              className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:border-[#6E1A26] focus:outline-none"
            />
          </div>
          <div className="flex gap-2">
            <input
              aria-label="As of date"
              type="date"
              value={asOfDate}
              onChange={(e) => setAsOfDate(e.target.value)}
              className="rounded-md border border-gray-300 px-2.5 py-2 text-xs"
            />
            <button
              type="submit"
              disabled={askMutation.isPending || !question.trim()}
              className="inline-flex items-center gap-1.5 rounded-md bg-[#6E1A26] px-4 py-2 text-xs font-semibold text-white hover:bg-[#57141E] disabled:opacity-60"
            >
              <Send className="w-3.5 h-3.5" />
              Ask
            </button>
          </div>
        </form>

        <div className="flex flex-wrap gap-1.5">
          {sampleQuestions.map((sq) => (
            <button
              key={sq}
              type="button"
              onClick={() => setQuestion(sq)}
              className="rounded border border-gray-200 bg-gray-50 px-2.5 py-1 text-xs text-gray-700 hover:bg-gray-100"
            >
              <Search className="w-3 h-3 inline mr-1 text-[#5B6470]" />
              {sq}
            </button>
          ))}
        </div>

        {errMsg && (
          <div className="rounded-md bg-[#C2410C]/10 border border-[#C2410C]/30 p-3 text-xs text-[#C2410C]">
            {errMsg}
          </div>
        )}

        {result && (
          <div className="rounded-lg border border-gray-200 bg-gray-50 p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <StatusBadge status={result.status} />
                {!result.rule_verified && result.answerable && <UnverifiedRuleBadge />}
                <span className="text-xs text-[#5B6470]">
                  Effective as of {formatDateDisplay(result.as_of_date)}
                </span>
              </div>
            </div>
            <p className="text-sm text-gray-900 leading-relaxed">{result.answer}</p>
            {result.citations.length > 0 && (
              <div className="space-y-2 border-t border-gray-200 pt-2">
                <div className="text-xs font-semibold text-[#2E4A7D]">Supporting Citations</div>
                {result.citations.map((c, idx) => (
                  <div
                    key={idx}
                    className="rounded border border-[#2E4A7D]/20 bg-white p-2.5 text-xs space-y-1"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono font-semibold text-[#2E4A7D]">
                        {c.doc_number || c.doc_key}
                      </span>
                      {!c.verified && <UnverifiedRuleBadge />}
                      <span className="text-[#5B6470]">
                        ({formatDateDisplay(c.effective_from)}
                        {c.effective_to ? ` – ${formatDateDisplay(c.effective_to)}` : " onwards"})
                      </span>
                    </div>
                    <blockquote className="italic text-gray-700">“{c.quote}”</blockquote>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      <div className="bg-white rounded-xl border border-gray-200 p-5 space-y-3">
        <h3 className="font-heading text-sm font-bold text-[#6E1A26]">
          Accountant Rule Escalations (NO_SOURCE)
        </h3>
        {(escalations?.items ?? []).length === 0 ? (
          <p className="text-xs text-[#5B6470]">No unresolved rule escalations.</p>
        ) : (
          <div className="space-y-2">
            {escalations?.items.map((esc) => (
              <div
                key={esc.id}
                className="rounded-md border border-[#E8971A]/50 bg-[#E8971A]/10 p-3 text-xs flex justify-between gap-4"
              >
                <span className="text-gray-900">{esc.body}</span>
                <span className="text-[#5B6470] whitespace-nowrap">
                  {formatDateTimeIst(esc.created_at)}
                </span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
