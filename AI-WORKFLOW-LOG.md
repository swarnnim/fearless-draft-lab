# AI Workflow Log — Fearless Draft Lab

Documentation for the hackathon's AI-workflow bonus. Every AI-assisted step
in this project is logged here with dates and tools, truthfully — including
what the AI got wrong and how it was caught.

## Tools used

| Tool | Role in this project |
|---|---|
| Muse (Meta AI agent) | Research, data analysis, code generation, testing, documentation — the primary build agent |
| Riot official rulebooks (via web research) | Source of truth for Fearless rules; AI summarised, human-verifiable citations kept |
| NotebookLM / Gemini / ChatGPT | Planned for presentation polish (deck + demo script) in the submission phase |
| JetBrains PyCharm 2025.3 | IDE workflow for the build phase (mandatory JetBrains tool); S1 setup + test run done 2026-12-06 (see JetBrains sessions below) |

## Log

### 2 Dec 2026 — Research phase
- **Fearless rules verification**: AI research agent read Riot's official
  2025 First Stand rulebook, MSI ruleset, and the 2026 Season Start
  article; produced a simulator-ready state-machine spec with a citation
  for every rule. Items that could not be verified from official sources
  (remade-game Fearless treatment, Soft Fearless rulebook text) were
  flagged UNVERIFIED rather than presented as fact.
- **GRID data inspection**: AI agent cloned the official starter repo
  (sparse checkout), reverse-engineered the event format, and validated
  Fearless pool exhaustion on a real Bo5 before any product code was
  written. Licence constraints (proprietary, hackathon-only, no
  redistribution) were identified and baked into the project layout:
  derived aggregates only, raw files never enter the repo.

### 2 Dec 2026 — Data layer
- AI-written extraction pipeline parsed all 745 series / 1,739 games with
  zero parse failures. Three findings were derived and cross-checked:
  zero repeat picks, zero wasted bans (17,342 bans), first-pick win rate
  rising 54.1% → 66.7% from Game 1 to Game 5, Cloud9 Kia's late-series
  fade. These findings — not assumptions — set the product pitch:
  pool-depth planning.
- **AI error caught by verification**: the first pricing pass labelled
  Blue-side win rate as "first-pick" win rate. Re-deriving slot A from
  each game's draft record showed 2026 First Selection games decouple
  the two (Red held first pick in 244/452 games in 2026). Pricing was
  rebuilt to price both dimensions separately. Lesson kept in the code:
  derive, don't assume.

### 2 Dec 2026 — Skeleton build (this commit)
- AI agent built the full prototype skeleton: draft engine, pool-depth
  planner, tendency engine, Bo5 simulator, backtest, CLI, web UI, and a
  48-test suite. Every claim in the README is backed by a runnable
  command or a test.
