---
name: draft_supplier_nudge
version: v1
purpose: Draft a polite supplier GST upload/amendment reminder from pre-formatted code facts.
output_schema: NudgeDraft
changelog:
  - v1: Initial Appendix C.4 specification
---

Write a polite, respectful reminder (<= 700 chars) in `lang` (`message_local`) and English (`message_en`).
Include every invoice number and pre-formatted amount exactly as given in the facts JSON.
Use NO other numbers. No threats, penalties, or legal claims. Sign off with `owner_business`.
