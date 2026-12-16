# MunimAI

Multilingual (**English / Kannada / Hindi**) agentic GST, Input Tax Credit (ITC) reconciliation, E-Way Bill readiness, and month-end return filing copilot for Indian MSMEs and their chartered accountants.

MunimAI enforces a strict split-trust workflow: **MunimAI prepares** (OCR extraction, deterministic statutory validation, ITC matching, Rule 88A tax set-off, and GSTR-1/3B drafts), **the business owner decides** (confirming low-confidence fields, dispatch details, and supplier/transporter approvals in chat), and **the accountant files** (auditing findings side-by-side, checking 2B variances, and filing into the simulated government sandbox via typed confirmation).

---

## Core Features

- **Multilingual Bill & Dispatch Capture (`en` / `kn` / `hi`):**
  - Web Chat Simulator and document upload endpoints accept invoice photos, multi-page PDFs, interactive buttons, and voice notes (`MockSpeechProvider`).
  - Image preprocessing normalizes uploads to RGB JPEG (`sha256` deduplicated in `media_blobs`), runs a Variance-of-Laplacian blur gate (`QUALITY_BLUR_MIN`), renders PDFs with `pypdfium2`, and runs stateful **LangGraph** workflows (`capture`, `dispatch`) with confirmation interrupts on low-confidence extractions or missing transport slots.
  - Multilingual YAML message catalogs (`app/i18n/messages.{en,kn,hi}.yaml`) enforce key parity, placeholder parity, and 20-character interactive button limits.

- **Deterministic GST Domain Engine (`backend/app/domain/`):**
  - Strictly typed (`pyright` strict) pure-Python calculations with zero framework or database imports.
  - Uses integer paise (`BIGINT` / `int`) for currency and basis points (`bp`, e.g., `18% = 1800`) for tax rates—eliminating floating-point drift in money paths.
  - Implements GSTIN checksum & taxpayer classification, invoice number normalization, CGST/SGST vs. IGST supply-type math, date-effective HSN lookups (`hsn_rates`), FY & statutory due-date calculation, `V001`–`V020` purchase/sale validations, `E001`–`E013` E-Way checks, explicit entity state transition tables, and **Rule 88A** optimal ITC utilization.

- **ITC Reconciliation & Payload-Bound Approval Gates:**
  - Reconciles book purchases against **IMS Live** and **GSTR-2B** snapshots over HTTP via `GstnClient`, classifying exact matches, fuzzy invoice-number matches, GSTIN slips, wrong tax heads, and missing portal filings.
  - Drafts localized supplier nudges post-checked against deterministic numbers (`INV-01`, falling back to templates on mismatch).
  - External side effects (sending supplier nudges, transporter messages, issuing E-Way bills, filing returns) require a compare-and-set transition from `PENDING` to `APPROVED` (`app/services/approvals.py`) verified against canonical `payload_sha256` inside `execute_approval`. A database `CHECK` constraint (`outbound_approval_required_chk`) blocks `SUPPLIER`/`TRANSPORTER` rows in `outbound_messages` without an `approval_id`.

- **Sandbox E-Way Bill Issuance & Month-End Return Workflows:**
  - Builds NIC v1.03–shaped JSON payloads, computes seed/Haversine pincode distance, issues 12-digit sandbox E-Way bill numbers (`9...`) via `EwbClient`, schedules transporter notifications and expiry reminders (`valid_upto - 4h`), and supports delivery completion.
  - Generates **GSTR-1** drafts (with B2B/B2CS/HSN summaries and CSV register exports) and **GSTR-3B** drafts (Rule 88A set-off matrix, portal 2B vs. books reconciliation, and counterfactual tax savings).
  - Enforces inputs-hash staleness checks and typed-confirmation filing (`FILE GSTR1 <period>`, `FILE GSTR3B <period>`) into the isolated `/sandbox` API.

