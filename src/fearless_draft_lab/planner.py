"""Pool-depth planner — the core Fearless Draft Lab pitch.

Real pro data shows zero wasted bans and zero repeat picks: coaches do not
lose series on draft errors, they lose them when a player's champion pool
runs dry in Game 4 or 5. This planner tracks each team's remaining pool
per role across a Bo5 and projects who runs out first, so Games 1-3 can be
drafted to protect Games 4-5.
"""
from __future__ import annotations

from dataclasses import dataclass

from .champions import ROLES, ChampionCatalog
from .engine import DraftError, FearlessMode, SeriesState
from .tendencies import TendencyEngine

# A role pool below this many comfort picks entering a game is a risk.
RISK_THRESHOLD = 3
# Assumed targeted standard bans against one role per game (projection knob).
DEFAULT_TARGETED_BANS_PER_ROLE = 1


@dataclass
class RoleDepth:
    role: str
    pool: list[str]          # comfort champions, best first
    remaining: list[str]     # still available now
    depth: int
    risk: str                # "safe" | "thin" | "critical" | "empty"
    exhaustion_game: int | None  # first game where projected depth hits 0
    # Same projection, but only over games that must still be played
    # before the earliest possible clinch (score-aware; audit B12).
    exhaustion_game_earliest_clinch: int | None = None


def series_games_remaining(series: SeriesState) -> dict:
    """Score-aware remaining-games horizons (audit B12).

    `worst_case_after_current` assumes the series goes the distance
    (best_of - game_number) — the right basis for protecting pools,
    since a coach must survive Game 5. `earliest_clinch_after_current`
    is the fewest games that can still follow the current one: the
    leader needs (wins_needed - leader_score) wins, one of which can
    be the current game, so the series can end that many games from
    now. Reporting both keeps a 2-0 lead from reading as if Games 4-5
    were guaranteed."""
    worst_case = max(0, series.best_of - series.game_number)
    leader_score = max(series.score.values(), default=0)
    earliest_clinch = max(0, series.wins_needed - leader_score - 1)
    return {
        "worst_case_after_current": worst_case,
        "earliest_clinch_after_current": min(earliest_clinch, worst_case),
        "projection_basis": "worst_case_series_goes_distance",
    }


def team_pool_from_tendencies(
    tendencies: TendencyEngine,
    catalog: ChampionCatalog,
    team: str,
    per_role_limit: int = 10,
    min_picks: int = 3,
) -> dict[str, list[str]]:
    """Build a team's comfort pool per role from its historical picks.

    Champions the team picked at least `min_picks` times, ordered by pick
    count, capped per role. Falls back to meta staples for empty roles so
    the planner always has a pool to reason about."""
    try:
        picks = tendencies.team(team)["picks"]
    except KeyError:
        raise DraftError(f"unknown team {team!r}") from None
    pool: dict[str, list[str]] = {role: [] for role in ROLES}
    for champ, count in picks.items():
        if count < min_picks or champ not in catalog:
            continue
        role = catalog.get(champ).role
        if role in pool:
            pool[role].append(champ)
    for role in ROLES:
        pool[role] = pool[role][:per_role_limit]
        if not pool[role]:
            pool[role] = [c.name for c in catalog.by_role(role)[:6]]
    return pool


def unavailable_for_team(series: SeriesState, team: str,
                         include_current_game: bool = True) -> set[str]:
    """Champions `team` cannot pick in the upcoming/current game."""
    out: set[str] = set(series.disabled_champions)
    if series.fearless_mode.name == "FULL":
        out |= series.fearless_banned
    else:
        out |= series.fearless_banned_by_team.get(team, set())
    game = series.current_game
    if include_current_game and game is not None:
        out |= set(game.all_bans()) | set(game.all_picks())
    return out


