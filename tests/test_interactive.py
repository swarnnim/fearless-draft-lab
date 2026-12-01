"""Phase 2 interactive draft board tests (session level + HTTP level)."""

import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from fearless_draft_lab.champions import ROLES, ChampionCatalog  # noqa: E402
from fearless_draft_lab.engine import SelectionMode  # noqa: E402
from fearless_draft_lab.interactive import DraftSession  # noqa: E402
from fearless_draft_lab.players import PlayerBook  # noqa: E402
from fearless_draft_lab.tendencies import TendencyEngine  # noqa: E402
from fearless_draft_lab.web import Handler  # noqa: E402


def make_session(**kwargs):
    return DraftSession("Cloud9 Kia", "FlyQuest", "Cloud9 Kia",
                        TendencyEngine.load(), ChampionCatalog.load(),
                        PlayerBook.load(), seed=kwargs.pop("seed", 11), **kwargs)


def human_move(session):
    """One legal human action: ban first bannable, pick for unfilled role."""
    state = session.state()
    action = state["current_action"]
    assert action and action["human_turn"]
    if action["kind"] == "ban":
        champ = next(c["name"] for c in state["champions"] if c["bannable"])
        return session.act(champ)
    by_name = {c["name"]: c for c in state["champions"]}
    filled = {by_name[c]["role"] for c in state["picks"].get(state["human_team"], [])}
    available = [c for c in state["champions"] if c["status"] == "available"]
    for role in ROLES:
        if role in filled:
            continue
        for c in available:
            if c["role"] == role or c["secondary_role"] == role:
                return session.act(c["name"])
    return session.act(available[0]["name"])


def play_series(session, max_steps=600):
    steps = 0
    while session.phase != "series_over" and steps < max_steps:
        steps += 1
        if session.phase == "selection":
            opts = session.selection_prompt["options"]
            session.select("first_pick" if "first_pick" in opts else opts[0])
        elif session.phase == "game_over":
            session.next_game()
        else:
            result = human_move(session)
            assert "error" not in result, result
    assert session.phase == "series_over", "series did not complete"
    return session


class TestSessionFlow(unittest.TestCase):
    def test_full_series_completes_with_fearless_invariant(self):
        s = play_series(make_session())
        games = sum(s.series.score.values())
        self.assertIn(games, (3, 4, 5))
        self.assertEqual(len(s.series.fearless_banned), 10 * games)
        self.assertEqual(s.series.score[s.series.series_winner], 3)

    def test_ai_never_wastes_bans(self):
        s = play_series(make_session(seed=3))
        for game in s.series.games:
            for event in game.wasted_bans:
                self.assertEqual(event.team, s.human_team)

    def test_state_has_pool_meters_and_pricing(self):
        s = make_session()
        state = s.state()
        self.assertIsNotNone(state["player_plan"])
        self.assertEqual(len(state["player_plan"]["teams"]["Cloud9 Kia"]), 5)
        self.assertIn("pricing", state["selection_prompt"])
        self.assertEqual(len(state["champions"]), 156)

    def test_win_probability_breakdown_present(self):
        s = make_session()
        s.select("first_pick")
        while s.phase == "draft":
            human_move(s)
        result = s.last_game_result
        self.assertIsNotNone(result)
        prob = result["win_probability"]
        self.assertEqual(set(prob["components"]),
                         {"elo_strength", "first_pick_pricing", "pool_depth"})
        self.assertTrue(0 < prob["p_slot_a_wins"] < 1)


