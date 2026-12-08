"""Regression tests for the 8 Dec 2026 audit fixes (B1-B13).

Each test proves the failing scenario from the audit now behaves
correctly. B8 (flex-role data) and B12 (score-aware games_left) were
closed in the follow-up round: Locke/Zaahen lanes come from the
dataset's own per-player picks, and exhaustion is reported on both
the worst-case and earliest-clinch horizons.
"""
import http.client
import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from fearless_draft_lab import web  # noqa: E402
from fearless_draft_lab.champions import ChampionCatalog  # noqa: E402
from fearless_draft_lab.engine import (  # noqa: E402
    DraftError, FearlessMode, SelectionMode, SeriesState,
)
from fearless_draft_lab.interactive import DraftSession  # noqa: E402
from fearless_draft_lab.planner import (  # noqa: E402
    role_depths, series_games_remaining, series_plan,
    team_pool_from_tendencies,
)
from fearless_draft_lab.players import PlayerBook  # noqa: E402
from fearless_draft_lab.simulator import AutoDrafter, simulate_series  # noqa: E402
from fearless_draft_lab.tendencies import TendencyEngine  # noqa: E402

CHAMPS = [f"Champ{i:03d}" for i in range(140)]
TENDENCIES = TendencyEngine.load()
CATALOG = ChampionCatalog.load()
CATALOG_NAMES = [c.name for c in CATALOG.champions]


def classic_series(**kwargs) -> SeriesState:
    return SeriesState(team_a="Alpha", team_b="Beta",
                       selection_mode=SelectionMode.CLASSIC, **kwargs)


def play_draft(series: SeriesState, pool_start: int) -> int:
    game = series.current_game
    idx = pool_start
    while not game.draft_complete:
        series.apply_action(CHAMPS[idx])
        idx += 1
    return idx


class TestB1CompletedDraftNotDiscarded(unittest.TestCase):
    def test_start_game_raises_until_complete_game(self):
        s = classic_series()
        s.start_game(("side", "blue"))
        play_draft(s, 0)
        with self.assertRaises(DraftError):
            s.start_game(("side", "blue"))
        # The finished draft was not discarded: picks still close out.
        self.assertEqual(s.fearless_banned, set())
        s.complete_game("Alpha")
        self.assertEqual(len(s.fearless_banned), 10)
        s.start_game(("side", "blue"))  # now legal


class TestB2SameTeamRejected(unittest.TestCase):
    def test_same_team_both_sides_raises(self):
        with self.assertRaises(DraftError):
            SeriesState(team_a="X", team_b="X")

    def test_empty_team_name_raises(self):
        with self.assertRaises(DraftError):
            SeriesState(team_a="", team_b="Y")
        with self.assertRaises(DraftError):
            SeriesState(team_a="  ", team_b="Y")


class TestB3SelectionValidation(unittest.TestCase):
    def test_invalid_side_value_raises(self):
        s = SeriesState(team_a="Alpha", team_b="Beta")
        with self.assertRaises(DraftError):
            s.resolve_selection(("side", "gren"), ("priority", "first"))

    def test_invalid_priority_value_raises(self):
        s = SeriesState(team_a="Alpha", team_b="Beta")
        with self.assertRaises(DraftError):
            s.resolve_selection(("priority", "middle"), ("side", "blue"))

    def test_unknown_dimension_raises(self):
        s = SeriesState(team_a="Alpha", team_b="Beta")
        with self.assertRaises(DraftError):
            s.resolve_selection(("banana", "blue"), ("priority", "first"))

    def test_invalid_opponent_value_raises(self):
        s = SeriesState(team_a="Alpha", team_b="Beta")
        with self.assertRaises(DraftError):
            s.resolve_selection(("priority", "first"), ("side", "purple"))

    def test_classic_invalid_side_raises(self):
        s = classic_series()
        with self.assertRaises(DraftError):
            s.resolve_selection(("side", "green"))

    def test_valid_choices_still_resolve(self):
        s = SeriesState(team_a="Alpha", team_b="Beta")
        # Holder Alpha takes first pick; Beta chooses Red side -> Alpha Blue.
        blue, slot_a = s.resolve_selection(("priority", "first"), ("side", "red"))
        self.assertEqual((blue, slot_a), ("Alpha", "Alpha"))


