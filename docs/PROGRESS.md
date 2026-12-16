# MunimAI Build Progress

## Environment & Toolchain Setup
- [x] Created `D:\munimai\.caches\{uv,uv-python,pip,ruff,pnpm,pnpm-store,npm}`, `D:\munimai\.tmp`, `D:\munimai\.pgdata`, `D:\munimai\.tools`.
- [x] Installed `uv` (`0.13.13`), Python `3.12.16`, and `pnpm` (`12.26.0`) strictly on `D:`.
- [x] Initialized dedicated PostgreSQL 18.6 cluster at `D:\munimai\.pgdata` on port `5433` with `munim` and `munim_test` databases.

## Phase 0: Foundations (Completed)
- [x] Repo layout, `pyproject.toml`, `.env`, `.env.example`, `.gitignore`, `Makefile`, `docker-compose.yml`, `CLAUDE.md`, `docs/DECISIONS.md`.
- [x] Pure `app/domain/` modules with strict Pyright (0 errors) and 97% line coverage across 50 unit/Hypothesis tests.
- [x] SQLAlchemy 2.0 models + Alembic `0001_baseline` (`sandbox` schema, `pgcrypto`, append-only `audit_log` trigger, `outbound_messages` CHECK, `include_object` for LangGraph checkpoint tables).
- [x] Cookie auth (`argon2-cffi`, `itsdangerous`), CSRF double-submit, `authorize_business` (IDOR=404), hash-chained audit log + verifier, Postgres `SKIP LOCKED` job worker + advisory locks + scheduler, `/health` & `/ready`.
- [x] Sandbox skeleton (`/sandbox/gstn/v1/*`, `/sandbox/ewb/v1/*`, `/sandbox/admin/*`) + `GstnClient` over HTTP.
- [x] Seed data (`data/seeds/*`, `tests/fixtures/rules_corpus/*`) + `scripts/seed.py` verified at `start`.
- [x] Frontend skeleton (Vite, React, TS strict, Tailwind, self-hosted Noto Sans en/kn/hi, generated `src/api/schema.d.ts`, Login & Layout, 3 Vitest tests, production build).
- Verification: `ruff check`, `pyright`, `pytest` (56 passed), `pnpm lint`, `tsc --noEmit`, `pnpm test` (3 passed), `pnpm build`.

## Phase 1: Bill Capture & Simulator (Completed)
- [x] i18n catalog (`en`, `kn`, `hi`) + validation tests
- [x] LLM gateway (`mock`, `record`, `replay`, post-check) + prompt files
- [x] `scripts/gen_bill_images.py` + `data/demo_media/` & `data/eval/`
- [x] Speech gateway (`mock`) & channel gateway (`web_sim`, `whatsapp_cloud` INV-15 guard)
- [x] Media upload sanitization, validation V001-V020, LangGraph capture graph, conversation router
- [x] Phase 1 API routers (`businesses`, `documents`, `invoices`, `sim`) + Frontend (Clients Overview, Bills Review Drawer, 3-column Simulator)

## Phase 2: ITC Reconciliation, Nudges, Approvals & Demo Panel (Completed)
- [x] Pure `app/domain/matching.py` (exact, fuzzy, GSTIN slip, all Section 8.2.3 categories) + unit tests
- [x] `services/recon.py`, `services/nudges.py`, `services/approvals.py` (CAS + expiry + outbox execution), `services/demo.py` (timeline autopilot)
- [x] Phase 2 API routers (`recon`, `approvals`, `demo`) + integration tests (exact Section 16.3 numbers)
- [x] Frontend `ReconTab.tsx`, `ApprovalsPage.tsx`, `DemoPanelPage.tsx`, regenerated OpenAPI `schema.d.ts`

## Phase 3: E-Way Bill Readiness (Completed)
- [x] `integrations/ewb_client.py` + `services/eway.py` (E001-E013, NIC JSON, expiry reminder)
- [x] `agents/graphs/dispatch.py` + `api/routers/eway.py` + `EwayTab.tsx`
- [x] Phase 3 integration tests (S1/S4 E001, S2 E006->KA25AB1234->EWB 9..., transporter notice, E14 delivery, IDOR=404)

## Phase 4: Rules Q&A, Returns & Golden E2E (Completed)
- [x] `app/rag/` (`ingest`, `retrieve`, `verify`, `answer`) + `scripts/ingest_rules.py` + `api/routers/rules.py`
- [x] `services/returns_gstr1.py` + `services/returns_gstr3b.py` + `agents/graphs/month_end.py` + `api/routers/{returns,audit}.py`
- [x] Frontend (`RulesTab.tsx`, `ReturnsTab.tsx`, `AuditTab.tsx`, `RulesAdminPage.tsx`, `JudgeLandingPage.tsx`, Vitest UI tests)
- [x] Full Section 15.2 `test_invariants.py` + Section 16 Golden Scenario `test_golden_scenario.py`

## Phase 5: Submission Hardening (16 Dec 2026, Claude Code)
- [x] Git repo, MIT licence, `.gitattributes`, secret scan; root `CLAUDE.md`, `docs/SUMMARY.md`, `docs/HANDOFF.md`
- [x] Gemini live provider (`app/llm/providers/gemini.py`), `LLM_LIVE_PURPOSES`, `scripts/check_llm.py`
- [x] Single-container `Dockerfile` (bundled Postgres) + `deploy/deploy_hf.py` for Hugging Face Spaces
- [x] Judge landing redesign, humanised agent feed, chat autoscroll, CSP `font-src` fix
- [x] Fixes: recon runs ordering (empty case table), login limiter counts failures only
- [x] Playwright E2E (12 specs), `scripts/smoke.py`, GitHub Actions CI
- [x] Judge README with screenshots; deck v2 (`docs/MunimAI_Tech4Bharat_2026_Final_v2.pptx`, 17 slides)
- Verification: backend 95 passed (ruff, pyright clean); frontend 9 unit passed, tsc clean, build OK;
  E2E 12 passed against a month_end seed; smoke 6/6 passed.
- Re-verified 16 Dec 12:10 IST after README/deck: same results, plus `ruff format --check` now clean
  (two scripts were unformatted, which would have failed CI).
- Pending (needs user): push access, `HF_TOKEN` + `LLM_API_KEY`, deploy, CI's first run.
