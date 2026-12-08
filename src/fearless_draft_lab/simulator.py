"""End-to-end Bo5 simulation: auto-drafter + outcome model.

The auto-drafter plays both sides with the tendency engine and the
pool-depth planner:
- Bans target the opponent's highest-tendency available champions
  (never wasted — matching real pro behaviour: 0 wasted bans in 1,739 games).
- Picks fill unfilled roles from the team's own tendency ranking,
  preferring champions that keep thin pools alive late in the series.

Game outcomes use a transparent logistic model: team strength (historical
win rate), first-pick pricing for the game number, and pool-depth
differential entering the game. It is a demo model, seeded for
reproducibility — not a betting model.
"""
from __future__ import annotations

import math
import random

from .champions import ROLES, ChampionCatalog
from .engine import DraftError, FearlessMode, SelectionMode, SeriesState
from .planner import series_plan, team_pool_from_tendencies, unavailable_for_team
from .tendencies import TendencyEngine


def _logistic(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


class AutoDrafter:
    def __init__(self, tendencies: TendencyEngine, catalog: ChampionCatalog):
        self.tendencies = tendencies
        self.catalog = catalog

    def _roles_filled(self, series: SeriesState, team: str) -> set[str]:
        game = series.current_game
        filled: set[str] = set()
        if game is None:
            return filled
        for champ in game.picks_of(team):
            if champ in self.catalog:
                filled.add(self.catalog.get(champ).role)
        return filled

    def choose_ban(self, series: SeriesState, team: str) -> str | None:
        game = series.current_game
        assert game is not None
        unavailable = set(game.all_bans()) | set(game.all_picks())
        unavailable |= set(series.disabled_champions)
        if series.fearless_mode is FearlessMode.FULL:
            unavailable |= series.fearless_banned
        opponent = series.opponent(team)
        for row in self.tendencies.predict_picks(opponent, game.game_number,
                                                 unavailable, limit=20):
            if series.is_bannable(row["champion"], team):
                return row["champion"]
        for champ, _ in self.tendencies.meta_bans(limit=30):
            if champ not in unavailable and series.is_bannable(champ, team):
                return champ
        return None

    def choose_pick(self, series: SeriesState, team: str,
                    pool: dict[str, list[str]]) -> str:
        game = series.current_game
        assert game is not None
        filled = self._roles_filled(series, team)
        unfilled = [r for r in ROLES if r not in filled]
        unavailable = unavailable_for_team(series, team)
        # Late in the series, protect thin pools: pick the shallowest
        # unfilled role first so its last comfort picks are secured.
        role_priority = sorted(
            unfilled,
            key=lambda r: sum(1 for c in pool.get(r, []) if c not in unavailable),
        ) if game.game_number >= 4 else unfilled
        ranked = self.tendencies.predict_picks(team, game.game_number,
                                               unavailable, limit=40)
        for role in role_priority:
            for row in ranked:
                champ = row["champion"]
                if champ in pool.get(role, []) and series.is_pickable(champ, team):
                    return champ
            for champ in pool.get(role, []):
                if series.is_pickable(champ, team):
                    return champ
            for c in self.catalog.by_role(role):
                if series.is_pickable(c.name, team):
                    return c.name
        for row in ranked:
            if series.is_pickable(row["champion"], team):
                return row["champion"]
        for c in self.catalog.champions:
            if series.is_pickable(c.name, team):
                return c.name
        raise DraftError(f"no pickable champion remains for {team} in "
                         f"Game {game.game_number} (pool exhausted)")


def game_win_probability(
    series: SeriesState,
    tendencies: TendencyEngine,
    plan: dict,
    slot_a_team: str,
) -> dict:
    """P(slot A team wins this game) with an auditable breakdown."""
    a, b = slot_a_team, series.opponent(slot_a_team)
    wr_a = tendencies.team(a)["win_rate"]
    wr_b = tendencies.team(b)["win_rate"]
    strength = (wr_a - wr_b) * 4.0
    pricing = tendencies.first_pick_edge(series.game_number)
    first_pick = (pricing["rate"] - 0.5) * 2.0
    def min_depth(team: str) -> int:
        return min(row["depth"] for row in plan["teams"][team])
    def total_depth(team: str) -> int:
        return sum(row["depth"] for row in plan["teams"][team])
    pool_edge = (total_depth(a) - total_depth(b)) * 0.03 + (min_depth(a) - min_depth(b)) * 0.08
    logit = strength + first_pick + pool_edge
    return {
        "slot_a_team": a, "p_slot_a_wins": round(_logistic(logit), 4),
        "components": {"strength": round(strength, 3),
                       "first_pick_pricing": round(first_pick, 3),
                       "pool_depth": round(pool_edge, 3)},
        "pricing_basis": pricing,
    }


def simulate_series(
    team_a: str,
    team_b: str,
    tendencies: TendencyEngine,
    catalog: ChampionCatalog,
    seed: int = 7,
    fearless_mode: FearlessMode = FearlessMode.FULL,
    selection_mode: SelectionMode = SelectionMode.FIRST_SELECTION,
    best_of: int = 5,
) -> dict:
    for team in (team_a, team_b):
        try:
            tendencies.team(team)
        except KeyError:
            raise DraftError(f"unknown team {team!r}") from None
    rng = random.Random(seed)
    drafter = AutoDrafter(tendencies, catalog)
    pools = {t: team_pool_from_tendencies(tendencies, catalog, t)
             for t in (team_a, team_b)}
    series = SeriesState(team_a=team_a, team_b=team_b, best_of=best_of,
                         fearless_mode=fearless_mode, selection_mode=selection_mode,
                         priority_holder=team_a)
    games_out: list[dict] = []
    while not series.series_over:
        holder = series.priority_holder
        pricing = tendencies.first_pick_edge(series.game_number)
        # First Selection: holder takes first pick when priced positive,
        # else takes Blue side. Opponent takes the remaining dimension,
        # preferring first pick when it is priced positive.
        if selection_mode is SelectionMode.FIRST_SELECTION:
            if pricing["edge_vs_coinflip_pp"] > 0:
                holder_choice = ("priority", "first")
                opponent_choice = ("side", "blue")
            else:
                holder_choice = ("side", "blue")
                opponent_choice = ("priority", "second")
        else:
            holder_choice = ("side", "blue")
            opponent_choice = None
        game = series.start_game(holder_choice, opponent_choice)
        plan_before = series_plan(series, catalog, pools)
        while not game.draft_complete:
            kind, slot, team = game.current_action()  # type: ignore[misc]
            if kind == "ban":
                series.apply_action(drafter.choose_ban(series, team))
            else:
                series.apply_action(drafter.choose_pick(series, team, pools[team]))
        prob = game_win_probability(series, tendencies, plan_before, game.slot_a_team)
        winner = game.slot_a_team if rng.random() < prob["p_slot_a_wins"] else game.slot_b_team
        games_out.append({
            "game": game.game_number,
            "blue": game.blue_team, "red": game.red_team,
            "first_pick": game.slot_a_team,
            "priority_holder": holder,
            "picks": {game.slot_a_team: game.picks["A"], game.slot_b_team: game.picks["B"]},
            "bans": {game.slot_a_team: game.bans["A"], game.slot_b_team: game.bans["B"]},
            "wasted_bans": len(game.wasted_bans),
            "pool_plan_before": plan_before,
            "win_probability": prob,
            "winner": winner,
        })
        series.complete_game(winner)
    return {
        "teams": [team_a, team_b], "seed": seed, "best_of": best_of,
        "fearless_mode": fearless_mode.value, "selection_mode": selection_mode.value,
        "score": dict(series.score), "series_winner": series.series_winner,
        "distinct_champions_played": len(series.fearless_banned),
        "games": games_out,
    }
