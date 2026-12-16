# AGENTS.md: MunimAI (Autonomous Solo Build — D: Drive Only)

## 1. Execution Mode (Overrides munim_PLAN.md Section 0, 19.2, and Appendix F)
- You are running in **fully autonomous, one-shot solo mode** inside Google Antigravity on Windows.
- **DO NOT pause for approval, DO NOT enter read-only plan mode, and DO NOT ask clarifying questions.** Make the safest engineering decision consistent with `munim_PLAN.md`, log it in `docs/DECISIONS.md`, and keep going until all P0 phases and the full Section 16 Golden Scenario pass.
- **Specification file:** Read `munim_PLAN.md` (or `PLAN.md` if renamed) in full chunks so you do not miss any section or appendix. **NEVER edit `munim_PLAN.md`.**
- **Ignore legacy Claude files:** If `munim_CLAUDE.md` or `CLAUDE_CODE_PLANNING_PROMPT.md` exist in `D:\munimai`, **IGNORE them completely**. Do NOT follow `CLAUDE_CODE_PLANNING_PROMPT.md`'s "do not build" instruction, and ignore all Claude Code plugin instructions in `munim_PLAN.md` Section 0.2 (`superpowers`, `backend-design`, `pr-review-toolkit`, `security-guidance`, `frontend-design`, Context7). Follow `.agents/rules/autonomous-build.md` instead.
- **No GitHub remote, PRs, branches, or git worktrees are required.** Work directly inside `D:\munimai`.

## 2. CRITICAL: D: Drive Only Policy (C: Drive Is Critically Full)
- **NEVER write caches, packages, virtualenvs, temp files, or database files to `C:`.**
- At the very start, create these directories and export these environment variables in **every** shell command/session:
  - `UV_CACHE_DIR=D:\munimai\.caches\uv`
  - `UV_PYTHON_INSTALL_DIR=D:\munimai\.caches\uv-python`
  - `PIP_CACHE_DIR=D:\munimai\.caches\pip`
  - `RUFF_CACHE_DIR=D:\munimai\.caches\ruff`
  - `PNPM_HOME=D:\munimai\.caches\pnpm`
  - `PNPM_STORE_DIR=D:\munimai\.caches\pnpm-store`
  - `NPM_CONFIG_CACHE=D:\munimai\.caches\npm`
  - `TEMP=D:\munimai\.tmp`
  - `TMP=D:\munimai\.tmp`
- Keep Python virtualenv at `D:\munimai\backend\.venv` and Node modules at `D:\munimai\frontend\node_modules`.
- **Database Storage Check (run before starting Postgres):**
  1. Check free space on `C:` and check available tools (`psql`, `initdb`, `pg_ctl`, `docker`, `python`, `uv`, `node`, `pnpm`).
  2. If local PostgreSQL binaries (`initdb` / `pg_ctl`) are installed, initialize a dedicated cluster on D: (`initdb -D D:\munimai\.pgdata -U munim --encoding=UTF8`) and start it on port `5432` with `pg_ctl -D D:\munimai\.pgdata -l D:\munimai\.tmp\pg.log start`.
  3. Only use Docker (`docker-compose.yml`) if `C:` has >= 5 GB free OR Docker's WSL disk is already on `D:`. When using Docker, always bind-mount `D:\munimai\.pgdata:/var/lib/postgresql/data` (never an anonymous volume on `C:`).
  4. If neither local Postgres nor safe Docker space is available, download the official EDB Windows PostgreSQL portable zip binaries into `D:\munimai\.tools\pgsql` and initialize `D:\munimai\.pgdata` there so `C:` is untouched.
  5. `pgvector` is P1 (P0 rules Q&A uses Postgres full-text search `tsvector`). Only execute `CREATE EXTENSION IF NOT EXISTS vector;` if the extension is installed on the Postgres server; otherwise defer the vector column/index and record that in `docs/DECISIONS.md`.

## 3. Scope for This Autonomous Run: Complete P0 End-to-End
Build all **P0 features** from `munim_PLAN.md` Section 1.4 in sequence (Phases 0 -> 1 -> 2 -> 3 -> 4 P0) running end-to-end with zero external API keys (`LLM_MODE=mock`, `SPEECH_PROVIDER=mock`, `CHANNELS_ENABLED=web_sim`):

