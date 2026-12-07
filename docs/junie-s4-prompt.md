# S4 — Junie session prompt (staged, 2026-12-07)

Status: staged. Junie is not bundled in this PyCharm 2025.3 free-tier
install and the hackathon's JetBrains trial licence code (All Products
Pack + AI Ultimate, promised by email within 5 business days of the
1 Dec registration) had not arrived as of 2026-12-07. The mandatory
JetBrains gate is already met by S1–S3 + S5; S4 runs as soon as the
licence code lands. Prompt is ready to paste into Junie verbatim.

## Prompt

Review `src/fearless_draft_lab/engine.py` against `docs/RULES.md`.
Focus on `resolve_selection`, `pick_block_reason`, `fearless_blocked_for`
and the pool-ladder methods (`fearless_count_entering`,
`total_unavailable_at_draft`). For each rule in RULES.md that the code
implements, state: the rule, the implementing lines, and whether the
implementation matches. Flag any deviation, missing edge case, or
ambiguity with a concrete scenario (game number, picks/bans so far,
expected vs actual). Do not change any code. End with a ranked list of
the three most valuable tests to add, if any.

## Acceptance check for the S4 output

- Every RULES.md rule is either mapped to code lines or explicitly
  called out as unimplemented.
- Each flagged deviation is reproduced (or refuted) by a failing-then-
  passing test before any code change is accepted.
- The session, its output and the verdict are appended to
  `AI-WORKFLOW-LOG.md` with the Junie model/version noted.
