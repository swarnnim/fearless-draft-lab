"""Interactive human-vs-AI Fearless draft session (Phase 2).

The human drafts one team through a full Bo5 Fearless series. The AI
opponent drafts from the tendency engine with pool-aware play:

- Bans target the opponent's highest-tendency champions early, and from
  Game 4 target the remaining comfort picks of the opponent's thinnest
  player pool — the Fearless-specific play the planner recommends.
- Picks fill roles from the AI team's per-player comfort pools when a
  lineup is known, protecting thin pools late (shallowest role first).

Rules are enforced by the verified engine: an illegal pick is rejected
with the official reason and state is unchanged (champion select
restarts at the point of error); a ban on an unavailable champion is
accepted but flagged as a wasted ban. Game outcomes resolve through
the simulator's transparent win-probability model (strength from Elo,
first-pick pricing, pool-depth differential), seeded per session.
"""
from __future__ import annotations

import math
import random
import threading
import uuid

from .champions import ROLES, ChampionCatalog
from .engine import (DraftError, FearlessMode, IllegalPickError, SelectionMode,
                     SeriesState)
from .planner import (player_series_plan, series_plan, team_pool_from_tendencies,
                      unavailable_for_team)
from .players import PlayerBook
from .simulator import AutoDrafter
from .strength import load_strength
from .tendencies import TendencyEngine


