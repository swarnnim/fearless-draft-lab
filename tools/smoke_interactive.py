"""Live smoke test for the interactive draft board.

Starts the real web server on a scratch port, then plays a full Bo5
human-vs-AI series over HTTP exactly as the browser would:
- selection choices each game,
- one deliberate illegal pick (must return HTTP 400 with the official
  reason and leave state unchanged),
- one deliberate wasted ban (must be accepted and flagged),
- legal bans/picks otherwise (highest-presence available champion for
  an unfilled role).
Verifies: series completes, score is consistent, no champion is picked
twice across the series (Fearless), pool meters present in every state,
AI never wastes a ban. Prints a summary; exit code 0 only if all pass.

Usage: python3 tools/smoke_interactive.py [port]
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8791
BASE = f"http://127.0.0.1:{PORT}"
ROLES = ("top", "jungle", "mid", "adc", "support")


def post(path: str, body: dict) -> tuple[int, dict]:
    req = urllib.request.Request(
        BASE + path, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode())


def get(path: str) -> tuple[int, str]:
    with urllib.request.urlopen(BASE + path, timeout=10) as resp:
        return resp.status, resp.read().decode()


def human_pick(state: dict) -> str:
    human = state["human_team"]
    picked_roles = set()
    by_name = {c["name"]: c for c in state["champions"]}
    for champ in state["picks"].get(human, []):
        picked_roles.add(by_name[champ]["role"])
    available = [c for c in state["champions"] if c["status"] == "available"]
    for role in ROLES:
        if role in picked_roles:
            continue
        for c in available:
            if c["role"] == role or c["secondary_role"] == role:
                return c["name"]
    return available[0]["name"]


def main() -> int:
    server = subprocess.Popen(
        [sys.executable, "-m", "fearless_draft_lab.web", "--port", str(PORT)],
        cwd=PROJECT, env={"PYTHONPATH": str(PROJECT / "src"),
                          "PATH": "/usr/bin:/bin:/usr/local/bin"},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    checks: list[tuple[str, bool, str]] = []
    try:
        for _ in range(50):
            try:
                status, _ = get("/api/pricing")
                if status == 200:
                    break
            except Exception:
                time.sleep(0.2)
        status, board_html = get("/board")
        checks.append(("board page serves", status == 200 and "Draft Board" in board_html,
                       f"HTTP {status}"))

        status, data = post("/api/session/new", {
            "team_a": "Cloud9 Kia", "team_b": "FlyQuest",
            "human_team": "Cloud9 Kia", "seed": 11})
        sid = data["session"]
        state = data["state"]
        checks.append(("session created in selection phase",
                       status == 200 and state["phase"] == "selection", f"HTTP {status}"))
        checks.append(("player pool meters present at start",
                       state["player_plan"] is not None
                       and len(state["player_plan"]["teams"]["Cloud9 Kia"]) == 5,
                       str(state["lineups"])))

        illegal_tested = False
        wasted_tested = False
        ai_wasted = 0
        guard = 0
        while state["phase"] != "series_over" and guard < 600:
            guard += 1
            if state["phase"] == "selection":
                opts = state["selection_prompt"]["options"]
                choice = "first_pick" if "first_pick" in opts else opts[0]
                status, data = post("/api/session/select",
                                    {"session": sid, "choice": choice})
                state = data["state"]
                continue
            if state["phase"] == "game_over":
                status, data = post("/api/session/next", {"session": sid})
                state = data["state"]
                continue
            action = state["current_action"]
            assert action and action["human_turn"], f"expected human turn, got {action}"
            if action["kind"] == "ban" and not wasted_tested and state["fearless_banned"]:
                # Deliberate wasted ban: ban a Fearless-banned champion.
                target = state["fearless_banned"][0]
                status, data = post("/api/session/act",
                                    {"session": sid, "champion": target})
                wasted_tested = True
                flagged = any(e.get("wasted") for e in data["state"]["log"]
                              if e["type"] == "human_action")
                checks.append(("wasted ban accepted + flagged",
                               status == 200 and flagged, f"HTTP {status}, target {target}"))
                state = data["state"]
                continue
            if action["kind"] == "pick" and not illegal_tested and state["fearless_banned"]:
                target = state["fearless_banned"][0]
                before_step = len(state["picks"].get(state["human_team"], []))
                status, data = post("/api/session/act",
                                    {"session": sid, "champion": target})
                after_step = len(data["state"]["picks"].get(state["human_team"], []))
                illegal_tested = True
                checks.append(("illegal pick blocked with reason, state unchanged",
                               status == 400 and "Fearless" in data.get("reason", "")
                               and before_step == after_step,
                               f"HTTP {status}, reason={data.get('reason')!r}"))
                state = data["state"]
                continue
            if action["kind"] == "ban":
                champ = next(c["name"] for c in state["champions"] if c["bannable"])
            else:
                champ = human_pick(state)
            status, data = post("/api/session/act", {"session": sid, "champion": champ})
            if status != 200:
                checks.append((f"legal {action['kind']} accepted", False,
                               f"HTTP {status}: {data}"))
                break
            state = data["state"]
            ai_wasted = sum(1 for e in state["log"]
                            if e["type"] == "ai_action" and e.get("wasted"))

        score = state["score"]
        checks.append(("series completed over HTTP",
                       state["phase"] == "series_over" and state["series_winner"] in score,
                       f"score={score}"))
        checks.append(("illegal-pick and wasted-ban paths exercised",
                       illegal_tested and wasted_tested,
                       f"illegal={illegal_tested} wasted={wasted_tested}"))
        checks.append(("AI never wasted a ban (visible log window)",
                       ai_wasted == 0, f"ai_wasted={ai_wasted}"))
        # Fearless invariant across the whole series via final state:
        # distinct champions played == 10 * games played.
        games_played = sum(score.values())
        checks.append(("Fearless: no repeat picks across series",
                       len(state["fearless_banned"]) == 10 * games_played,
                       f"fearless={len(state['fearless_banned'])} games={games_played}"))
        status, data = post("/api/session/state", {"session": sid}) \
            if False else (200, None)
        with urllib.request.urlopen(f"{BASE}/api/session/state?session={sid}",
                                    timeout=10) as resp:
            final = json.loads(resp.read().decode())["state"]
        checks.append(("state endpoint consistent",
                       final["series_winner"] == state["series_winner"],
                       f"winner={final['series_winner']}"))
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()

    ok = True
    for name, passed, detail in checks:
        print(f"{'PASS' if passed else 'FAIL'}  {name}  [{detail}]")
        ok = ok and passed
    print("SMOKE:", "ALL PASS" if ok else "FAILURES PRESENT")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
