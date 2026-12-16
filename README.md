# MunimAI

**MunimAI prepares. The owner decides. The accountant files.**

A WhatsApp-first agentic copilot for GST, input tax credit (ITC) and e-way bills, built for India's micro-enterprises
and the local accountants who serve them. Tech4Bharat 2026 (GAVS), problem statement 3.1, Agentic AI.
Team InnovationIRL, KLE Technological University, Hubballi.

- **Live demo:** _added after deployment_ (one-click demo login on the landing page)
- **Demo login:** `ca@demo.munimai.local` / `demo-ca-pass`
- All businesses, GSTINs and bills are synthetic. GST and e-way bill systems are simulated; nothing is filed for real.

![Landing page](docs/screenshots/01-landing.png)

## The problem

A shop just above the GST threshold pays an accountant Rs 1,500 to 3,000 per filing and its owner still loses
15 to 20 hours a month. Bills sit in a bag until the accountant collects them, so a wrong tax rate is noticed after it
is paid. Input tax credit is lost when a supplier forgets to upload an invoice. E-way bills are made at the last minute
and lorries are held at checkpoints. Rules change often, and the owner rarely understands the return filed in his name.

## What MunimAI does

| Agent | What it does, in the moment |
|---|---|
| **Bill capture** | The owner forwards a bill photo or voice note on chat. A quality gate refuses blurry photos before any AI call. A vision model reads the fields; deterministic code re-checks GSTIN checksums, arithmetic and the dated HSN rate, and replies in the owner's language with a citation. |
| **ITC reconciliation and supplier follow-up** | Matches the books against the supplier-side IMS and GSTR-2B every day, shows rupees at risk by reason, and drafts a polite reminder in the owner's language. Nothing is sent until the owner taps Approve. |
| **E-way bill readiness** | Spots sales that need an e-way bill, asks for the lorry number by chat or voice, validates it (13 checks), computes distance and validity to the IST midnight rule, builds NIC-shaped JSON and, after approval, gets a bill number from the sandbox. |
| **Rules and vernacular explainer** | Answers GST questions as of a date from an effective-dated corpus of official notifications. Every answer quotes its source verbatim; with no source it stays silent and escalates to the accountant. |
| **Return preparation** | Drafts GSTR-1 and GSTR-3B with the Rule 88A set-off order. The accountant approves and files in the sandbox by typing a confirmation such as `FILE GSTR3B 2026-11`. |

The accountant works in a multi-client web workspace sorted by urgency; the owner never needs a login.

## One month in the demo, in rupees

The demo business is Kittur Cement and Hardware, Hubballi (fictional). Every figure is computed by the product and
pinned by the golden-scenario tests in [backend/tests/golden](backend/tests/golden).

| Date | What happened | Effect |
|---|---|---|
| 12 Nov | Cement bill charged 28% GST where 18% applies since 22 Sep 2025 (Notification 9/2025-CT (Rate)) | ₹3,400 overcharge flagged |
| 14 Nov | Blurry photo refused before any AI call; the retake was saved | No wasted model call |
| 18 Nov | Wrong lorry number caught; sandbox e-way bill valid till 19 Nov 23:59, 100 km | Truck leaves compliant |
| 8 Dec | Three suppliers had not uploaded bills before the GSTR-1 date | ₹34,200 credit at risk |
| 10 Dec | Owner approved one reminder in Kannada; the supplier uploaded | ₹21,600 credit kept |
| 15 Dec | GSTR-3B with Rule 88A set-off, filed by the accountant in the sandbox | Cash tax ₹19,010 instead of ₹40,610 |

| Owner chat with the agent feed | Reconciliation |
|---|---|
| ![Simulator](docs/screenshots/07-simulator.png) | ![Reconciliation](docs/screenshots/04-recon.png) |
| **GSTR-3B with Rule 88A set-off** | **Sandbox e-way bill** |
| ![Returns](docs/screenshots/06-returns.png) | ![E-way bills](docs/screenshots/05-eway.png) |

## Built so a person decides

These are enforced in code and each has a test in
[backend/tests/integration/test_invariants.py](backend/tests/integration/test_invariants.py):

- **Numbers come from code.** Money is integer paise and rates are basis points. AI only extracts fields and drafts
  wording; any number in generated text is checked against computed values, with a template fallback.
- **Approval before any side effect.** Supplier and transporter messages, e-way bills and filings run only from an
  approved, unexpired approval whose payload hash matches. A database constraint blocks unapproved outbound rows.