def _logistic(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


class PoolAwareDrafter(AutoDrafter):
    """AutoDrafter + Fearless-specific ban targeting from Game 4."""

    def __init__(self, tendencies, catalog, player_pools: dict[str, dict[str, list[str]]]):
        super().__init__(tendencies, catalog)
        # {team: {role: [comfort champions]}} from per-player pools.
        self.player_pools = player_pools

    def choose_ban(self, series: SeriesState, team: str) -> str | None:
        game = series.current_game
        assert game is not None
        if game.game_number >= 4:
            opponent = series.opponent(team)
            opp_pools = self.player_pools.get(opponent, {})
            unavailable = unavailable_for_team(series, opponent)
            # Thinnest opponent role first: ban its last comfort picks.
            roles_by_depth = sorted(
                ROLES,
                key=lambda r: sum(1 for c in opp_pools.get(r, []) if c not in unavailable),
            )
            for role in roles_by_depth:
                for champ in opp_pools.get(role, []):
                    if series.is_bannable(champ, team):
                        return champ
        return super().choose_ban(series, team)


class DraftSession:
    """One human-vs-AI Bo5. Thread-safe enough for the local UI server."""

    def __init__(
        self,
        team_a: str,
        team_b: str,
        human_team: str,
        tendencies: TendencyEngine,
        catalog: ChampionCatalog,
        player_book: PlayerBook,
        seed: int = 7,
        fearless_mode: FearlessMode = FearlessMode.FULL,
        selection_mode: SelectionMode = SelectionMode.FIRST_SELECTION,
        human_priority_first: bool = True,
    ):
        if human_team not in (team_a, team_b):
            raise DraftError("human_team must be one of the two teams")
        for team in (team_a, team_b):
            try:
                tendencies.team(team)
            except KeyError:
                raise DraftError(f"unknown team {team!r}") from None
        self.tendencies = tendencies
        self.catalog = catalog
        self.player_book = player_book
        self.human_team = human_team
        self.ai_team = team_b if human_team == team_a else team_a
        self.rng = random.Random(seed)
        self.strength = load_strength()
        self.team_pools = {t: team_pool_from_tendencies(tendencies, catalog, t)
                           for t in (team_a, team_b)}
        self.lineups = {t: player_book.lineup(t) for t in (team_a, team_b)}
        self.player_pools_by_team: dict[str, dict[str, list[str]]] = {}
        self.pools_by_player: dict[str, list[str]] = {}
        for t in (team_a, team_b):
            lineup = self.lineups[t]
            if lineup:
                self.player_pools_by_team[t] = {
                    role: player_book.pool(player, role)
                    for role, player in lineup.items()
                }
                for role, player in lineup.items():
                    self.pools_by_player[player] = player_book.pool(player, role)
            else:
                self.player_pools_by_team[t] = self.team_pools[t]
        self.drafter = PoolAwareDrafter(tendencies, catalog, self.player_pools_by_team)
        holder = human_team if human_priority_first else self.ai_team
        self.series = SeriesState(team_a=team_a, team_b=team_b, best_of=5,
                                  fearless_mode=fearless_mode,
                                  selection_mode=selection_mode,
                                  priority_holder=holder)
        self.phase = "selection"          # selection | draft | game_over | series_over
        self.selection_prompt: dict | None = None
        self._pending_holder_choice: tuple[str, str] | None = None
        self.log: list[dict] = []
        self.last_game_result: dict | None = None
        self._begin_selection()

    # ---- selection phase ---------------------------------------------
    def _ai_dimension_choice(self, dimension: str) -> tuple[str, str]:
        pricing = self.tendencies.first_pick_edge(self.series.game_number)
        if dimension == "priority":
            return "priority", "first" if pricing["edge_vs_coinflip_pp"] > 0 else "second"
        return "side", "blue"

    def _begin_selection(self) -> None:
        s = self.series
        holder = s.priority_holder
        pricing = self.tendencies.first_pick_edge(s.game_number)
        advice = self.tendencies.recommend_selection(s.game_number)
        if s.selection_mode is SelectionMode.CLASSIC:
            if holder == self.human_team:
                self.selection_prompt = {
                    "who": "human", "dimension": "side",
                    "options": ["blue", "red"], "advice": advice,
                    "pricing": pricing,
                    "text": "You hold priority. Choose your side (first pick = Blue in Classic mode).",
                }
            else:
                self._start_game(("side", "blue"), None)
            return
        # FIRST_SELECTION
        if holder == self.human_team:
            self.selection_prompt = {
                "who": "human", "dimension": "either",
                "options": ["first_pick", "second_pick", "blue", "red"],
                "advice": advice, "pricing": pricing,
                "text": "You hold First Selection priority. Take first pick, or take a side — the AI takes the other dimension.",
            }
        else:
            # AI holder takes first pick when priced positive, else Blue.
            holder_choice = (self._ai_dimension_choice("priority")
                             if pricing["edge_vs_coinflip_pp"] > 0
                             else ("side", "blue"))
            self._pending_holder_choice = holder_choice
            remaining = "side" if holder_choice[0] == "priority" else "priority"
            options = ["blue", "red"] if remaining == "side" else ["first_pick", "second_pick"]
            took = ("first pick" if holder_choice == ("priority", "first")
                    else "second pick" if holder_choice == ("priority", "second")
                    else f"{holder_choice[1]} side")
            self.selection_prompt = {
                "who": "human", "dimension": remaining, "options": options,
                "advice": advice, "pricing": pricing,
                "text": f"The AI holds priority and took {took}. You choose the remaining dimension: {remaining}.",
            }

    @staticmethod
    def _choice_tuple(choice: str) -> tuple[str, str]:
        return {
            "first_pick": ("priority", "first"),
            "second_pick": ("priority", "second"),
            "blue": ("side", "blue"),
            "red": ("side", "red"),
        }[choice]

    def select(self, choice: str) -> dict:
        if self.phase != "selection" or self.selection_prompt is None:
            raise DraftError("not in selection phase")
        if choice not in self.selection_prompt["options"]:
            raise DraftError(f"invalid selection {choice!r}; options: "
                             f"{self.selection_prompt['options']}")
        human_choice = self._choice_tuple(choice)
        s = self.series
        if s.selection_mode is SelectionMode.CLASSIC:
            self._start_game(human_choice, None)
        elif s.priority_holder == self.human_team:
            remaining = "side" if human_choice[0] == "priority" else "priority"
            self._start_game(human_choice, self._ai_dimension_choice(remaining))
        else:
            assert self._pending_holder_choice is not None
            self._start_game(self._pending_holder_choice, human_choice)
        return self.state()

    def _start_game(self, holder_choice, opponent_choice) -> None:
        game = self.series.start_game(holder_choice, opponent_choice)
        self.selection_prompt = None
        self._pending_holder_choice = None
        self.phase = "draft"
        self.log.append({
            "type": "game_start", "game": game.game_number,
            "blue": game.blue_team, "red": game.red_team,
            "first_pick": game.slot_a_team,
            "text": f"Game {game.game_number}: {game.blue_team} Blue, "
                    f"{game.slot_a_team} first pick.",
        })
        self._run_ai_turns()

    # ---- draft phase ---------------------------------------------------
    def _ai_pool_for(self, team: str) -> dict[str, list[str]]:
        return self.player_pools_by_team.get(team, self.team_pools[team])

    def _run_ai_turns(self) -> None:
        s = self.series
        while self.phase == "draft":
            game = s.current_game
            if game is None or game.draft_complete:
                break
            action = game.current_action()
            if action is None:
                break
            kind, slot, team = action
            if team == self.human_team:
                return
            if kind == "ban":
                champ = self.drafter.choose_ban(s, team)
            else:
                champ = self.drafter.choose_pick(s, team, self._ai_pool_for(team))
            event = s.apply_action(champ)
            self.log.append({
                "type": "ai_action", "game": game.game_number, "kind": kind,
                "team": team, "champion": champ, "wasted": event.wasted,
                "text": f"AI {team} {kind}s {champ or '(no ban)'}.",
            })
            if game.draft_complete:
                self._resolve_game()
                return

    def act(self, champion: str | None) -> dict:
        """Apply the human's next draft action; returns state or error dict."""
        if self.phase != "draft":
            return {"error": f"not in draft phase (phase={self.phase})",
                    "state": self.state()}
        game = self.series.current_game
        action = game.current_action() if game else None
        if action is None:
            return {"error": "draft already complete", "state": self.state()}
        kind, slot, team = action
        if team != self.human_team:
            return {"error": "not the human's turn", "state": self.state()}
        if champion is not None and champion not in self.catalog:
            return {"error": f"unknown champion {champion!r}",
                    "state": self.state()}
        try:
            event = self.series.apply_action(champion)
        except IllegalPickError as exc:
            self.log.append({
                "type": "illegal_pick", "game": game.game_number,
                "champion": exc.champion, "reason": exc.reason,
                "text": f"Illegal pick blocked: {exc.champion} — {exc.reason}. "
                        f"Champion select restarts at the point of error; pick again.",
            })
            return {"error": str(exc), "reason": exc.reason, "state": self.state()}
        except DraftError as exc:
            return {"error": str(exc), "state": self.state()}
        entry = {
            "type": "human_action", "game": game.game_number, "kind": kind,
            "team": team, "champion": champion, "wasted": event.wasted,
            "text": f"You {kind} {champion or '(no ban)'}.",
        }
        if event.wasted:
            entry["text"] += (" Wasted ban — that champion was already "
                              "unavailable; the ban is spent with no restart.")
        self.log.append(entry)
        if game.draft_complete:
            self._resolve_game()
        else:
            self._run_ai_turns()
        return {"state": self.state()}

    def _resolve_game(self) -> None:
        s = self.series
        game = s.current_game
        assert game is not None
        plan = series_plan(s, self.catalog, self.team_pools)
        prob = self._win_probability(game.slot_a_team, plan)
        winner = (game.slot_a_team if self.rng.random() < prob["p_slot_a_wins"]
                  else game.slot_b_team)
        self.last_game_result = {
            "game": game.game_number, "winner": winner,
            "blue": game.blue_team, "red": game.red_team,
            "first_pick": game.slot_a_team,
            "picks": {game.slot_a_team: list(game.picks["A"]),
                      game.slot_b_team: list(game.picks["B"])},
            "bans": {game.slot_a_team: list(game.bans["A"]),
                     game.slot_b_team: list(game.bans["B"])},
            "wasted_bans": len(game.wasted_bans),
            "win_probability": prob,
            "pool_plan": plan,
        }
        self.log.append({
            "type": "game_result", "game": game.game_number, "winner": winner,
            "text": f"Game {game.game_number}: {winner} wins "
                    f"(model gave {prob['slot_a_team']} "
                    f"{prob['p_slot_a_wins']:.1%}).",
        })
        s.complete_game(winner)
        self.phase = "series_over" if s.series_over else "game_over"
        if s.series_over:
            self.log.append({
                "type": "series_result", "winner": s.series_winner,
                "text": f"Series: {s.series_winner} wins "
                        f"{s.score[s.series_winner]}-"
                        f"{s.score[s.opponent(s.series_winner)]}.",
            })

    def _win_probability(self, slot_a_team: str, plan: dict) -> dict:
        """Transparent outcome model: Elo strength + first-pick pricing +
        pool-depth differential. Depth is a small term by design — the
        strength-adjusted backtest found no significant depth effect
        beyond strength, so the model does not pretend otherwise."""
        s = self.series
        a, b = slot_a_team, s.opponent(slot_a_team)
        ratings = self.strength["ratings"]
        aliases = self.strength["aliases"]
        elo_a = ratings.get(aliases.get(a, a), {}).get("elo", 1500.0)
        elo_b = ratings.get(aliases.get(b, b), {}).get("elo", 1500.0)
        strength = (elo_a - elo_b) / 400.0 * math.log(10) / 2.0
        pricing = self.tendencies.first_pick_edge(s.game_number)
        first_pick = (pricing["rate"] - 0.5) * 2.0
        def total_depth(team: str) -> int:
            return sum(row["depth"] for row in plan["teams"][team])
        def min_depth(team: str) -> int:
            return min(row["depth"] for row in plan["teams"][team])
        pool_edge = ((total_depth(a) - total_depth(b)) * 0.01
                     + (min_depth(a) - min_depth(b)) * 0.03)
        logit = strength + first_pick + pool_edge
        return {
            "slot_a_team": a, "p_slot_a_wins": round(_logistic(logit), 4),
            "components": {"elo_strength": round(strength, 3),
                           "first_pick_pricing": round(first_pick, 3),
                           "pool_depth": round(pool_edge, 3)},
            "elo": {a: elo_a, b: elo_b},
            "pricing_basis": pricing,
        }

    def next_game(self) -> dict:
        if self.phase != "game_over":
            raise DraftError(f"cannot start next game from phase {self.phase}")
        self.phase = "selection"
        self._begin_selection()
        return self.state()

    # ---- state ---------------------------------------------------------
    def _champion_status(self) -> list[dict]:
        s = self.series
        game = s.current_game
        out = []
        for c in self.catalog.champions:
            reason = s.pick_block_reason(c.name, self.human_team)
            status = "available"
            if c.name in s.disabled_champions:
                status = "disabled"
            elif s.fearless_blocked_for(c.name, self.human_team):
                status = "fearless"
            elif game is not None and c.name in game.all_picks():
                status = "picked"
            elif game is not None and c.name in game.all_bans():
                status = "banned"
            out.append({
                "name": c.name, "role": c.role, "secondary_role": c.secondary_role,
                "status": status, "block_reason": reason,
                "bannable": (s.is_bannable(c.name, self.human_team)
                             if game is not None else False),
            })
        return out

    def state(self) -> dict:
        s = self.series
        game = s.current_game
        plan = series_plan(s, self.catalog, self.team_pools)
        player_plan = None
        if all(self.lineups[t] for t in (s.team_a, s.team_b)):
            player_plan = player_series_plan(
                s, {t: self.lineups[t] for t in (s.team_a, s.team_b)},
                self.pools_by_player)
        action = game.current_action() if game else None
        return {
            "teams": [s.team_a, s.team_b],
            "human_team": self.human_team, "ai_team": self.ai_team,
            "score": dict(s.score), "game_number": s.game_number,
            "phase": self.phase,
            "priority_holder": s.priority_holder,
            "selection_prompt": self.selection_prompt,
            "current_action": ({"kind": action[0], "slot": action[1],
                                "team": action[2],
                                "human_turn": action[2] == self.human_team}
                               if action else None),
            "blue": game.blue_team if game else None,
            "red": game.red_team if game else None,
            "first_pick": game.slot_a_team if game else None,
            "picks": ({game.slot_a_team: list(game.picks["A"]),
                       game.slot_b_team: list(game.picks["B"])} if game else {}),
            "bans": ({game.slot_a_team: list(game.bans["A"]),
                      game.slot_b_team: list(game.bans["B"])} if game else {}),
            "fearless_banned": sorted(s.fearless_banned),
            "total_unavailable_at_draft": s.total_unavailable_at_draft(s.game_number),
            "pool_plan": plan,
            "player_plan": player_plan,
            "lineups": self.lineups,
            "champions": self._champion_status(),
            "last_game_result": self.last_game_result,
            "series_winner": s.series_winner,
            "log": self.log[-40:],
        }


class SessionStore:
    """In-memory session registry for the local web server."""

    def __init__(self, tendencies: TendencyEngine, catalog: ChampionCatalog,
                 player_book: PlayerBook):
        self.tendencies = tendencies
        self.catalog = catalog
        self.player_book = player_book
        self._sessions: dict[str, DraftSession] = {}
        self._lock = threading.Lock()

    def create(self, team_a: str, team_b: str, human_team: str, seed: int = 7,
               fearless_mode: str = "full", selection_mode: str = "first_selection",
               human_priority_first: bool = True) -> tuple[str, DraftSession]:
        session = DraftSession(
            team_a, team_b, human_team, self.tendencies, self.catalog,
            self.player_book, seed=seed,
            fearless_mode=FearlessMode(fearless_mode),
            selection_mode=SelectionMode(selection_mode),
            human_priority_first=human_priority_first)
        sid = uuid.uuid4().hex[:12]
        with self._lock:
            self._sessions[sid] = session
        return sid, session

    def get(self, sid: str) -> DraftSession:
        with self._lock:
            session = self._sessions.get(sid)
        if session is None:
            raise DraftError(f"unknown session {sid!r}")
        return session
