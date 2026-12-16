# HANDOFF: MunimAI final-day push (read this first in any new chat)

Deadline: **Wed 16 Dec 2026, 23:59 IST** (Tech4Bharat 2026 online submission, PS 3.1).
Goal: a winning submission that reaches the offline final round.
Last updated: 16 Dec 2026 (session 1, Claude Code, Opus 5.5).

## How a new chat should continue

1. Read this file, then `docs/PROGRESS.md` (history) and `docs/DECISIONS.md` (deviations).
2. Only read `docs/munim_PLAN.md` sections a task needs (it is 180 KB; grep its headings).
3. Pick the first unchecked item in "Work queue" below. Update this file after each item.
4. Commit rules: plain messages, **never add a `Co-Authored-By: Claude` trailer** (user rule).
   Remote: https://github.com/teaminnovationirl/MunimAI (branch `main`).

## Environment (Windows dev box, D: only)

- Dot-source the env first in every PowerShell call: `. D:\munimai\scripts\dev-env.ps1`
  (puts `uv`, `pnpm` on PATH and keeps caches/temp on D:).
- Postgres 18 cluster: `D:\munimai\.pgdata`, port **5433**, DBs `munim` and `munim_test` (user/pass `munim`).
- A stale uvicorn from an earlier session may hold port **8000** (cannot be killed from Claude).
  Run your own on **8010**:
  `$env:SANDBOX_BASE_URL='http://127.0.0.1:8010/sandbox'; uv run uvicorn app.main:app --port 8010` (from `backend/`).
- Checks: backend `uv run pytest -q`, `uv run ruff check .`, `uv run pyright`;
  frontend `pnpm exec tsc --noEmit`, `pnpm lint`, `pnpm test`, `pnpm build`.
- Seed: `uv run python -m scripts.seed --stage=month_end` (from `backend/`).
- Demo logins: `ca@demo.munimai.local` / `demo-ca-pass`; admin `admin@demo.munimai.local` / `demo-admin-pass`.

## Status at start of session 1 (verified 16 Dec, 11:25)

- P0 Phases 0 to 4 built (see PROGRESS.md). Backend **84 passed**; frontend tsc clean, **5 passed**, build OK.
- App runs, `/ready` green, judge landing, clients, workspace tabs, simulator all render.
- Gaps found: not a git repo; no Dockerfile/deploy; no live LLM provider (mock only); no E2E tests;
  no CI workflow; agent feed shows raw JSON; landing page is generic; CSP blocked data: fonts.

## Decisions taken with the user (16 Dec)

- Deploy: **Hugging Face Spaces**, Docker SDK, Postgres bundled inside the image, auto-seed `month_end`.
- Live LLM: **Google Gemini** provider behind the existing gateway (`LLM_PROVIDER=gemini`,
  `LLM_MODE=replay_then_live`). Mock stays the default for CI (INV-11). Key only in `.env` / Space secrets.
- Claude updates the PPT as a **new copy** in `docs/`; original pptx kept. User records the video.

## Work queue (in order; tick when done and verified)

- [x] 0. Verify baseline, fix CSP `font-src` (backend/app/main.py).
- [x] 1. Git init, LICENSE, .gitignore/.gitattributes, secret scan, commits. **Push blocked**: local
      GitHub login `Sagar-58` gets 403 on `teaminnovationirl/MunimAI`; user must add Sagar-58 as
      collaborator (or log in as the org account), then `git push -u origin main`.
- [x] 2. Gemini live provider (`backend/app/llm/providers/gemini.py`, 8 respx tests, 92 total pass).
      Live only for `LLM_LIVE_PURPOSES` (default `extract_invoice`); demo sample bills always use
      golden fixtures. Verify a key with `uv run python -m scripts.check_llm` (from backend/).
- [~] 3. `Dockerfile`, `deploy/entrypoint.sh`, `deploy/deploy_hf.py`, `deploy/hf_space_README.md` written.
      Docker Desktop is not running locally, so the image is built by HF. Deploy needs `HF_TOKEN` in
      `.env`, then: `uv run --project backend --with huggingface_hub python deploy/deploy_hf.py`.
      Judges must use the `https://<owner>-munimai.hf.space` URL (the HF page iframe blocks cookies).
- [x] 4. UI polish: judge landing redesigned (tagline hero, Kannada P6 catch, golden ledger, one-click
      deep links), agent feed humanised (`frontend/src/lib/agentFeed.ts` + 4 tests), chat autoscroll.
- [x] 5. E2E: `frontend/e2e/*.spec.ts` (12 specs, all pass) and `backend/scripts/smoke.py` (passes).
      Run: `$env:E2E_BASE_URL='http://127.0.0.1:8010'; $env:PW_CHANNEL='chrome'; pnpm exec playwright test`.
      Found and fixed: recon run ordering (empty case table) and login limiter counting successes.
- [x] 6. `.github/workflows/ci.yml` (backend + frontend + e2e jobs). Not yet run: needs the first push.
- [x] 7. README for judges (screenshots in `docs/screenshots/`, golden ledger, architecture, tests).
      Live demo line says "_added after deployment_": replace it with the hf.space URL after deploy.
- [x] 8. Deck `docs/MunimAI_Tech4Bharat_2026_Final_v2.pptx` (17 slides; original kept). New slides
      12-14 (screenshots, demo month in rupees, test evidence); slide 11 corrected to what runs;
      notes placeholders filled; "NIC JSON schema" claim removed. Rebuild from the original with
      `uv run --no-project --python 3.12 --with python-pptx --with pillow python scripts/build_deck.py`
      and add `--demo-url https://<owner>-munimai.hf.space` once deployed. Render check:
      `.tmp/export-slides.ps1 -Deck <pptx> -OutDir .tmp/deck-v2` (PowerPoint COM).
- [ ] 9. Final verification gate, PROGRESS.md, push, give the user the submission checklist.

## Things only the user can do

- Put the Gemini key in `D:\munimai\.env` as `LLM_API_KEY=...` (never paste it in chat).
- Create a Hugging Face write token and put it in `D:\munimai\.env` as `HF_TOKEN=...` (for deploy script).
- Record the demo video (script: munim_PLAN.md Section 17.1) and fill the submission form.

- Rules rows are seeded `verified=false`, so cement answers show "Unverified rule". A human should
  read Notification 9/2025-CT(Rate) (cement 2523: 28% -> 18% from 22 Sep 2025) and flip the flag in
  `data/seeds/hsn_rates.csv` / `rules_manifest.yaml`, then reseed. Do not flip it without reading.

## Session log

- Session 1: baseline verified; CSP font fix; this handoff created.
- Session 2: README for judges, deck v2 built and render-checked. Local server for checks runs on
  port 8010 (a stale server holds 8000). Full gate re-run at 12:10 IST: all green (see PROGRESS).
  Still waiting on the user for push access and the two keys; item 9 is done except push/deploy.
