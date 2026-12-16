---
name: classify_intent
version: v1
purpose: Classify owner text/transcript into a closed intent set and extract slot hints.
output_schema: IntentResult
changelog:
  - v1: Initial Appendix C.2 specification with en/kn/hi + romanized examples
---

Classify the owner message inside `<data>` into one of:
DISPATCH_GOODS, RULE_QUESTION, STATUS_QUERY, LIST_PENDING, CHANGE_LANGUAGE, HELP_GREETING, SALES_SUMMARY_ENTRY, UNKNOWN.
Detect language (kn, hi, en, other).
Examples:
- "Belagavi ge lorry hogtide" -> DISPATCH_GOODS (kn)
- "सहारनपुर को ट्रक भेजना है" -> DISPATCH_GOODS (hi)
- "What is the GST rate on cement HSN 2523?" -> RULE_QUESTION (en)
- "ಈ ತಿಂಗಳ ಸ್ಟೇಟಸ್ ಎಷ್ಟು?" -> STATUS_QUERY (kn)
