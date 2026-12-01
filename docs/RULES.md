# Fearless Draft rules implemented in Fearless Draft Lab

Every rule below is implemented in `engine.py` and covered by tests in
`tests/test_engine.py`. Sources are Riot's official publications.

## Core rule — Full Fearless (default)

Any champion **picked** in a game is banned for **both teams** for the rest
of the series ("Fearless Bans"). Standard bans (10 per game) reset every
game — a champion that was only banned in Game 1 is pickable in Game 2.

*Source: 2025 First Stand Tournament Ruleset §7.5.4.*

Pool ladder (champions unavailable once standard bans are spent):
Game 1 = 10, Game 2 = 20, Game 3 = 30, Game 4 = 40, Game 5 = 50.
Entering Game 5, each role has lost 8 champions to Fearless Bans.

## Draft order (20 actions)

Bans **ABABAB** → Picks **ABBAAB** → Bans **BABA** → Picks **BAAB**,
where A = first-pick team, B = second-pick team. Pick pattern
1-2-2-2-2-1; A gets first pick, B gets last pick. Each team: 5 bans,
5 picks.

*Source: FST Ruleset §7.5.5 (snake draft); explicit sequence in ERL
Rulebook 2026 §9.7.8 / EM Rulebook 2025 §8.8.7.*

## Error rules

- Picking a Fearless-banned (or otherwise unavailable) champion:
  champion select restarts at the point of error. The engine raises
  `IllegalPickError` and leaves state unchanged — the team re-picks.
- Banning an already-unavailable champion: no restart; the ban is wasted.
  The engine records a wasted ban and the draft continues. (Real pro
  data: 0 wasted bans in 17,342 — see `tools/integrity_check.py`.)

*Source: FST Ruleset §7.5.7–7.5.8.*

## Side and priority selection

- Game 1: priority holder is configurable (higher seed / coin flip).
- Games 2–5: **the loser of the previous game holds priority**.

*Source: FST Ruleset §6.1.1.2; MSI 2025 Ruleset §6.1.1.2.*

### Classic mode (through 2025)
Priority holder chooses a side; A = Blue.

### First Selection mode (2026, default)
Priority holder chooses **either** side **or** draft priority; the
opponent chooses the remaining dimension. Map side and A/B slot are
independent variables in the engine.

*Source: LoL Esports, Season Start 2026.*

Verified in the GRID dataset: slot A was Blue in 1,284/1,284 games in
2025, but Red held first pick in 244/452 games in 2026.

## Optional modes

- **Soft Fearless** (LPL 2024 trial, secondary sources): only the team
  that picked a champion loses it; the opponent may still pick it.
  Implemented as `FearlessMode.SOFT` with per-team Fearless sets.

## Flagged as unverified (not presented as official)

- Fearless treatment of picks in remade/forfeited games (engine counts
  only completed games).
- Exact Game 1 priority rule per regional league (engine: configurable).
- Riot publishes no numeric champion-diversity statistics; all numbers
  in this project come from the GRID dataset itself.
