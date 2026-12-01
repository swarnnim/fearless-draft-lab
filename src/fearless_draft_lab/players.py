"""Per-player champion pools and lineups (derived GRID aggregates).

Phase 1 planned at team level. Fearless exhaustion actually happens to
*players*: a team's mid laner runs out of comfort picks, not "the team".
This module loads data/players.json (282 players, pools by role, modal
lineups for 46 teams) and feeds the planner's per-player exhaustion
projections and the interactive board's AI.

Pools were verified against the roster record: e.g. Faker's top picks
(Viktor 19, Galio 13, Ryze 13) and Thanatos's (Renekton 21, Gnar 20)
match independent recounts from GRID meta rosters.
"""
from __future__ import annotations

import json
from pathlib import Path

from .champions import ROLES
from .strength import load_strength

_DATA = Path(__file__).parent / "data"


class PlayerBook:
    def __init__(self, payload: dict):
        self.payload = payload
        self.players: dict[str, dict] = payload["players"]
        self.lineups: dict[str, dict] = payload["lineups"]
        self._aliases: dict[str, str] = load_strength()["aliases"]

    @classmethod
    def load(cls, path: Path | None = None) -> "PlayerBook":
        return cls(json.loads((path or _DATA / "players.json").read_text(encoding="utf-8")))

    @property
    def provenance(self) -> dict:
        return self.payload["provenance"]

    def canonical_team(self, team: str) -> str:
        return self._aliases.get(team, team)

    def player(self, name: str) -> dict:
        if name not in self.players:
            raise KeyError(f"unknown player {name!r}")
        return self.players[name]

    def pool(self, name: str, role: str | None = None) -> list[str]:
        """The player's comfort pool for a role (default: primary role)."""
        p = self.player(name)
        return list(p["pools"].get(role or p["primary_role"], []))

    def lineup(self, team: str) -> dict[str, str] | None:
        """Modal five for a team as {role: player}, or None if unknown."""
        entry = self.lineups.get(self.canonical_team(team))
        if not entry:
            return None
        return {role: entry[role]["player"] for role in ROLES if role in entry}

    def lineup_pools(self, team: str) -> dict[str, list[str]] | None:
        """{role: comfort pool} for the team's modal lineup."""
        lineup = self.lineup(team)
        if lineup is None:
            return None
        return {role: self.pool(player, role) for role, player in lineup.items()}

    def scout_player(self, name: str) -> dict:
        p = self.player(name)
        return {
            "name": p["name"], "primary_role": p["primary_role"],
            "games": p["games"], "win_rate": p["win_rate"],
            "teams": p["teams"],
            "top_picks": list(p["picks"].items())[:10],
            "pools": p["pools"],
            "pool_sizes": {r: len(v) for r, v in p["pools"].items()},
        }
