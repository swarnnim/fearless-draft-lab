# Fearless Draft Lab

A best-of-five **Fearless Draft** simulator, per-player pool-depth
planner, and opponent tendency engine for League of Legends coaches —
built for the Cloud9 x JetBrains "Sky's The Limit" hackathon
(Category 2) by **Swarnnim Agnihotri**.

In Fearless Draft, every champion picked in a game is banned for both
teams for the rest of the series. By Game 5, 50 champions are gone.
Fearless Draft Lab plans the whole series, not one game: it shows
exactly which player runs out of comfort picks, and when, before the
series starts — and lets you rehearse the draft against an AI opponent
that plays the same constraints.

**Stack:** Python 3.10+ standard library only — zero dependencies, zero
cost, opens cleanly in PyCharm (JetBrains) with a standard src layout.

## Why this exists (verified on 1,739 pro games)

Analysis of the official GRID starter data (745 series, Jan 2025–Oct 2026):

- **Fearless is airtight in real pro play**: zero repeat picks and zero
  wasted bans across 17,342 bans. The value is pool-depth planning, not
  error-catching. (`tools/integrity_check.py` re-verifies this.)
- **Exhaustion is mechanical and foreseeable**: picks off a player's
  proven pool rise from 23.5% in Game 1 to **52.4% in Game 5**;
  entering Game 5, an average of **3.6 of 10 players** have ≤1 proven
  champion left in their role. Which player runs out first is computable
  in advance — that computation is the product.
- **First pick matters more as the pool shrinks**: first-pick win rate
  rises from 54.1% in Game 1 (402/743) to 66.7% in Game 5 (20/30, small
  sample — confidence intervals shown). Blue-side rate: 53.3% → 70.0%.
  The simulator prices both First Selection dimensions by game number.
- **2026 First Selection is real in the data**: slot A was always Blue in
  2025 (1,284/1,284 games) but Red held first pick in 244 of 452 games
  in 2026. Side and draft order are modelled independently.
- **Cloud9 Kia fades late**: 66.7% across Games 1–3, 37.5% in Games 4–5
  (small late samples). Exactly the failure mode this tool plans against.
- **We stress-tested our own premise**: the Phase 1 backtest suggested
  deeper pools win late games (62.7% of decided Game 4s). The Phase 2
  strength-adjusted model (no-lookahead Elo control, logistic
  regression, Game 1 placebo, player-level specifications) found the
  effect is **not distinguishable from zero** beyond team strength at
  n=98 (+0.023 log-odds per champion, 95% CI −0.028..+0.075). So the
  product does not claim depth wins games. It claims exhaustion is
  certain, foreseeable, and plannable — and publishes the null result.
  Full analysis: `docs/BACKTEST.md`.

## What's here (Phase 2, 2 Dec 2026)

- `src/fearless_draft_lab/engine.py` — verified Fearless state machine:
  20-action draft sequence (Bans ABABAB → Picks ABBAAB → Bans BABA →
  Picks BAAB), Full/Soft Fearless, Classic/First Selection modes,
  loser-holds-priority, official error rules (illegal pick restarts
  champion select; wasted ban flagged, draft continues). Rules and
  sources: `docs/RULES.md`.
- `src/fearless_draft_lab/planner.py` — pool-depth tracking and
  "who runs out first" projection across a Bo5, at team-role level and
  **per player** (Phase 2): exhaustion game, risk flags, and draft
  recommendations per named player.
- `src/fearless_draft_lab/players.py` — per-player comfort pools and
  modal lineups for 46 teams / 282 players, derived from GRID meta
  rosters and verified against the roster record (e.g. Thanatos:
  Renekton 21, Gnar 20; Faker: Viktor 19).
- `src/fearless_draft_lab/strength.py` — no-lookahead Elo ratings
  (sponsor renames folded via GRID team IDs) and a transparent IRLS
  logistic regression used by the adjusted backtest.
- `src/fearless_draft_lab/tendencies.py` — opponent pick/ban tendencies
  by game number, first-pick and side pricing with Wilson intervals,
  late-series fade analysis, next-pick prediction.
