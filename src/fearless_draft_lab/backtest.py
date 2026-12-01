"""Backtest: does remaining pool depth predict late-series wins?

The product claim under test: in Fearless Draft, the team with more proven
champions still available entering Games 4-5 wins those games (and the
series) more often. We replay every best-of-5 in the derived GRID dataset
and measure pool depth entering each late game.

Method (no lookahead): series are processed in date order. A team's proven
pool at a series is the set of champions it picked at least twice in
earlier-dated series. Entering game N, depth(team) =
|proven_pool - fearless_banned|, where fearless_banned is the union of all
picks from games 1..N-1 of this series. Late games where either team's
proven pool has fewer than MIN_POOL champions are skipped (thin early
history) and counted separately.

This is a directional signal test on observational data, not a causal
proof: stronger teams have both deeper pools and higher win rates. Results
are always reported with sample sizes.

Verified 2 Dec 2026 on 745 series / 1,739 games:
  Game 4: deeper-pool team won 42/67 decided games (62.7%), 4 ties
  Game 5: deeper-pool team won 13/24 decided games (54.2%), 3 ties
  Series vs Game-4 depth: deeper team won 39/67 (58.2%), 4 ties

Run: PYTHONPATH=src python3 -m fearless_draft_lab.backtest
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter, defaultdict
from pathlib import Path

MIN_POOL = 10
LATE_GAMES = (4, 5)


def _normalize(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _matches(query: str, name: str) -> bool:
    return _normalize(query) in _normalize(name)


def load_series(path: str | Path | None = None) -> list[dict]:
    """Load drafts.json (derived aggregates; raw GRID files stay local)."""
    if path is not None:
        resolved = Path(path)
    elif os.environ.get("FEARLESS_DATA"):
        resolved = Path(os.environ["FEARLESS_DATA"])
    else:
        here = Path(__file__).resolve()
        candidates = [
            here.parent / "data" / "drafts.json",
            here.parents[4] / "hidden_files" / "drafts.json",
        ]
        resolved = next((c for c in candidates if c.exists()), candidates[0])
    return json.loads(Path(resolved).read_text(encoding="utf-8"))


def _game_teams(game: dict) -> tuple[str, str]:
    return game["blue"], game["red"]


def _picks_for(game: dict, team: str) -> list[str]:
    return [p["champion"] for p in game["picks"] if p["team"] == team]


def run_backtest(series_records: list[dict]) -> dict:
    ordered = sorted(series_records, key=lambda s: (s["date"], str(s["series_id"])))
    pick_counts: dict[str, Counter] = defaultdict(Counter)

    def proven_pool(team: str) -> set[str]:
        return {c for c, n in pick_counts[team].items() if n >= 2}

    game_results = {n: {"deeper_won": 0, "deeper_lost": 0, "ties": 0} for n in LATE_GAMES}
    role_results = {n: {"deeper_won": 0, "deeper_lost": 0, "ties": 0} for n in LATE_GAMES}
    series_results = {"deeper_won": 0, "deeper_lost": 0, "ties": 0}
    roles = _load_roles()

    def weakest_role_depth(team: str, fearless: set[str]) -> int:
        pool = proven_pool(team)
        return min(
            sum(1 for c in pool if roles.get(c) == role and c not in fearless)
            for role in ("top", "jungle", "mid", "adc", "support")
        )
    skipped_thin_pool = 0
    bo5_seen = 0

    for s in ordered:
        if s["format"] == "best-of-5":
            bo5_seen += 1
            fearless: set[str] = set()
            depth_at_game4: dict[str, int] | None = None
            for g in s["games"]:
                if g["game"] in LATE_GAMES:
                    teams = _game_teams(g)
                    pools = {t: proven_pool(t) for t in teams}
                    if min(len(p) for p in pools.values()) < MIN_POOL:
                        skipped_thin_pool += 1
                    else:
                        depths = {t: len(pools[t] - fearless) for t in teams}
                        t1, t2 = teams
                        bucket = game_results[g["game"]]
                        if depths[t1] == depths[t2]:
                            bucket["ties"] += 1
                        else:
                            deeper = t1 if depths[t1] > depths[t2] else t2
                            key = "deeper_won" if g["winner"] == deeper else "deeper_lost"
                            bucket[key] += 1
                        rdepths = {t: weakest_role_depth(t, fearless) for t in teams}
                        rbucket = role_results[g["game"]]
                        if rdepths[t1] == rdepths[t2]:
                            rbucket["ties"] += 1
                        else:
                            deeper_r = t1 if rdepths[t1] > rdepths[t2] else t2
                            rbucket["deeper_won" if g["winner"] == deeper_r else "deeper_lost"] += 1
                        if g["game"] == 4:
                            depth_at_game4 = depths
                fearless.update(p["champion"] for p in g["picks"])
            if depth_at_game4 and s.get("series_winner"):
                t1, t2 = list(depth_at_game4)
                if depth_at_game4[t1] == depth_at_game4[t2]:
                    series_results["ties"] += 1
                else:
                    deeper = t1 if depth_at_game4[t1] > depth_at_game4[t2] else t2
                    won = deeper == s["series_winner"] or _matches(deeper, s["series_winner"])
                    series_results["deeper_won" if won else "deeper_lost"] += 1
        # Update pools only after the series: no within-series lookahead.
        for g in s["games"]:
            for team in _game_teams(g):
                pick_counts[team].update(_picks_for(g, team))

    def rate(bucket: dict) -> float | None:
        decided = bucket["deeper_won"] + bucket["deeper_lost"]
        return (bucket["deeper_won"] / decided) if decided else None

    return {
        "bo5_series": bo5_seen,
        "skipped_thin_pool_games": skipped_thin_pool,
        "by_game": {
            n: {**game_results[n], "deeper_win_rate": rate(game_results[n])}
            for n in LATE_GAMES
        },
        "by_game_weakest_role": {
            n: {**role_results[n], "deeper_win_rate": rate(role_results[n])}
            for n in LATE_GAMES
        },
        "series_from_game4_depth": {
            **series_results,
            "deeper_win_rate": rate(series_results),
        },
    }


# ----------------------------------------------------------------------
# Phase 2: strength-adjusted backtest.
#
# Phase 1's 62.7% has an obvious confound: stronger teams have deeper
# pools AND win more. Here every late game is modelled with logistic
# regression on (a) pre-series Elo difference alone, then (b) Elo plus
# pool-depth difference, so the depth effect is isolated with an effect
# size and confidence interval. A Game 1 placebo (pool *size* entering
# the series, before Fearless removes anything) checks whether "depth"
# is merely a strength proxy: a late-specific depth effect should show
# up in Games 4-5 but not in Game 1 once Elo is controlled.
# ----------------------------------------------------------------------

from .strength import canonical, cross_validated_log_loss, elo_snapshots, load_strength, logistic_fit
from .tendencies import wilson_interval


def _load_player_games() -> list[dict] | None:
    """Local player-game dataset for the player-level depth test.

    Lives in hidden_files (per-game detail, not shipped). Returns None
    when absent so the team-level analysis still runs anywhere.
    """
    here = Path(__file__).resolve()
    candidates = [
        here.parent / "data" / "player_games.json",
        here.parents[4] / "hidden_files" / "player_games.json",
    ]
    for c in candidates:
        if c.exists():
            return json.loads(c.read_text(encoding="utf-8"))
    return None


def _collect_rows(series_records: list[dict], aliases: dict[str, str],
                  k: float = 32.0) -> dict[str, list[dict]]:
    """Replay Bo5s once, emitting one row per analysed game.

    Orientation: t1 = the game's Blue team; y=1 when t1 wins. Depth is
    proven-pool depth entering the game (Phase 1 definition); Elo is the
    no-lookahead rating entering the series. When the local player-game
    dataset is present, rows also carry player-level depth features:
    the lineup is the five players from the team's previous game in the
    series (no lookahead), and each player's depth is their remaining
    proven champions (picked >= 2 in earlier series) in the role they
    played last game, minus Fearless-banned champions.
    """
    ordered = sorted(series_records, key=lambda s: (s["date"], str(s["series_id"])))
    snapshots, _ = elo_snapshots(series_records, aliases, k=k)
    pick_counts: dict[str, Counter] = defaultdict(Counter)
    roles = _load_roles()
    player_games = _load_player_games()
    lineups: dict[tuple[str, int, str], list[dict]] = defaultdict(list)
    player_series_rows: dict[str, list[dict]] = defaultdict(list)
    if player_games:
        for r in player_games:
            lineups[(r["series_id"], r["game"], r["team_raw"])].append(r)
            player_series_rows[r["series_id"]].append(r)
    player_counts: dict[str, Counter] = defaultdict(Counter)

    def player_depths(series_id: str, game_no: int, team_raw: str,
                      fearless: set[str]) -> list[int] | None:
        prev = lineups.get((series_id, game_no - 1, team_raw), [])
        if len(prev) != 5:
            return None
        depths = []
        for r in prev:
            pool = {c for c, n in player_counts[r["player"]].items()
                    if n >= 2 and roles.get(c) == r["role"]}
            depths.append(len(pool - fearless))
        return depths

    def proven_pool(team: str) -> set[str]:
        return {c for c, n in pick_counts[team].items() if n >= 2}

    def weakest_role_depth(team: str, fearless: set[str]) -> int:
        pool = proven_pool(team)
        return min(
            sum(1 for c in pool if roles.get(c) == role and c not in fearless)
            for role in ("top", "jungle", "mid", "adc", "support")
        )

    rows: dict[str, list[dict]] = {"game1": [], "game4": [], "game5": [], "series": []}
    for s in ordered:
        if s["format"] == "best-of-5":
            snap = snapshots[str(s["series_id"])]
            fearless: set[str] = set()
            g4_row: dict | None = None
            for g in s["games"]:
                t1, t2 = _game_teams(g)
                pools = {t: proven_pool(t) for t in (t1, t2)}
                thin = min(len(p) for p in pools.values()) < MIN_POOL
                if not thin:
                    elo_diff = (snap[canonical(t1, aliases)]
                                - snap[canonical(t2, aliases)]) / 100.0
                    depths = {t: len(pools[t] - fearless) for t in (t1, t2)}
                    row = {
                        "y": 1 if g["winner"] == t1 else 0,
                        "elo_diff": elo_diff,
                        "depth_diff": depths[t1] - depths[t2],
                        "weakest_diff": (weakest_role_depth(t1, fearless)
                                         - weakest_role_depth(t2, fearless)),
                        "pool_size_diff": len(pools[t1]) - len(pools[t2]),
                    }
                    if g["game"] in LATE_GAMES and player_games:
                        d1 = player_depths(str(s["series_id"]), g["game"], t1, fearless)
                        d2 = player_depths(str(s["series_id"]), g["game"], t2, fearless)
                        if d1 is not None and d2 is not None:
                            row["player_weakest_diff"] = min(d1) - min(d2)
                            row["player_total_diff"] = sum(d1) - sum(d2)
                    if g["game"] == 1:
                        rows["game1"].append(row)
                    elif g["game"] in LATE_GAMES:
                        rows[f"game{g['game']}"].append(row)
                        if g["game"] == 4:
                            g4_row = row
                fearless.update(p["champion"] for p in g["picks"])
            if g4_row is not None and s.get("series_winner"):
                t1 = s["games"][3]["blue"] if len(s["games"]) >= 4 else None
                # Series row reuses the Game 4 orientation (t1 = G4 Blue).
                g4_blue = [g for g in s["games"] if g["game"] == 4][0]["blue"]
                won = (canonical(g4_blue, aliases)
                       == canonical(s["series_winner"], aliases)
                       or _matches(g4_blue, s["series_winner"]))
                rows["series"].append({**g4_row, "y": 1 if won else 0})
        for g in s["games"]:
            for team in _game_teams(g):
                pick_counts[team].update(_picks_for(g, team))
        for r in player_series_rows.get(str(s["series_id"]), []):
            player_counts[r["player"]][r["champion"]] += 1
    return rows


def _fit_summary(rows: list[dict], feature_names: list[str]) -> dict:
    X = [[float(r[f]) for f in feature_names] for r in rows]
    y = [r["y"] for r in rows]
    fit = logistic_fit(X, y)
    out = {"n": len(rows), "features": feature_names,
           "log_loss": round(fit["log_loss"], 4), "brier": round(fit["brier"], 4),
           "terms": {}}
    for i, name in enumerate(["intercept"] + feature_names):
        lo, hi = fit["ci95"][i]
        out["terms"][name] = {
            "coef": round(fit["beta"][i], 4), "se": round(fit["se"][i], 4),
            "ci95": (round(lo, 4), round(hi, 4)), "p": round(fit["p"][i], 4),
            "odds_ratio": round(2.718281828 ** fit["beta"][i], 3),
        }
    return out


def run_adjusted_backtest(series_records: list[dict],
                          aliases: dict[str, str] | None = None) -> dict:
    if aliases is None:
        aliases = load_strength()["aliases"]
    rows = _collect_rows(series_records, aliases, k=32.0)
    late = rows["game4"] + rows["game5"]

    def pearson(xs: list[float], ys: list[float]) -> float:
        n = len(xs)
        mx, my = sum(xs) / n, sum(ys) / n
        num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
        den = (sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys)) ** 0.5
        return round(num / den, 3) if den else 0.0

    # Stratified check: near-even Elo matchups only.
    even = [r for r in late if abs(r["elo_diff"]) < 0.5 and r["depth_diff"] != 0]
    deeper_won = sum(1 for r in even if (r["depth_diff"] > 0) == (r["y"] == 1))
    lo, hi = wilson_interval(deeper_won, len(even))

    result = {
        "rows": {k: len(v) for k, v in rows.items()},
        "confound_correlation_elo_depth_late": pearson(
            [r["elo_diff"] for r in late], [float(r["depth_diff"]) for r in late]),
        "game4": {
            "elo_only": _fit_summary(rows["game4"], ["elo_diff"]),
            "elo_plus_depth": _fit_summary(rows["game4"], ["elo_diff", "depth_diff"]),
            "elo_depth_weakest": _fit_summary(
                rows["game4"], ["elo_diff", "depth_diff", "weakest_diff"]),
        },
        "game5": {
            "elo_only": _fit_summary(rows["game5"], ["elo_diff"]),
            "elo_plus_depth": _fit_summary(rows["game5"], ["elo_diff", "depth_diff"]),
        },
        "late_pooled": {
            "elo_only": _fit_summary(late, ["elo_diff"]),
            "elo_plus_depth": _fit_summary(late, ["elo_diff", "depth_diff"]),
            "elo_depth_weakest": _fit_summary(
                late, ["elo_diff", "depth_diff", "weakest_diff"]),
        },
        "series_from_game4": {
            "elo_only": _fit_summary(rows["series"], ["elo_diff"]),
            "elo_plus_depth": _fit_summary(rows["series"], ["elo_diff", "depth_diff"]),
        },
        "game1_placebo": {
            "elo_only": _fit_summary(rows["game1"], ["elo_diff"]),
            "elo_plus_poolsize": _fit_summary(rows["game1"], ["elo_diff", "pool_size_diff"]),
        },
        "even_elo_stratum": {
            "definition": "|Elo diff| < 50, depth diff != 0, Games 4-5 pooled",
            "deeper_won": deeper_won, "n": len(even),
            "rate": round(deeper_won / len(even), 4) if even else None,
            "ci95": (round(lo, 4), round(hi, 4)),
        },
        "cv_log_loss_late": {
            "elo_only": round(cross_validated_log_loss(
                [[r["elo_diff"]] for r in late], [r["y"] for r in late]), 4),
            "elo_plus_depth": round(cross_validated_log_loss(
                [[r["elo_diff"], float(r["depth_diff"])] for r in late],
                [r["y"] for r in late]), 4),
        },
        "k_sensitivity": {},
    }
    # Unadjusted depth-only fit, to show how much of the raw signal Elo absorbs.
    result["late_pooled"]["depth_only"] = _fit_summary(late, ["depth_diff"])
    # Player-level depth (sharper specification of the same claim).
    late_player = [r for r in late if "player_weakest_diff" in r]
    result["player_level"] = {
        "n": len(late_player),
        "elo_plus_player_weakest": _fit_summary(
            late_player, ["elo_diff", "player_weakest_diff"]),
        "elo_plus_player_total": _fit_summary(
            late_player, ["elo_diff", "player_total_diff"]),
        "elo_depth_player_weakest": _fit_summary(
            late_player, ["elo_diff", "depth_diff", "player_weakest_diff"]),
    } if late_player else {"n": 0}
    for k in (16.0, 48.0):
        alt = _collect_rows(series_records, aliases, k=k)
        alt_late = alt["game4"] + alt["game5"]
        fit = _fit_summary(alt_late, ["elo_diff", "depth_diff"])
        result["k_sensitivity"][str(int(k))] = fit["terms"]["depth_diff"]
    return result


def exhaustion_stats(series_records: list[dict]) -> dict | None:
    """Mechanical exhaustion facts (the reframed, verifiable claim).

    Even if depth does not predict wins beyond strength, Fearless
    *guarantees* pool exhaustion: by Game 5 half of all picks are
    champions the player has fewer than two prior pro picks on. This
    measures that directly: off-proven-pool pick rate by game number,
    and how many players enter Games 4-5 with <= 1 proven champion left
    in their role. No-lookahead throughout. Needs the local
    player_games dataset; returns None without it.
    """
    player_games = _load_player_games()
    if not player_games:
        return None
    roles = _load_roles()
    by_series: dict[str, list[dict]] = defaultdict(list)
    for r in player_games:
        by_series[r["series_id"]].append(r)
    ordered = sorted(series_records, key=lambda s: (s["date"], str(s["series_id"])))
    pcounts: dict[str, Counter] = defaultdict(Counter)
    per_game = {n: {"picks": 0, "offpool": 0, "first_ever": 0} for n in range(1, 6)}
    thin = {4: {"players": 0, "games": 0}, 5: {"players": 0, "games": 0}}
    for s in ordered:
        sid = str(s["series_id"])
        if s["format"] == "best-of-5":
            fearless: set[str] = set()
            for g in s["games"]:
                rows = [r for r in by_series[sid] if r["game"] == g["game"]]
                if g["game"] in LATE_GAMES:
                    thin[g["game"]]["games"] += 1
                    for team in _game_teams(g):
                        prev = [r for r in by_series[sid]
                                if r["game"] == g["game"] - 1 and r["team_raw"] == team]
                        for r in prev:
                            pool = {c for c, n in pcounts[r["player"]].items()
                                    if n >= 2 and roles.get(c) == r["role"]}
                            if len(pool - fearless) <= 1:
                                thin[g["game"]]["players"] += 1
                for r in rows:
                    st = per_game[g["game"]]
                    st["picks"] += 1
                    prior = pcounts[r["player"]][r["champion"]]
                    if prior < 2:
                        st["offpool"] += 1
                    if prior == 0:
                        st["first_ever"] += 1
                fearless.update(p["champion"] for p in g["picks"])
        for r in by_series[sid]:
            pcounts[r["player"]][r["champion"]] += 1
    return {
        "offpool_by_game": {
            str(n): {**per_game[n],
                     "offpool_rate": round(per_game[n]["offpool"] / per_game[n]["picks"], 4),
                     "first_ever_rate": round(per_game[n]["first_ever"] / per_game[n]["picks"], 4)}
            for n in range(1, 6)
        },
        "thin_entering": {
            str(n): {**thin[n],
                     "players_per_game": round(thin[n]["players"] / thin[n]["games"], 2)}
            for n in LATE_GAMES
        },
    }


def format_exhaustion_report(stats: dict) -> str:
    lines = ["", "Exhaustion facts (mechanical, no-lookahead player pools)"]
    for n in range(1, 6):
        st = stats["offpool_by_game"][str(n)]
        lines.append(
            f"Game {n}: {st['offpool']}/{st['picks']} picks off the player's proven "
            f"pool ({st['offpool_rate']:.1%}); first-ever picks {st['first_ever_rate']:.1%}")
    for n in LATE_GAMES:
        t = stats["thin_entering"][str(n)]
        lines.append(
            f"Entering Game {n}: {t['players']} player-instances with <=1 proven "
            f"champion left in role across {t['games']} games "
            f"({t['players_per_game']} of 10 players per game)")
    return "\n".join(lines)


def _term_line(label: str, term: dict, unit: str) -> str:
    lo, hi = term["ci95"]
    return (f"  {label}: coef {term['coef']:+.3f} per {unit} "
            f"(95% CI {lo:+.3f}..{hi:+.3f}, p={term['p']:.3f}, "
            f"OR {term['odds_ratio']:.2f})")


def format_adjusted_report(result: dict) -> str:
    lines = [
        "",
        "Strength-adjusted backtest (logistic regression, no-lookahead Elo)",
        f"Rows: G1 placebo n={result['rows']['game1']}, G4 n={result['rows']['game4']}, "
        f"G5 n={result['rows']['game5']}, series n={result['rows']['series']}",
        f"Confound check: corr(Elo diff, depth diff) in late games = "
        f"{result['confound_correlation_elo_depth_late']:+.3f}",
    ]
    for label, key in (("Game 4", "game4"), ("Game 5", "game5"),
                       ("Games 4-5 pooled", "late_pooled"),
                       ("Series (from G4 depth)", "series_from_game4")):
        block = result[key]
        lines.append(f"{label} (n={block['elo_plus_depth']['n']}):")
        lines.append(_term_line("Elo (elo-only model)",
                                block["elo_only"]["terms"]["elo_diff"], "100 Elo"))
        lines.append(_term_line("Elo (adjusted model)",
                                block["elo_plus_depth"]["terms"]["elo_diff"], "100 Elo"))
        lines.append(_term_line("Depth (adjusted model)",
                                block["elo_plus_depth"]["terms"]["depth_diff"],
                                "extra proven champion"))
        if "elo_depth_weakest" in block:
            lines.append(_term_line("Weakest-role depth (full model)",
                                    block["elo_depth_weakest"]["terms"]["weakest_diff"],
                                    "champion"))
        lines.append(f"  log-loss: elo-only {block['elo_only']['log_loss']:.4f} -> "
                     f"elo+depth {block['elo_plus_depth']['log_loss']:.4f}")
    pooled = result["late_pooled"]
    lines.append(_term_line("Depth (UNadjusted, depth-only model, pooled)",
                            pooled["depth_only"]["terms"]["depth_diff"],
                            "extra proven champion"))
    player = result.get("player_level", {"n": 0})
    if player.get("n"):
        lines.append(f"Player-level depth, Games 4-5 pooled (n={player['n']}):")
        lines.append(_term_line("Weakest-player depth (adjusted)",
                                player["elo_plus_player_weakest"]["terms"]["player_weakest_diff"],
                                "champion"))
        lines.append(_term_line("Total player-pool depth (adjusted)",
                                player["elo_plus_player_total"]["terms"]["player_total_diff"],
                                "champion"))
        lines.append(_term_line("Weakest-player depth (with team depth too)",
                                player["elo_depth_player_weakest"]["terms"]["player_weakest_diff"],
                                "champion"))
    placebo = result["game1_placebo"]
    lines.append(f"Game 1 placebo (n={placebo['elo_plus_poolsize']['n']}):")
    lines.append(_term_line("Pool size (adjusted model)",
                            placebo["elo_plus_poolsize"]["terms"]["pool_size_diff"],
                            "extra proven champion"))
    ev = result["even_elo_stratum"]
    lines.append(f"Even-Elo stratum ({ev['definition']}): deeper team won "
                 f"{ev['deeper_won']}/{ev['n']} ({ev['rate']:.1%}, "
                 f"95% CI {ev['ci95'][0]:.0%}-{ev['ci95'][1]:.0%})")
    cv = result["cv_log_loss_late"]
    lines.append(f"5-fold CV log-loss (late games): elo-only {cv['elo_only']:.4f} vs "
                 f"elo+depth {cv['elo_plus_depth']:.4f} (lower is better)")
    for k, term in result["k_sensitivity"].items():
        lines.append(_term_line(f"Depth coef sensitivity, Elo K={k}", term,
                                "extra proven champion"))
    return "\n".join(lines)


def _load_roles() -> dict[str, str]:
    path = Path(__file__).parent / "data" / "champions.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    return {c["name"]: c["role"] for c in data["champions"]}


def format_report(result: dict) -> str:
    lines = [
        "Pool-depth backtest (Bo5 replay, no-lookahead pools)",
        f"Bo5 series in dataset: {result['bo5_series']}",
        f"Late games skipped (proven pool < {MIN_POOL}): {result['skipped_thin_pool_games']}",
    ]
    for n in LATE_GAMES:
        b = result["by_game"][n]
        decided = b["deeper_won"] + b["deeper_lost"]
        rate = b["deeper_win_rate"]
        rate_s = f"{rate:.1%}" if rate is not None else "n/a"
        lines.append(
            f"Game {n}: deeper-pool team won {b['deeper_won']}/{decided} "
            f"decided games ({rate_s}); ties {b['ties']}"
        )
        rb = result["by_game_weakest_role"][n]
        rdecided = rb["deeper_won"] + rb["deeper_lost"]
        rrate = rb["deeper_win_rate"]
        lines.append(
            f"Game {n} (weakest-role depth): deeper team won "
            f"{rb['deeper_won']}/{rdecided} ({rrate:.1%}); ties {rb['ties']}"
            if rrate is not None else f"Game {n} (weakest-role depth): n/a"
        )
    b = result["series_from_game4_depth"]
    decided = b["deeper_won"] + b["deeper_lost"]
    rate = b["deeper_win_rate"]
    rate_s = f"{rate:.1%}" if rate is not None else "n/a"
    lines.append(
        f"Series outcome vs Game-4 depth: deeper team won {b['deeper_won']}/{decided} "
        f"({rate_s}); ties {b['ties']}"
    )
    lines.append(
        "Note: observational signal, not causal proof - stronger teams tend "
        "to have deeper pools. Sample sizes above; Game 5 n is small."
    )
    return "\n".join(lines)


def main() -> int:
    series = load_series()
    print(format_report(run_backtest(series)))
    print(format_adjusted_report(run_adjusted_backtest(series)))
    stats = exhaustion_stats(series)
    if stats:
        print(format_exhaustion_report(stats))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
