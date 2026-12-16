---
title: MunimAI
emoji: 🧾
colorFrom: red
colorTo: yellow
sdk: docker
app_port: 7860
pinned: true
license: mit
short_description: Agentic GST, ITC and e-way bill copilot for Indian MSMEs
---

# MunimAI (Tech4Bharat 2026 prototype)

MunimAI prepares. The owner decides. The accountant files.

This Space runs the full prototype in one container: FastAPI + LangGraph agents, the React
accountant workspace, the owner chat simulator, a simulated GSTN / e-way bill sandbox and a bundled
PostgreSQL seeded with a synthetic Hubballi business at month end.

- Open the app directly (not inside this page's frame): the landing page has one-click demo login.
- All businesses and GSTINs are synthetic. No real government system is ever called.
- Source code: https://github.com/teaminnovationirl/MunimAI
