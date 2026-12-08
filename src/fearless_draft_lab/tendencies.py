"""Tendency engine over derived GRID aggregates.

Answers three coach questions:
1. What does the opponent pick/ban, overall and by game number?
2. What is first pick worth in Game N? (priced from 1,739 real games,
   with sample sizes and Wilson intervals shown honestly)
3. Given what Fearless has removed, what is the opponent likely to pick next?
"""
from __future__ import annotations

import json
import math
from pathlib import Path

_DATA = Path(__file__).parent / "data"


def wilson_interval(wins: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for a binomial proportion."""
    if n == 0:
        return 0.0, 1.0
    p = wins / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - margin), min(1.0, centre + margin)


class TendencyEngine:
    def __init__(self, aggregates: dict):
        self.agg = aggregates
        self.teams: dict[str, dict] = aggregates["teams"]

    @classmethod
    def load(cls, path: Path | None = None) -> "TendencyEngine":
        return cls(json.loads((path or _DATA / "aggregates.json").read_text(encoding="utf-8")))

    # ---- dataset -----------------------------------------------------
    @property
    def provenance(self) -> dict:
        return self.agg["provenance"]

    def team_names(self) -> list[str]:
        return sorted(self.teams, key=lambda t: -self.teams[t]["games"])

    def team(self, name: str) -> dict:
        if name not in self.teams:
            raise KeyError(f"unknown team {name!r}; known: {self.team_names()[:8]}...")
        return self.teams[name]

    # ---- first-pick pricing ------------------------------------------
    def first_pick_pricing(self) -> list[dict]:
        """First-pick (slot A) win rate by game number, with 95% CI.

        Slot A is derived from each game's draft record (first actor), so
        2026 First Selection games — where Red can hold first pick — are
        priced correctly instead of being folded into the Blue-side rate."""
        rows = []
        for n_str, row in sorted(self.agg["first_pick_win_rate_by_game"].items(),
                                 key=lambda kv: int(kv[0])):
            lo, hi = wilson_interval(row["first_pick_wins"], row["games"])
            rows.append({
                "game": int(n_str), "first_pick_wins": row["first_pick_wins"],
                "games": row["games"], "rate": row["rate"],
                "ci95": (round(lo, 4), round(hi, 4)),
                "edge_vs_coinflip_pp": round((row["rate"] - 0.5) * 100, 1),
            })
        return rows

    def side_pricing(self) -> list[dict]:
        """Blue-side win rate by game number (the other First Selection
        dimension), with 95% CI."""
        rows = []
        for n_str, row in sorted(self.agg["blue_win_rate_by_game"].items(),
                                 key=lambda kv: int(kv[0])):
            lo, hi = wilson_interval(row["blue_wins"], row["games"])
            rows.append({
                "game": int(n_str), "blue_wins": row["blue_wins"],
                "games": row["games"], "rate": row["rate"],
                "ci95": (round(lo, 4), round(hi, 4)),
                "edge_vs_coinflip_pp": round((row["rate"] - 0.5) * 100, 1),
            })
        return rows

    def first_selection_evidence(self) -> dict:
        """How often slot A was Red, by year — decoupling in real data."""
        return self.agg.get("first_selection_evidence", {})

    def first_pick_edge(self, game_number: int) -> dict:
        for row in self.first_pick_pricing():
            if row["game"] == game_number:
                return row
        raise KeyError(f"no pricing for game {game_number}")

    def recommend_selection(self, game_number: int) -> str:
        """First Selection advice: take first pick when its priced edge is
        positive; the edge grows as the pool shrinks (slot-A G1 +4.1pp ->
        G5 +16.7pp, small Game 5 sample — see CI)."""
        row = self.first_pick_edge(game_number)
        if row["edge_vs_coinflip_pp"] >= 5:
            return (f"Take FIRST PICK: priced at {row['rate']:.1%} "
                    f"({row['first_pick_wins']}/{row['games']}, 95% CI "
                    f"{row['ci95'][0]:.0%}-{row['ci95'][1]:.0%}).")
        if row["edge_vs_coinflip_pp"] > 0:
            return (f"First pick slightly favoured ({row['rate']:.1%}, "
                    f"n={row['games']}); side comfort can override.")
        return (f"First pick not favoured in Game {game_number} "
                f"({row['rate']:.1%}, n={row['games']}); take preferred side.")

    # ---- team profiles ------------------------------------------------
    def top_picks(self, team: str, limit: int = 10) -> list[tuple[str, int]]:
        return list(self.team(team)["picks"].items())[:max(0, limit)]

    def top_bans(self, team: str, limit: int = 10) -> list[tuple[str, int]]:
        return list(self.team(team)["bans"].items())[:max(0, limit)]

    def bans_against(self, team: str, limit: int = 10) -> list[tuple[str, int]]:
        return list(self.team(team)["bans_against"].items())[:max(0, limit)]

    def win_rate_by_game(self, team: str) -> list[dict]:
        t = self.team(team)
        rows = []
        for n_str in sorted(t["games_by_game"], key=int):
            games = t["games_by_game"][n_str]
            wins = t["wins_by_game"][n_str]
            rows.append({"game": int(n_str), "wins": wins, "games": games,
                         "rate": round(wins / games, 4) if games else 0.0})
        return rows

    def late_series_fade(self, team: str) -> dict:
        """Early (G1-3) vs late (G4-5) win rate — the pool-depth signal."""
        rows = {r["game"]: r for r in self.win_rate_by_game(team)}
        def agg(games: list[int]) -> tuple[int, int]:
            w = sum(rows[g]["wins"] for g in games if g in rows)
            n = sum(rows[g]["games"] for g in games if g in rows)
            return w, n
        ew, en = agg([1, 2, 3])
        lw, ln = agg([4, 5])
        return {
            "early": {"wins": ew, "games": en, "rate": round(ew / en, 4) if en else 0.0},
            "late": {"wins": lw, "games": ln, "rate": round(lw / ln, 4) if ln else 0.0},
            "fade_pp": round(((ew / en) - (lw / ln)) * 100, 1) if en and ln else None,
        }

    # ---- prediction ---------------------------------------------------
    def predict_picks(
        self,
        team: str,
        game_number: int,
        unavailable: set[str] | frozenset[str] = frozenset(),
        limit: int = 8,
        game_weight: float = 2.0,
    ) -> list[dict]:
        """Rank the team's likely next picks.

        Score = overall pick count + game_weight * picks in this game
        number, over champions still available. Counts are raw historical
        frequencies (skeleton model; a smoothed Bayesian version is on the
        roadmap)."""
        t = self.team(team)
        overall = t["picks"]
        by_game = t["picks_by_game"].get(str(game_number), {})
        scored = []
        for champ, count in overall.items():
            if champ in unavailable:
                continue
            g = by_game.get(champ, 0)
            scored.append({"champion": champ, "score": count + game_weight * g,
                           "overall_picks": count, "game_picks": g})
        scored.sort(key=lambda r: (-r["score"], r["champion"]))
        return scored[:max(0, limit)]

    def predict_bans(
        self,
        team: str,
        unavailable: set[str] | frozenset[str] = frozenset(),
        limit: int = 8,
    ) -> list[dict]:
        """Champions this team most often bans (still available only)."""
        out = [{"champion": c, "bans": n}
               for c, n in self.team(team)["bans"].items() if c not in unavailable]
        return out[:limit]

    def meta_picks(self, limit: int = 15) -> list[tuple[str, int]]:
        return list(self.agg["champion_picks"].items())[:limit]

    def meta_bans(self, limit: int = 15) -> list[tuple[str, int]]:
        return list(self.agg["champion_bans"].items())[:limit]
