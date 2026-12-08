"""Fearless Draft engine — verified rules implementation.

Rules source: Riot 2025 First Stand Tournament Ruleset §7.5.4-7.5.8,
2025 MSI Ruleset §6.1.1.2 (side selection), LoL Esports Season Start 2026
(First Selection). Full citations in docs/RULES.md.

Core semantics:
- FULL Fearless (default, current official standard): any champion picked
  in a game is banned for BOTH teams for the rest of the series.
- SOFT Fearless (optional historical mode, LPL 2024 trial): only the team
  that picked a champion loses it; the opponent may still pick it.
- Standard bans (10 per game, 5 per team) reset every game.
- Draft order (20 actions): Bans ABABAB -> Picks ABBAAB -> Bans BABA ->
  Picks BAAB, where A = first-pick team, B = second-pick team.
- Error rules: picking an unavailable champion is blocked and champion
  select restarts at the point of error (state unchanged, re-pick);
  banning an unavailable champion consumes the ban with no restart
  (a wasted ban — recorded and flagged).
- Side/priority: Game 1 priority holder is configurable (higher seed /
  coin flip); Games 2+ the loser of the previous game holds priority.
  CLASSIC mode: holder chooses side, A = Blue. FIRST_SELECTION mode
  (2026, default): holder chooses side OR draft priority, opponent
  chooses the remaining dimension; side and A/B slot are independent.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class FearlessMode(Enum):
    FULL = "full"
    SOFT = "soft"


class SelectionMode(Enum):
    CLASSIC = "classic"
    FIRST_SELECTION = "first_selection"


class IllegalPickError(ValueError):
    """A pick that champion select would restart on (§7.5.7)."""

    def __init__(self, champion: str, reason: str):
        super().__init__(f"Illegal pick {champion!r}: {reason}")
        self.champion = champion
        self.reason = reason


class DraftError(ValueError):
    pass


# (kind, slot) — slot "A" = first-pick team, "B" = second-pick team.
DRAFT_SEQUENCE: tuple[tuple[str, str], ...] = (
    ("ban", "A"), ("ban", "B"), ("ban", "A"), ("ban", "B"), ("ban", "A"), ("ban", "B"),
    ("pick", "A"), ("pick", "B"), ("pick", "B"), ("pick", "A"), ("pick", "A"), ("pick", "B"),
    ("ban", "B"), ("ban", "A"), ("ban", "B"), ("ban", "A"),
    ("pick", "B"), ("pick", "A"), ("pick", "A"), ("pick", "B"),
)

STANDARD_BANS_PER_GAME = 10
PICKS_PER_GAME = 10


@dataclass
class DraftEvent:
    step: int
    kind: str          # "ban" | "pick"
    team: str
    champion: str | None
    wasted: bool = False
    note: str = ""


@dataclass
class GameState:
    game_number: int
    blue_team: str
    red_team: str
    slot_a_team: str   # first-pick team (draft order), may differ from Blue
    slot_b_team: str
    bans: dict[str, list[str]] = field(default_factory=lambda: {"A": [], "B": []})
    picks: dict[str, list[str]] = field(default_factory=lambda: {"A": [], "B": []})
    step: int = 0
    events: list[DraftEvent] = field(default_factory=list)
    wasted_bans: list[DraftEvent] = field(default_factory=list)

    @property
    def draft_complete(self) -> bool:
        return self.step >= len(DRAFT_SEQUENCE)

    def team_of_slot(self, slot: str) -> str:
        if slot == "A":
            return self.slot_a_team
        if slot == "B":
            return self.slot_b_team
        raise DraftError(f"unknown draft slot {slot!r}")

    def current_action(self) -> tuple[str, str, str] | None:
        """(kind, slot, team) of the next action, or None when complete."""
        if self.draft_complete:
            return None
        kind, slot = DRAFT_SEQUENCE[self.step]
        return kind, slot, self.team_of_slot(slot)

    def all_picks(self) -> list[str]:
        return self.picks["A"] + self.picks["B"]

    def all_bans(self) -> list[str]:
        return self.bans["A"] + self.bans["B"]

    def picks_of(self, team: str) -> list[str]:
        if team == self.slot_a_team:
            return list(self.picks["A"])
        if team == self.slot_b_team:
            return list(self.picks["B"])
        raise DraftError(f"unknown team {team!r} in this game")


@dataclass
class SeriesState:
    team_a: str
    team_b: str
    best_of: int = 5
    fearless_mode: FearlessMode = FearlessMode.FULL
    selection_mode: SelectionMode = SelectionMode.FIRST_SELECTION
    disabled_champions: frozenset[str] = frozenset()
    score: dict[str, int] = field(default_factory=dict)
    game_number: int = 1
    fearless_banned: set[str] = field(default_factory=set)          # FULL mode
    fearless_banned_by_team: dict[str, set[str]] = field(default_factory=dict)  # SOFT
    priority_holder: str = ""
    games: list[GameState] = field(default_factory=list)
    current_game: GameState | None = None
    series_winner: str | None = None

    def __post_init__(self) -> None:
        if not self.team_a.strip() or not self.team_b.strip():
            raise DraftError("team names must be non-empty")
        if self.team_a == self.team_b:
            raise DraftError("a series needs two different teams")
        if self.best_of not in (1, 3, 5):
            raise DraftError("best_of must be 1, 3 or 5")
        if not self.score:
            self.score = {self.team_a: 0, self.team_b: 0}
        if not self.priority_holder:
            self.priority_holder = self.team_a
        if not self.fearless_banned_by_team:
            self.fearless_banned_by_team = {self.team_a: set(), self.team_b: set()}

    @property
    def wins_needed(self) -> int:
        return self.best_of // 2 + 1

    @property
    def series_over(self) -> bool:
        return self.series_winner is not None

    def opponent(self, team: str) -> str:
        if team == self.team_a:
            return self.team_b
        if team == self.team_b:
            return self.team_a
        raise DraftError(f"unknown team {team!r}")

    # ---- pool ladder -------------------------------------------------
    @staticmethod
    def fearless_count_entering(game_number: int) -> int:
        """Fearless Bans in force before game `game_number` (FULL mode)."""
        return PICKS_PER_GAME * (game_number - 1)

    def total_unavailable_at_draft(self, game_number: int) -> int:
        """Champions unavailable once the game's standard bans are spent.

        The official ladder: G1=10, G2=20, G3=30, G4=40, G5=50.
        """
        return self.fearless_count_entering(game_number) + STANDARD_BANS_PER_GAME

    # ---- availability ------------------------------------------------
    def fearless_blocked_for(self, champion: str, team: str) -> bool:
        if self.fearless_mode is FearlessMode.FULL:
            return champion in self.fearless_banned
        return champion in self.fearless_banned_by_team.get(team, set())

    def pick_block_reason(self, champion: str, team: str) -> str | None:
        """Why `team` cannot pick `champion` right now, or None if legal."""
        game = self.current_game
        if champion in self.disabled_champions:
            return "champion is disabled for this event/patch"
        if self.fearless_blocked_for(champion, team):
            if self.fearless_mode is FearlessMode.FULL:
                return "Fearless-banned (picked earlier in this series)"
            return "Fearless-banned for this team (Soft Fearless)"
        if game is not None:
            if champion in game.all_picks():
                return "already picked in this game"
            if champion in game.all_bans():
                return "banned in this game (standard ban)"
        return None

    def is_pickable(self, champion: str, team: str) -> bool:
        return self.pick_block_reason(champion, team) is None

    def is_bannable(self, champion: str, team: str | None = None) -> bool:
        """A ban is meaningful only if it can still deny a pick.

        With `team` (the banning team): meaningful only if the OPPONENT
        could still pick the champion — in SOFT mode, banning a champion
        the opponent already lost to Fearless denies nothing. Without
        `team`: meaningful if at least one team could still pick it."""
        if champion in self.disabled_champions:
            return False
        game = self.current_game
        if game is not None and (champion in game.all_picks()
                                 or champion in game.all_bans()):
            return False
        if self.fearless_mode is FearlessMode.FULL:
            return champion not in self.fearless_banned
        if team is not None:
            return not self.fearless_blocked_for(champion, self.opponent(team))
        return not all(champion in s for s in self.fearless_banned_by_team.values())

    # ---- selection (side / priority) ---------------------------------
    def resolve_selection(
        self,
        holder_choice: tuple[str, str],
        opponent_choice: tuple[str, str] | None = None,
    ) -> tuple[str, str]:
        """Resolve pre-game selection. Returns (blue_team, slot_a_team).

        holder_choice is ("side", "blue"|"red") or ("priority", "first"|"second").
        CLASSIC: holder must choose a side; A = Blue; opponent_choice ignored.
        FIRST_SELECTION: holder chooses one dimension, opponent chooses the
        other; opponent_choice is required and must be the other dimension.
        """
        holder = self.priority_holder
        opp = self.opponent(holder)
        kind, value = holder_choice
        valid_values = {"side": ("blue", "red"), "priority": ("first", "second")}
        if kind not in valid_values:
            raise DraftError(f"unknown selection dimension {kind!r}")
        if value not in valid_values[kind]:
            raise DraftError(f"invalid {kind} choice {value!r}; "
                             f"expected one of {valid_values[kind]}")
        if self.selection_mode is SelectionMode.CLASSIC:
            if kind != "side":
                raise DraftError("CLASSIC mode: priority holder chooses a side")
            blue = holder if value == "blue" else opp
            return blue, blue
        # FIRST_SELECTION
        if opponent_choice is None:
            raise DraftError("FIRST_SELECTION: opponent must choose the remaining dimension")
        okind, ovalue = opponent_choice
        if okind not in valid_values:
            raise DraftError(f"unknown selection dimension {okind!r}")
        if ovalue not in valid_values[okind]:
            raise DraftError(f"invalid {okind} choice {ovalue!r}; "
                             f"expected one of {valid_values[okind]}")
        if {kind, okind} != {"side", "priority"}:
            raise DraftError("holder and opponent must choose different dimensions")
        choices = {kind: (holder, value), okind: (opp, ovalue)}
        side_chooser, side_value = choices["side"]
        blue = side_chooser if side_value == "blue" else self.opponent(side_chooser)
        prio_chooser, prio_value = choices["priority"]
        slot_a = prio_chooser if prio_value == "first" else self.opponent(prio_chooser)
        return blue, slot_a

    def start_game(
        self,
        holder_choice: tuple[str, str],
        opponent_choice: tuple[str, str] | None = None,
    ) -> GameState:
        if self.series_over:
            raise DraftError("series is already decided")
        if self.current_game is not None:
            raise DraftError("previous game is not closed — call complete_game "
                             "first so its picks join the Fearless bans")
        blue, slot_a = self.resolve_selection(holder_choice, opponent_choice)
        red = self.opponent(blue)
        slot_b = self.opponent(slot_a)
        game = GameState(game_number=self.game_number, blue_team=blue,
                         red_team=red, slot_a_team=slot_a, slot_b_team=slot_b)
        self.current_game = game
        self.games.append(game)
        return game

    # ---- draft actions -----------------------------------------------
    def apply_action(self, champion: str | None) -> DraftEvent:
        """Apply the next draft action.

        Pick of an unavailable champion raises IllegalPickError and leaves
        state unchanged (champion select restarts at the point of error).
        Ban of an unavailable champion is recorded as a wasted ban and the
        draft continues. champion=None on a ban step is an intentional
        no-ban (legal, not wasted).
        """
        game = self.current_game
        if game is None:
            raise DraftError("no game in progress — call start_game first")
        action = game.current_action()
        if action is None:
            raise DraftError("draft is already complete")
        kind, slot, team = action
        step = game.step
        if kind == "pick":
            if champion is None:
                raise DraftError("a pick step requires a champion")
            reason = self.pick_block_reason(champion, team)
            if reason is not None:
                raise IllegalPickError(champion, reason)
            game.picks[slot].append(champion)
            event = DraftEvent(step=step, kind="pick", team=team, champion=champion)
        else:  # ban
            if champion is None:
                event = DraftEvent(step=step, kind="ban", team=team, champion=None,
                                   note="intentional no-ban")
            elif self.is_bannable(champion, team):
                game.bans[slot].append(champion)
                event = DraftEvent(step=step, kind="ban", team=team, champion=champion)
            else:
                event = DraftEvent(step=step, kind="ban", team=team, champion=champion,
                                   wasted=True,
                                   note="wasted ban: champion already unavailable (§7.5.8)")
                game.wasted_bans.append(event)
        game.events.append(event)
        game.step += 1
        return event

    # ---- game / series end -------------------------------------------
    def complete_game(self, winner: str) -> None:
        game = self.current_game
        if game is None or not game.draft_complete:
            raise DraftError("draft must be complete before the game can end")
        if winner not in (self.team_a, self.team_b):
            raise DraftError(f"unknown winner {winner!r}")
        # Fearless carry-over: exactly the 10 picks join the banned set.
        for slot in ("A", "B"):
            team = game.team_of_slot(slot)
            for champ in game.picks[slot]:
                self.fearless_banned.add(champ)
                self.fearless_banned_by_team[team].add(champ)
        self.score[winner] += 1
        if self.score[winner] >= self.wins_needed:
            self.series_winner = winner
        else:
            # Loser of the previous game holds priority for the next game.
            self.priority_holder = self.opponent(winner)
            self.game_number += 1
        self.current_game = None