1. **Phase 0 (Foundations):**
   - Repo layout (`backend/`, `frontend/`, `data/`, `docs/`), `pyproject.toml`, `.env.example`, `.env` (auto-generated dev defaults), `.gitignore`, `Makefile`, `docker-compose.yml`.
   - `app/core/`: pydantic-settings config, injectable `app.core.clock` (`app_clock` table + test override, IST logic, UTC storage), `structlog` JSON logging with secret/OTP/phone redaction, `application/problem+json` error handlers, `/health`, `/ready`.
   - Synchronous SQLAlchemy 2.0 (`postgresql+psycopg://`) + Alembic baseline migration for all Section 7.5 tables (including `sandbox` schema, `audit_log` append-only trigger, `outbound_messages` approval CHECK, `include_object` filter excluding LangGraph checkpoint tables).
   - Pure `backend/app/domain/` (tests first, Pyright strict, >= 95% coverage): `gstin`, `states`, `money`, `periods`, `taxmath`, `invoice_no`, `setoff` (Rule 88A + Hypothesis brute-force optimality test), `eway_rules`, `due_dates`, `rates`, `states.py` transition tables.
   - Seed files (`data/seeds/*` from Appendix B and Section 16.1), fixture rules corpus (`backend/tests/fixtures/rules_corpus/`), and idempotent `backend/scripts/seed.py`.
   - Cookie auth (`argon2-cffi`, `itsdangerous`), CSRF double-submit, `authorize_business` (IDOR returns 404), hash-chained `audit_log` + verifier, Postgres `SKIP LOCKED` job worker + per-business advisory lock + scheduler + `run_jobs_until_idle()`.
   - Sandbox skeleton (`/sandbox` with `X-Sandbox-Key`) + `GstnClient` over HTTP.
   - Vite + React + TypeScript strict + Tailwind + TanStack Query + OpenAPI-generated types (`frontend/src/api/schema.d.ts`) + self-hosted Noto Sans (`en`, `kn`, `hi`) + Login & layout.

2. **Phase 1 (Bill Capture & Simulator):**
   - Channel gateway, Web Chat Simulator adapter & `/api/v1/sim/*` routes, inbound dedupe, conversation router (deterministic first + multilingual keyword fallback classifier), credential guard (INV-04).
   - i18n catalog (`app/i18n/messages.{en,kn,hi}.yaml`) with key/placeholder/20-char button length checks.
   - LLM gateway (`mock`, `record`, `replay`, schema validation, INV-01 number post-checker with Kannada/Devanagari digit normalization and template fallback).
   - `backend/scripts/gen_bill_images.py` generating synthetic bills in `data/demo_media/` and `data/eval/` (including blurry + clean P7).
   - LangGraph capture graph (quality gate, sha256 dedupe, vision extraction, normalization, validation V001-V020, confidence confirm interrupt, persist, owner reply, dispatch suggestion).
   - Frontend: Clients Overview (sorted by urgency score), Bills list + side-by-side Review Drawer (zoom/rotate, live GSTIN validation, findings + citation popovers, B2C summary form), 3-column Chat Simulator with "What MunimAI did" agent feed.

3. **Phase 2 (ITC Reconciliation, Nudges, Approvals & Demo Panel):**
   - IMS & GSTR-2B sync via `GstnClient`, pure matching engine (`domain/matching.py`: exact, fuzzy, GSTIN slip) + all Section 8.2.3 categories/amounts, `recon_daily` + nudge timing (8th of M+1).
   - Supplier nudge drafting with INV-01 post-check + template fallback, approvals service (compare-and-set, expiry, `execute_approval` + transactional outbox), owner approval buttons, supplier/transporter simulator inboxes.
   - Frontend: Reconciliation tab, Approvals Inbox, Demo Panel (IST clock +1h/+1d, presets, reset, supplier upload, generate GSTR-2B, LLM mode, job queue/DEAD jobs view), demo autopilot.

4. **Phase 3 (E-Way Bill Readiness):**
   - Sandbox EWB routes (`/sandbox/ewb/v1/distance`, `/generate`) + `EwbClient` over HTTP.
   - Dispatch graph (slots, invoice matching, validations E001-E013, NIC-shaped JSON, approval, sandbox submission returning 12-digit `9...` EWB number, transporter message with approval ID, expiry reminder at `valid_upto - 4h`).
   - Frontend: E-way Bills tab (validations, read-only JSON preview & download, SANDBOX badge, Mark Delivered).