- **Backtest before belief**: the core product claim ("deeper pools win
  late games") was tested on all 130 real Bo5s with no-lookahead pools
  before being written into the pitch. Result: 62.7% of decided Game 4s
  (42/67) — a directional signal, reported with sample sizes and the
  strength-confound caveat, not as proof.
- **Parallel-build consolidation**: two AI build passes produced
  overlapping skeletons; they were merged into one canonical
  implementation (the backtest module and its regression tests were
  salvaged from the second pass). Recorded here for honesty.
- Tests caught real bugs during the build (a pricing format error, a
  test-fixture overflow, draft-order anomalies in 2 of 1,723 feed
  records) — each fixed and re-verified, none hidden.

### 2 Dec 2026 — Phase 2 build
- **Strength-adjusted backtest (the premise stress-test)**: AI built a
  no-lookahead Elo layer (sponsor renames folded via GRID team IDs) and
  an IRLS logistic regression, then re-ran the Phase 1 claim with Elo
  controlled, a Game 1 placebo, even-Elo stratification, 5-fold CV, and
  K-sensitivity. **Result: the depth effect does not survive adjustment**
  (pooled +0.023/champion, 95% CI −0.028..+0.075, p=0.37; CV log-loss
  worsens with depth). Player-level specifications (weakest-player,
  total player-pool) are also null. The finding was reported straight
  and the product pitch was reframed around what the data does support:
  exhaustion is mechanical (off-pool picks 23.5% G1 → 52.4% G5; 3.6 of
  10 players enter Game 5 with ≤1 proven champion left). The interactive
  board's outcome model keeps its depth term small for the same reason.
- **Per-player pools**: AI derived 282 player pools + 46 modal lineups
  from GRID meta rosters, verified by independent recount (Thanatos
  Renekton 21/Gnar 20; Faker Viktor 19; roster-vs-draft pick check
  3,464/3,478 team-games match, 14 known feed anomalies). Planner now
  projects exhaustion per named player.
- **Interactive draft board**: human-vs-AI Bo5 over HTTP with First
  Selection prompts, live per-player pool meters, engine-enforced error
  rules. **AI error caught by the smoke test**: an f-string brace
  escaping bug in the board's JavaScript made `/board` return an error
  payload with HTTP 200 — the live smoke test failed the page-content
  check, the bug was fixed, and the smoke suite now passes 10/10
  including a full 5-game series played over HTTP with a deliberate
  illegal pick (HTTP 400 + official reason, state unchanged) and a
  deliberate wasted ban (accepted + flagged).
- Test suite extended 48 → 88, all passing, including regression
  anchors that lock in the null backtest result so it cannot silently
  drift back into the pitch.

### 8 Dec 2026 — Audit follow-up (B8, B12)
- The 8 Dec audit left two report-only items. Both closed with
  dataset-derived evidence, not guesses: **B8** — Locke's 7 picks are
  all by mid players (role: mid); Zaahen's picks split jungle 17 /
  top 13, 5 by players without a modal lineup role (role: jungle,
  secondary: top). No champion remains "flex"; `tools/build_data.py`
  carries the same mapping so regeneration cannot revert it.
- **B12** — exhaustion projections now report two score-aware
  horizons: worst case (series goes the distance, the pool-protection
  basis) and earliest clinch (fewest games that can still follow at
  the current score). A 2-0 lead no longer reads as if Games 4-5 were
  guaranteed. Suite 133 → 141, all passing.

## JetBrains sessions

### S1 — Project setup + test run (2026-12-06)

- PyCharm 2025.3 (free tier) installed on the build VM and driven by
  Muse (the build agent) under a virtual display; the project was
  opened, trusted, and indexed in the IDE.
- Project interpreter: Python 3.12 (`/usr/bin/python3`), auto-configured
  by PyCharm and recorded in `.idea/misc.xml`; `src/` marked as the
  Sources Root in `.idea/fearless-draft-lab.iml`.
- Full test suite run in the IDE test runner via the saved project run
  configuration "Python tests in tests"
  (`.idea/runConfigurations/Python_tests_in_tests.xml`):
  **88 tests passed, 88 total** — matches the command-line baseline
  (`PYTHONPATH=src python3 -m unittest discover -s tests`, OK).
- Evidence: `docs/screenshots/s1-test-run.png` (IDE window with
  `engine.py` open and the green test panel), committed `.idea/`.
- Note: the IDE's first launch was terminated before project files
  flushed; the project was reopened, the run configuration saved as a
  project file, and the IDE closed cleanly so `.idea/` persisted. The
  screenshot is from the first launch's completed green run; the second
  launch re-ran the suite green (88/88) before the configuration was
  saved.

### S2 — PyCharm debugger session (2026-12-07)

- Probe: `tools/s2_debug_probe.py` plays two scripted games (Alpha wins
  G1, Beta wins G2), then inspects the Fearless lockout entering Game 3.
- Breakpoints: `engine.py:223` (`resolve_selection`, FIRST_SELECTION
  branch) and `engine.py:182` (`pick_block_reason`, Fearless-banned
  return). Debugged in PyCharm 2025.3 (Python 3.12) under a virtual
  display, driven by Muse.
- Verified live at the breakpoints: Game 1 holder Alpha → blue=Alpha,
  slot_a=Beta; Game 2 holder Beta → blue=Beta, slot_a=Alpha; watch
  `self.fearless_count_entering(3)` = 20; in Game 3, watch
  `self.fearless_blocked_for("Champ006", "Alpha")` = True (Champ006 was
  a Game 1 pick) while Champ000 (a Game 1 standard ban) is correctly
  not blocked — bans do not carry over, picks do.
- Evidence: `docs/screenshots/s2-debugger-selection.png`,
  `s2-debugger-watch.png`, `s2-debugger-lockout.png`,
  `s2-debugger-console.png`. Probe exits 0 with all checkpoints
  matching the hand-computed expectations in its docstring.

### S3 — PyCharm inspections (2026-12-07)

- Headless `inspect.sh` run (Project Default profile, committed) over
  the whole project; every finding reviewed. Genuine fixes: unused
  imports in `cli.py`, dead local in `backtest.py`, unused `catalog`
  parameter dropped from `planner.role_depths`, two
  may-be-static methods made `@staticmethod`, redundant parentheses
  removed. `PyClassHasNoInit` ×6 reviewed as not applicable (all
  dataclasses); spellcheck/Grazie volume recorded, not churned.
- Full table: `docs/inspection-2026-12-07.md`. Suite green after fixes.

### S4 — Junie session (staged, 2026-12-07)

- Junie is not bundled in this free-tier PyCharm install and the
  hackathon's JetBrains trial licence code had not arrived by
  2026-12-07, so S4 is staged rather than faked: the exact prompt and
  its acceptance check are committed at `docs/junie-s4-prompt.md`
  (rules-vs-code audit of `engine.py` against `docs/RULES.md`, no code
  changes, deviations must be reproduced by a test before acceptance).
  It runs the day the licence code lands; the mandatory JetBrains gate
  is already met by S1–S3 and S5.

### S5 — Coverage session (2026-12-07)

- Baseline (88 tests): 87% total, `web.py` 58% — the HTTP layer was
  the gap. Added `tests/test_web.py` (13 tests: real HTTP round-trips
  against an ephemeral-port server — dashboard, board, pricing/scout/
  simulate/players APIs, the full create→selection→draft session flow,
  error paths — plus render-helper units). Suite: **101 tests, all
  passing** in both the IDE runner and the CLI.
- Coverage after: **90% total, `web.py` 89%** (remaining web.py misses
  are the `main()`/`__main__` entry lines). Report:
  `docs/coverage-2026-12-07.txt`; IDE test-run evidence:
  `docs/screenshots/s5-test-run.png`.
- Honest limit: PyCharm's coverage panel is Pro-gated in the free tier
  ("Run with Coverage" greyed out), so the numbers come from
  coverage.py 7.18.0 — the same engine PyCharm's runner drives. The
  IDE panel re-runs when the trial licence arrives (with S4).

## Principles followed

1. **Verify against live sources**: rules from Riot rulebooks, numbers
   from the dataset, never from model memory.
2. **Honest uncertainty**: small samples labelled, confidence intervals
   shown, unverified rules flagged.
3. **Zero cost**: no paid APIs or services anywhere in the stack.
4. **Licence respect**: GRID raw data never leaves the local machine;
   only derived aggregates ship.

## Planned AI workflow (submission phase, Dec 2026 – Jan 2027)

- PyCharm + JetBrains AI Assistant for final development and the
  mandatory JetBrains tool evidence (documented here as it happens;
  S1–S3 and S5 done 2026-12-06/07, S4 staged pending the trial
  licence code).
- NotebookLM for the submission deck and demo-video script, with a
  strict-judge critique pass before submission.
- Any further backtesting logged here whether or not it favours the
  pitch — the Phase 2 null result above is the precedent.
