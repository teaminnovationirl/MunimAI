# MunimAI Architecture (P0 Autonomous Build)

## Overview

MunimAI is a split-trust GST, ITC reconciliation, E-Way Bill readiness, and returns preparation copilot built on a strict separation between deterministic statutory computation, AI orchestration, and isolated sandboxed government simulation.

- **MunimAI prepares:** OCR extraction, line-item rate validation (`V001`–`V020`), E-Way checks (`E001`–`E013`), ITC matching, Rule 88A set-off, and GSTR-1/3B draft preparation.
- **The business owner decides:** Multilingual chat (`en`, `kn`, `hi`) confirmations, supplier nudge approvals, and E-Way dispatch approvals via Web Simulator or WhatsApp allow-listed webhook.
- **The accountant files:** Client triage workspace, review drawer, GSTR-2B variance analysis, typed-confirmation sandbox filing, and hash-chained audit verification.

## Backend Boundaries (`backend/app/`)

- **`domain/` (Pure Statutory Engine):** Zero framework/DB/network imports; all money in integer paise (`int`/`BIGINT`) and rates in basis points (`bp`). Covers `gstin`, `state_codes`, `money`, `periods`, `taxmath`, `invoice_no`, `setoff` (Rule 88A), `matching`, `eway_rules`, `due_dates`, `rates`, and `states` transition tables.
- **`core/`:** `config` (pydantic-settings), injectable `clock` (`app_clock` IST business clock with UTC storage), `security` (`argon2-cffi`, `itsdangerous`, double-submit CSRF, INV-04 OTP/password redaction), hash `ids`, RFC 9457 `application/problem+json` error handlers, and `structlog` JSON logging with redaction.
- **`db/` & `migrations/`:** Synchronous SQLAlchemy 2.0 (`postgresql+psycopg://`) + Alembic `0001_baseline` including `audit_log` append-only triggers, `outbound_messages` third-party approval CHECK (`INV-02`), and `rules_chunks` PostgreSQL `TSVECTOR` + `GIN` index.
- **`sandbox/` & `integrations/`:** In-process `/sandbox/*` FastAPI routes authenticated via `X-Sandbox-Key` storing state in PostgreSQL schema `sandbox`. Business services communicate exclusively over HTTP via `GstnClient` and `EwbClient` (`INV-03`).
- **`agents/graphs/` & `conversation/`:** Stateful LangGraph workflows (`capture`, `dispatch`, `month_end`) backed by PostgreSQL `PostgresSaver` checkpointer (`checkpoints` excluded from Alembic diffs).
- **`rag/`:** `websearch_to_tsquery` effective-dated FTS retrieval, strict 8–40 word verbatim chunk quote verification (`verify.py`), structured rate/E-Way lookups, and automatic `NO_SOURCE` escalation to accountant (`INV-05`).
- **`services/` & `jobs/`:** PostgreSQL `SKIP LOCKED` worker + advisory per-business locks + IST scheduler running idempotent jobs (`process_inbound`, `run_capture`, `resume_graph`, `recon_daily`, `fetch_gstr2b`, `draft_nudges`, `execute_approval`, `send_outbound`, `expire_approvals`, `eway_expiry_reminder`, `build_returns`, `month_summary`).

## Frontend (`frontend/src/`)

- React 19 + TypeScript strict + Vite + Tailwind + TanStack Query + generated OpenAPI types (`src/api/schema.d.ts`).
- Self-hosted Noto Sans (`latin`, `kannada`, `devanagari`) and Plus Jakarta Sans fonts via `@fontsource`.
- Features: `judge/` (`JudgeLandingPage`), `clients/` (`ClientsOverviewPage`, `ClientWorkspacePage`), `simulator/` (`SimulatorPage`), `recon/` (`ReconTab`), `eway/` (`EwayTab`), `returns/` (`ReturnsTab`), `rules/` (`RulesTab`, `RulesAdminPage`), `approvals/` (`ApprovalsPage`), `demo/` (`DemoPanelPage`), and `audit/` (`AuditTab`).
