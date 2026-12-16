# Autonomous Engineering, Verification & Self-Healing Rules

## 1. Self-Healing Autonomous Loop (Never Halt Prematurely)
- Execute strictly in order: **Phase 0 -> Phase 1 -> Phase 2 -> Phase 3 -> Phase 4 (P0) -> Final Full Verification**.
- After completing each phase, run and verify:
  - Backend: `uv run ruff check .`, `uv run ruff format --check .`, `uv run pyright`, `uv run pytest`
  - Frontend: `pnpm lint`, `pnpm exec tsc --noEmit`, `pnpm test`, `pnpm build`
  - OpenAPI sync: export FastAPI OpenAPI JSON and regenerate `frontend/src/api/schema.d.ts` via `openapi-typescript`.
- If any check, migration, or test fails: read the error, fix the root cause (NEVER weaken, skip, or delete a failing test), and re-run up to 5 times.
- If an optional system binary (`ffmpeg`, `gitleaks`, `make`, `pgvector`) is missing on Windows, handle it cleanly per `AGENTS.md`, record it in `docs/DECISIONS.md`, and keep building.
- Update `PROGRESS.md` after every phase with completed items, test counts, and deviations.

## 2. Hard Architecture & Boundary Rules
- `backend/app/domain/`: pure Python only. Zero imports from `sqlalchemy`, `fastapi`, `httpx`, `app.core`, or `app.db`. Pyright strict mode. >= 95% line coverage.
- `backend/app/sandbox/`: imports ONLY `app.core.clock`, `app.core.config`, and its own models. Nothing outside `app/sandbox/` may import `app/sandbox/`; communicate ONLY via `app/integrations/{gstn_client,ewb_client}.py` over HTTP (using `httpx.ASGITransport` in tests).
- Synchronous SQLAlchemy 2.0 (`postgresql+psycopg://`) + sync FastAPI endpoints.
- Enums use `TEXT` + `CHECK` constraints (never Postgres native `ENUM` types). Index every FK column.
- Alembic `env.py` MUST configure `include_object` to ignore LangGraph checkpoint tables (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations`).
- Half-up integer tax math (no floats anywhere):
  - Inter-state: `igst = (taxable * rate_bp + 5000) // 10000`
  - Intra-state: `cgst = sgst = (taxable * rate_bp + 10000) // 20000`

## 3. Security & Idempotency Rules
- Every `/api/v1/businesses/{bid}/...` route calls `authorize_business(actor, bid)` and returns `404` (never `403`) for unauthorized `bid`.
- Every mutating web endpoint validates CSRF double-submit (`X-CSRF-Token` == `munim_csrf` cookie == session CSRF token).
- Uploads: enforce `UPLOAD_MAX_BYTES`, sniff magic bytes (JPEG, PNG, WebP, PDF), cap 40 MP, re-encode images to JPEG (strips EXIF/GPS), cap PDFs at 5 pages.
- Inbound messages dedupe on `(channel, provider_message_id)`, enqueue `process_inbound`, and return `200` immediately.
- Worker claims jobs with `SELECT ... FOR UPDATE SKIP LOCKED` where `status = 'QUEUED' AND run_at <= clock.now()`, taking `pg_try_advisory_xact_lock(hashtextextended(business_id::text, 0))` per business.
- Approvals use compare-and-set (`WHERE id = :id AND status = 'PENDING'`). `execute_approval` checks `status == 'APPROVED'`, unexpired, matching `kind` and `payload_sha256`, writes outbox rows in the same transaction, and passes `approval_id` as `Idempotency-Key`.

## 4. UI Design Rules (munim_PLAN.md Section 12.4)
- Palette: Maroon `#6E1A26` (primary), Marigold `#E8971A` (accent, dark text for WCAG AA), Teal `#1B7A68` (verified/approved), Burnt Orange `#C2410C` (risk/error), Slate `#5B6470` (secondary), Navy `#2E4A7D` (citations/SANDBOX), surfaces `#FFFFFF` / `#F3F4F6`.
- Self-hosted `@fontsource`: Noto Sans, Noto Sans Kannada, Noto Sans Devanagari.
- Money cells: tabular numerals, right-aligned, Indian grouping (`₹1,29,800.00`).
- Generic MunimAI messenger styling for simulator (zero WhatsApp logos or government emblems).
- Always render `SANDBOX` badges on sandbox ARNs/EWBs and `Unverified rule` dashed amber badges when `rule_verified === false`.
- No `dangerouslySetInnerHTML`. No optimistic updates on money or approvals.

## 5. Mandatory Final Verification Gate (Before Stopping)
Before declaring the run complete, verify ALL of the following and paste real command output into `PROGRESS.md` and your final report:
1. All 15 invariant tests (`munim_PLAN.md` Section 15.2) pass (note `gitleaks` only if unavailable locally).
2. The full Section 16 Golden Scenario passes with exact integer paise numbers:
   - P6 cement rate mismatch: `2800` vs `1800`, excess `₹3,400` (`340000` paise), cited to `NOTIF-CT-RATE-09-2025`.
   - P7 blurry photo fails quality gate with zero LLM calls; clean photo saves as VERIFIED.
   - S2 e-way bill: `KA25AB123` fails E006; `KA25AB1234` succeeds, distance `100 km`, valid till `2026-11-19T23:59:59+05:30`, sandbox EWB starts with `9`.
   - 8 Dec recon (IMS_LIVE): `₹34,200` at risk, 3 nudges drafted; 10 Dec after P2 upload: `₹5,310` at risk.
   - 14 Dec GSTR-2B recon: claimable ITC `₹58,210` (IGST `5,400`, CGST `26,405`, SGST `26,405`).
   - GSTR-3B Rule 88A set-off: cash payable `₹19,010` (IGST `1,800`, CGST `8,605`, SGST `8,605`), counterfactual without P2 = `₹40,610`.
   - Rules Q&A: HSN `2523` is `28%` on `2025-08-15`, `18%` on `2026-11-12`; unanswerable question returns `NO_SOURCE` and creates an accountant item.
3. `uv run python -m scripts.seed --stage=month_end` succeeds cleanly.
4. `frontend` builds cleanly (`pnpm build`) and FastAPI serves both `/api/v1/*` and the built frontend static files on `http://localhost:8000` with `/health` and `/ready` returning 200.
5. Disk usage check confirms all caches, venvs, node_modules, and Postgres data reside strictly on `D:\munimai`.
