"""Draft-engine state-machine tests (verified Fearless rules)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from fearless_draft_lab.engine import (  # noqa: E402
    DRAFT_SEQUENCE, FearlessMode, IllegalPickError, SelectionMode, SeriesState,
)

CHAMPS = [f"Champ{i:03d}" for i in range(140)]


def play_game(series: SeriesState, winner: str, pool_start: int) -> int:
    """Play one full draft with fresh champions; returns next pool index."""
    game = series.current_game
    assert game is not None
    idx = pool_start
    while not game.draft_complete:
        series.apply_action(CHAMPS[idx])
        idx += 1
    series.complete_game(winner)
    return idx


def start_classic(series: SeriesState) -> None:
    series.start_game(("side", "blue"))


class TestDraftSequence(unittest.TestCase):
    def test_sequence_is_20_actions(self):
        self.assertEqual(len(DRAFT_SEQUENCE), 20)

    def test_sequence_matches_official_order(self):
        kinds = [k for k, _ in DRAFT_SEQUENCE]
        slots = [s for _, s in DRAFT_SEQUENCE]
        self.assertEqual(kinds, ["ban"] * 6 + ["pick"] * 6 + ["ban"] * 4 + ["pick"] * 4)
        self.assertEqual(slots, list("ABABAB") + list("ABBAAB") + list("BABA") + list("BAAB"))

    def test_each_team_gets_5_bans_5_picks(self):
        s = SeriesState(team_a="Alpha", team_b="Beta",
                        selection_mode=SelectionMode.CLASSIC)
        start_classic(s)
        play_game(s, "Alpha", 0)
        game = s.games[0]
        self.assertEqual(len(game.bans["A"]), 5)
        self.assertEqual(len(game.bans["B"]), 5)
        self.assertEqual(len(game.picks["A"]), 5)
        self.assertEqual(len(game.picks["B"]), 5)


class TestPoolLadder(unittest.TestCase):
    def test_ladder_10_20_30_40_50(self):
        s = SeriesState(team_a="Alpha", team_b="Beta")
        self.assertEqual([s.total_unavailable_at_draft(g) for g in range(1, 6)],
                         [10, 20, 30, 40, 50])

    def test_fearless_grows_by_exactly_10_per_game(self):
        s = SeriesState(team_a="Alpha", team_b="Beta",
                        selection_mode=SelectionMode.CLASSIC)
        idx = 0
        winners = ["Alpha", "Beta", "Alpha", "Beta"]
        for i, w in enumerate(winners):
            start_classic(s)
            idx = play_game(s, w, idx)
            self.assertEqual(len(s.fearless_banned), 10 * (i + 1))


class TestFearlessCarryOver(unittest.TestCase):
    def setUp(self):
        self.s = SeriesState(team_a="Alpha", team_b="Beta",
                             selection_mode=SelectionMode.CLASSIC)
        start_classic(self.s)
        self.idx = play_game(self.s, "Alpha", 0)

    def test_picked_champion_blocked_for_both_teams(self):
        picked = self.s.games[0].all_picks()[0]
        start_classic(self.s)
        self.assertFalse(self.s.is_pickable(picked, "Alpha"))
        self.assertFalse(self.s.is_pickable(picked, "Beta"))
        self.assertIn("Fearless", self.s.pick_block_reason(picked, "Beta"))

    def test_banned_only_champion_available_next_game(self):
        banned_only = self.s.games[0].all_bans()[0]
        start_classic(self.s)
        self.assertTrue(self.s.is_pickable(banned_only, "Alpha"))

    def test_no_repeat_picks_across_series(self):
        winners = ["Beta", "Alpha", "Beta", "Alpha"]
        idx = self.idx
        for w in winners:
            start_classic(self.s)
            idx = play_game(self.s, w, idx)
        all_picks = [c for g in self.s.games for c in g.all_picks()]
        self.assertEqual(len(all_picks), len(set(all_picks)))
        self.assertEqual(len(all_picks), 50)

    def test_standard_bans_may_repeat_across_games(self):
        banned_g1 = self.s.games[0].all_bans()[0]
        start_classic(self.s)
        self.assertTrue(self.s.is_bannable(banned_g1))


class TestErrorRules(unittest.TestCase):
    def setUp(self):
        self.s = SeriesState(team_a="Alpha", team_b="Beta",
                             selection_mode=SelectionMode.CLASSIC)
        start_classic(self.s)
        play_game(self.s, "Alpha", 0)
        start_classic(self.s)

    def test_picking_fearless_banned_raises_and_state_unchanged(self):
        picked_g1 = self.s.games[0].all_picks()[0]
        # Advance to first pick step (6 bans first).
        for i in range(6):
            self.s.apply_action(CHAMPS[30 + i])
        step_before = self.s.current_game.step
        with self.assertRaises(IllegalPickError):
            self.s.apply_action(picked_g1)
        self.assertEqual(self.s.current_game.step, step_before)
        # Re-pick with a legal champion succeeds (restart semantics).
        self.s.apply_action(CHAMPS[40])
        self.assertEqual(self.s.current_game.step, step_before + 1)

    def test_banning_unavailable_is_wasted_but_draft_continues(self):
        picked_g1 = self.s.games[0].all_picks()[0]
        event = self.s.apply_action(picked_g1)  # first action is a ban
        self.assertTrue(event.wasted)
        self.assertEqual(len(self.s.current_game.wasted_bans), 1)
        self.assertEqual(self.s.current_game.step, 1)
        self.assertNotIn(picked_g1, self.s.current_game.all_bans())

    def test_banning_already_banned_is_wasted(self):
        self.s.apply_action(CHAMPS[50])
        event = self.s.apply_action(CHAMPS[50])
        self.assertTrue(event.wasted)

    def test_intentional_no_ban_is_legal(self):
        event = self.s.apply_action(None)
        self.assertFalse(event.wasted)
        self.assertEqual(event.note, "intentional no-ban")

    def test_pick_of_banned_champion_blocked(self):
        for i in range(6):
            self.s.apply_action(CHAMPS[30 + i])
        with self.assertRaises(IllegalPickError):
            self.s.apply_action(CHAMPS[30])


class TestSelectionModes(unittest.TestCase):
    def test_classic_forces_a_equals_blue(self):
        s = SeriesState(team_a="Alpha", team_b="Beta",
                        selection_mode=SelectionMode.CLASSIC)
        game = s.start_game(("side", "red"))  # holder Alpha chooses Red
        self.assertEqual(game.blue_team, "Beta")
        self.assertEqual(game.slot_a_team, "Beta")

    def test_first_selection_decouples_side_from_draft_order(self):
        s = SeriesState(team_a="Alpha", team_b="Beta",
                        selection_mode=SelectionMode.FIRST_SELECTION)
        # Holder Alpha takes first pick; opponent Beta takes Blue side.
        game = s.start_game(("priority", "first"), ("side", "blue"))
        self.assertEqual(game.slot_a_team, "Alpha")   # Alpha drafts first
        self.assertEqual(game.blue_team, "Beta")      # ...but plays Red side
        self.assertEqual(game.red_team, "Alpha")

    def test_first_selection_holder_takes_side(self):
        s = SeriesState(team_a="Alpha", team_b="Beta",
                        selection_mode=SelectionMode.FIRST_SELECTION)
        game = s.start_game(("side", "red"), ("priority", "second"))
        self.assertEqual(game.blue_team, "Beta")
        self.assertEqual(game.slot_a_team, "Alpha")

    def test_first_selection_requires_opponent_choice(self):
        s = SeriesState(team_a="Alpha", team_b="Beta",
                        selection_mode=SelectionMode.FIRST_SELECTION)
        with self.assertRaises(ValueError):
            s.start_game(("side", "blue"))

    def test_loser_holds_priority_next_game(self):
        s = SeriesState(team_a="Alpha", team_b="Beta",
                        selection_mode=SelectionMode.CLASSIC)
        start_classic(s)
        play_game(s, "Alpha", 0)
        self.assertEqual(s.priority_holder, "Beta")
        start_classic(s)
        play_game(s, "Beta", 20)
        self.assertEqual(s.priority_holder, "Alpha")


class TestSoftFearless(unittest.TestCase):
    def test_soft_blocks_only_the_picking_team(self):
        s = SeriesState(team_a="Alpha", team_b="Beta",
                        selection_mode=SelectionMode.CLASSIC,
                        fearless_mode=FearlessMode.SOFT)
        start_classic(s)
        game = s.current_game
        idx = 0
        while not game.draft_complete:
            s.apply_action(CHAMPS[idx])
            idx += 1
        alpha_pick = game.picks_of("Alpha")[0]
        beta_pick = game.picks_of("Beta")[0]
        s.complete_game("Alpha")
        start_classic(s)
        self.assertFalse(s.is_pickable(alpha_pick, "Alpha"))
        self.assertTrue(s.is_pickable(alpha_pick, "Beta"))   # opponent may take it
        self.assertFalse(s.is_pickable(beta_pick, "Beta"))
        self.assertTrue(s.is_pickable(beta_pick, "Alpha"))


class TestSeriesEnd(unittest.TestCase):
    def test_first_to_three_wins_bo5(self):
        s = SeriesState(team_a="Alpha", team_b="Beta",
                        selection_mode=SelectionMode.CLASSIC)
        idx = 0
        for w in ["Alpha", "Alpha", "Beta", "Alpha"]:
            start_classic(s)
            idx = play_game(s, w, idx)
        self.assertTrue(s.series_over)
        self.assertEqual(s.series_winner, "Alpha")
        self.assertEqual(s.score, {"Alpha": 3, "Beta": 1})
        with self.assertRaises(ValueError):
            s.start_game(("side", "blue"))

    def test_disabled_champions_blocked(self):
        s = SeriesState(team_a="Alpha", team_b="Beta",
                        selection_mode=SelectionMode.CLASSIC,
                        disabled_champions=frozenset({"Champ00"}))
        start_classic(s)
        self.assertFalse(s.is_pickable("Champ00", "Alpha"))
        self.assertFalse(s.is_bannable("Champ00"))


if __name__ == "__main__":
    unittest.main()
