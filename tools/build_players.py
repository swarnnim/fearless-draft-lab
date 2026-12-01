"""Build data/players.json: per-player champion pools from GRID meta rosters.

Source: meta/rosters.csv (one row per player per game: team, champion
played) joined to meta/games.csv (winner per game) and restricted to the
745 series in drafts.json, so player aggregates cover exactly the same
universe as the team aggregates. Roles come from the shipped champion
role map (champions.json): a player's role in a game is the primary role
of the champion they played; their primary role is the modal role across
their games. A player's pool for a role = champions whose primary or
secondary role matches, picked at least twice, best first.

Only derived aggregates ship. Raw GRID files are proprietary,
hackathon-only, and never enter this project.

Usage: python3 tools/build_players.py [drafts.json] [meta-dir]
"""
from __future__ import annotations

import collections
import csv
import json
import sys
from pathlib import Path

ROLES = ("top", "jungle", "mid", "adc", "support")
MIN_POOL_PICKS = 2
MIN_LINEUP_GAMES = 3


def main() -> int:
    here = Path(__file__).resolve()
    project = here.parent.parent
    hidden = project.parent.parent / "hidden_files"
    drafts_path = Path(sys.argv[1]) if len(sys.argv) > 1 else hidden / "drafts.json"
    meta_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else hidden / "grid-starter" / "meta"
    data_dir = project / "src" / "fearless_draft_lab" / "data"

    series = json.loads(drafts_path.read_text(encoding="utf-8"))
    draft_series = {str(s["series_id"]) for s in series}
    strength = json.loads((data_dir / "team_strength.json").read_text(encoding="utf-8"))
    aliases: dict[str, str] = strength["aliases"]
    champions = json.loads((data_dir / "champions.json").read_text(encoding="utf-8"))
    champ_role = {c["name"]: (c["role"], c["secondary_role"]) for c in champions["champions"]}

    # Game winners keyed by (series_id, game_number) -> winning team name.
    winners: dict[tuple[str, int], str] = {}
    game_dates: dict[tuple[str, int], str] = {}
    for r in csv.DictReader(open(meta_dir / "games.csv", encoding="utf-8")):
        if r["series_id"] in draft_series:
            key = (r["series_id"], int(r["game_number"]))
            winners[key] = r["team1_name"] if r["winner_team_id"] == r["team1_id"] else r["team2_name"]
            game_dates[key] = r["started_at"]

    players: dict[str, dict] = {}
    roster_rows = 0
    # Cross-check roster picks against drafts.json picks per team-game.
    roster_picks: dict[tuple[str, int, str], list[str]] = collections.defaultdict(list)
    for r in csv.DictReader(open(meta_dir / "rosters.csv", encoding="utf-8")):
        if r["series_id"] not in draft_series or r["participation_status"] != "active":
            continue
        roster_rows += 1
        pid = r["player_id"]
        name = r["player_name"].strip()
        team_raw = r["team_name"]
        team = aliases.get(team_raw, team_raw)
        champ = r["character_name"]
        key = (r["series_id"], int(r["game_number"]))
        roster_picks[(r["series_id"], int(r["game_number"]), team_raw)].append(champ)
        p = players.setdefault(pid, {
            "player_id": pid, "name": name, "games": 0, "wins": 0,
            "picks": collections.Counter(), "wins_by_champion": collections.Counter(),
            "role_games": collections.Counter(), "teams": collections.Counter(),
            "team_role_games": collections.Counter(),
            "first_seen": game_dates.get(key, ""), "last_seen": game_dates.get(key, ""),
        })
        p["games"] += 1
        won = winners.get(key) == team_raw
        if won:
            p["wins"] += 1
            p["wins_by_champion"][champ] += 1
        p["picks"][champ] += 1
        p["teams"][team] += 1
        role, _ = champ_role.get(champ, ("flex", None))
        if role in ROLES:
            p["role_games"][role] += 1
            p["team_role_games"][(team, role)] += 1
        date = game_dates.get(key, "")
        if date:
            p["first_seen"] = min(p["first_seen"] or date, date)
            p["last_seen"] = max(p["last_seen"] or date, date)

    mismatches = 0
    checked = 0
    for s in series:
        for g in s["games"]:
            for team in (g["blue"], g["red"]):
                checked += 1
                rp = sorted(roster_picks.get((str(s["series_id"]), g["game"], team), []))
                dp = sorted(p["champion"] for p in g["picks"] if p["team"] == team)
                if rp != dp:
                    mismatches += 1

    def counter_dict(c: collections.Counter) -> dict[str, int]:
        return dict(sorted(c.items(), key=lambda kv: (-kv[1], kv[0])))

    out_players = {}
    for pid, p in players.items():
        primary_role = (p["role_games"].most_common(1)[0][0]
                        if p["role_games"] else "flex")
        pools: dict[str, list[str]] = {}
        for role in ROLES:
            pool = [c for c, n in p["picks"].items()
                    if n >= MIN_POOL_PICKS and role in champ_role.get(c, ("flex", None))]
            pool.sort(key=lambda c: (-p["picks"][c], c))
            if pool:
                pools[role] = pool
        out_players[p["name"]] = {
            "player_id": pid, "name": p["name"],
            "games": p["games"], "wins": p["wins"],
            "win_rate": round(p["wins"] / p["games"], 4) if p["games"] else 0.0,
            "primary_role": primary_role,
            "role_games": counter_dict(p["role_games"]),
            "teams": counter_dict(p["teams"]),
            "picks": counter_dict(p["picks"]),
            "wins_by_champion": counter_dict(p["wins_by_champion"]),
            "pools": pools,
            "first_seen": p["first_seen"], "last_seen": p["last_seen"],
        }

    # Modal lineups: per canonical team, the player with most games in
    # each role for that team (minimum MIN_LINEUP_GAMES).
    lineups: dict[str, dict] = {}
    team_role_players: dict[tuple[str, str], list[tuple[str, int]]] = collections.defaultdict(list)
    for p in players.values():
        for (team, role), n in p["team_role_games"].items():
            if n >= MIN_LINEUP_GAMES:
                team_role_players[(team, role)].append((p["name"], n))
    for (team, role), candidates in team_role_players.items():
        candidates.sort(key=lambda kv: (-kv[1], kv[0]))
        lineups.setdefault(team, {})[role] = {
            "player": candidates[0][0], "games_in_role": candidates[0][1],
        }

    payload = {
        "provenance": {
            "source": "Derived aggregates from GRID meta rosters/games (official "
                      "hackathon starter data, LoL Jan 2025-Oct 2026), restricted to "
                      "the 745 series in drafts.json. Raw GRID files are proprietary, "
                      "hackathon-only, and are not included in this project.",
            "roster_rows_used": roster_rows,
            "players": len(out_players),
            "roster_vs_draft_pick_check": {
                "team_games_checked": checked, "mismatches": mismatches,
                "note": "Mismatches are the known incomplete/anomalous draft "
                        "records; player pools are built from rosters (who "
                        "actually played the champion).",
            },
            "pool_definition": f"champions picked >= {MIN_POOL_PICKS} times whose "
                               "primary or secondary role matches the role",
            "lineup_definition": f"modal player per role per team "
                                 f"(>= {MIN_LINEUP_GAMES} games in role for that team)",
        },
        "players": dict(sorted(out_players.items())),
        "lineups": dict(sorted(lineups.items())),
    }
    out = data_dir / "players.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"players={len(out_players)} roster_rows={roster_rows} "
          f"pick-check mismatches={mismatches}/{checked}")
    c9 = lineups.get("Cloud9 Kia", {})
    print("Cloud9 Kia lineup:", {r: c9[r]["player"] for r in ROLES if r in c9})
    for role in ROLES:
        if role in c9:
            name = c9[role]["player"]
            print(f"  {role}: {name} pool={out_players[name]['pools'].get(role, [])[:6]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
