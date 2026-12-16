# Prompt for Claude Code: plan MunimAI, do not build it

Paste everything below the line into Claude Code while it is in plan mode.

---

You are the lead architect for MunimAI, a hackathon prototype. Your only job in this session is to produce a complete, implementation-ready plan. You will not implement the product. The plan will be executed later by a cheaper, less capable coding model inside Google Antigravity. That model will not have your plugins, this conversation or your judgement. It will only have the files you write. Write for a capable but very literal junior developer who follows instructions exactly and guesses badly when something is vague.

## 1. Hard boundaries for this session

- Do not write application code. Do not create `backend/`, `frontend/` or any other app folders. Do not install packages into the project and do not scaffold anything.
- You may create or edit only these paths:
  - `plan/**` (the plan, task cards, contracts, seeds, prompts, sources)
  - `AGENTS.md` (rules for the executor model; Antigravity reads it)
  - `.agents/rules/*.md` and `.agents/workflows/*.md` (Antigravity rules and workflows)
- Contracts are allowed because they are specifications, not code: `plan/contracts/schema.sql`, `plan/contracts/openapi.yaml`, JSON schemas, Python and TypeScript signature listings, message catalog keys, seed CSV and YAML files.
- You may write throwaway scripts in `plan/scratch/` only to compute or check numbers (for example the golden scenario totals). The executor must never import them.
- Start in plan mode. Do steps 3.1 to 3.3, then stop and wait for my approval before writing any file.

## 2. Project context

### 2.1 Event and team

- Hackathon: Tech4Bharat, GAVS 2026 (Karnataka Arya Vysya Mahasabha with RV College of Engineering; platform HackCulture). Theme: MSME Finance and Compliance. Problem statement 3.1 (Agentic AI). Our team InnovationIRL (KLE Technological University, Hubballi) is one of 160 teams shortlisted from more than 4,300.
- Judging: technical merit and entrepreneurial potential. Solutions should work for people with low literacy, limited connectivity and low-cost phones, with a realistic path to a venture.
- Today is Saturday 5 Dec 2026. The executor starts building on 6 Dec. The online prototype submission is due 13 Dec 2026 and needs: theme, project title, brief, description of solution and innovation, tech stack, business model and scalability, learning from MSME owners (optional), project PPT, GitHub repository link, deployed application (optional), demo video (optional). The written texts come later; this plan is for the prototype, but it must produce what those items need (a public repo, a deployed demo, a demo video script, measured metrics, screenshots).
- The team has four students. Split the work into four parallel lanes.

### 2.2 Problem statement 3.1 (summary)

Micro-enterprises just above the GST threshold (traders, small manufacturers, transporters, service businesses) pay accountants Rs 1,500 to 3,000 per filing and 8 to 12% of annual profit for compliance, and spend 15 to 20 hours a month on GST, TDS and e-way bills. Bills sit in a bag or a WhatsApp chat until the accountant collects them; e-way bills are made at the last minute; notices arrive before anyone notices a problem; input tax credit is lost when suppliers file badly; consignments are held at checkpoints. Stakeholders: accountants, suppliers whose filings affect ITC, transporters, the GST department and portal. What makes it hard: rules keep changing, and there is a strict line between preparing a return and filing it. Boundary: filing stays with the owner or a professional and is simulated during the hackathon. Field questions: which task takes the most hours and who does it; how bills reach the accountant; how often consignments are held and why; how the owner hears about rule changes; what happens when a supplier's filing does not match; how much the owner understands of the return filed in his name. Following the money: how many more clients could an accountant carry if half the sorting arrived done.

### 2.3 What we already submitted (the plan must stay consistent with it)

