"""Team strength (Elo) and small-sample logistic regression, stdlib only.

Phase 2 exists to answer one question honestly: does pool depth predict
late-series wins *beyond* team strength, or was the Phase 1 signal just
"stronger teams have deeper pools"? This module provides:

- No-lookahead Elo ratings: series are processed in date order; the
  rating snapshot entering a series uses only earlier-dated results.
  Sponsor renames (e.g. HANJIN BRION -> OKSavingsBank BRION) are folded
  into one canonical team via data/team_strength.json aliases, derived
  from GRID meta team IDs.
- A tiny IRLS logistic regression with standard errors, so the depth
  effect can be reported as an effect size with a confidence interval
  instead of a bare win rate.

Caveat kept in the open: Elo pools are effectively league-segregated
(teams mostly play inside their own league), so cross-league rating
gaps are weakly identified. Bo5 matchups in this dataset are
within-league, which is where the backtest uses the ratings.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

_DATA = Path(__file__).parent / "data"

START_RATING = 1500.0
DEFAULT_K = 32.0


def load_strength(path: Path | None = None) -> dict:
    return json.loads((path or _DATA / "team_strength.json").read_text(encoding="utf-8"))


def canonical(name: str, aliases: dict[str, str]) -> str:
    return aliases.get(name, name)


def expected_score(rating_a: float, rating_b: float) -> float:
    return 1.0 / (1.0 + 10.0 ** ((rating_b - rating_a) / 400.0))


def elo_snapshots(
    series_records: list[dict],
    aliases: dict[str, str],
    k: float = DEFAULT_K,
    start: float = START_RATING,
) -> tuple[dict[str, dict[str, float]], dict[str, float]]:
    """Return (entering_ratings_by_series_id, final_ratings).

    entering_ratings_by_series_id[series_id] maps canonical team name to
    its Elo *before* that series is played — the no-lookahead control
    used by the strength-adjusted backtest. Ratings update game by game
    after each series, in game order.
    """
    ordered = sorted(series_records, key=lambda s: (s["date"], str(s["series_id"])))
    ratings: dict[str, float] = {}
    snapshots: dict[str, dict[str, float]] = {}

    def rating(team: str) -> float:
        return ratings.setdefault(team, start)

    for s in ordered:
        teams = set()
        for g in s["games"]:
            teams.add(canonical(g["blue"], aliases))
            teams.add(canonical(g["red"], aliases))
        snapshots[str(s["series_id"])] = {t: rating(t) for t in teams}
        for g in s["games"]:
            blue = canonical(g["blue"], aliases)
            red = canonical(g["red"], aliases)
            winner = canonical(g["winner"], aliases)
            rb, rr = rating(blue), rating(red)
            eb = expected_score(rb, rr)
            sb = 1.0 if winner == blue else 0.0
            ratings[blue] = rb + k * (sb - eb)
            ratings[red] = rr + k * ((1.0 - sb) - (1.0 - eb))
    return snapshots, dict(ratings)


# ----------------------------------------------------------------------
# Logistic regression (IRLS) — small, transparent, no dependencies.
# ----------------------------------------------------------------------

def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    """Gaussian elimination with partial pivoting for small dense systems."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-12:
            raise ValueError("singular matrix in logistic fit")
        m[col], m[piv] = m[piv], m[col]
        for r in range(col + 1, n):
            f = m[r][col] / m[col][col]
            for c in range(col, n + 1):
                m[r][c] -= f * m[col][c]
    x = [0.0] * n
    for i in range(n - 1, -1, -1):
        x[i] = (m[i][n] - sum(m[i][j] * x[j] for j in range(i + 1, n))) / m[i][i]
    return x


def _invert(a: list[list[float]]) -> list[list[float]]:
    n = len(a)
    cols = []
    for i in range(n):
        e = [1.0 if j == i else 0.0 for j in range(n)]
        cols.append(_solve(a, e))
    return [[cols[j][i] for j in range(n)] for i in range(n)]


