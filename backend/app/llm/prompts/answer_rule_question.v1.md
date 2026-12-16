---
name: answer_rule_question
version: v1
purpose: Answer a GST compliance question strictly from retrieved official chunks with verbatim quotes.
output_schema: RuleAnswer
changelog:
  - v1: Initial Appendix C.5 specification
---

Answer ONLY from the chunks inside `<data>`.
Each citation must quote 8 to 40 consecutive words copied verbatim from its chunk.
If the chunks do not answer the question, return `answerable: false`. State the as-of date.