def project_depth(
    depth_now: int,
    games_remaining_after_current: int,
    consumption_per_game: int = 2,
    targeted_bans: int = DEFAULT_TARGETED_BANS_PER_ROLE,
    current_game: int = 1,
) -> tuple[list[int], int | None]:
    """Project a role's depth entering each future game.

    Each game consumes `consumption_per_game` champions from the role
    (one pick per team under standard role assignment) plus targeted
    standard bans. Returns (depths entering games current+1..end,
    first game where depth would hit 0 before drafting)."""
    per_game_loss = consumption_per_game + targeted_bans
    depths: list[int] = []
    exhaustion: int | None = None
    depth = depth_now
    for i in range(games_remaining_after_current):
        depth = max(0, depth - per_game_loss)
        depths.append(depth)
        if depth == 0 and exhaustion is None:
            exhaustion = current_game + i + 1
    return depths, exhaustion


def _consumption_per_game(series: SeriesState) -> int:
    """Champions a role loses per game to picks alone: FULL Fearless
    removes both teams' picks from everyone's pool (2); SOFT removes
    only the picking team's own pick from its pool (1)."""
    return 2 if series.fearless_mode is FearlessMode.FULL else 1


def role_depths(
    series: SeriesState,
    team: str,
    pool: dict[str, list[str]],
    targeted_bans: int = DEFAULT_TARGETED_BANS_PER_ROLE,
) -> list[RoleDepth]:
    unavailable = unavailable_for_team(series, team)
    horizons = series_games_remaining(series)
    games_left = horizons["worst_case_after_current"]
    games_guaranteed = horizons["earliest_clinch_after_current"]
    rows: list[RoleDepth] = []
    for role in ROLES:
        comfort = pool.get(role, [])
        remaining = [c for c in comfort if c not in unavailable]
        _, exhaustion = project_depth(len(remaining), games_left,
                                      consumption_per_game=_consumption_per_game(series),
                                      targeted_bans=targeted_bans,
                                      current_game=series.game_number)
        _, exhaustion_guaranteed = project_depth(
            len(remaining), games_guaranteed,
            consumption_per_game=_consumption_per_game(series),
            targeted_bans=targeted_bans,
            current_game=series.game_number)
        depth = len(remaining)
        risk = ("empty" if depth == 0 else "critical" if depth <= 1
                else "thin" if depth <= RISK_THRESHOLD else "safe")
        rows.append(RoleDepth(role=role, pool=list(comfort), remaining=remaining,
                              depth=depth, risk=risk, exhaustion_game=exhaustion,
                              exhaustion_game_earliest_clinch=exhaustion_guaranteed))
    return rows


def series_plan(
    series: SeriesState,
    catalog: ChampionCatalog,
    pools: dict[str, dict[str, list[str]]],
    targeted_bans: int = DEFAULT_TARGETED_BANS_PER_ROLE,
) -> dict:
    """Full pool-depth report: per-team role depths + who runs out first."""
    report: dict = {
        "game_number": series.game_number,
        "score": dict(series.score),
        "games_remaining": series_games_remaining(series),
        "fearless_banned": sorted(series.fearless_banned),
        "total_unavailable_at_draft": series.total_unavailable_at_draft(series.game_number),
        "teams": {},
    }
    first_exhaustion: dict[str, tuple[int, int, str] | None] = {}
    for team in (series.team_a, series.team_b):
        depths = role_depths(series, team, pools[team], targeted_bans)
        report["teams"][team] = [
            {"role": d.role, "depth": d.depth, "risk": d.risk,
             "remaining": d.remaining, "exhaustion_game": d.exhaustion_game,
             "exhaustion_game_earliest_clinch": d.exhaustion_game_earliest_clinch}
            for d in depths
        ]
        # Earliest exhaustion first; ties go to the shallower pool.
        candidates = [(d.exhaustion_game, d.depth, d.role) for d in depths
                      if d.exhaustion_game is not None]
        first_exhaustion[team] = min(candidates) if candidates else None
    a, b = first_exhaustion[series.team_a], first_exhaustion[series.team_b]
    runs_out_tie = False
    if a and b:
        if a[:2] == b[:2]:
            runs_out_first, runs_out_tie = None, True
        else:
            runs_out_first = series.team_a if a[:2] < b[:2] else series.team_b
    elif a:
        runs_out_first = series.team_a
    elif b:
        runs_out_first = series.team_b
    else:
        runs_out_first = None
    report["runs_out_first"] = runs_out_first
    report["runs_out_tie"] = runs_out_tie
    report["first_exhaustion"] = {
        series.team_a: ({"game": a[0], "role": a[2]} if a else None),
        series.team_b: ({"game": b[0], "role": b[2]} if b else None),
    }
    report["recommendations"] = _recommendations(report, series)
    return report