5. **Phase 4 (Rules Q&A, Returns & Golden E2E):**
   - Rules corpus ingestion (`scripts/ingest_rules.py` on fixture corpus + manifest), FTS retrieval (`websearch_to_tsquery`), quote-verified answering (`rag/verify.py`), NO_SOURCE escalation to accountant.
   - GSTR-1 & GSTR-3B builders, Rule 88A set-off matrix, GSTR-2B vs draft reconciliation display, JSON/CSV exports, accountant approve + typed-confirmation sandbox filing (`FILE GSTR1 2026-11`, `FILE GSTR3B 2026-11`), owner text month-end summary.
   - Frontend: Rules Q&A tab, Returns tab (set-off matrix, typed filing dialog, exports), Audit tab (Chain Verified badge), Judge Landing page (`/`) with 6-step tour.
   - Full Section 16 Golden E2E test suite (`backend/tests/golden/`) passing with exact numbers.

**Explicitly deferred (P1/P2 cut list):** Real WhatsApp Cloud API live calls, Bhashini/Sarvam live speech, pgvector HNSW embeddings, TDS watchlist, Playwright E2E, PDF export, multi-page pHash dedupe, cloud deploy. Keep clean adapter interfaces and mocks per INV-11.

## 4. Non-Negotiable Invariants (munim_PLAN.md Section 2)
- **INV-01:** Deterministic code computes all numbers; LLM text numbers are post-checked (fallback to template on failure).
- **INV-02:** Third-party side effects run ONLY inside `execute_approval` on an `APPROVED` approval with matching `payload_sha256`. DB CHECK blocks unapproved `SUPPLIER`/`TRANSPORTER` outbound rows.
- **INV-03:** Government systems are simulated only (`GstnClient`/`EwbClient` over HTTP to `/sandbox`). Zero real GSTN/IRP/NIC URLs or government branding.
- **INV-04:** Never ask for, store, or log portal passwords or OTPs. Redact to `[REDACTED]`, warn owner, write audit entry.
- **INV-05:** Cited or silent for every rule-dependent output; unverified badge + disclaimer when `verified=false`; NO_SOURCE escalates to accountant.
- **INV-06:** Money is integer paise (`int` / `BIGINT`); rates are basis points (`18% = 1800`). No floats in money paths.
- **INV-07:** Business time ONLY from `app.core.clock` (IST business logic, UTC storage).
- **INV-08:** `authorize_business(actor, bid)` on every business-scoped route; return 404 for foreign IDs; IDOR tests.
- **INV-09:** Audit every state change in the same transaction; `audit_log` append-only (DB trigger) and hash-chained per business.
- **INV-10:** Idempotent inbound messages, jobs (`dedupe_key`), approvals (CAS on `PENDING`), and outbound sends.
- **INV-11:** Runs end-to-end with zero external keys (`LLM_MODE=mock`, `SPEECH_PROVIDER=mock`, `CHANNELS_ENABLED=web_sim`).
- **INV-12 / INV-13:** Secrets in `.env` only (gitignored); synthetic data only (`data/private/` gitignored).
- **INV-14:** No silent failures (`E722`, `BLE001`, `S110` enabled in ruff; no bare `except:` or `except Exception: pass`).
- **INV-15:** Allow-list check on outbound third-party numbers (`ROUTED_TO_SIM` otherwise).

## 5. Windows Environment Defaults
- Create `.env` from `.env.example` automatically with working local values:
  - `APP_ENV=dev`, `DEMO_MODE=true`, `APP_BASE_URL=http://localhost:8000`
  - `SECRET_KEY=dev-munimai-secret-key-change-in-prod`
  - `DATABASE_URL=postgresql+psycopg://munim:munim@localhost:5432/munim`
  - `SANDBOX_BASE_URL=http://localhost:8000/sandbox`, `SANDBOX_API_KEY=dev-sandbox-key`
  - `DEMO_ADMIN_TOKEN=dev-admin-token`
  - `DEMO_ACCOUNTANT_PASSWORD=demo-ca-pass`, `DEMO_ADMIN_PASSWORD=demo-admin-pass`
  - `DEMO_SEED_STAGE=month_end`
  - `LLM_MODE=mock`, `SPEECH_PROVIDER=mock`, `CHANNELS_ENABLED=web_sim`
- Do not fail if `make`, `ffmpeg`, or `gitleaks` are unavailable on Windows; invoke `uv run ...` and `pnpm ...` directly.