class TestB4StrictTypesAndSlots(unittest.TestCase):
    def test_unknown_slot_raises(self):
        s = classic_series()
        game = s.start_game(("side", "blue"))
        with self.assertRaises(DraftError):
            game.team_of_slot("C")

    def test_unknown_team_picks_raises(self):
        s = classic_series()
        game = s.start_game(("side", "blue"))
        with self.assertRaises(DraftError):
            game.picks_of("Nobody")


class TestB5ChampionAndTeamValidation(unittest.TestCase):
    def _session(self) -> DraftSession:
        session = DraftSession("Cloud9 Kia", "FlyQuest", "Cloud9 Kia",
                               TENDENCIES, CATALOG, PlayerBook.load(), seed=7)
        session.select("first_pick")
        return session

    def test_unknown_champion_act_errors_without_state_change(self):
        session = self._session()
        step_before = session.series.current_game.step
        result = session.act("NotAChampion")
        self.assertIn("error", result)
        self.assertIn("unknown champion", result["error"])
        self.assertEqual(session.series.current_game.step, step_before)

    def test_session_creation_unknown_team_raises(self):
        with self.assertRaises(DraftError):
            DraftSession("NoSuchTeam", "FlyQuest", "FlyQuest",
                         TENDENCIES, CATALOG, PlayerBook.load())


class TestB6PlannerConsumptionAndTies(unittest.TestCase):
    def _pool(self, top_depth: int) -> dict[str, list[str]]:
        # Non-top roles are deep (never exhaust) so only top drives the
        # exhaustion comparison.
        deep = CATALOG_NAMES[10:30]
        return {"top": CATALOG_NAMES[:top_depth], "jungle": deep, "mid": deep,
                "adc": deep, "support": deep}

    def test_soft_mode_exhausts_later_than_full(self):
        full = SeriesState(team_a="Alpha", team_b="Beta",
                           fearless_mode=FearlessMode.FULL)
        soft = SeriesState(team_a="Alpha", team_b="Beta",
                           fearless_mode=FearlessMode.SOFT)
        pool = self._pool(5)
        full_top = role_depths(full, "Alpha", pool)[0]
        soft_top = role_depths(soft, "Alpha", pool)[0]
        self.assertEqual(full_top.exhaustion_game, 3)
        self.assertEqual(soft_top.exhaustion_game, 4)

    def test_equal_exhaustion_is_a_tie(self):
        s = SeriesState(team_a="Alpha", team_b="Beta")
        pools = {"Alpha": self._pool(3), "Beta": self._pool(3)}
        plan = series_plan(s, CATALOG, pools)
        self.assertTrue(plan["runs_out_tie"])
        self.assertIsNone(plan["runs_out_first"])

    def test_shallower_pool_wins_exhaustion_tiebreak(self):
        s = SeriesState(team_a="Alpha", team_b="Beta")
        pools = {"Alpha": self._pool(2), "Beta": self._pool(3)}
        plan = series_plan(s, CATALOG, pools)
        self.assertFalse(plan["runs_out_tie"])
        self.assertEqual(plan["runs_out_first"], "Alpha")


class TestB7SoftBannableTeamAware(unittest.TestCase):
    def test_soft_ban_of_opponent_blocked_champion_is_wasted(self):
        s = classic_series(fearless_mode=FearlessMode.SOFT)
        s.start_game(("side", "blue"))
        idx = play_draft(s, 0)
        alpha_pick = s.current_game.picks_of("Alpha")[0]
        s.complete_game("Alpha")
        # Beta lost G1, holds priority, takes Blue -> slot A, bans first.
        s.start_game(("side", "blue"))
        self.assertFalse(s.is_bannable(alpha_pick, "Beta"))
        self.assertTrue(s.is_bannable(alpha_pick, "Alpha"))
        event = s.apply_action(alpha_pick)
        self.assertTrue(event.wasted)