- **Cited Rules Q&A with Quote Grounding & Escalation (`app/rag/`):**
  - Indexes statutory acts, rules, notifications, circulars, and advisories in PostgreSQL using `tsvector` + `GIN` (`websearch_to_tsquery` with sanitized token-OR fallback), filtered by effective date (`effective_from` / `effective_to`).
  - `verify_rule_answer` enforces **cited-or-silent** answers: every citation must supply an exact **8–40 word** verbatim quote present in the retrieved chunk plus verified number provenance (`INV-01` / `INV-05`). Missing sources automatically generate an accountant escalation (`NO_SOURCE`).

- **Security, Safety & Tamper-Evident Audit:**
  - **INV-04 Credential Guard:** Multilingual detection (`en`/`kn`/`hi`) rejects and redacts GST/EWB portal passwords, PINs, or OTPs to `[REDACTED]`, warns the owner, and logs an audit event.
  - **INV-15 Channel Allow-List:** Outbound WhatsApp sends check `WHATSAPP_ALLOWED_RECIPIENTS`; non-allow-listed or offline targets route cleanly to `ROUTED_TO_SIM`.
  - **Append-Only Hash-Chained Audit Log:** `audit_log` rows are SHA-256 chained per business (`prev_hash` -> `hash`) inside the mutating DB transaction and protected by the PostgreSQL trigger `trg_audit_log_append_only` (`prevent_audit_log_mutation()`).
  - **Auth & Isolation:** Argon2id password hashing, `itsdangerous`-signed session cookies, double-submit CSRF tokens, `X-Sandbox-Key` isolation, and per-business authorization (`authorize_business`) returning `404` for unauthorized IDs.

---

## System Architecture & Repository Layout

### Directory Tree

```text
munimai/
├── .env.example                 # Environment variable template (dev, sandbox, mock LLM/speech)
├── Makefile                     # Convenience targets (up, down, dev, seed, test, check, types, fmt)
├── docker-compose.yml           # Local Postgres service (pgvector/pgvector:pg16) & app container
├── docs/
│   ├── architecture.md          # Component boundaries and P0 design summary
│   └── DECISIONS.md             # Logged environment and implementation decisions
├── data/
│   ├── seeds/                   # Statutory master data (HSN rates, pincodes, distances, rule params, demo scenario)
│   ├── demo_media/              # Synthetic invoice JPEGs, samples index, and voice manifest
│   └── eval/                    # Degraded image fixtures & ground-truth evaluation JSON
├── backend/
│   ├── alembic.ini              # Alembic configuration (script_location = migrations)
│   ├── pyproject.toml           # Python 3.12 dependencies, ruff, pyright, pytest & coverage config
│   ├── migrations/
│   │   ├── env.py               # Excludes LangGraph checkpoint tables from autogenerate diffs
│   │   └── versions/
│   │       └── 0001_baseline.py # 38 tables across public + sandbox schemas, GIN FTS & audit triggers
│   ├── scripts/
│   │   ├── seed.py              # Idempotent rules, demo accounts, sandbox & timeline seeder
│   │   ├── ingest_rules.py      # CLI to chunk and ingest rules corpus manifests into PostgreSQL
│   │   ├── gen_bill_images.py   # Synthetic bill image, eval fixture, and voice manifest generator
│   │   └── export_openapi.py    # Exports FastAPI OpenAPI JSON for frontend TypeScript codegen
│   ├── app/
│   │   ├── main.py              # FastAPI app factory, CSP/headers, router wiring, lifespan worker & SPA static serving
│   │   ├── core/                # config, IST/UTC AppClock, argon2/itsdangerous/INV-04 security, structlog, RFC 9457 errors
│   │   ├── db/models/           # Synchronous SQLAlchemy 2.0 ORM models (tenancy, documents, recon, rules, messaging, workflow, ops)
│   │   ├── domain/              # Pure statutory math & state machines (gstin, money, taxmath, rates, setoff, matching, eway_rules)
│   │   ├── channels/            # ChannelGateway (inbound dedupe on channel+provider_message_id), WebSim & WhatsApp adapters
│   │   ├── conversation/        # Message routing, deterministic command handling & LangGraph invocation hooks
│   │   ├── agents/              # LangGraph capture, dispatch & month-end workflows + PostgresSaver checkpointer
│   │   ├── llm/                 # LLMGateway (mock/record/replay/live modes, budget cap, cassettes, INV-01 post-check, prompts)
│   │   ├── rag/                 # Rules corpus ingestion, date-effective Postgres FTS retrieval, quote verifier & Q&A
│   │   ├── speech/              # SpeechProvider protocol & MockSpeechProvider
│   │   ├── jobs/                # PostgreSQL FOR UPDATE SKIP LOCKED worker, advisory locks, IST scheduler & handlers
│   │   ├── services/            # Validation, recon, nudges, approvals, eway, returns_gstr1/3b, audit, media, demo autopilot
│   │   ├── integrations/        # HTTP clients (GstnClient, EwbClient) talking strictly to SANDBOX_BASE_URL
│   │   ├── sandbox/             # Isolated /sandbox/* FastAPI router & models in PostgreSQL schema "sandbox"
│   │   └── api/routers/         # REST API under /api/v1/* + /health and /ready probes
│   └── tests/                   # Unit (incl. Hypothesis), Phase 1–3 integration, INV-01..15 invariants & Section 16 Golden E2E
└── frontend/
    ├── package.json             # React 19, Vite, Tailwind, TanStack Query, Vitest & ESLint config
    ├── vite.config.ts           # Vite dev server (:5173 proxy -> :8000) & Vitest jsdom test config
    ├── tests/                   # Formatting & UI component tests
    └── src/
        ├── App.tsx              # Protected SPA router (/, /login, /app/*)
        ├── api/                 # openapi-fetch client & OpenAPI-generated schema.d.ts
        ├── app/                 # AuthContext (session + CSRF) & navigation Layout
        ├── components/          # MoneyCell, StatusBadge, SandboxBadge, CitationPopover
        └── features/            # judge, auth, clients (workspace + bill drawer), simulator, approvals, recon, eway, returns, rules, audit, demo
```