# ----------------------------------------------------------------------
# Phase 2: per-player exhaustion projection.
# ----------------------------------------------------------------------

@dataclass
class PlayerDepth:
    player: str
    role: str
    pool: list[str]
    remaining: list[str]
    depth: int
    risk: str
    exhaustion_game: int | None
    exhaustion_game_earliest_clinch: int | None = None


def player_depths(
    series: SeriesState,
    team: str,
    lineup: dict[str, str],
    pools_by_player: dict[str, list[str]],
    targeted_bans: int = DEFAULT_TARGETED_BANS_PER_ROLE,
) -> list[PlayerDepth]:
    """Exhaustion projection per player, not just per team-role.

    Consumption model matches the team planner (mode-aware: 2 champions
    per game leave a role under FULL Fearless, 1 under SOFT, plus
    targeted bans), applied to the individual player's comfort pool.
    """
    unavailable = unavailable_for_team(series, team)
    horizons = series_games_remaining(series)
    games_left = horizons["worst_case_after_current"]
    games_guaranteed = horizons["earliest_clinch_after_current"]
    rows: list[PlayerDepth] = []
    for role in ROLES:
        player = lineup.get(role)
        if player is None:
            continue
        comfort = pools_by_player.get(player, [])
        remaining = [c for c in comfort if c not in unavailable]
        _, exhaustion = project_depth(len(remaining), games_left,
                                      consumption_per_game=_consumption_per_game(series),
                                      targeted_bans=targeted_bans,
                                      current_game=series.game_number)
        _, exhaustion_guaranteed = project_depth(
            len(remaining), games_guaranteed,
            consumption_per_game=_consumption_per_game(series),
            targeted_bans=targeted_bans,
            current_game=series.game_number)
        depth = len(remaining)
        risk = ("empty" if depth == 0 else "critical" if depth <= 1
                else "thin" if depth <= RISK_THRESHOLD else "safe")
        rows.append(PlayerDepth(player=player, role=role, pool=list(comfort),
                                remaining=remaining, depth=depth, risk=risk,
                                exhaustion_game=exhaustion,
                                exhaustion_game_earliest_clinch=exhaustion_guaranteed))
    return rows


