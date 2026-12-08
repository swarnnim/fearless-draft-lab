"""Command-line demo for Fearless Draft Lab.

  python -m fearless_draft_lab.cli demo [--a "Cloud9 Kia"] [--b "FlyQuest"] [--seed 7]
  python -m fearless_draft_lab.cli pricing
  python -m fearless_draft_lab.cli scout "Cloud9 Kia"
  python -m fearless_draft_lab.cli plan [--a ...] [--b ...]
  python -m fearless_draft_lab.cli backtest
"""
from __future__ import annotations

import argparse
import json
import sys

from .champions import ChampionCatalog
from .engine import DraftError, SeriesState
from .planner import series_plan, team_pool_from_tendencies
from .simulator import simulate_series
from .tendencies import TendencyEngine


def _load() -> tuple[TendencyEngine, ChampionCatalog]:
    return TendencyEngine.load(), ChampionCatalog.load()


def cmd_pricing(t: TendencyEngine) -> int:
    p = t.provenance
    print(f"First-pick pricing — derived from {p['games']:,} pro games "
          f"({p['series']} series, Jan 2025-Oct 2026)")
    print(f"{'Game':<6}{'FP wins':<12}{'Rate':<8}{'95% CI':<16}{'Edge vs 50%'}")
    for row in t.first_pick_pricing():
        ci = f"{row['ci95'][0]:.0%}-{row['ci95'][1]:.0%}"
        print(f"{row['game']:<6}{row['first_pick_wins']}/{row['games']:<9}"
              f"{row['rate']:<8.1%}{ci:<16}"
              f"{row['edge_vs_coinflip_pp']:+.1f}pp")
    print("\nBlue-side (map side) pricing, the other First Selection dimension:")
    for row in t.side_pricing():
        print(f"Game {row['game']}: {row['blue_wins']}/{row['games']} "
              f"({row['rate']:.1%}, {row['edge_vs_coinflip_pp']:+.1f}pp)")
    print(f"\nFirst Selection evidence (slot A side by year): "
          f"{t.first_selection_evidence()}")
    print("Note: Game 5 sample is small (30 games) — the CI shows it.")
    return 0


def cmd_scout(t: TendencyEngine, team: str) -> int:
    info = t.team(team)
    print(f"{team}: {info['games']} games, {info['wins']} wins "
          f"({info['win_rate']:.1%})")
    print("Top picks:", ", ".join(f"{c} x{n}" for c, n in t.top_picks(team, 8)))
    print("Top bans:", ", ".join(f"{c} x{n}" for c, n in t.top_bans(team, 8)))
    print("Most banned against:", ", ".join(f"{c} x{n}" for c, n in t.bans_against(team, 8)))
    fade = t.late_series_fade(team)
    print(f"Early (G1-3): {fade['early']['wins']}/{fade['early']['games']} "
          f"({fade['early']['rate']:.1%}) | Late (G4-5): "
          f"{fade['late']['wins']}/{fade['late']['games']} ({fade['late']['rate']:.1%})"
          f" | fade {fade['fade_pp']}pp")
    return 0


def cmd_plan(t: TendencyEngine, catalog: ChampionCatalog, a: str, b: str) -> int:
    from .planner import player_series_plan
    from .players import PlayerBook
    series = SeriesState(team_a=a, team_b=b)
    pools = {x: team_pool_from_tendencies(t, catalog, x) for x in (a, b)}
    plan = series_plan(series, catalog, pools)
    book = PlayerBook.load()
    lineups = {x: book.lineup(x) for x in (a, b)}
    if all(lineups.values()):
        by_player = {}
        for lineup in lineups.values():
            for role, player in lineup.items():
                by_player[player] = book.pool(player, role)
        plan["player_plan"] = player_series_plan(series, lineups, by_player)
    print(json.dumps(plan, indent=2))
    return 0


def cmd_players(team: str) -> int:
    from .players import PlayerBook
    book = PlayerBook.load()
    lineup = book.lineup(team)
    if not lineup:
        print(f"No modal lineup known for {team!r}")
        return 1
    print(f"{team} modal lineup (per-player comfort pools, GRID aggregates):")
    for role in ("top", "jungle", "mid", "adc", "support"):
        player = lineup[role]
        info = book.scout_player(player)
        pool = info["pools"].get(role, [])
        print(f"  {role:<8} {player:<12} {info['games']} games, "
              f"pool[{len(pool)}]: {', '.join(pool[:8])}")
    return 0


def cmd_demo(t: TendencyEngine, catalog: ChampionCatalog,
             a: str, b: str, seed: int, as_json: bool) -> int:
    result = simulate_series(a, b, t, catalog, seed=seed)
    if as_json:
        print(json.dumps(result, indent=2))
        return 0
    print(f"=== Fearless Draft Lab — simulated Bo5: {a} vs {b} (seed {seed}) ===")
    print("2026 First Selection + Full Fearless. First-pick pricing and "
          "pool-depth planning drive every decision.\n")
    for g in result["games"]:
        plan = g["pool_plan_before"]
        print(f"--- Game {g['game']} | Blue: {g['blue']} | First pick: {g['first_pick']} "
              f"| Priority: {g['priority_holder']} ---")
        runs_first = plan['runs_out_first'] or ('tie' if plan.get('runs_out_tie') else 'neither')
        print(f"Unavailable at draft: {plan['total_unavailable_at_draft']} champions "
              f"(Fearless ladder). Runs out first (projection): {runs_first}")
        for team in (a, b):
            rows = plan["teams"][team]
            print(f"  {team} pool depth: " +
                  ", ".join(f"{r['role']}={r['depth']}({r['risk']})" for r in rows))
        for team in (a, b):
            print(f"  {team} bans: {', '.join(g['bans'][team])}")
            print(f"  {team} picks: {', '.join(g['picks'][team])}")
        prob = g["win_probability"]
        print(f"  Model: P({prob['slot_a_team']} wins) = {prob['p_slot_a_wins']:.1%} "
              f"(strength {prob['components']['strength']:+.2f}, "
              f"first-pick {prob['components']['first_pick_pricing']:+.2f}, "
              f"pool {prob['components']['pool_depth']:+.2f})")
        print(f"  Winner: {g['winner']} | wasted bans: {g['wasted_bans']}\n")
    print(f"Series: {a} {result['score'][a]} - {result['score'][b]} {b} "
          f"-> {result['series_winner']} wins. "
          f"{result['distinct_champions_played']} distinct champions played.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fearless-draft-lab")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pricing")
    sub.add_parser("backtest")
    scout = sub.add_parser("scout")
    scout.add_argument("team")
    players = sub.add_parser("players")
    players.add_argument("team")
    for name in ("plan", "demo"):
        p = sub.add_parser(name)
        p.add_argument("--a", default="Cloud9 Kia")
        p.add_argument("--b", default="FlyQuest")
        if name == "demo":
            p.add_argument("--seed", type=int, default=7)
            p.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    t, catalog = _load()
    try:
        if args.cmd == "backtest":
            from .backtest import main as backtest_main
            return backtest_main()
        if args.cmd == "pricing":
            return cmd_pricing(t)
        if args.cmd == "scout":
            return cmd_scout(t, args.team)
        if args.cmd == "players":
            return cmd_players(args.team)
        if args.cmd == "plan":
            return cmd_plan(t, catalog, args.a, args.b)
        return cmd_demo(t, catalog, args.a, args.b, args.seed, args.json)
    except (DraftError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
