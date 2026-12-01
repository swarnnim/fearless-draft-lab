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
from .engine import SeriesState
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
    picks = tendencies.team(team)["picks"]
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


def role_depths(
    series: SeriesState,
    catalog: ChampionCatalog,
    team: str,
    pool: dict[str, list[str]],
    targeted_bans: int = DEFAULT_TARGETED_BANS_PER_ROLE,
) -> list[RoleDepth]:
    unavailable = unavailable_for_team(series, team)
    # Games that could still be played after the current one in this series.
    games_left = max(0, series.best_of - series.game_number)
    rows: list[RoleDepth] = []
    for role in ROLES:
        comfort = pool.get(role, [])
        remaining = [c for c in comfort if c not in unavailable]
        _, exhaustion = project_depth(len(remaining), games_left,
                                      targeted_bans=targeted_bans,
                                      current_game=series.game_number)
        depth = len(remaining)
        risk = ("empty" if depth == 0 else "critical" if depth <= 1
                else "thin" if depth <= RISK_THRESHOLD else "safe")
        rows.append(RoleDepth(role=role, pool=list(comfort), remaining=remaining,
                              depth=depth, risk=risk, exhaustion_game=exhaustion))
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
        "fearless_banned": sorted(series.fearless_banned),
        "total_unavailable_at_draft": series.total_unavailable_at_draft(series.game_number),
        "teams": {},
    }
    first_exhaustion: dict[str, tuple[int, str] | None] = {}
    for team in (series.team_a, series.team_b):
        depths = role_depths(series, catalog, team, pools[team], targeted_bans)
        report["teams"][team] = [
            {"role": d.role, "depth": d.depth, "risk": d.risk,
             "remaining": d.remaining, "exhaustion_game": d.exhaustion_game}
            for d in depths
        ]
        candidates = [(d.exhaustion_game, d.role) for d in depths
                      if d.exhaustion_game is not None]
        first_exhaustion[team] = min(candidates) if candidates else None
    a, b = first_exhaustion[series.team_a], first_exhaustion[series.team_b]
    if a and b:
        runs_out_first = series.team_a if a[0] <= b[0] else series.team_b
    elif a:
        runs_out_first = series.team_a
    elif b:
        runs_out_first = series.team_b
    else:
        runs_out_first = None
    report["runs_out_first"] = runs_out_first
    report["first_exhaustion"] = {
        series.team_a: ({"game": a[0], "role": a[1]} if a else None),
        series.team_b: ({"game": b[0], "role": b[1]} if b else None),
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


def player_depths(
    series: SeriesState,
    team: str,
    lineup: dict[str, str],
    pools_by_player: dict[str, list[str]],
    targeted_bans: int = DEFAULT_TARGETED_BANS_PER_ROLE,
) -> list[PlayerDepth]:
    """Exhaustion projection per player, not just per team-role.

    Consumption model matches the team planner (2 champions per game
    leave a role: one pick per team under standard assignment, plus
    targeted bans), applied to the individual player's comfort pool.
    """
    unavailable = unavailable_for_team(series, team)
    games_left = max(0, series.best_of - series.game_number)
    rows: list[PlayerDepth] = []
    for role in ROLES:
        player = lineup.get(role)
        if player is None:
            continue
        comfort = pools_by_player.get(player, [])
        remaining = [c for c in comfort if c not in unavailable]
        _, exhaustion = project_depth(len(remaining), games_left,
                                      targeted_bans=targeted_bans,
                                      current_game=series.game_number)
        depth = len(remaining)
        risk = ("empty" if depth == 0 else "critical" if depth <= 1
                else "thin" if depth <= RISK_THRESHOLD else "safe")
        rows.append(PlayerDepth(player=player, role=role, pool=list(comfort),
                                remaining=remaining, depth=depth, risk=risk,
                                exhaustion_game=exhaustion))
    return rows


def player_series_plan(
    series: SeriesState,
    lineups: dict[str, dict[str, str]],
    pools_by_player: dict[str, list[str]],
    targeted_bans: int = DEFAULT_TARGETED_BANS_PER_ROLE,
) -> dict:
    """Per-player pool report: who (which player) runs out first."""
    report: dict = {"game_number": series.game_number, "teams": {}}
    first: dict[str, tuple[int, str, str] | None] = {}
    for team in (series.team_a, series.team_b):
        depths = player_depths(series, team, lineups.get(team, {}),
                               pools_by_player, targeted_bans)
        report["teams"][team] = [
            {"player": d.player, "role": d.role, "depth": d.depth,
             "risk": d.risk, "remaining": d.remaining,
             "exhaustion_game": d.exhaustion_game}
            for d in depths
        ]
        candidates = [(d.exhaustion_game, d.player, d.role) for d in depths
                      if d.exhaustion_game is not None]
        first[team] = min(candidates) if candidates else None
    a, b = first[series.team_a], first[series.team_b]
    if a and b:
        runs_out_first = series.team_a if a[0] <= b[0] else series.team_b
    elif a:
        runs_out_first = series.team_a
    elif b:
        runs_out_first = series.team_b
    else:
        runs_out_first = None
    report["runs_out_first"] = runs_out_first
    report["first_exhaustion"] = {
        t: ({"game": f[0], "player": f[1], "role": f[2]} if f else None)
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
        recs.append(
            f"Projection: {report['runs_out_first']} runs out first "
            f"({fe['role']} exhausted by Game {fe['game']}) under current pools — "
            f"draft Games 1-{series.game_number} to protect that role.")
    else:
        recs.append("Projection: neither team's comfort pools exhaust before the "
                    "series ends at current consumption rates.")
    return recs
