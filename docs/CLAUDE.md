# CLAUDE.md: MunimAI

MunimAI is a WhatsApp-first agentic GST, ITC and e-way bill copilot for micro-enterprises
(Tech4Bharat 2026, PS 3.1). `munim_PLAN.md` is the specification and the source of truth.
Read Section 2 of `munim_PLAN.md` every session and the sections your task touches before coding.

## Non-negotiables (full text: munim_PLAN.md Section 2)
- INV-01 Numbers come from code; numbers in LLM text are post-checked.
- INV-02 Third-party side effects only through `execute_approval` on an APPROVED approval.
- INV-03 Government systems are simulated only; no real GSTN, IRP or NIC calls; no government branding.
- INV-04 Never ask for, store or log portal passwords or OTPs.
- INV-05 Cited or silent for every rule-dependent output.
- INV-06 Money is integer paise; rates are basis points; no floats.
- INV-07 Time only from `app.core.clock`; IST business logic.
- INV-08 `authorize_business` on every business-scoped route; IDOR tests.
- INV-09 Audit every state change; audit log append-only and hash-chained.
- INV-10 Idempotent inbound messages, jobs, approvals and sends.
- INV-11 Runs end to end with mocks and no keys; CI uses this mode.
- INV-12 Secrets only in environment variables. INV-13 Synthetic or consented data only.
- INV-14 No silent failures. INV-15 Real WhatsApp only to allow-listed numbers.

## Working rules
- Never edit `munim_PLAN.md`. Propose changes in `docs/PLAN_CHANGES.md`.
- Never invent tax rules, rates, thresholds, due dates, API fields or numbers.
- Tests first for `backend/app/domain`. Never weaken, skip or delete a failing test.
- Update `PROGRESS.md` after every phase. Record deviations in `docs/DECISIONS.md`.
- On Windows, follow `AGENTS.md` (D:-drive only caches, `.venv`, `node_modules`, `.pgdata`).

## Layout
- `backend/app`: core, db, domain (pure, no I/O), services, agents, conversation, channels,
  llm, speech, rag, jobs, integrations, sandbox (HTTP boundary only), api, i18n
- `frontend/src`: api (generated types), app, features, components, lib
- `data`: seeds, rules_corpus, demo_media, llm_cassettes, eval, private (gitignored)

## Style
- Python 3.12, fully typed, ruff and pyright clean, small functions, problem+json errors, structlog JSON logs.
- TypeScript strict, generated API types, no `dangerouslySetInnerHTML`.
- User-facing text short and plain; catalog strings in `en`, `kn` and `hi`; amounts formatted by code.
