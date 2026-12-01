"""Phase 2 strength-layer tests: Elo, logistic regression, adjusted backtest.

The adjusted-backtest anchors are the verified 2 Dec 2026 Phase 2 run:
the pool-depth effect does NOT survive Elo adjustment (pooled depth
coef +0.023/champion, 95% CI includes 0), while the mechanical
exhaustion gradient (off-pool picks 23.5% G1 -> 52.4% G5) is real.
These tests lock both findings in as regression checks.
"""

import math
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from fearless_draft_lab.backtest import (  # noqa: E402
    exhaustion_stats, load_series, run_adjusted_backtest)
from fearless_draft_lab.strength import (  # noqa: E402
    elo_snapshots, expected_score, load_strength, logistic_fit)


def _series(sid, date, games, fmt="best-of-1"):
    return {"series_id": sid, "date": date, "format": fmt, "games": games}


def _game(blue, red, winner, n=1):
    return {"game": n, "blue": blue, "red": red, "winner": winner,
            "picks": [], "bans": []}


class TestElo(unittest.TestCase):
    def test_expected_score(self):
        self.assertAlmostEqual(expected_score(1500, 1500), 0.5)
        self.assertAlmostEqual(expected_score(1900, 1500), 10 / 11, places=6)
        self.assertAlmostEqual(expected_score(1500, 1900), 1 / 11, places=6)

    def test_no_lookahead_snapshot(self):
        series = [
            _series("1", "2025-01-01", [_game("A", "B", "A")]),
            _series("2", "2025-01-02", [_game("A", "B", "B")]),
        ]
        snaps, final = elo_snapshots(series, {}, k=32.0)
        # Entering series 1 both are at start; entering series 2, A leads.
        self.assertEqual(snaps["1"], {"A": 1500.0, "B": 1500.0})
        self.assertAlmostEqual(snaps["2"]["A"], 1516.0)
        self.assertAlmostEqual(snaps["2"]["B"], 1484.0)
        # After series 2 (B wins as underdog), ratings move back toward parity.
        self.assertLess(final["A"], 1516.0)
        self.assertGreater(final["B"], 1484.0)

    def test_aliases_fold_renames(self):
        series = [
            _series("1", "2025-01-01", [_game("Old Name", "B", "Old Name")]),
            _series("2", "2025-01-02", [_game("New Name", "B", "B")]),
        ]
        snaps, final = elo_snapshots(series, {"Old Name": "New Name"}, k=32.0)
        self.assertIn("New Name", snaps["2"])
        self.assertAlmostEqual(snaps["2"]["New Name"], 1516.0)
        self.assertEqual(set(final), {"New Name", "B"})

    def test_shipped_strength_table(self):
        payload = load_strength()
        self.assertEqual(len(payload["ratings"]), 47)
        self.assertEqual(payload["aliases"]["HANJIN BRION"], "OKSavingsBank BRION")
        top = next(iter(payload["ratings"]))
        self.assertEqual(top, "Gen.G Esports")
        self.assertAlmostEqual(payload["ratings"]["Cloud9 Kia"]["elo"], 1615.1, places=1)


class TestLogisticFit(unittest.TestCase):
    def test_recovers_known_coefficients(self):
        rng = random.Random(42)
        X, y = [], []
        for _ in range(4000):
            x1 = rng.gauss(0, 1)
            x2 = rng.gauss(0, 1)
            p = 1 / (1 + math.exp(-(-0.5 + 1.2 * x1 - 0.8 * x2)))
            X.append([x1, x2])
            y.append(1 if rng.random() < p else 0)
        fit = logistic_fit(X, y)
        self.assertAlmostEqual(fit["beta"][0], -0.5, delta=0.15)
        self.assertAlmostEqual(fit["beta"][1], 1.2, delta=0.15)
        self.assertAlmostEqual(fit["beta"][2], -0.8, delta=0.15)
        for lo, hi in fit["ci95"][1:]:
            self.assertLess(lo, hi)
        self.assertLess(fit["p"][1], 0.001)

    def test_null_feature_not_significant(self):
        rng = random.Random(1)
        X = [[rng.gauss(0, 1)] for _ in range(500)]
        y = [rng.randint(0, 1) for _ in range(500)]
        fit = logistic_fit(X, y)
        lo, hi = fit["ci95"][1]
        self.assertLess(lo, 0)
        self.assertGreater(hi, 0)


class TestAdjustedBacktest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.series = load_series()
        cls.result = run_adjusted_backtest(cls.series)

    def test_row_counts(self):
        self.assertEqual(self.result["rows"],
                         {"game1": 119, "game4": 71, "game5": 27, "series": 71})

    def test_depth_effect_does_not_survive_adjustment(self):
        term = self.result["late_pooled"]["elo_plus_depth"]["terms"]["depth_diff"]
        self.assertAlmostEqual(term["coef"], 0.023, delta=0.005)
        lo, hi = term["ci95"]
        self.assertLess(lo, 0)
        self.assertGreater(hi, 0)  # CI includes zero: no significant effect
        self.assertGreater(term["p"], 0.05)

    def test_elo_predicts_series_outcome(self):
        term = self.result["series_from_game4"]["elo_only"]["terms"]["elo_diff"]
        self.assertGreater(term["coef"], 0.4)
        self.assertLess(term["p"], 0.05)

    def test_confound_correlation(self):
        self.assertAlmostEqual(
            self.result["confound_correlation_elo_depth_late"], 0.294, delta=0.01)

    def test_even_elo_stratum(self):
        ev = self.result["even_elo_stratum"]
        self.assertEqual((ev["deeper_won"], ev["n"]), (23, 41))
        lo, hi = ev["ci95"]
        self.assertLess(lo, 0.5)
        self.assertGreater(hi, 0.5)

    def test_cv_depth_does_not_help(self):
        cv = self.result["cv_log_loss_late"]
        self.assertGreaterEqual(cv["elo_plus_depth"], cv["elo_only"] - 0.001)

    def test_player_level_depth_also_null(self):
        player = self.result["player_level"]
        self.assertEqual(player["n"], 98)
        weakest = player["elo_plus_player_weakest"]["terms"]["player_weakest_diff"]
        lo, hi = weakest["ci95"]
        self.assertLess(lo, 0)
        self.assertGreater(hi, 0)
        total = player["elo_plus_player_total"]["terms"]["player_total_diff"]
        self.assertAlmostEqual(total["coef"], 0.0, delta=0.01)

    def test_k_sensitivity_stable(self):
        for term in self.result["k_sensitivity"].values():
            lo, hi = term["ci95"]
            self.assertLess(lo, 0)
            self.assertGreater(hi, 0)


class TestExhaustionStats(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stats = exhaustion_stats(load_series())

    def test_available(self):
        self.assertIsNotNone(self.stats)

    def test_offpool_gradient(self):
        rates = [self.stats["offpool_by_game"][str(n)]["offpool_rate"]
                 for n in range(1, 6)]
        self.assertEqual(rates, sorted(rates))  # monotone increase G1->G5
        self.assertAlmostEqual(rates[0], 0.2346, delta=0.001)
        self.assertAlmostEqual(rates[4], 0.5241, delta=0.001)

    def test_thin_entering_game5(self):
        t = self.stats["thin_entering"]["5"]
        self.assertEqual((t["players"], t["games"]), (103, 29))
        self.assertAlmostEqual(t["players_per_game"], 3.55, delta=0.01)


if __name__ == "__main__":
    unittest.main()
