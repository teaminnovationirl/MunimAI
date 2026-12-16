import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot, Image as ImageIcon, Send, User } from "lucide-react";
import { apiFetch } from "../../api/client";
import { describeAgentEvent, type FeedTone } from "../../lib/agentFeed";
import { formatDateTimeIst } from "../../lib/format";

const TONE_RULE: Record<FeedTone, string> = {
  risk: "border-[#C2410C]",
  ok: "border-[#1B7A68]",
  agent: "border-[#6E1A26]",
  sandbox: "border-[#2E4A7D]",
  neutral: "border-gray-300",
};

const ACTOR_LABEL: Record<string, string> = {
  AGENT: "MunimAI agent",
  USER: "a person",
  SYSTEM: "system",
  SANDBOX: "sandbox",
};

interface Persona {
  id: string;
  business_id: string;
  business_name: string;
  role: string;
  name: string;
  phone_e164: string;
  lang: string;
  can_send: boolean;
}

interface SimButton {
  id: string;
  title: string;
}

interface ThreadMessage {
  id: string;
  direction: "INBOUND" | "OUTBOUND";
  msg_type: string;
  body: string;
  media_id: string | null;
  status: string;
  at: string;
  buttons: SimButton[];
}

interface AgentFeedItem {
  id: number;
  at: string;
  actor_type: string;
  actor_id: string | null;
  action: string;
  entity_type: string;
  data: Record<string, unknown>;
}

interface SampleItem {
  id: string;
  filename: string;
  label: string;
}

