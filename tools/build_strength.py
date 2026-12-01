"""Build data/team_strength.json: canonical team aliases + final Elo ratings.

Aliases fold sponsor renames into one canonical team using GRID meta team
IDs (meta/games.csv maps every draft team name to a team_id; meta/teams.csv
gives the canonical name). Final Elo ratings are derived aggregates over
the full dataset — used by the simulator/demo. The strength-adjusted
backtest does NOT use these final ratings; it recomputes no-lookahead
snapshots from drafts.json (see strength.elo_snapshots).

Usage: python3 tools/build_strength.py [path-to-drafts.json] [path-to-meta-dir]
Defaults follow the goal workspace layout.
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from fearless_draft_lab.strength import elo_snapshots  # noqa: E402


def main() -> int:
    here = Path(__file__).resolve()
    project = here.parent.parent
    hidden = project.parent.parent / "hidden_files"
    drafts_path = Path(sys.argv[1]) if len(sys.argv) > 1 else hidden / "drafts.json"
    meta_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else hidden / "grid-starter" / "meta"

    series = json.loads(drafts_path.read_text(encoding="utf-8"))
    teams_meta = {r["team_id"]: r["name"].strip()
                  for r in csv.DictReader(open(meta_dir / "teams.csv", encoding="utf-8"))}
    name2id: dict[str, str] = {}
    for r in csv.DictReader(open(meta_dir / "games.csv", encoding="utf-8")):
        name2id[r["team1_name"]] = r["team1_id"]
        name2id[r["team2_name"]] = r["team2_id"]

    draft_names = set()
    for s in series:
        for g in s["games"]:
            draft_names.add(g["blue"])
            draft_names.add(g["red"])
    aliases = {}
    for name in sorted(draft_names):
        tid = name2id.get(name)
        if tid is None:
            raise SystemExit(f"draft team {name!r} has no GRID team_id — cannot canonicalise")
        aliases[name] = teams_meta[tid]

    _, final = elo_snapshots(series, aliases)
    games_played: dict[str, int] = {}
    for s in series:
        for g in s["games"]:
            for t in (aliases[g["blue"]], aliases[g["red"]]):
                games_played[t] = games_played.get(t, 0) + 1

    payload = {
        "provenance": {
            "source": "Derived aggregates: Elo ratings computed locally from the "
                      "official GRID hackathon starter data (LoL, Jan 2025-Oct 2026). "
                      "Aliases from GRID meta team IDs. Raw GRID files are proprietary, "
                      "hackathon-only, and are not included in this project.",
            "method": "Elo, start 1500, K=32, game-by-game updates in date order; "
                      "final ratings use the full dataset (demo use). The backtest "
                      "recomputes no-lookahead snapshots.",
            "series": len(series),
            "through": max(s["date"] for s in series),
        },
        "aliases": aliases,
        "ratings": {
            team: {"elo": round(final[team], 1), "games": games_played.get(team, 0)}
            for team in sorted(final, key=lambda t: -final[t])
        },
    }
    out = project / "src" / "fearless_draft_lab" / "data" / "team_strength.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    renamed = {k: v for k, v in aliases.items() if k != v}
    print(f"teams: {len(final)} canonical from {len(aliases)} draft names; renames folded: {renamed}")
    print("top 8 Elo:", [(t, payload['ratings'][t]['elo']) for t in list(payload['ratings'])[:8]])
    print("Cloud9 Kia:", payload["ratings"].get("Cloud9 Kia"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