### End-to-End Request & Worker Flow

1. **Single-Host HTTP Serving (`backend/app/main.py`):** FastAPI registers `/health`, `/ready`, `/sandbox/*`, `/api/v1/*`, security headers (`CSP`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`), and serves the compiled production SPA from `frontend/dist/` at `/` (falling back to `index.html` for client-side routes).
2. **Inbound Dedupe & Background Job Worker (`channels/` -> `jobs/`):** Simulator/webhook events enter `ChannelGateway.ingest_inbound`, which inserts into `inbound_messages` (`ON CONFLICT DO NOTHING` on `(channel, provider_message_id)`) and enqueues a `process_inbound` job. During FastAPI `lifespan`, `BackgroundWorker` polls `jobs` using `SELECT ... FOR UPDATE SKIP LOCKED`, acquires a per-business `pg_try_advisory_xact_lock`, executes registered job handlers inside nested savepoints, retries with exponential backoff, and updates `worker_heartbeat` (monitored by `/ready`).
3. **Orchestration & State Persistence (`conversation/` -> `agents/` -> `services/`):** The conversation router applies the `INV-04` credential guard, executes deterministic actions or resumes interrupted **LangGraph** threads (`capture` / `dispatch`) backed by `PostgresSaver` checkpoint tables, and delegates statutory calculations to `app/domain/`.
4. **Approval-Gated External & Sandbox Calls (`services/approvals.py` -> `integrations/` -> `sandbox/`):** Outbound third-party actions and filings commit inside `execute_approval` only after verifying `status == "APPROVED"` and matching `payload_sha256`. Government GSTN/NIC interactions travel over HTTP via `GstnClient` / `EwbClient` (`X-Sandbox-Key`) to `/sandbox/*`, backed by isolated `schema="sandbox"` tables.

---

## Tech Stack Summary

| Layer | Technologies |
| --- | --- |
| **Backend API & Agents** | Python `3.12`, FastAPI, Uvicorn, Pydantic v2, `pydantic-settings`, LangGraph (`PostgresSaver`), `structlog`, `httpx`, `tenacity` |
| **Persistence & Search** | PostgreSQL (`psycopg` v3 sync + `psycopg-pool`), SQLAlchemy 2.0, Alembic (`0001_baseline`), Postgres `tsvector` + `GIN`, `pgcrypto` |
| **Document & Domain Processing** | `opencv-python-headless`, `pillow`, `imagehash`, `pypdfium2`, `rapidfuzz`, `pyyaml`, `argon2-cffi`, `itsdangerous` |
| **Frontend SPA** | React 19, TypeScript `5.7`, Vite, Tailwind CSS `3.4`, TanStack Query v5, React Router v7, `react-hook-form`, `zod`, `openapi-typescript`, `lucide-react`, `@fontsource` |
| **Verification & Tooling** | `pytest`, `pytest-cov`, `hypothesis`, `respx`, `pyright` (strict on `app/domain`), `ruff`, `vitest`, `@testing-library/react`, `eslint` |

---

## Local Setup & Running Instructions

### Prerequisites

- **Python `>=3.12,<3.13`** and **`uv`**
- **Node.js** with **`npm`** (or **`pnpm`** matching `frontend/pnpm-lock.yaml`)
- **PostgreSQL 16/18** (local instance or via `docker compose up -d db`)

### 1. Environment Variables

Copy `.env.example` to `.env` at the repository root and update database/secrets as needed:

```bash
cp .env.example .env
```

Key settings loaded by `app.core.config.Settings` (from `.env` at repo root):

| Variable | Default (`.env.example`) | Purpose |
| --- | --- | --- |
| `APP_ENV`, `DEMO_MODE` | `dev`, `true` | Enables demo panel, Judge Landing page, and IST clock travel (`DEMO_MODE=true` requires demo credentials below unless `APP_ENV=test`) |
| `DATABASE_URL` | `postgresql+psycopg://munim:munim@localhost:5432/munim` | Direct, non-pooled PostgreSQL DSN required for advisory locks & LangGraph checkpoints (see [docs/DECISIONS.md](docs/DECISIONS.md) for local Windows port `5433` / `munim_test` notes) |
| `SECRET_KEY` | `dev-munimai-secret-key-change-in-prod` | `itsdangerous` cookie signing key |
| `SANDBOX_BASE_URL`, `SANDBOX_API_KEY` | `http://localhost:8000/sandbox`, `dev-sandbox-key` | Simulated GSTN/NIC base URL and `X-Sandbox-Key` secret |
| `DEMO_ADMIN_TOKEN`, `DEMO_ACCOUNTANT_PASSWORD`, `DEMO_ADMIN_PASSWORD` | `dev-admin-token`, `demo-ca-pass`, `demo-admin-pass` | Required tokens/passwords for sandbox admin endpoints and seeded demo users when `DEMO_MODE=true` |
| `DEMO_SEED_STAGE` | `mid_month` | Initial seed stage (`start`, `mid_month`, or `month_end`) |
| `LLM_MODE`, `LLM_DAILY_BUDGET_PAISE`, `LLM_CASSETTE_DIR` | `mock`, `50000`, `data/llm_cassettes` | Zero-key `mock` mode, `record`, `replay`, `replay_then_live`, or `live` |
| `SPEECH_PROVIDER`, `CHANNELS_ENABLED` | `mock`, `web_sim` | Speech and messaging modes (`web_sim`, optionally `whatsapp` with `WHATSAPP_ALLOWED_RECIPIENTS`) |
| `QUALITY_BLUR_MIN`, `BUSINESS_TZ`, `WORKER_ENABLED` | `80`, `Asia/Kolkata`, `true` | Photo blur threshold, business timezone, and background job worker toggle |

### 2. Database Setup & Migrations

Start PostgreSQL (for example via Docker Compose from repo root, or your local PostgreSQL service):

```bash
docker compose up -d db
```

Install backend dependencies and apply the Alembic baseline migration (`backend/migrations/versions/0001_baseline.py`):

```bash
cd backend
uv sync
uv run alembic upgrade head
```

### 3. Seeding, Synthetic Media & Rule Ingestion (`backend/scripts/`)

```bash
cd backend

# Option A: Seed demo database + sandbox + rules at a timeline stage (start | mid_month | month_end)
uv run python -m scripts.seed --stage=month_end

# Option B: Re-ingest or force-rechunk rules corpus manifests independently
uv run python -m scripts.ingest_rules --manifest tests/fixtures/rules_corpus/manifest.yaml

# Optional: Regenerate synthetic bill JPEGs, eval images, and voice manifest in data/demo_media & data/eval
uv run python -m scripts.gen_bill_images

# Optional: Re-export OpenAPI schema JSON for frontend TypeScript typegen
uv run python -m scripts.export_openapi --out ../frontend/openapi.json
```

### 4. Build or Run the Frontend

From `frontend/` (`npm run ...` works directly against `frontend/package.json`; `pnpm` uses `frontend/pnpm-lock.yaml`):

```bash
cd frontend
npm install

# Build static production assets into frontend/dist/ (served by FastAPI at /)
npm run build
```

For Vite hot-reload during frontend development (proxies `/api`, `/sandbox`, `/health`, `/ready` to `http://localhost:8000` on port `5173`):

```bash
cd frontend
npm run dev
```

### 5. Start the Backend Server

```bash
cd backend

# Production / single-host mode (API + Sandbox + BackgroundWorker + built frontend/dist SPA)
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000

# Development mode with auto-reload
uv run uvicorn app.main:app --reload --port 8000
```

Verify liveness and readiness probes:
- `GET http://localhost:8000/health` → `{"status":"ok"}`
- `GET http://localhost:8000/ready` → checks PostgreSQL connectivity, `alembic_version`, and `worker_heartbeat` freshness

### 6. Demo & Judge Tour Usage

Once FastAPI is running on `http://localhost:8000`:

- **Judge Tour (`http://localhost:8000/`):** Opens `JudgeLandingPage`, featuring a 6-step guided walkthrough (Clients Overview, `P6` HSN 28% vs 18% catch, `S2` E-Way Bill sandbox issuance, IMS/2B reconciliation & `P2` nudge savings, Rule 88A GSTR-3B set-off & typed filing, and Vernacular Chat Simulator + Rules Q&A) with one-click demo authentication.
- **Seeded Login Accounts (`http://localhost:8000/login`):**
  - **Accountant 1 (3 MSME clients):** `ca@demo.munimai.local` / `demo-ca-pass` (`DEMO_ACCOUNTANT_PASSWORD`)
  - **Accountant 2 (1 MSME client):** `ca2@demo.munimai.local` / `demo-ca-pass`
  - **Demo Admin (Demo Panel `/app/demo` & Rules Admin `/app/rules-admin`):** `admin@demo.munimai.local` / `demo-admin-pass` (`DEMO_ADMIN_PASSWORD`)

---

## Testing & Quality Checks

### Backend (`cd backend`)

> **Note:** If `DATABASE_URL` is not already set in your environment, `tests/conftest.py` defaults to `postgresql+psycopg://munim:munim@localhost:5433/munim_test`.

```bash
# Run full test suite (unit, Hypothesis property tests, Phase 1–3 integration, INV-01..15, Golden E2E)
uv run pytest

# Run tests with line coverage report (configured in pyproject.toml)
uv run pytest --cov=app --cov-report=term-missing

# Static type checking (strict mode enforced on app/domain/)
uv run pyright

# Linting and formatting checks
uv run ruff check .
uv run ruff format --check .
```

### Frontend (`cd frontend`)

```bash
# Unit & UI tests (Vitest + jsdom + @testing-library/react)
npm test

# TypeScript typecheck & ESLint
npx tsc --noEmit
npm run lint

# Regenerate API TypeScript definitions from backend OpenAPI schema
cd ../backend && uv run python -m scripts.export_openapi --out ../frontend/openapi.json && cd ../frontend && npm run types
```
