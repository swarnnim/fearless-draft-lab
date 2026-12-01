"""Build the LOCAL player-level backtest dataset (hidden_files only).

Emits one derived row per player-game (series, game, team, player,
champion, role) for the 745 draft series, so the backtest can test
player-level pool depth with no lookahead. This file stays in the goal
workspace's hidden_files — it is per-game detail, so unlike the shipped
count aggregates (data/players.json) it does not enter the project.

Usage: python3 tools/build_player_games.py [drafts.json] [meta-dir] [out]
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path


def main() -> int:
    here = Path(__file__).resolve()
    project = here.parent.parent
    hidden = project.parent.parent / "hidden_files"
    drafts_path = Path(sys.argv[1]) if len(sys.argv) > 1 else hidden / "drafts.json"
    meta_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else hidden / "grid-starter" / "meta"
    out_path = Path(sys.argv[3]) if len(sys.argv) > 3 else hidden / "player_games.json"
    data_dir = project / "src" / "fearless_draft_lab" / "data"

    series = json.loads(drafts_path.read_text(encoding="utf-8"))
    draft_series = {str(s["series_id"]) for s in series}
    aliases = json.loads((data_dir / "team_strength.json").read_text(encoding="utf-8"))["aliases"]
    champions = json.loads((data_dir / "champions.json").read_text(encoding="utf-8"))
    champ_role = {c["name"]: c["role"] for c in champions["champions"]}

    rows = []
    for r in csv.DictReader(open(meta_dir / "rosters.csv", encoding="utf-8")):
        if r["series_id"] not in draft_series or r["participation_status"] != "active":
            continue
        champ = r["character_name"]
        rows.append({
            "series_id": r["series_id"],
            "game": int(r["game_number"]),
            "team": aliases.get(r["team_name"], r["team_name"]),
            "team_raw": r["team_name"],
            "player": r["player_name"].strip(),
            "champion": champ,
            "role": champ_role.get(champ, "flex"),
        })
    rows.sort(key=lambda r: (r["series_id"], r["game"], r["team"], r["player"]))
    out_path.write_text(json.dumps(rows), encoding="utf-8")
    print(f"player-game rows: {len(rows)} -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