class TestB10Boundaries(unittest.TestCase):
    def test_negative_limit_returns_empty(self):
        self.assertEqual(TENDENCIES.predict_picks("Cloud9 Kia", 1, limit=-1), [])
        self.assertEqual(TENDENCIES.top_picks("Cloud9 Kia", -3), [])

    def test_simulate_unknown_team_raises_draft_error(self):
        with self.assertRaises(DraftError):
            simulate_series("NoSuchTeam", "FlyQuest", TENDENCIES, CATALOG)

    def test_team_pool_unknown_team_raises_draft_error(self):
        with self.assertRaises(DraftError):
            team_pool_from_tendencies(TENDENCIES, CATALOG, "NoSuchTeam")

    def test_cli_unknown_team_exits_2(self):
        from fearless_draft_lab import cli
        self.assertEqual(cli.main(["scout", "NoSuchTeam"]), 2)


class TestB11PoolExhaustionDomainError(unittest.TestCase):
    def test_exhausted_pool_raises_draft_error(self):
        s = SeriesState(team_a="Cloud9 Kia", team_b="FlyQuest",
                        selection_mode=SelectionMode.CLASSIC,
                        disabled_champions=frozenset(CATALOG_NAMES))
        s.start_game(("side", "blue"))
        drafter = AutoDrafter(TENDENCIES, CATALOG)
        with self.assertRaises(DraftError):
            drafter.choose_pick(s, "Cloud9 Kia", {})

    def test_roles_filled_tolerates_unknown_pick(self):
        s = SeriesState(team_a="Cloud9 Kia", team_b="FlyQuest",
                        selection_mode=SelectionMode.CLASSIC)
        game = s.start_game(("side", "blue"))
        game.picks["A"].append("NotAChampion")
        drafter = AutoDrafter(TENDENCIES, CATALOG)
        self.assertEqual(drafter._roles_filled(s, "Cloud9 Kia"), set())


class TestB8FlexRolesResolved(unittest.TestCase):
    def test_no_champion_is_flex(self):
        self.assertEqual(
            [c.name for c in CATALOG.champions if c.role == "flex"], [])

    def test_locke_is_mid_from_dataset_picks(self):
        locke = CATALOG.get("Locke")
        self.assertEqual(locke.role, "mid")
        self.assertIn("Locke", [c.name for c in CATALOG.by_role("mid")])

    def test_zaahen_is_jungle_primary_top_secondary(self):
        zaahen = CATALOG.get("Zaahen")
        self.assertEqual(zaahen.role, "jungle")
        self.assertEqual(zaahen.secondary_role, "top")
        self.assertTrue(zaahen.plays("top"))
        self.assertIn("Zaahen", [c.name for c in CATALOG.by_role("top")])


class TestB12ScoreAwareHorizons(unittest.TestCase):
    def _series_at(self, score_a: int, score_b: int, game: int) -> SeriesState:
        s = SeriesState(team_a="Alpha", team_b="Beta")
        s.score = {"Alpha": score_a, "Beta": score_b}
        s.game_number = game
        return s

    def test_horizons_at_2_0_entering_game_3(self):
        h = series_games_remaining(self._series_at(2, 0, 3))
        self.assertEqual(h["worst_case_after_current"], 2)      # G4, G5
        self.assertEqual(h["earliest_clinch_after_current"], 0)  # clinch in G3

    def test_horizons_at_2_2_entering_game_5(self):
        h = series_games_remaining(self._series_at(2, 2, 5))
        self.assertEqual(h["worst_case_after_current"], 0)
        self.assertEqual(h["earliest_clinch_after_current"], 0)

    def test_horizons_at_0_0_entering_game_1(self):
        h = series_games_remaining(self._series_at(0, 0, 1))
        self.assertEqual(h["worst_case_after_current"], 4)
        self.assertEqual(h["earliest_clinch_after_current"], 2)  # 3-0 ends it

    def test_exhaustion_reported_on_both_horizons(self):
        # Depth 5 under FULL (3 lost/game): worst case exhausts in G5,
        # but at 2-0 the series can clinch in G3, so the guaranteed
        # horizon shows no exhaustion.
        s = self._series_at(2, 0, 3)
        deep = CATALOG_NAMES[10:30]
        pool = {"top": CATALOG_NAMES[:5], "jungle": deep, "mid": deep,
                "adc": deep, "support": deep}
        top = role_depths(s, "Alpha", pool)[0]
        self.assertEqual(top.exhaustion_game, 5)
        self.assertIsNone(top.exhaustion_game_earliest_clinch)

    def test_series_plan_carries_horizons_and_basis_note(self):
        s = self._series_at(2, 0, 3)
        deep = CATALOG_NAMES[10:30]
        pool = {"top": CATALOG_NAMES[:5], "jungle": deep, "mid": deep,
                "adc": deep, "support": deep}
        plan = series_plan(s, CATALOG, {"Alpha": pool, "Beta": pool})
        self.assertEqual(plan["games_remaining"]["worst_case_after_current"], 2)
        self.assertTrue(any("worst case" in r for r in plan["recommendations"]))