class TestRuleEnforcement(unittest.TestCase):
    def _session_in_game2_draft(self):
        s = make_session()
        s.select("first_pick")
        while s.phase == "draft":
            human_move(s)
        s.next_game()
        if s.phase == "selection":
            opts = s.selection_prompt["options"]
            s.select("first_pick" if "first_pick" in opts else opts[0])
        return s

    def test_illegal_pick_blocked_state_unchanged(self):
        s = self._session_in_game2_draft()
        # Advance to a human pick turn.
        while True:
            action = s.state()["current_action"]
            if action["kind"] == "pick":
                break
            human_move(s)
        target = sorted(s.series.fearless_banned)[0]
        before = (s.series.current_game.step,
                  list(s.series.current_game.picks["A"]),
                  list(s.series.current_game.picks["B"]))
        result = s.act(target)
        self.assertIn("error", result)
        self.assertIn("Fearless", result["reason"])
        after = (s.series.current_game.step,
                 list(s.series.current_game.picks["A"]),
                 list(s.series.current_game.picks["B"]))
        self.assertEqual(before, after)

    def test_wasted_ban_flagged_and_spent(self):
        s = self._session_in_game2_draft()
        action = s.state()["current_action"]
        self.assertEqual(action["kind"], "ban")
        target = sorted(s.series.fearless_banned)[0]
        result = s.act(target)
        self.assertNotIn("error", result)
        wasted = s.series.current_game.wasted_bans
        self.assertEqual(len(wasted), 1)
        self.assertEqual(wasted[0].champion, target)
        self.assertTrue(any(e.get("wasted") for e in s.log
                            if e["type"] == "human_action"))

    def test_act_out_of_phase_rejected(self):
        s = make_session()  # selection phase
        result = s.act("Ahri")
        self.assertIn("error", result)


class TestSelectionFlows(unittest.TestCase):
    def test_human_holder_takes_side(self):
        s = make_session()
        state = s.select("red")  # holder takes Red; AI takes priority dim
        self.assertEqual(state["red"], "Cloud9 Kia")
        self.assertEqual(state["first_pick"], "FlyQuest")  # AI took first pick (priced +)

    def test_ai_holder_then_human_chooses_remaining(self):
        s = make_session(human_priority_first=False)
        prompt = s.selection_prompt
        self.assertEqual(prompt["who"], "human")
        self.assertEqual(prompt["dimension"], "side")  # AI took first pick
        state = s.select("red")
        self.assertEqual(state["first_pick"], "FlyQuest")
        self.assertEqual(state["red"], "Cloud9 Kia")

    def test_classic_mode(self):
        s = make_session(selection_mode=SelectionMode.CLASSIC)
        state = s.select("blue")
        self.assertEqual(state["blue"], "Cloud9 Kia")
        self.assertEqual(state["first_pick"], "Cloud9 Kia")  # A = Blue in Classic
        s2 = play_series(make_session(selection_mode=SelectionMode.CLASSIC, seed=5))
        self.assertIsNotNone(s2.series.series_winner)


class TestHttpBoard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def _post(self, path, body):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode())

    def test_board_page_and_session_roundtrip(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/board",
                                    timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("Draft Board", resp.read().decode())
        status, data = self._post("/api/session/new", {
            "team_a": "Cloud9 Kia", "team_b": "FlyQuest",
            "human_team": "Cloud9 Kia", "seed": 11})
        self.assertEqual(status, 200)
        sid = data["session"]
        status, data = self._post("/api/session/select",
                                  {"session": sid, "choice": "first_pick"})
        self.assertEqual(status, 200)
        self.assertEqual(data["state"]["phase"], "draft")
        # Illegal pick over HTTP: ban-step pick of a picked champion is a
        # ban (legal), so instead try acting with a bogus session -> 400.
        status, data = self._post("/api/session/act",
                                  {"session": "nope", "champion": "Ahri"})
        self.assertEqual(status, 400)

    def test_players_endpoint(self):
        with urllib.request.urlopen(
                f"http://127.0.0.1:{self.port}/api/players?team=Cloud9%20Kia",
                timeout=10) as resp:
            data = json.loads(resp.read().decode())
        self.assertEqual(data["lineup"]["top"], "Thanatos")
        self.assertIn("Renekton", data["players"]["Thanatos"]["pools"]["top"])


if __name__ == "__main__":
    unittest.main()
