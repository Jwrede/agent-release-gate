"""Statistics over repeated trials.

Cases are the unit of sampling. A case's pass rate is the share of its trials that passed; the pass rate
of a configuration is the mean over cases, so a case with more trials does not weigh more. Confidence
bounds come from a bootstrap over cases (resample cases with replacement), which keeps the trials of a
case together: k trials of the same case are not k independent observations.

pass^k follows tau-bench (Yao et al. 2024): for a case with n trials and c passes, the unbiased estimate
of "all of k fresh trials pass" is C(c, k) / C(n, k); pass@k ("at least one of k passes") is
1 - C(n - c, k) / C(n, k).
"""

from __future__ import annotations

import math
import random
from collections import Counter, defaultdict

from .store import Trial


def by_case(trials: list[Trial]) -> dict[str, list[Trial]]:
    out: dict[str, list[Trial]] = defaultdict(list)
    for t in trials:
        out[t.case].append(t)
    return {c: sorted(ts, key=lambda t: t.trial) for c, ts in sorted(out.items())}


def case_rates(trials: list[Trial]) -> dict[str, float]:
    return {c: sum(t.passed for t in ts) / len(ts) for c, ts in by_case(trials).items()}


def mean(xs) -> float:
    xs = list(xs)
    return math.fsum(xs) / len(xs) if xs else float("nan")


def quantile(xs: list[float], q: float) -> float:
    """Linear interpolation between order statistics (numpy's default)."""
    s = sorted(xs)
    if not s:
        return float("nan")
    pos = (len(s) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def bootstrap_lower(values: list[float], confidence: float = 0.95, reps: int = 2000, seed: int = 0) -> float:
    """One-sided lower confidence bound of the mean of `values` (one value per case)."""
    n = len(values)
    if n == 0:
        return float("nan")
    rng = random.Random(seed)
    idx = range(n)
    means = [math.fsum([values[i] for i in rng.choices(idx, k=n)]) / n for _ in range(reps)]
    return quantile(means, 1 - confidence)


def pass_hat_k(n: int, c: int, k: int) -> float | None:
    if n < k:
        return None
    return math.comb(c, k) / math.comb(n, k)


def pass_at_k(n: int, c: int, k: int) -> float | None:
    if n < k:
        return None
    return 1 - math.comb(n - c, k) / math.comb(n, k)


def summarize(trials: list[Trial], k: int = 3, confidence: float = 0.95, reps: int = 2000) -> dict:
    cases = by_case(trials)
    if not cases:
        return {"cases": 0, "trials": 0}
    rates = {c: sum(t.passed for t in ts) / len(ts) for c, ts in cases.items()}
    ns = [len(ts) for ts in cases.values()]
    hat = [pass_hat_k(len(ts), sum(t.passed for t in ts), k) for ts in cases.values()]
    at = [pass_at_k(len(ts), sum(t.passed for t in ts), k) for ts in cases.values()]
    passed = sum(t.passed for t in trials)
    cost = math.fsum(t.cost_usd for t in trials)
    lat = [t.latency_ms / 1000 for t in trials]
    outcomes = Counter(t.outcome for t in trials)
    # pass rate of each single repetition (trial index): what one evaluation run would have reported
    per_rep: dict[int, list[bool]] = defaultdict(list)
    for t in trials:
        per_rep[t.trial].append(t.passed)
    single = [sum(per_rep[r]) / len(cases) for r in sorted(per_rep) if len(per_rep[r]) == len(cases)]
    return {
        "cases": len(cases),
        "trials": len(trials),
        "trials_per_case": [min(ns), max(ns)],
        "pass_rate": round(mean(rates.values()), 4),
        "pass_rate_lower": round(bootstrap_lower(list(rates.values()), confidence, reps), 4),
        "pass_hat_k": round(mean(hat), 4) if None not in hat else None,
        "pass_at_k": round(mean(at), 4) if None not in at else None,
        "k": k,
        "single_run_pass_rates": [round(x, 4) for x in single],
        "flaky_cases": [c for c, r in rates.items() if 0 < r < 1],
        "failing_cases": [c for c, r in rates.items() if r == 0],
        "outcome_counts": dict(sorted(outcomes.items())),
        "error_rate": round(sum(t.error for t in trials) / len(trials), 4),
        "cost_usd": round(cost, 4),
        "cost_per_pass_usd": round(cost / passed, 5) if passed else None,
        "cost_per_trial_usd": round(cost / len(trials), 5),
        "latency_p50_s": round(quantile(lat, 0.5), 2),
        "latency_p95_s": round(quantile(lat, 0.95), 2),
    }