export function SimulatorPage() {
  const queryClient = useQueryClient();
  const [selectedPhone, setSelectedPhone] = useState<string>("+919000000101");
  const [text, setText] = useState("");
  const [sampleId, setSampleId] = useState("");
  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const threadRef = useRef<HTMLDivElement | null>(null);

  const { data: personasData } = useQuery({
    queryKey: ["sim-personas"],
    queryFn: () => apiFetch<{ personas: Persona[] }>("/api/v1/sim/personas"),
  });

  const { data: samplesData } = useQuery({
    queryKey: ["sim-samples"],
    queryFn: () => apiFetch<{ samples: SampleItem[] }>("/api/v1/sim/samples"),
  });

  const { data: threadData } = useQuery({
    queryKey: ["sim-thread", selectedPhone],
    queryFn: () =>
      apiFetch<{ messages: ThreadMessage[]; agent_feed: AgentFeedItem[] }>(
        `/api/v1/sim/threads?phone=${encodeURIComponent(selectedPhone)}`,
      ),
    refetchInterval: 1500,
  });

  const personas = personasData?.personas ?? [];
  const activePersona = personas.find((p) => p.phone_e164 === selectedPhone);

  const sendMutation = useMutation({
    mutationFn: async (payload: {
      kind: string;
      text?: string;
      interactive_payload?: string;
      sample_id?: string;
      file?: File;
    }) => {
      const form = new FormData();
      form.append("from_phone", selectedPhone);
      form.append("client_message_id", crypto.randomUUID());
      form.append("kind", payload.kind);
      if (payload.text) form.append("text", payload.text);
      if (payload.interactive_payload) {
        form.append("interactive_payload", payload.interactive_payload);
      }
      if (payload.sample_id) form.append("sample_id", payload.sample_id);
      if (payload.file) form.append("file", payload.file);
      return apiFetch("/api/v1/sim/messages", {
        method: "POST",
        body: form,
        isMutation: true,
      });
    },
    onSuccess: () => {
      setText("");
      setSampleId("");
      void queryClient.invalidateQueries({ queryKey: ["sim-thread", selectedPhone] });
      window.setTimeout(() => {
        void queryClient.invalidateQueries({ queryKey: ["sim-thread", selectedPhone] });
      }, 450);
    },
  });

  const messages = threadData?.messages ?? [];
  const feed = threadData?.agent_feed ?? [];

  useEffect(() => {
    // Pin the thread to the newest message; repeat once after bill thumbnails load and grow it.
    const el = threadRef.current;
    if (!el) return undefined;
    const toBottom = () => {
      el.scrollTop = el.scrollHeight;
    };
    toBottom();
    const timer = window.setTimeout(toBottom, 500);
    return () => window.clearTimeout(timer);
  }, [messages.length, selectedPhone]);

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 h-[calc(100vh-11rem)]">
      {/* Column 1: Personas */}
      <aside className="lg:col-span-3 rounded-xl border border-gray-200 bg-white overflow-y-auto p-3 space-y-2">
        <div className="px-2 py-1 text-xs font-bold uppercase tracking-wider text-[#5B6470]">
          Personas &amp; Inboxes
        </div>
        {personas.map((p) => (
          <button
            key={p.id}
            type="button"
            onClick={() => setSelectedPhone(p.phone_e164)}
            className={`w-full text-left rounded-lg p-2.5 text-xs transition-colors border ${
              p.phone_e164 === selectedPhone
                ? "border-[#6E1A26] bg-[#6E1A26]/5"
                : "border-transparent hover:bg-gray-50"
            }`}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="font-semibold text-gray-900 truncate">{p.name}</span>
              <span className="rounded bg-gray-100 px-1.5 py-0.5 text-[10px] font-bold text-[#5B6470]">
                {p.role}
              </span>
            </div>
            <div className="text-[11px] text-[#5B6470] truncate mt-0.5">{p.business_name}</div>
            <div className="text-[11px] font-mono text-gray-500 mt-0.5">{p.phone_e164}</div>
          </button>
        ))}
      </aside>

      {/* Column 2: Generic MunimAI Messenger Phone Frame */}
      <section className="lg:col-span-5 rounded-xl border border-gray-200 bg-white flex flex-col overflow-hidden">
        <div className="bg-[#6E1A26] text-white px-4 py-3 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <User className="w-4 h-4 text-[#E8971A]" />
            <div>
              <div className="text-sm font-semibold">{activePersona?.name ?? selectedPhone}</div>
              <div className="text-[11px] text-white/80">
                MunimAI Messenger ({activePersona?.role ?? "INBOX"}) ·{" "}
                {activePersona?.lang.toUpperCase()}
              </div>
            </div>
          </div>
        </div>

        <div ref={threadRef} className="flex-1 overflow-y-auto p-4 space-y-3 bg-[#F3F4F6]">
          {messages.length === 0 ? (
            <div className="text-center text-xs text-[#5B6470] py-8">
              No messages in this inbox yet.
            </div>
          ) : (
            messages.map((m) => {
              const isInbound = m.direction === "INBOUND";
              return (
                <div key={m.id} className={`flex ${isInbound ? "justify-end" : "justify-start"}`}>
                  <div
                    className={`max-w-[85%] rounded-2xl px-3.5 py-2.5 text-sm shadow-sm ${
                      isInbound
                        ? "bg-[#6E1A26] text-white rounded-br-sm"
                        : "bg-white text-gray-900 border border-gray-200 rounded-bl-sm"
                    }`}
                  >
                    {m.media_id && (
                      <img
                        src={`/api/v1/sim/media/${m.media_id}`}
                        alt="Attachment"
                        className="mb-2 max-h-44 rounded-lg border border-black/10"
                      />
                    )}
                    <div className="whitespace-pre-wrap break-words">{m.body}</div>
                    {m.buttons.length > 0 && (
                      <div className="mt-2.5 flex flex-wrap gap-1.5">
                        {m.buttons.map((b) => (
                          <button
                            key={b.id}
                            type="button"
                            disabled={!activePersona?.can_send}
                            onClick={() =>
                              sendMutation.mutate({
                                kind: "INTERACTIVE",
                                interactive_payload: b.id,
                                text: b.title,
                              })
                            }
                            className="min-h-[44px] rounded-full border border-[#6E1A26]/30 bg-[#E8971A]/20 px-3.5 py-1.5 text-xs font-semibold text-gray-900 hover:bg-[#E8971A]/35"
                          >
                            {b.title}
                          </button>
                        ))}
                      </div>
                    )}
                    <div
                      className={`mt-1 text-[10px] ${
                        isInbound ? "text-white/75" : "text-[#5B6470]"
                      }`}
                    >
                      {formatDateTimeIst(m.at)} · {m.status}
                    </div>
                  </div>
                </div>
              );
            })
          )}
          <div ref={messagesEndRef} />
        </div>

        {activePersona?.can_send ? (
          <div className="border-t border-gray-200 bg-white p-3 space-y-2">
            <div className="flex items-center gap-2">
              <select
                aria-label="Sample bill picker"
                value={sampleId}
                onChange={(e) => setSampleId(e.target.value)}
                className="flex-1 rounded-md border border-gray-300 px-2.5 py-1.5 text-xs"
              >
                <option value="">Choose a demo sample bill...</option>
                {(samplesData?.samples ?? []).map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.label}
                  </option>
                ))}
              </select>
              <button
                type="button"
                disabled={!sampleId || sendMutation.isPending}
                onClick={() => sendMutation.mutate({ kind: "IMAGE", sample_id: sampleId })}
                className="rounded-md bg-[#2E4A7D] px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-40"
              >
                Send Sample
              </button>
            </div>

            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (!text.trim()) return;
                sendMutation.mutate({ kind: "TEXT", text });
              }}
              className="flex items-center gap-2"
            >
              <label
                aria-label="Attach bill image"
                className="min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded-md border border-gray-300 text-gray-700 hover:bg-gray-50 cursor-pointer"
              >
                <ImageIcon className="w-4 h-4" />
                <input
                  type="file"
                  accept="image/*,application/pdf"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) sendMutation.mutate({ kind: "IMAGE", file: f });
                  }}
                />
              </label>
              <input
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder="Type message in English, ಕನ್ನಡ, or हिन्दी..."
                className="flex-1 min-h-[44px] rounded-md border border-gray-300 px-3 text-sm focus:border-[#6E1A26] focus:outline-none"
              />
              <button
                type="submit"
                disabled={sendMutation.isPending || !text.trim()}
                aria-label="Send message"
                className="min-h-[44px] inline-flex items-center gap-1 rounded-md bg-[#6E1A26] px-4 text-sm font-semibold text-white hover:bg-[#58131d] disabled:opacity-50"
              >
                <Send className="w-4 h-4" />
                Send
              </button>
            </form>
          </div>
        ) : (
          <div className="border-t border-gray-200 bg-gray-50 p-3 text-center text-xs text-[#5B6470]">
            Read-only third-party inbox (receives approved MunimAI dispatches/nudges only).
          </div>
        )}
      </section>

      {/* Column 3: What MunimAI Did */}
      <aside className="lg:col-span-4 rounded-xl border border-gray-200 bg-white flex flex-col overflow-hidden">
        <div className="px-4 py-3 border-b border-gray-200 flex items-center gap-2">
          <Bot className="w-4 h-4 text-[#6E1A26]" />
          <h2 className="font-heading text-sm font-bold text-[#6E1A26]">What MunimAI did</h2>
        </div>
        <div className="flex-1 overflow-y-auto p-3 space-y-2.5 text-xs">
          {feed.length === 0 ? (
            <div className="text-center text-[#5B6470] py-8">Agent steps will appear here.</div>
          ) : (
            feed.map((item) => {
              const ev = describeAgentEvent(item.action, item.data);
              return (
                <div
                  key={item.id}
                  className={`rounded-r-lg border-l-[3px] bg-gray-50 py-2 pl-3 pr-2.5 ${TONE_RULE[ev.tone]}`}
                  title={item.action}
                >
                  <div className="text-[13px] font-semibold leading-snug text-gray-900">{ev.title}</div>
                  {ev.detail && <div className="mt-0.5 text-[12px] leading-snug text-[#5B6470]">{ev.detail}</div>}
                  {ev.facts.length > 0 && (
                    <div className="mt-1.5 flex flex-wrap gap-1.5">
                      {ev.facts.map((f) => (
                        <span key={f} className="rounded bg-white px-1.5 py-0.5 text-[11px] font-semibold tabular-nums text-gray-800 ring-1 ring-gray-200">
                          {f}
                        </span>
                      ))}
                    </div>
                  )}
                  <div className="mt-1 text-[11px] text-gray-500">
                    {formatDateTimeIst(item.at)} · {ACTOR_LABEL[item.actor_type] ?? item.actor_type.toLowerCase()}
                  </div>
                </div>
              );
            })
          )}
        </div>
      </aside>
    </div>
  );
}
