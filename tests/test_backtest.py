"""Backtest + dataset-integrity regression tests.

Expected values are the independently verified figures from the tendency
brief and the 2 Dec 2026 backtest run, so these tests double as regression
checks on the derived dataset.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from fearless_draft_lab.backtest import load_series, run_backtest  # noqa: E402


class TestDatasetIntegrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.series = load_series()

    def test_inventory(self):
        self.assertEqual(len(self.series), 745)
        self.assertEqual(sum(len(s["games"]) for s in self.series), 1739)

    def test_zero_repeat_picks(self):
        bad = 0
        for s in self.series:
            seen = set()
            for g in s["games"]:
                for p in g["picks"]:
                    if p["champion"] in seen:
                        bad += 1
                    seen.add(p["champion"])
        self.assertEqual(bad, 0)

    def test_zero_wasted_bans(self):
        bad = 0
        for s in self.series:
            fearless = set()
            for g in s["games"]:
                bad += sum(1 for b in g["bans"] if b["champion"] in fearless)
                fearless.update(p["champion"] for p in g["picks"])
        self.assertEqual(bad, 0)

    def test_blue_side_win_rates(self):
        wins = {}
        games = {}
        for s in self.series:
            for g in s["games"]:
                n = g["game"]
                games[n] = games.get(n, 0) + 1
                if g["winner"] == g["blue"]:
                    wins[n] = wins.get(n, 0) + 1
        self.assertEqual((wins[1], games[1]), (397, 745))
        self.assertEqual((wins[5], games[5]), (21, 30))


class TestBacktest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = run_backtest(load_series())

    def test_bo5_count(self):
        self.assertEqual(self.result["bo5_series"], 130)

    def test_game4_depth_signal(self):
        b = self.result["by_game"][4]
        self.assertEqual((b["deeper_won"], b["deeper_lost"], b["ties"]), (42, 25, 4))

    def test_game5_depth_signal(self):
        b = self.result["by_game"][5]
        self.assertEqual((b["deeper_won"], b["deeper_lost"], b["ties"]), (13, 11, 3))

    def test_series_depth_signal(self):
        b = self.result["series_from_game4_depth"]
        self.assertEqual((b["deeper_won"], b["deeper_lost"], b["ties"]), (39, 28, 4))


if __name__ == "__main__":
    unittest.main()
