"""Phase 2 per-player pool tests.

Anchors are verified against the GRID meta roster record (independent
recounts during the Phase 2 build): Thanatos Renekton 21 / Gnar 20,
Faker Viktor 19, Chovy Galio 18 — the shipped aggregates must match.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from fearless_draft_lab.champions import ROLES, ChampionCatalog  # noqa: E402
from fearless_draft_lab.engine import SeriesState  # noqa: E402
from fearless_draft_lab.planner import player_depths, player_series_plan  # noqa: E402
from fearless_draft_lab.players import PlayerBook  # noqa: E402


class TestPlayerData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = PlayerBook.load()
        cls.catalog = ChampionCatalog.load()

    def test_inventory(self):
        self.assertEqual(len(self.book.players), 282)
        self.assertEqual(self.book.provenance["roster_rows_used"], 17415)
        total_games = sum(p["games"] for p in self.book.players.values())
        self.assertEqual(total_games, 17415)

    def test_pick_check_against_drafts(self):
        check = self.book.provenance["roster_vs_draft_pick_check"]
        self.assertEqual(check["team_games_checked"], 3478)
        self.assertEqual(check["mismatches"], 14)

    def test_known_player_pools(self):
        thanatos = self.book.player("Thanatos")
        self.assertEqual(thanatos["primary_role"], "top")
        self.assertEqual(list(thanatos["picks"].items())[:2],
                         [("Renekton", 21), ("Gnar", 20)])
        faker = self.book.player("Faker")
        self.assertEqual(list(faker["picks"].items())[0], ("Viktor", 19))
        chovy = self.book.player("Chovy")
        self.assertEqual(list(chovy["picks"].items())[0], ("Galio", 18))

    def test_pools_consistent_with_picks(self):
        for p in self.book.players.values():
            for role, pool in p["pools"].items():
                self.assertIn(role, ROLES)
                for champ in pool:
                    self.assertGreaterEqual(p["picks"][champ], 2)
                    c = self.catalog.get(champ)
                    self.assertIn(role, (c.role, c.secondary_role))

    def test_primary_role_is_modal(self):
        for p in self.book.players.values():
            if p["role_games"]:
                modal = max(p["role_games"].items(), key=lambda kv: kv[1])[0]
                # Ties break by Counter order in the build; modal must be a max.
                self.assertEqual(p["role_games"][p["primary_role"]],
                                 p["role_games"][modal])

    def test_lineups_complete(self):
        self.assertEqual(len(self.book.lineups), 46)
        for team, lineup in self.book.lineups.items():
            self.assertEqual(set(lineup), set(ROLES), team)

    def test_cloud9_lineup(self):
        self.assertEqual(self.book.lineup("Cloud9 Kia"), {
            "top": "Thanatos", "jungle": "Blaber", "mid": "Loki",
            "adc": "Zven", "support": "Vulcan"})

    def test_lineup_pools_nonempty(self):
        pools = self.book.lineup_pools("Cloud9 Kia")
        for role in ROLES:
            self.assertGreaterEqual(len(pools[role]), 4, role)


class TestPlayerPlanner(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = PlayerBook.load()

    def _series_with_fearless(self, fearless):
        s = SeriesState(team_a="Cloud9 Kia", team_b="FlyQuest")
        s.fearless_banned = set(fearless)
        s.game_number = 3
        return s

    def test_player_depths_counts_remaining(self):
        lineup = self.book.lineup("Cloud9 Kia")
        pools = {p: self.book.pool(p, r) for r, p in lineup.items()}
        series = self._series_with_fearless({"Renekton", "Gnar", "Vi"})
        depths = {d.player: d for d in player_depths(series, "Cloud9 Kia", lineup, pools)}
        self.assertEqual(depths["Thanatos"].depth, len(pools["Thanatos"]) - 2)
        self.assertNotIn("Renekton", depths["Thanatos"].remaining)
        self.assertEqual(depths["Blaber"].depth, len(pools["Blaber"]) - 1)

    def test_exhaustion_projection(self):
        lineup = self.book.lineup("Cloud9 Kia")
        pools = {p: self.book.pool(p, r) for r, p in lineup.items()}
        # Strip Thanatos to 3 remaining: at 3/game consumption he is gone by G4.
        keep = pools["Thanatos"][:3]
        fearless = set(pools["Thanatos"][3:])
        series = self._series_with_fearless(fearless)
        depths = {d.player: d for d in player_depths(series, "Cloud9 Kia", lineup, pools)}
        self.assertEqual(depths["Thanatos"].remaining, keep)
        self.assertEqual(depths["Thanatos"].exhaustion_game, 4)
        self.assertEqual(depths["Thanatos"].risk, "thin")

    def test_player_series_plan_identifies_first_exhaustion(self):
        lineups = {t: self.book.lineup(t) for t in ("Cloud9 Kia", "FlyQuest")}
        pools = {}
        for lineup in lineups.values():
            for role, player in lineup.items():
                pools[player] = self.book.pool(player, role)
        series = self._series_with_fearless(set(pools["Thanatos"][2:]))
        plan = player_series_plan(series, lineups, pools)
        self.assertEqual(plan["runs_out_first"], "Cloud9 Kia")
        self.assertEqual(plan["first_exhaustion"]["Cloud9 Kia"]["player"], "Thanatos")
        self.assertTrue(any("Thanatos" in r for r in plan["recommendations"]))


if __name__ == "__main__":
    unittest.main()
