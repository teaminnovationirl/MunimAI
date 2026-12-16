# CLAUDE.md (root, auto-loaded every session)

## Start of every session (mandatory, in this order)
1. Read `docs/SUMMARY.md` (under 200 words: what is done, what is next).
2. Only if continuing build work, read `docs/HANDOFF.md` (environment, commands, work queue).
3. Read other docs only when the task needs them. `docs/munim_PLAN.md` is 180 KB: grep headings, read sections.

## Keep these updated (token-saving rules)
- After every finished task: update `docs/SUMMARY.md` (stay under 200 words; replace, do not append
  history) and tick the item in `docs/HANDOFF.md`.
- Deviations go in `docs/DECISIONS.md`; phase history in `docs/PROGRESS.md`.

## Hard rules
- Never add `Co-Authored-By: Claude` or any Claude attribution to commits or PRs.
- Never edit `docs/munim_PLAN.md` (the spec). Project rules: `docs/CLAUDE.md`, invariants INV-01..15.
- Windows box, D: only: dot-source `scripts/dev-env.ps1` before uv/pnpm commands.
- Never commit `.env` or keys. Government systems are simulated only (sandbox).
- Mock mode must keep working with no keys (CI default).
