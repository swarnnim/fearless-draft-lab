"""Build derived data files shipped with Fearless Draft Lab.

Reads the local derived dataset (drafts.json, produced from the official GRID
hackathon starter data) and writes:
  - src/fearless_draft_lab/data/champions.json  (champion list + role map)
  - src/fearless_draft_lab/data/aggregates.json (derived tendency aggregates)

License note: raw GRID event files are proprietary and are NEVER copied into
this project. drafts.json is itself a derived aggregate; this script derives
further aggregates from it. Only aggregates ship.

Usage:
  python3 tools/build_data.py [path-to-drafts.json]
Default drafts path: ../../hidden_files/drafts.json (goal workspace layout).
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

# Primary-role map for champions seen in the 2025-2026 Tier-1 dataset.
# Curated from standard pro-play lane assignments; flex picks list a
# secondary role. This is a skeleton approximation — the roadmap replaces
# it with Riot Data Dragon tags + a reviewed lane map (see README).
ROLES: dict[str, tuple[str, str | None]] = {
    # Top
    "Aatrox": ("top", None), "Ambessa": ("top", None), "Aurora": ("top", "mid"),
    "Camille": ("top", None), "Cho'Gath": ("top", None), "Darius": ("top", None),
    "Dr. Mundo": ("top", None), "Fiora": ("top", None), "Gangplank": ("top", None),
    "Garen": ("top", None), "Gnar": ("top", None), "Gwen": ("top", None),
    "Irelia": ("top", "mid"), "Jax": ("top", "jungle"), "Jayce": ("top", "mid"),
    "K'Sante": ("top", None), "Kennen": ("top", None), "Kled": ("top", None),
    "Malphite": ("top", None), "Mordekaiser": ("top", None), "Nasus": ("top", None),
    "Olaf": ("top", "jungle"), "Ornn": ("top", None), "Poppy": ("top", "jungle"),
    "Quinn": ("top", None), "Renekton": ("top", None), "Riven": ("top", None),
    "Rumble": ("top", None), "Sett": ("top", "support"), "Shen": ("top", None),
    "Singed": ("top", None), "Sion": ("top", None), "Tryndamere": ("top", None),
    "Urgot": ("top", None), "Volibear": ("top", "jungle"), "Yorick": ("top", None),
    # Jungle
    "Amumu": ("jungle", "support"), "Diana": ("jungle", "mid"), "Ekko": ("jungle", "mid"),
    "Elise": ("jungle", None), "Fiddlesticks": ("jungle", None), "Gragas": ("jungle", "top"),
    "Graves": ("jungle", None), "Hecarim": ("jungle", None), "Ivern": ("jungle", None),
    "Jarvan IV": ("jungle", None), "Karthus": ("jungle", None), "Kha'Zix": ("jungle", None),
    "Kindred": ("jungle", None), "Lee Sin": ("jungle", None), "Lillia": ("jungle", None),
    "Maokai": ("jungle", "support"), "Naafiri": ("jungle", None), "Nidalee": ("jungle", None),
    "Nocturne": ("jungle", None), "Pantheon": ("jungle", "support"), "Qiyana": ("jungle", "mid"),
    "Rammus": ("jungle", None), "Rek'Sai": ("jungle", None), "Sejuani": ("jungle", None),
    "Shyvana": ("jungle", None), "Skarner": ("jungle", None), "Taliyah": ("jungle", "mid"),
    "Trundle": ("jungle", "top"), "Udyr": ("jungle", "top"), "Vi": ("jungle", None),
    "Viego": ("jungle", None), "Warwick": ("jungle", "top"), "Wukong": ("jungle", "top"),
    "Xin Zhao": ("jungle", None), "Zac": ("jungle", None),
    # Zaahen: dataset picks split jungle 17 / top 13 (5 by players with
    # no modal lineup role) — primary jungle, secondary top (8 Dec audit B8).
    "Zaahen": ("jungle", "top"),
    # Mid
    "Ahri": ("mid", None), "Akali": ("mid", "top"), "Anivia": ("mid", None),
    "Annie": ("mid", "support"), "Aurelion Sol": ("mid", None), "Azir": ("mid", None),
    "Cassiopeia": ("mid", None), "Corki": ("mid", "adc"), "Galio": ("mid", "support"),
    "Hwei": ("mid", None), "Kassadin": ("mid", None), "LeBlanc": ("mid", None),
    "Lissandra": ("mid", None), "Malzahar": ("mid", None), "Mel": ("mid", "support"),
    # Locke: all 7 dataset picks by mid players (8 Dec audit B8).
    "Locke": ("mid", None),
    "Neeko": ("mid", "support"), "Orianna": ("mid", None), "Ryze": ("mid", "top"),
    "Swain": ("mid", "support"), "Sylas": ("mid", None), "Syndra": ("mid", None),
    "Talon": ("mid", "jungle"), "Twisted Fate": ("mid", None), "Veigar": ("mid", None),
    "Vex": ("mid", None), "Viktor": ("mid", None), "Vladimir": ("mid", "top"),
    "Xerath": ("mid", "support"), "Yasuo": ("mid", "top"), "Yone": ("mid", "top"),
    "Zed": ("mid", None), "Ziggs": ("mid", "adc"), "Zoe": ("mid", None),
    # ADC
    "Aphelios": ("adc", None), "Ashe": ("adc", "support"), "Caitlyn": ("adc", None),
    "Draven": ("adc", None), "Ezreal": ("adc", None), "Jhin": ("adc", None),
    "Jinx": ("adc", None), "Kai'Sa": ("adc", None), "Kalista": ("adc", None),
    "Kog'Maw": ("adc", None), "Lucian": ("adc", None), "Miss Fortune": ("adc", None),
    "Nilah": ("adc", None), "Senna": ("adc", "support"), "Sivir": ("adc", None),
    "Smolder": ("adc", None), "Tristana": ("adc", None), "Twitch": ("adc", None),
    "Varus": ("adc", None), "Vayne": ("adc", "top"), "Xayah": ("adc", None),
    "Yunara": ("adc", None), "Zeri": ("adc", None),
    # Support
    "Alistar": ("support", None), "Bard": ("support", None), "Blitzcrank": ("support", None),
    "Brand": ("support", "mid"), "Braum": ("support", None), "Janna": ("support", None),
    "Karma": ("support", "mid"), "Leona": ("support", None), "Lulu": ("support", None),
    "Lux": ("support", "mid"), "Milio": ("support", None), "Morgana": ("support", "mid"),
    "Nami": ("support", None), "Nautilus": ("support", None), "Pyke": ("support", None),
    "Rakan": ("support", None), "Rell": ("support", None), "Renata Glasc": ("support", None),
    "Seraphine": ("support", "mid"), "Sona": ("support", None), "Soraka": ("support", None),
    "Tahm Kench": ("support", "top"), "Taric": ("support", None), "Thresh": ("support", None),
    "Yuumi": ("support", None), "Zilean": ("support", "mid"), "Zyra": ("support", None),
}


def counter_dict(c: collections.Counter) -> dict[str, int]:
    return dict(sorted(c.items(), key=lambda kv: (-kv[1], kv[0])))


def main() -> int:
    here = Path(__file__).resolve()
    project = here.parent.parent
    default_drafts = project.parent.parent / "hidden_files" / "drafts.json"
    drafts_path = Path(sys.argv[1]) if len(sys.argv) > 1 else default_drafts
    series_list = json.loads(drafts_path.read_text(encoding="utf-8"))

    picks: collections.Counter = collections.Counter()
    bans: collections.Counter = collections.Counter()
    blue_wins: collections.Counter = collections.Counter()
    first_pick_wins: collections.Counter = collections.Counter()
    first_pick_games: collections.Counter = collections.Counter()
    slot_a_side: collections.Counter = collections.Counter()
    games_by_number: collections.Counter = collections.Counter()
    teams: dict[str, dict] = {}
    formats: collections.Counter = collections.Counter()
    total_games = 0

    def team(name: str) -> dict:
        return teams.setdefault(name, {
            "games": 0, "wins": 0,
            "picks": collections.Counter(), "bans": collections.Counter(),
            "bans_against": collections.Counter(),
            "picks_by_game": collections.defaultdict(collections.Counter),
            "wins_by_game": collections.Counter(), "games_by_game": collections.Counter(),
            "blue_games": 0, "blue_wins": 0, "red_games": 0, "red_wins": 0,
        })

    for s in series_list:
        formats[s["format"]] += 1
        for g in s["games"]:
            total_games += 1
            n = g["game"]
            games_by_number[n] += 1
            blue, red, winner = g["blue"], g["red"], g["winner"]
            if winner == blue:
                blue_wins[n] += 1
            # Slot A (first-pick team) = first actor in the draft record.
            # In 2025 A is always Blue; 2026 First Selection decouples them.
            if g["draft_order"]:
                slot_a = g["draft_order"][0]["team"]
                first_pick_games[n] += 1
                if winner == slot_a:
                    first_pick_wins[n] += 1
                slot_a_side[(s["date"][:4], "blue" if slot_a == blue else "red")] += 1
            for name, side in ((blue, "blue"), (red, "red")):
                t = team(name)
                t["games"] += 1
                t["games_by_game"][n] += 1
                t[f"{side}_games"] += 1
                if winner == name:
                    t["wins"] += 1
                    t["wins_by_game"][n] += 1
                    t[f"{side}_wins"] += 1
            for p in g["picks"]:
                picks[p["champion"]] += 1
                t = team(p["team"])
                t["picks"][p["champion"]] += 1
                t["picks_by_game"][n][p["champion"]] += 1
            for b in g["bans"]:
                bans[b["champion"]] += 1
                team(b["team"])["bans"][b["champion"]] += 1
                other = red if b["team"] == blue else blue
                team(other)["bans_against"][b["champion"]] += 1

    champions = []
    for name in sorted(set(picks) | set(bans)):
        role, secondary = ROLES.get(name, ("flex", None))
        champions.append({
            "name": name, "role": role, "secondary_role": secondary,
            "picks": picks.get(name, 0), "bans": bans.get(name, 0),
        })

    aggregates = {
        "provenance": {
            "source": "Derived aggregates from the official GRID hackathon starter data "
                      "(LoL, Jan 2025-Oct 2026) via local extraction. Raw GRID files are "
                      "proprietary, hackathon-only, and are not included in this project.",
            "series": len(series_list), "games": total_games,
            "formats": dict(formats),
            "champions_picked": len(picks),
        },
        "blue_win_rate_by_game": {
            str(n): {"blue_wins": blue_wins[n], "games": games_by_number[n],
                     "rate": round(blue_wins[n] / games_by_number[n], 4)}
            for n in sorted(games_by_number)
        },
        "first_pick_win_rate_by_game": {
            str(n): {"first_pick_wins": first_pick_wins[n],
                     "games": first_pick_games[n],
                     "rate": round(first_pick_wins[n] / first_pick_games[n], 4)}
            for n in sorted(first_pick_games)
        },
        "first_selection_evidence": {
            f"{year}_slot_a_{side}": count
            for (year, side), count in sorted(slot_a_side.items())
        },
        "champion_picks": counter_dict(picks),
        "champion_bans": counter_dict(bans),
        "teams": {
            name: {
                "games": t["games"], "wins": t["wins"],
                "win_rate": round(t["wins"] / t["games"], 4) if t["games"] else 0.0,
                "picks": counter_dict(t["picks"]),
                "bans": counter_dict(t["bans"]),
                "bans_against": counter_dict(t["bans_against"]),
                "picks_by_game": {str(n): counter_dict(c)
                                  for n, c in sorted(t["picks_by_game"].items())},
                "wins_by_game": {str(n): t["wins_by_game"][n]
                                 for n in sorted(t["games_by_game"])},
                "games_by_game": {str(n): t["games_by_game"][n]
                                  for n in sorted(t["games_by_game"])},
                "blue": {"games": t["blue_games"], "wins": t["blue_wins"]},
                "red": {"games": t["red_games"], "wins": t["red_wins"]},
            }
            for name, t in sorted(teams.items())
        },
    }

    data_dir = project / "src" / "fearless_draft_lab" / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "champions.json").write_text(
        json.dumps({"roles": ["top", "jungle", "mid", "adc", "support"],
                    "champions": champions}, indent=2), encoding="utf-8")
    (data_dir / "aggregates.json").write_text(
        json.dumps(aggregates, indent=2), encoding="utf-8")
    print(f"series={len(series_list)} games={total_games} champions={len(champions)} "
          f"teams={len(teams)}")
    print("blue win rate by game:", aggregates["blue_win_rate_by_game"])
    print("first-pick win rate by game:", aggregates["first_pick_win_rate_by_game"])
    print("first selection evidence:", aggregates["first_selection_evidence"])
    unmapped = [c["name"] for c in champions if c["role"] == "flex"]
    print("flex (unmapped role):", unmapped)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