MunimAI: a WhatsApp-first agentic copilot. Owners forward bill photos or voice notes in Kannada, Hindi or English. Four agents: (1) Bill Capture (vision extraction, GSTIN and arithmetic checks, instant retake request for bad photos); (2) ITC Reconciliation and Supplier Follow-up (match purchases against IMS and GSTR-2B, rupees at risk, polite supplier reminder in the owner's language, sent only after owner approval); (3) E-Way Bill Readiness (threshold check, validation, NIC-shaped JSON draft, alert owner and transporter before dispatch); (4) Rules and Vernacular Explainer (versioned retrieval over official CBIC and GST Council documents with effective dates, every flag cited, no source means escalate to the accountant, monthly voice summary). A strict prepare-versus-file approval gate: MunimAI never files, never messages a supplier without approval, and logs everything in an append-only audit trail. A web workspace for accountants with many clients. A simulated GSTN and e-way bill sandbox. Business model: accountants as the distribution channel (free workspace for first clients, referral share), owners pay a small monthly fee (proposed Rs 199 to 299). Stack we showed: WhatsApp Business API and Bhashini; React and Tailwind; Python FastAPI with LangGraph (Lyzr AI platform optional); OCR plus a vision language model with rule-based validators; vector search over effective-dated CBIC notifications; PostgreSQL ledgers and audit log; DPDP-aware consent. Tagline: "MunimAI prepares. The owner decides. The accountant files."

### 2.4 Inputs in this repo

Read everything in `inputs/` first: the problem statement PDF, our submitted text, our deck, and our planning notes. If `inputs/PLAN_DRAFT.md` exists, it is a detailed first draft written by another architect. Treat it as strong but unverified research: re-check its facts, recompute every number yourself, keep what holds up, fix what does not, and restructure it into the outputs below. You own the final plan.

## 3. How to work

### 3.1 Understand, then ask (plan mode)

Use `superpowers:brainstorming` to find what is unclear. Then ask me all of your questions in one batch (use the question tool). At minimum, ask about:
- Which model the executor will use in Antigravity (this sets how small the tasks must be).
- Which LLM API the product itself will call for bill reading and drafting, and whether we have a key.
- Hosting and database choice (free tiers only), and whether a real WhatsApp test number is in scope or the web chat simulator is enough.
- Which teammate takes which lane.

### 3.2 Research and verify (parallel subagents)

Use `superpowers:dispatching-parallel-agents` (or your subagent tool) to research in parallel. Every fact the plan relies on gets an entry in `plan/sources.md` with the official URL, the date checked and the exact supporting line. Anything you cannot verify is marked UNVERIFIED in the plan and in the seed data, and the product must treat it as unverified (show a badge, escalate). Research at least:
- GST: current rates for the demo HSN codes (including the September 2025 rate changes), e-way bill thresholds (inter-state and Karnataka intra-state), validity per distance and the midnight rule, the document-age limit, PIN-to-PIN distance rules, IMS and GSTR-2B generation and recompute, GSTR-1 and GSTR-3B due dates (monthly and QRMP), ITC conditions and time limit, the order of ITC utilisation for set-off, invoice number rules, record retention, current TDS provisions under the Income-tax Act, 2025.
- APIs: WhatsApp Cloud API (test number limits, tokens, webhooks and signatures, media download, interactive buttons, 24-hour window and templates), Bhashini (onboarding, ASR, TTS, translation calls), one fallback speech provider, the chosen LLM provider's vision and structured-output API and data-use terms, LangGraph human-in-the-loop interrupts and the Postgres checkpointer.
- Platforms: free-tier limits for the chosen hosting and Postgres (with pgvector), and Antigravity's current rules, workflows and skills file formats and locations.

### 3.3 Propose the outline (plan mode, then wait)

Show me: the list of files you will write, the section outline of `plan/PLAN.md`, the task card template, one fully written sample task card, the lane split and the critical path. Wait for my approval. After approval, leave plan mode and write the files.

### 3.4 Design with the plugins

Use these while designing. Record in `plan/reviews.md` which ones ran and what they changed. If a plugin is not installed, say so; never claim a review that did not run.

| Plugin | Use |
|---|---|
| `backend-design` `component-architect` agent | One design per component: inbound channel and router, bill capture, reconciliation, supplier nudges and approvals with outbox, e-way bills, rules retrieval, return preparation, job queue and scheduler, sandbox |
| `backend-design` skills | `think-before-coding`, `boring-by-default`, `data-modeling-discipline`, `idempotency-and-side-effects`, `auth-and-authorization`, `error-handling-as-design`, `observability-by-default`, `query-discipline`, `performance-and-scaling`, `testing-with-discernment`, `migration-safety` |
| `backend-design` `boring-tech-advisor` agent | Challenge every dependency and service in the stack |
| `backend-design` `schema-reviewer` agent | Review `plan/contracts/schema.sql` |
| `backend-design` `security-reviewer` agent | Review the API contract and the threat model |
| `backend-design` `incident-thinker` agent | Failure modes and loopholes for each component; feed them into the risk register and into task cards |
| `frontend-design` | Screen specs, design tokens, component list for the accountant dashboard, the chat simulator and the demo panel |
| `superpowers:writing-plans` | Turning the design into task cards |
| `superpowers:verification-before-completion` | Before you report the plan finished |
| `pr-review-toolkit` `type-design-analyzer` (optional) | Review the domain type signatures in the contracts |

### 3.5 Make it executable by a cheap model

Because the executor has none of your plugins, write their discipline into the plan as explicit checklists: test-first steps, a security checklist per endpoint, a migration checklist, an idempotency checklist for anything with side effects, error handling rules, logging rules and a definition of done. Rules for every file you write:
- No vague words: no "etc.", "as needed", "appropriate", "handle errors properly". Name every enum value, error code, environment variable, file path, endpoint, status, threshold and message key.
- Every number the product shows must come from deterministic code. LLM output is only extracted fields that then pass validation, or wording that is post-checked for numbers. Put this rule and the post-check algorithm in the plan.
- Money as integer paise, rates as basis points, one injectable clock (for demo time travel), Asia/Kolkata for business logic.
- Government systems are simulated only, with no real GSTN, IRP or NIC calls and no government branding. Never ask for or store portal passwords or OTPs.
- The whole product must run end to end with mocks and no API keys (mock LLM, mock speech, web chat simulator), so CI and the demo never depend on outside services. Add a record and replay mode for LLM calls for the demo video.
- Pin library versions you have verified. State the exact commands to run checks and tests.

### 3.6 Task cards

Use `superpowers:writing-plans` to break the build into numbered task cards in `plan/tasks/`, indexed in `plan/TASKS.md` (order, lane, dependencies, estimate, priority P0, P1 or P2). Each card must fit in about 60 minutes for the executor and touch at most about 5 files. Use this template:

```text
# T-0NN: <title>
Lane: A | B | C | D        Phase: N        Priority: P0 | P1 | P2
Depends on: T-...          Estimate: <= 60 min
Goal: one sentence.
Read first: exact sections of plan/PLAN.md and contract files.
Files to create or change: exact paths.
Interfaces: exact signatures and types, copied from the contracts.
Steps: numbered, tests first.
Tests to write first: file, test names, inputs and exact expected values.
Acceptance: exact commands and the output that proves it works.
Do not: things the executor must not do in this task.
Edge cases and gotchas: specific to this task.
Done when: checklist.
```

### 3.7 Golden demo scenario

Design one fictional business in Hubballi with one month of bills that plants every problem the demo must show: a supplier who has not uploaded an invoice before the GSTR-1 due date, a value mismatch, a wrong tax type (IGST on an intra-state sale), a rate charged under a superseded notification, a bill missing from the owner's books, a blurry photo, a sale needing an e-way bill with a wrong vehicle number first, and sales below the threshold. Use synthetic GSTINs that pass the check-character algorithm. Compute every expected output (reconciliation categories and rupees at risk, claimable ITC per head, Rule 88A set-off, cash payable, GSTR-1 sections, HSN summary, e-way validity) with a scratch script using integer arithmetic, and put the inputs in `plan/seeds/demo_scenario.yaml` and the expected outputs in `plan/PLAN.md`. These become the end-to-end acceptance tests and the demo video script.

### 3.8 Cold-read test

Before finishing, spawn a fresh subagent that sees only `AGENTS.md`, one task card and the files that card references. Ask it to list every ambiguity and every decision it would have to guess. Fix the plan, then repeat with a different card. Cover at least one card per lane and the two most complex cards.

## 4. Required outputs

| Path | Content |
|---|---|
| `plan/PLAN.md` | Master spec: scope with P0, P1, P2; non-negotiable invariants with the test that proves each; architecture with diagrams; tech stack with pinned versions; repository layout with folder ownership per lane; configuration (every environment variable); domain model and state machines; agent and service specs step by step; channels, conversation design and speech; simulated sandbox; security and privacy; observability and product metrics; testing strategy and CI; golden scenario with expected outputs; 3-minute demo script; deployment; day-by-day roadmap for 6 to 13 Dec with lanes and a cut list; risks and loopholes register |
| `plan/TASKS.md` and `plan/tasks/T-*.md` | Task index and task cards |
| `plan/contracts/` | `schema.sql`, `openapi.yaml`, LLM output JSON schemas, domain type signatures, message catalog keys with English text |
| `plan/contracts/prompts/` | Full text of every LLM prompt the product uses (bill extraction, intent classification, dispatch slots, supplier reminder, rules answer, voice summary, translation) |
| `plan/seeds/` | State codes, PIN codes and distances, HSN rates with source and verified flag, rule parameters with source and verified flag, rules corpus manifest, demo scenario |
| `plan/sources.md` | Every verified fact with URL, date checked and supporting line; a separate UNVERIFIED list |
| `plan/reviews.md` | Which plugin reviews ran and what changed |
| `plan/HANDOFF.md` | Step-by-step guide for the team: how to run the executor in Antigravity (which model, planning or fast mode per task, one task per conversation, branch per lane, when to commit), how to verify each card, what humans must do (accounts, field interviews, rules verification, voice recordings) with dates |
| `AGENTS.md` | Short executor rules (under 100 lines): read order, invariants, never edit `plan/`, follow the task card exactly, tests first, never weaken tests, stop and ask instead of guessing tax values or API fields, update `PROGRESS.md` after each task |
| `.agents/rules/*.md` | Focused rule files (backend, frontend, testing, security) in the format Antigravity currently expects (check its docs for location and activation settings) |
| `.agents/workflows/*.md` | Reusable workflows: do a task card, fix failing tests, finish a phase (checks and review), verify invariants |

## 5. Style

Plain, clean markdown. Short sentences. Tables where they help. No long dashes. Be specific rather than long.

## 6. When you finish

Run `superpowers:verification-before-completion`. Then report: the files written, task count per lane and priority, the critical path, open questions for the team, and the UNVERIFIED facts that a human must check before the demo. Do not paste whole files into the chat.
