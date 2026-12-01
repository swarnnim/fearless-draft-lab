# Backtest: does pool depth predict late-series wins?

**Claim under test:** in Fearless Draft, the team with more proven
champions still available entering Games 4–5 wins those games (and the
series) more often. This was the product's founding premise, so it was
tested on real data before being pitched — twice. Phase 1 found a
directional signal. Phase 2 controlled for team strength. **The depth
effect does not survive the adjustment at this sample size.** This
document reports both results and what the product claims instead.

Reproduce everything: `PYTHONPATH=src python3 -m fearless_draft_lab.backtest`

## Phase 1 method (no lookahead)

- Replay all 130 best-of-5 series from the derived GRID dataset
  (745 series / 1,739 games, Jan 2025–Oct 2026), in date order.
- A team's **proven pool** at a series = champions it picked at least
  twice in earlier-dated series. Pools update only after a series ends.
- Entering Game N, **depth(team)** = |proven pool − Fearless-banned|,
  where Fearless-banned is the union of all picks from Games 1..N−1.
- **Weakest-role depth** variant: the minimum remaining proven depth
  across the five roles.
- Late games where either proven pool has < 10 champions are skipped
  (8 games, thin early history).

## Phase 1 results (verified 2 Dec 2026)

| Test | Deeper team won | Decided | Rate | Ties |
|---|---|---|---|---|
| Game 4 (total proven depth) | 42 | 67 | **62.7%** | 4 |
| Game 4 (weakest-role depth) | 36 | 60 | 60.0% | 11 |
| Game 5 (total proven depth) | 13 | 24 | 54.2% | 3 |
| Game 5 (weakest-role depth) | 11 | 18 | 61.1% | 9 |
| Series outcome vs Game-4 depth | 39 | 67 | 58.2% | 4 |

## Phase 2: strength adjustment (verified 2 Dec 2026)

Phase 1's obvious confound: stronger teams have deeper pools *and* win
more (corr(Elo diff, depth diff) = +0.29 in late games). Phase 2 models
every late game with logistic regression:

- **Strength control:** no-lookahead Elo (start 1500, K=32, game-by-game
  updates in date order; sponsor renames folded via GRID team IDs). The
  rating entering each series uses only earlier results.
- **Depth features:** proven-depth difference entering the game (Phase 1
  definition), weakest-role difference, and player-level variants
  (weakest-player and total player-pool depth from the previous game's
  actual lineups, player pools built no-lookahead from GRID rosters).
- **Placebo:** Game 1 outcome vs proven *pool-size* difference entering
  the series — before Fearless removes anything. A Fearless-specific
  depth effect should appear in Games 4–5 but not Game 1.

### Adjusted results

Depth coefficient = change in log-odds of winning per extra proven
champion of depth advantage, holding Elo constant.

| Model | n | Depth coef | 95% CI | p | Odds ratio |
|---|---|---|---|---|---|
| Games 4–5 pooled, Elo + depth | 98 | +0.023 | −0.028..+0.075 | 0.37 | 1.02 |
| Game 4, Elo + depth | 71 | +0.025 | −0.031..+0.082 | 0.38 | 1.03 |
| Game 5, Elo + depth | 27 | +0.019 | −0.114..+0.151 | 0.78 | 1.02 |
| Series, Elo + G4 depth | 71 | +0.014 | −0.042..+0.070 | 0.62 | 1.01 |
| Games 4–5, depth only (unadjusted) | 98 | +0.034 | −0.016..+0.084 | 0.18 | 1.03 |
| Games 4–5, Elo + weakest-player depth | 98 | +0.044 | −0.127..+0.216 | 0.61 | 1.04 |
| Games 4–5, Elo + total player-pool depth | 98 | −0.000 | −0.047..+0.046 | 0.99 | 1.00 |
| Game 1 placebo, Elo + pool size | 119 | +0.019 | −0.010..+0.047 | 0.20 | 1.02 |

Supporting checks:

- **Elo itself** predicts series outcomes (+0.64 per 100 Elo, p=0.031)
  but is only weakly identified within single late games (n=71/27).
- **Even-Elo stratum** (|ΔElo| < 50, depth differs): deeper team won
  23/41 = 56.1% (95% CI 41–70%) — consistent with a small effect or none.
- **Out-of-sample:** 5-fold CV log-loss on late games is 0.6718
  (Elo only) vs 0.6818 (Elo + depth) — depth does not improve
  prediction out of sample.
- **Robustness:** depth coefficient is +0.020 (K=16) and +0.026 (K=48),
  CIs spanning zero in both.

### Honest interpretation

The Phase 1 headline (62.7%) mostly reflects that stronger, more
experienced teams carry deeper proven pools. After controlling for Elo,
the remaining depth effect is small (+0.023 log-odds per champion; a
10-champion depth edge ≈ OR 1.26) and **not statistically distinguishable
from zero** at n=98. The Game 1 placebo shows a similar-sized pool-size
coefficient before Fearless removes anything, which is what a
strength/experience proxy would look like. Player-level specifications
are also null. This does not prove depth is irrelevant — the confidence
interval admits a modest real effect, and 98 late games over two seasons
cannot resolve an effect this size — but **"deeper pools win late games"
is not a claim this data supports, so the product no longer makes it.**

## What is true instead: exhaustion is mechanical

Fearless does not need a win-rate effect to matter. It *guarantees*
that comfort pools run dry, and that is directly measurable
(no-lookahead player pools; "proven" = ≥2 prior pro picks):

| Game | Picks off player's proven pool | First-ever picks |
|---|---|---|
| 1 | 305/1300 (23.5%) | 12.4% |
| 2 | 392/1301 (30.1%) | 14.8% |
| 3 | 456/1301 (35.0%) | 20.5% |
| 4 | 336/770 (43.6%) | 25.8% |
| 5 | 152/290 (52.4%) | 33.4% |

Entering Game 4, an average of **2.9 of 10 players** have ≤1 proven
champion left in their role (221 player-instances / 77 games); entering
Game 5 it is **3.6 of 10** (103 / 29). By Game 5, more than half of all
picks are champions the player has fewer than two prior pro picks on.
Caveats: "proven" is measured inside the dataset window (thin early
history inflates Game 1's rate somewhat), and new champions/patches
contribute some first-ever picks. The game-number gradient is the point.

## The reframed pitch

Fearless Draft Lab does not claim depth wins games. It claims:

1. **Exhaustion is certain and foreseeable.** With 50 champions gone by
   Game 5 and median proven pools of ~12 per regular player, *which*
   player runs out, and when, is computable before the series starts.
2. **Drafting is planning under a hard constraint.** Protect thin pools
   early, spend bans on the opponent's thinnest player pool late, and
   never discover in Game 5 that your mid laner is on a first-time pick.
3. **First Selection is priced.** First pick's edge grows as the pool
   shrinks (54.1% G1 → 66.7% G5, small G5 sample, CIs shown) — a real,
   decision-relevant effect separate from team depth.
4. **We stress-tested our own premise and published the result.** The
   null finding above is part of the submission, not hidden from it.

## Supporting integrity checks

`python3 tools/integrity_check.py` verifies on the same dataset:
0 repeat picks within any series, 0 wasted bans in 17,342 bans, and the
official 20-action draft sequence in 1,721 of 1,723 complete draft
records (2 feed order anomalies; 16 incomplete records excluded).
Coaches do not lose series on draft errors — they draft into exhaustion
they could have seen coming. That is the gap Fearless Draft Lab fills.