class TestWebAuditFixes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def get(self, path):
        req = urllib.request.Request(self.base + path)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, resp.read().decode()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode()

    def post(self, path, payload):
        req = urllib.request.Request(
            self.base + path, data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, resp.read().decode()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode()

    # B9: HTTP status mapping
    def test_unknown_api_route_is_404(self):
        status, _ = self.get("/api/nope")
        self.assertEqual(status, 404)

    def test_simulate_unknown_team_is_400(self):
        status, _ = self.get("/api/simulate?a=NoSuchTeam&b=FlyQuest")
        self.assertEqual(status, 400)

    def test_simulate_bad_seed_is_400(self):
        status, _ = self.get("/api/simulate?seed=abc")
        self.assertEqual(status, 400)

    def test_scout_unknown_team_is_400(self):
        status, _ = self.get("/api/scout?team=NoSuchTeam")
        self.assertEqual(status, 400)

    # B4: strict JSON types on session creation
    def test_string_priority_flag_is_400(self):
        status, _ = self.post("/api/session/new", {
            "team_a": "Cloud9 Kia", "team_b": "FlyQuest",
            "human_team": "Cloud9 Kia", "human_priority_first": "false"})
        self.assertEqual(status, 400)

    def test_float_seed_is_400(self):
        status, _ = self.post("/api/session/new", {
            "team_a": "Cloud9 Kia", "team_b": "FlyQuest",
            "human_team": "Cloud9 Kia", "seed": 7.5})
        self.assertEqual(status, 400)

    def test_unknown_champion_act_is_400(self):
        status, body = self.post("/api/session/new", {
            "team_a": "Cloud9 Kia", "team_b": "FlyQuest",
            "human_team": "Cloud9 Kia", "seed": 7})
        self.assertEqual(status, 200)
        sid = json.loads(body)["session"]
        status, _ = self.post("/api/session/select",
                              {"session": sid, "choice": "first_pick"})
        self.assertEqual(status, 200)
        status, body = self.post("/api/session/act",
                                 {"session": sid, "champion": "NotAChampion"})
        self.assertEqual(status, 400)
        self.assertIn("unknown champion", json.loads(body)["error"])

    # B13: Content-Length validation
    def _raw_post_status(self, content_length: str) -> int:
        host, port = self.server.server_address
        conn = http.client.HTTPConnection(host, port, timeout=10)
        conn.putrequest("POST", "/api/session/new")
        conn.putheader("Content-Type", "application/json")
        conn.putheader("Content-Length", content_length)
        conn.endheaders(b"{}")
        resp = conn.getresponse()
        resp.read()
        conn.close()
        return resp.status

    def test_negative_content_length_is_400(self):
        self.assertEqual(self._raw_post_status("-1"), 400)

    def test_oversized_content_length_is_400(self):
        self.assertEqual(self._raw_post_status("70000"), 400)


if __name__ == "__main__":
    unittest.main()
