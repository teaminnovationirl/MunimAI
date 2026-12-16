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
- [ ] 4. UI polish (frontend-design): story-driven judge landing, humanised agent feed, chat autoscroll.
- [ ] 5. E2E: Playwright specs in `frontend/e2e/` (golden flow) + `backend/scripts/smoke.py` for the live URL.
- [ ] 6. GitHub Actions CI (backend with Postgres service, frontend lint/test/build).
- [ ] 7. README for judges (live link, screenshots, architecture, metrics, how to run, tests).
- [ ] 8. PPT update with screenshots + measured numbers (new file in docs/).
- [ ] 9. Final verification gate, PROGRESS.md, push, give the user the submission checklist.

## Things only the user can do

- Put the Gemini key in `D:\munimai\.env` as `LLM_API_KEY=...` (never paste it in chat).
- Create a Hugging Face write token and put it in `D:\munimai\.env` as `HF_TOKEN=...` (for deploy script).
- Record the demo video (script: munim_PLAN.md Section 17.1) and fill the submission form.

## Session log

- Session 1: baseline verified; CSP font fix; this handoff created.