def player_series_plan(
    series: SeriesState,
    lineups: dict[str, dict[str, str]],
    pools_by_player: dict[str, list[str]],
    targeted_bans: int = DEFAULT_TARGETED_BANS_PER_ROLE,
) -> dict:
    """Per-player pool report: who (which player) runs out first."""
    report: dict = {"game_number": series.game_number,
                    "games_remaining": series_games_remaining(series),
                    "teams": {}}
    first: dict[str, tuple[int, int, str, str] | None] = {}
    for team in (series.team_a, series.team_b):
        depths = player_depths(series, team, lineups.get(team, {}),
                               pools_by_player, targeted_bans)
        report["teams"][team] = [
            {"player": d.player, "role": d.role, "depth": d.depth,
             "risk": d.risk, "remaining": d.remaining,
             "exhaustion_game": d.exhaustion_game,
             "exhaustion_game_earliest_clinch": d.exhaustion_game_earliest_clinch}
            for d in depths
        ]
        # Earliest exhaustion first; ties go to the shallower pool.
        candidates = [(d.exhaustion_game, d.depth, d.player, d.role)
                      for d in depths if d.exhaustion_game is not None]
        first[team] = min(candidates) if candidates else None
    a, b = first[series.team_a], first[series.team_b]
    runs_out_tie = False
    if a and b:
        if a[:2] == b[:2]:
            runs_out_first, runs_out_tie = None, True
        else:
            runs_out_first = series.team_a if a[:2] < b[:2] else series.team_b
    elif a:
        runs_out_first = series.team_a
    elif b:
        runs_out_first = series.team_b
    else:
        runs_out_first = None
    report["runs_out_first"] = runs_out_first
    report["runs_out_tie"] = runs_out_tie
    report["first_exhaustion"] = {
        t: ({"game": f[0], "player": f[2], "role": f[3]} if f else None)
        for t, f in first.items()
    }
    recs: list[str] = []
    for team, rows in report["teams"].items():
        for row in rows:
            if row["risk"] in ("critical", "empty"):
                recs.append(
                    f"{team} {row['player']} ({row['role']}): only {row['depth']} "
                    f"comfort pick(s) left ({', '.join(row['remaining']) or 'none'}) "
                    f"— draft this role early or protect it with bans.")
            elif row["risk"] == "thin":
                recs.append(
                    f"{team} {row['player']} ({row['role']}): thin pool "
                    f"({row['depth']} left); avoid spending a comfort pick here "
                    f"unless it wins the lane.")
    if runs_out_first:
        fe = report["first_exhaustion"][runs_out_first]
        recs.append(
            f"Projection: {fe['player']} ({runs_out_first}, {fe['role']}) runs out "
            f"first, exhausted by Game {fe['game']} — plan Games 1-"
            f"{series.game_number} around protecting that pool.")
    elif runs_out_tie:
        game = report["first_exhaustion"][series.team_a]["game"]
        recs.append(
            f"Projection: both teams' thinnest player pools exhaust in the "
            f"same game (Game {game}) at equal depth — a genuine tie; "
            f"protect both pools.")
    report["recommendations"] = recs
    return report


def _recommendations(report: dict, series: SeriesState) -> list[str]:
    recs: list[str] = []
    for team, rows in report["teams"].items():
        for row in rows:
            if row["risk"] in ("critical", "empty"):
                recs.append(
                    f"{team} {row['role']}: only {row['depth']} comfort pick(s) left "
                    f"({', '.join(row['remaining']) or 'none'}) — prioritise this role "
                    f"early in the draft or spend bans protecting it.")
            elif row["risk"] == "thin":
                recs.append(
                    f"{team} {row['role']}: thin pool ({row['depth']} left); "
                    f"avoid spending a comfort pick here unless it wins the lane.")
    if report["runs_out_first"]:
        fe = report["first_exhaustion"][report["runs_out_first"]]
        horizons = report.get("games_remaining") or series_games_remaining(series)
        basis = (""
                 if horizons["worst_case_after_current"]
                 == horizons["earliest_clinch_after_current"]
                 else " (worst case: series goes the distance; the series "
                      "can clinch earlier at the current score)")
        recs.append(
            f"Projection: {report['runs_out_first']} runs out first "
            f"({fe['role']} exhausted by Game {fe['game']}) under current pools — "
            f"draft Games 1-{series.game_number} to protect that role.{basis}")
    elif report.get("runs_out_tie"):
        game = report["first_exhaustion"][series.team_a]["game"]
        horizons = report.get("games_remaining") or series_games_remaining(series)
        basis = (""
                 if horizons["worst_case_after_current"]
                 == horizons["earliest_clinch_after_current"]
                 else " (worst case: series goes the distance; the series "
                      "can clinch earlier at the current score)")
        recs.append(
            f"Projection: both teams' thinnest roles exhaust in the same "
            f"game (Game {game}) at equal depth — a genuine tie; draft to "
            f"protect both.{basis}")
    else:
        recs.append("Projection: neither team's comfort pools exhaust before the "
                    "series ends at current consumption rates.")
    return recs