def _sigmoid(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    e = math.exp(x)
    return e / (1.0 + e)


def _normal_cdf(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def logistic_fit(
    features: list[list[float]],
    outcomes: list[int],
    ridge: float = 1e-4,
    max_iter: int = 100,
) -> dict:
    """Fit y ~ Bernoulli(sigmoid(X beta)) by IRLS. X rows exclude intercept.

    Returns coefficients (intercept first), standard errors from the
    inverse Hessian, z-scores, two-sided p-values, 95% CIs, and fit
    quality (log-loss, Brier score). A tiny ridge keeps the fit stable
    on the small Game 5 sample; it is far too small to move estimates.
    """
    n = len(outcomes)
    p = len(features[0]) + 1
    X = [[1.0] + list(row) for row in features]
    beta = [0.0] * p
    for _ in range(max_iter):
        grad = [0.0] * p
        hess = [[0.0] * p for _ in range(p)]
        for xi, yi in zip(X, outcomes):
            mu = _sigmoid(sum(b * x for b, x in zip(beta, xi)))
            w = max(mu * (1.0 - mu), 1e-9)
            for a in range(p):
                grad[a] += xi[a] * (yi - mu)
                for b in range(p):
                    hess[a][b] += w * xi[a] * xi[b]
        for a in range(p):
            hess[a][a] += ridge
            grad[a] -= ridge * beta[a]
        step = _solve(hess, grad)
        beta = [b + s for b, s in zip(beta, step)]
        if max(abs(s) for s in step) < 1e-10:
            break
    # Final Hessian -> covariance.
    hess = [[0.0] * p for _ in range(p)]
    log_loss = 0.0
    brier = 0.0
    for xi, yi in zip(X, outcomes):
        mu = _sigmoid(sum(b * x for b, x in zip(beta, xi)))
        w = max(mu * (1.0 - mu), 1e-9)
        for a in range(p):
            for b in range(p):
                hess[a][b] += w * xi[a] * xi[b]
        mu_c = min(max(mu, 1e-12), 1 - 1e-12)
        log_loss += -(yi * math.log(mu_c) + (1 - yi) * math.log(1 - mu_c))
        brier += (yi - mu) ** 2
    cov = _invert(hess)
    ses = [math.sqrt(max(cov[i][i], 0.0)) for i in range(p)]
    zs = [beta[i] / ses[i] if ses[i] > 0 else 0.0 for i in range(p)]
    ps = [2.0 * (1.0 - _normal_cdf(abs(z))) for z in zs]
    cis = [(beta[i] - 1.96 * ses[i], beta[i] + 1.96 * ses[i]) for i in range(p)]
    return {
        "beta": beta, "se": ses, "z": zs, "p": ps, "ci95": cis,
        "n": n, "log_loss": log_loss / n, "brier": brier / n,
    }


def predict_probability(beta: list[float], features: list[float]) -> float:
    return _sigmoid(beta[0] + sum(b * x for b, x in zip(beta[1:], features)))


def cross_validated_log_loss(
    features: list[list[float]], outcomes: list[int], folds: int = 5
) -> float:
    """Deterministic K-fold CV log-loss (folds by row order, no shuffling).

    Rows arrive in date order, so folds are interleaved time slices —
    an honest out-of-sample check for whether a feature adds signal.
    """
    n = len(outcomes)
    total = 0.0
    count = 0
    for f in range(folds):
        test_idx = [i for i in range(n) if i % folds == f]
        train_idx = [i for i in range(n) if i % folds != f]
        if not test_idx or not train_idx:
            continue
        fit = logistic_fit([features[i] for i in train_idx],
                           [outcomes[i] for i in train_idx])
        for i in test_idx:
            mu = predict_probability(fit["beta"], features[i])
            mu = min(max(mu, 1e-12), 1 - 1e-12)
            y = outcomes[i]
            total += -(y * math.log(mu) + (1 - y) * math.log(1 - mu))
            count += 1
    return total / count if count else float("nan")
