"""Planner, tendency-engine, and simulator tests (real derived data)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from fearless_draft_lab.champions import ChampionCatalog  # noqa: E402
from fearless_draft_lab.engine import SeriesState  # noqa: E402
from fearless_draft_lab.planner import (  # noqa: E402
    project_depth, role_depths, series_plan, team_pool_from_tendencies,
)
from fearless_draft_lab.simulator import simulate_series  # noqa: E402
from fearless_draft_lab.tendencies import TendencyEngine, wilson_interval  # noqa: E402


class DataTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = TendencyEngine.load()
        cls.catalog = ChampionCatalog.load()


class TestDataset(DataTestCase):
    def test_dataset_shape(self):
        p = self.t.provenance
        self.assertEqual(p["series"], 745)
        self.assertEqual(p["games"], 1739)
        self.assertEqual(len(self.catalog), 156)
        self.assertEqual(len(self.t.team_names()), 54)

    def test_cloud9_present_with_53_series_worth_of_games(self):
        c9 = self.t.team("Cloud9 Kia")
        self.assertEqual(c9["games"], 142)
        self.assertEqual(c9["wins"], 90)


class TestPricing(DataTestCase):
    def test_pricing_matches_verified_brief(self):
        # Slot-A (first-pick) pricing, derived from draft records.
        rows = {r["game"]: r for r in self.t.first_pick_pricing()}
        self.assertAlmostEqual(rows[1]["rate"], 402 / 743, places=3)
        self.assertAlmostEqual(rows[5]["rate"], 20 / 30, places=3)
        self.assertEqual(rows[5]["games"], 30)
        self.assertEqual(rows[1]["games"], 743)
        # Blue-side pricing matches the tendency brief's table.
        side = {r["game"]: r for r in self.t.side_pricing()}
        self.assertAlmostEqual(side[1]["rate"], 0.5329, places=3)
        self.assertAlmostEqual(side[5]["rate"], 0.7000, places=3)

    def test_first_selection_decoupling_in_real_data(self):
        ev = self.t.first_selection_evidence()
        self.assertEqual(ev.get("2025_slot_a_red", 0), 0)   # 2025: A always Blue
        self.assertEqual(ev["2026_slot_a_red"], 244)        # 2026: decoupled

    def test_wilson_interval_widens_for_small_samples(self):
        lo5, hi5 = wilson_interval(21, 30)
        lo1, hi1 = wilson_interval(397, 745)
        self.assertGreater(hi5 - lo5, hi1 - lo1)
        self.assertLess(lo5, 0.70)
        self.assertGreater(hi5, 0.70)

    def test_recommendation_mentions_sample(self):
        rec = self.t.recommend_selection(5)
        self.assertIn("FIRST PICK", rec)
        self.assertIn("20/30", rec)


class TestTendencies(DataTestCase):
    def test_cloud9_late_fade(self):
        fade = self.t.late_series_fade("Cloud9 Kia")
        self.assertAlmostEqual(fade["early"]["rate"], 84 / 126, places=3)
        self.assertAlmostEqual(fade["late"]["rate"], 6 / 16, places=3)
        self.assertGreater(fade["fade_pp"], 20)

    def test_top_picks_match_brief(self):
        top = dict(self.t.top_picks("Cloud9 Kia", 3))
        self.assertEqual(top.get("Corki"), 24)
        self.assertEqual(top.get("Ezreal"), 22)

    def test_prediction_filters_unavailable(self):
        preds = self.t.predict_picks("Cloud9 Kia", 4, unavailable={"Corki", "Ezreal"})
        names = [p["champion"] for p in preds]
        self.assertNotIn("Corki", names)
        self.assertNotIn("Ezreal", names)
        self.assertTrue(all(p["score"] >= p["overall_picks"] for p in preds))

    def test_prediction_sorted_by_score(self):
        preds = self.t.predict_picks("Cloud9 Kia", 5, limit=10)
        scores = [p["score"] for p in preds]
        self.assertEqual(scores, sorted(scores, reverse=True))


class TestPlanner(DataTestCase):
    def test_projection_exhaustion(self):
        depths, exhaustion = project_depth(depth_now=5, games_remaining_after_current=4,
                                           consumption_per_game=2, targeted_bans=1,
                                           current_game=1)
        self.assertEqual(depths, [2, 0, 0, 0])
        self.assertEqual(exhaustion, 3)

    def test_projection_safe_pool_never_exhausts(self):
        _, exhaustion = project_depth(depth_now=20, games_remaining_after_current=4)
        self.assertIsNone(exhaustion)

    def test_role_depths_shrink_with_fearless(self):
        s = SeriesState(team_a="Cloud9 Kia", team_b="FlyQuest")
        pool = team_pool_from_tendencies(self.t, self.catalog, "Cloud9 Kia")
        before = {d.role: d.depth for d in role_depths(s, self.catalog, "Cloud9 Kia", pool)}
        # Simulate Fearless removing C9's top mid picks.
        s.fearless_banned |= {"Corki", "Azir", "Taliyah"}
        after = {d.role: d.depth for d in role_depths(s, self.catalog, "Cloud9 Kia", pool)}
        self.assertLess(after["mid"], before["mid"])

    def test_series_plan_structure(self):
        s = SeriesState(team_a="Cloud9 Kia", team_b="FlyQuest")
        pools = {x: team_pool_from_tendencies(self.t, self.catalog, x)
                 for x in ("Cloud9 Kia", "FlyQuest")}
        plan = series_plan(s, self.catalog, pools)
        self.assertEqual(plan["total_unavailable_at_draft"], 10)
        self.assertIn("runs_out_first", plan)
        self.assertTrue(plan["recommendations"])
        for team in ("Cloud9 Kia", "FlyQuest"):
            self.assertEqual(len(plan["teams"][team]), 5)


class TestSimulator(DataTestCase):
    def test_full_bo5_invariants(self):
        result = simulate_series("Cloud9 Kia", "FlyQuest", self.t, self.catalog, seed=7)
        self.assertIn(result["series_winner"], ("Cloud9 Kia", "FlyQuest"))
        self.assertEqual(max(result["score"].values()), 3)
        all_picks = [c for g in result["games"] for picks in g["picks"].values() for c in picks]
        self.assertEqual(len(all_picks), len(set(all_picks)))  # Fearless: no repeats
        self.assertEqual(result["distinct_champions_played"], 10 * len(result["games"]))
        self.assertTrue(all(g["wasted_bans"] == 0 for g in result["games"]))
        for g in result["games"]:
            for team, picks in g["picks"].items():
                self.assertEqual(len(picks), 5)
                roles = [self.catalog.get(c).role for c in picks]
                self.assertEqual(len(set(roles)), 5, f"{team} G{g['game']} roles {roles}")

    def test_deterministic_with_seed(self):
        r1 = simulate_series("Cloud9 Kia", "FlyQuest", self.t, self.catalog, seed=42)
        r2 = simulate_series("Cloud9 Kia", "FlyQuest", self.t, self.catalog, seed=42)
        self.assertEqual(r1["score"], r2["score"])
        self.assertEqual([g["winner"] for g in r1["games"]],
                         [g["winner"] for g in r2["games"]])

    def test_first_selection_decoupling_visible(self):
        result = simulate_series("Cloud9 Kia", "FlyQuest", self.t, self.catalog, seed=7)
        g1 = result["games"][0]
        # Game 1 pricing edge is positive, so the holder takes first pick
        # and the opponent takes Blue — side and draft order differ.
        self.assertEqual(g1["first_pick"], "Cloud9 Kia")
        self.assertEqual(g1["blue"], "FlyQuest")

    def test_pool_ladder_in_simulation(self):
        result = simulate_series("Cloud9 Kia", "FlyQuest", self.t, self.catalog, seed=3)
        for g in result["games"]:
            self.assertEqual(g["pool_plan_before"]["total_unavailable_at_draft"],
                             10 * g["game"])


if __name__ == "__main__":
    unittest.main()