- `src/fearless_draft_lab/interactive.py` + web board — **playable
  human-vs-AI Bo5**: First Selection choices with priced advice, live
  per-player pool meters, illegal picks blocked with the official
  reason, wasted bans flagged, AI opponent that targets your thinnest
  player pool from Game 4. Outcomes resolve through a transparent
  Elo + pricing + depth model (depth term kept small — see backtest).
- `src/fearless_draft_lab/simulator.py` — AI-vs-AI Bo5 simulation for
  batch rehearsal.
- `src/fearless_draft_lab/backtest.py` — Phase 1 pool-depth replay,
  Phase 2 strength-adjusted models, and the mechanical exhaustion
  statistics. One command reproduces every number in `docs/BACKTEST.md`.
- `src/fearless_draft_lab/web.py` — local web UI: dashboard, interactive
  draft board (`/board`), JSON APIs.
- `src/fearless_draft_lab/cli.py` — `demo`, `pricing`, `scout`,
  `players`, `plan`, `backtest`.
- `tests/` — 88 tests: state-machine invariants, error rules, First
  Selection decoupling, planner projections (team + player), pricing
  regression, dataset integrity, Elo no-lookahead, logistic-regression
  recovery, adjusted-backtest regression anchors, player-pool
  verification, full interactive series over HTTP.

## Run it

```bash
cd fearless-draft-lab
PYTHONPATH=src python3 -m fearless_draft_lab.web             # http://127.0.0.1:8765/ + /board
PYTHONPATH=src python3 -m fearless_draft_lab.cli demo        # simulated Bo5
PYTHONPATH=src python3 -m fearless_draft_lab.cli pricing     # first-pick pricing
PYTHONPATH=src python3 -m fearless_draft_lab.cli scout "Cloud9 Kia"
PYTHONPATH=src python3 -m fearless_draft_lab.cli players "Cloud9 Kia"
PYTHONPATH=src python3 -m fearless_draft_lab.cli backtest    # Phase 1 + adjusted + exhaustion
PYTHONPATH=src python3 -m unittest discover -s tests         # 88 tests
python3 tools/smoke_interactive.py                           # live HTTP board smoke test
```

No installation, no dependencies, no API keys. Python 3.10+.

## Data provenance and licence

All statistics are **derived aggregates** computed locally from the
official GRID hackathon starter data (LoL, Jan 2025–Oct 2026) via
`tools/build_data.py`, `tools/build_strength.py`, and
`tools/build_players.py`. The GRID data is proprietary and licensed for
hackathon use only: raw event files are never copied into this project,
and the shipped data files (`src/fearless_draft_lab/data/`) contain only
aggregates — per-team and per-player pick/ban counts, win rates by game
number, Elo ratings, and a champion/role catalogue. Champion role
assignments are a curated approximation (primary + secondary role per
champion); player roles are derived from the champions each player
actually played.

## JetBrains note

A JetBrains tool is mandatory for the final submission. This project
uses a standard Python src layout with `pyproject.toml`, so it opens
directly in PyCharm; development continues in PyCharm with the JetBrains
AI tooling documented in `AI-WORKFLOW-LOG.md`.

## Roadmap to submission (target: submit by 11 Jan 2027)

Done: verified rules engine · tendency engine with priced First
Selection · per-player pools + exhaustion planner · interactive
human-vs-AI draft board · strength-adjusted backtest with published
null result · 88-test suite · live smoke test.

Remaining:

1. **Presentation**: NotebookLM-polished deck + demo video following
   the project's AI-workflow documentation, with a strict-judge
   critique pass before submission.
2. **Submission packaging**: Devpost entry, repo finalisation, JetBrains
   workflow evidence — submit before the 13 Jan 2027 00:30 IST deadline
   (internal target 11 Jan).
3. Optional if time allows: smoothed Bayesian pick prediction with
   Fearless pool-state conditioning; side/priority choice optimiser.

## Author

Swarnnim Agnihotri — solo entry, Cloud9 x JetBrains "Sky's The Limit"
hackathon 2026, Category 2 (League of Legends).