- **Cited or silent.** Rule-dependent output carries a verbatim quote from an official document, or escalates.
- **Tamper-evident audit.** Every state change is written in the same transaction to a hash-chained, append-only log
  (a database trigger blocks updates and deletes). The accountant can re-verify the chain from the UI.
- **Safety.** Portal passwords and OTPs typed into chat are erased and the owner is warned. Tenants are isolated
  (foreign IDs return 404). Government systems are reached only through an HTTP sandbox boundary.

## Architecture

```mermaid
flowchart LR
  subgraph Channels
    O[Owner on WhatsApp / chat simulator]
    A[Accountant web workspace]
  end
  O --> GW[Channel gateway\ndedupe + credential guard]
  GW --> Q[(Postgres job queue\nSKIP LOCKED)]
  Q --> AG[LangGraph agents\ncapture, dispatch, month end]
  A --> API[FastAPI /api/v1]
  API --> SVC[Services\nrecon, nudges, approvals, e-way, returns]
  AG --> SVC
  AG --> LLM[LLM gateway\nmock / replay / Gemini live]
  SVC --> DOM[Pure domain engine\nGSTIN, tax maths, Rule 88A, e-way rules]
  SVC --> RAG[Rules retrieval\neffective-dated, quote-verified]
  SVC --> APR{Approval gate\nCAS + payload hash}
  APR --> INT[Integration clients over HTTP]
  INT --> SBX[Simulated GSTN and NIC sandbox]
  SVC --> AUD[(Hash-chained audit log)]
```

More detail: [docs/architecture.md](docs/architecture.md). Design decisions: [docs/DECISIONS.md](docs/DECISIONS.md).

## Tech stack

| Layer | Choice |
|---|---|
| Agents and API | Python 3.12, FastAPI, LangGraph with the Postgres checkpointer, Pydantic v2 |
| Data | PostgreSQL (ledgers, job queue, audit log, full-text rules search), SQLAlchemy 2, Alembic |
| AI | LLM gateway with mock, record/replay and live modes; Google Gemini for bill reading; per-day budget cap |
| Documents | OpenCV quality gate, Pillow, pypdfium2, rapidfuzz invoice matching |
| Frontend | React 19, TypeScript strict, Vite, Tailwind, TanStack Query, generated OpenAPI types, Noto Sans Kannada and Devanagari |
| Quality | pytest + Hypothesis, pyright strict on the domain, ruff, Vitest, Playwright, GitHub Actions |
| Deploy | One Docker image (API, worker, SPA, bundled Postgres) on Hugging Face Spaces |

## Tests

| Suite | Count | What it proves |
|---|---|---|
| Backend (pytest) | 95 | Domain maths incl. property tests, 15 invariants, Section 16 golden scenario with exact paise, IDOR, idempotency |
| Frontend unit (Vitest) | 9 | Money formatting, safety badges, typed filing confirmation, readable agent feed |
| End to end (Playwright) | 12 | The judge journey on a seeded month and the safety guarantees through the real UI |
| Smoke (`scripts/smoke.py`) | 6 checks | Health, readiness, login and a cited chat reply against any URL |

## Run it

**With Docker (one command, no keys needed):**

```bash
docker build -t munimai . && docker run -p 7860:7860 munimai
# open http://localhost:7860 (first start seeds the demo month in about a minute)
```

**For development:** Python 3.12 with `uv`, Node 22 with `pnpm`, PostgreSQL 16+.

```bash
cp .env.example .env                       # mock mode works with no API keys
cd frontend && pnpm install && pnpm build  # the API serves the built SPA
cd ../backend && uv sync && uv run alembic upgrade head
uv run uvicorn app.main:app --port 8000    # then, in a second terminal:
uv run python -m scripts.seed --stage=month_end
```

Live bill reading: set `LLM_PROVIDER=gemini`, `LLM_MODE=replay_then_live` and `LLM_API_KEY` in `.env`, then check
with `uv run python -m scripts.check_llm`.

Checks: `uv run pytest`, `uv run ruff check .`, `uv run pyright` (backend); `pnpm lint`, `pnpm test`,
`pnpm exec playwright test` with `E2E_BASE_URL` set (frontend).

## Business model

Accountants are the channel. The workspace is free for an accountant's first clients, with a referral share after that;
owners pay a small monthly fee (proposed Rs 199 to 299). If half the sorting arrives done, one accountant can serve
more clients in the same hours. Production path: a GST Suvidha Provider partnership for portal data, owner-held
credentials, and e-way JSON uploaded by a person.

## Licence

MIT. MunimAI is not legal or tax advice; the accountant decides.
