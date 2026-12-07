"""Web UI tests: real HTTP round-trips against the stdlib server.

Added in the S5 coverage session (2026-12-07): web.py sat at 58% because
only the interactive engine had tests. These tests drive the actual
Handler on an ephemeral port — dashboard, board, JSON APIs, and a full
session flow (create -> selection -> draft acts -> error paths).
"""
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

TEAM_A = "Cloud9 Kia"
TEAM_B = "FlyQuest"


def _request(base, path, payload=None):
    url = base + path
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode()


class TestWebServer(unittest.TestCase):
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
        return _request(self.base, path)

    def post(self, path, payload):
        return _request(self.base, path, payload)

    # ---- pages -------------------------------------------------------
    def test_dashboard_renders_pricing_and_simulation(self):
        status, body = self.get(f"/?a={TEAM_A.replace(' ', '+')}&b={TEAM_B}&seed=7")
        self.assertEqual(status, 200)
        self.assertIn("Fearless Draft Lab", body)
        self.assertIn("Game 1", body)
        self.assertIn(TEAM_A, body)

    def test_board_page_renders(self):
        status, body = self.get("/board")
        self.assertEqual(status, 200)
        self.assertIn("<html", body.lower())

    # ---- JSON APIs ---------------------------------------------------
    def test_pricing_api(self):
        status, body = self.get("/api/pricing")
        self.assertEqual(status, 200)
        rows = json.loads(body)
        self.assertTrue(rows)
        self.assertIn("game", rows[0])
        self.assertIn("rate", rows[0])

    def test_scout_api(self):
        status, body = self.get(f"/api/scout?team={TEAM_A.replace(' ', '+')}")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertEqual(payload["team"], TEAM_A)
        self.assertIn("profile", payload)
        self.assertIn("predicted_picks_g4", payload)

    def test_simulate_api(self):
        status, body = self.get(
            f"/api/simulate?a={TEAM_A.replace(' ', '+')}&b={TEAM_B}&seed=7")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertTrue(payload["games"])
        self.assertIn("winner", payload["games"][0])

    def test_players_api(self):
        status, body = self.get(f"/api/players?team={TEAM_A.replace(' ', '+')}")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertEqual(payload["team"], TEAM_A)
        self.assertIn("players", payload)

    def test_unknown_session_state_reports_error(self):
        status, body = self.get("/api/session/state?session=bogus-id")
        self.assertIn("error", json.loads(body))

    # ---- session flow --------------------------------------------------
    def test_session_flow_selection_to_draft(self):
        status, body = self.post("/api/session/new", {
            "team_a": TEAM_A, "team_b": TEAM_B, "human_team": TEAM_A, "seed": 7})
        self.assertEqual(status, 200)
        created = json.loads(body)
        sid = created["session"]
        state = created["state"]
        self.assertEqual(state["phase"], "selection")

        # Acting before selection resolves is a 400, state unchanged.
        status, body = self.post("/api/session/act",
                                 {"session": sid, "champion": None})
        self.assertEqual(status, 400)
        self.assertIn("not in draft phase", json.loads(body)["error"])

        # Resolve First Selection with the first offered option.
        options = state["selection_prompt"]["options"]
        self.assertTrue(options)
        status, body = self.post("/api/session/select",
                                 {"session": sid, "choice": options[0]})
        self.assertEqual(status, 200)
        state = json.loads(body)["state"]
        self.assertEqual(state["phase"], "draft")

        # State endpoint agrees.
        status, body = self.get(f"/api/session/state?session={sid}")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["state"]["phase"], "draft")

        # No-bans (champion=None) succeed on ban steps; the first pick
        # step must refuse None with the engine's reason.
        saw_ban_ok = False
        pick_error = None
        for _ in range(30):
            status, body = self.post("/api/session/act",
                                     {"session": sid, "champion": None})
            payload = json.loads(body)
            if status == 200:
                saw_ban_ok = True
                continue
            pick_error = payload.get("error", "")
            break
        self.assertTrue(saw_ban_ok, "expected at least one legal no-ban")
        self.assertIn("requires a champion", pick_error or "")

        # next_game mid-draft is refused.
        status, body = self.post("/api/session/next", {"session": sid})
        self.assertEqual(status, 400)

    def test_session_new_missing_keys_is_400(self):
        status, body = self.post("/api/session/new", {})
        self.assertEqual(status, 400)
        self.assertIn("error", json.loads(body))

    def test_unknown_post_route_is_404(self):
        status, body = self.post("/api/nope", {})
        self.assertEqual(status, 404)


class TestRenderHelpers(unittest.TestCase):
    def test_options_marks_selected_team(self):
        html = web._options(TEAM_A)
        self.assertIn(f'<option value="{TEAM_A}" selected>', html)
        self.assertIn(f'<option value="{TEAM_B}">', html)

    def test_render_dashboard_direct(self):
        html = web.render_dashboard(TEAM_A, TEAM_B, seed=3)
        self.assertIn("Fearless Draft Lab", html)
        self.assertIn(TEAM_B, html)
        self.assertIn("Unavailable at draft", html)

    def test_render_board_direct(self):
        html = web.render_board()
        self.assertIn("<html", html.lower())


if __name__ == "__main__":
    unittest.main()
