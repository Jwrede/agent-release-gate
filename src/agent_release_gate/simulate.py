"""How reliable is a gate decision that rests on k trials per case?

From the recorded trials, draw k trials per case for the baseline and k for the candidate (without
replacement), decide, and repeat. The share of PASS decisions estimates how often a gate with k trials
would let this candidate through. For each configuration against itself ("A/A") the 2k trials per case
are split into two disjoint halves, so both sides are independent runs of the identical configuration;
only the relative checks (non-inferiority, regressed cases) run there, and every FAIL is a false alarm.

Two simple gates are simulated next to the policy for comparison:
    naive_mean   candidate pass rate >= baseline pass rate (one number per side, no bound)
    naive_cases  no case the baseline passed in all its trials fails in any candidate trial
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import replace

from . import gate, stats
from .store import Store, Trial


def _draw(trials: list[Trial], k: int, rng: random.Random) -> list[Trial]:
    out = []
    for ts in stats.by_case(trials).values():
        out += rng.sample(ts, k)
    return out


def _split(trials: list[Trial], k: int, rng: random.Random) -> tuple[list[Trial], list[Trial]]:
    a, b = [], []
    for ts in stats.by_case(trials).values():
        s = rng.sample(ts, 2 * k)
        a += s[:k]
        b += s[k:]
    return a, b


def naive_mean(base: list[Trial], cand: list[Trial]) -> bool:
    return stats.mean(stats.case_rates(cand).values()) >= stats.mean(stats.case_rates(base).values())


def naive_cases(base: list[Trial], cand: list[Trial]) -> bool:
    b, c = stats.case_rates(base), stats.case_rates(cand)
    return not any(b[x] == 1.0 and c.get(x, 0) < 1.0 for x in b)


def run(store: Store, spec: dict, policy: gate.Policy, ks: list[int], draws: int = 500, seed: int = 1,
        reps: int = 500) -> dict:
    p = replace(policy, min_trials=1, bootstrap=reps)
    # A/A runs only the checks that compare with the baseline; absolute limits (pass rate, forbidden
    # outcomes, cost) would reject a weak configuration against itself for reasons unrelated to noise
    p_rel = gate.Policy(min_trials=1, bootstrap=reps, confidence=policy.confidence,
                        non_inferiority_margin=policy.non_inferiority_margin,
                        max_regressed_cases=policy.max_regressed_cases)
    base_name = spec["baseline"]
    base = store.load(base_name)
    n_base = min(len(ts) for ts in stats.by_case(base).values())
    res: dict = {"draws": draws, "bootstrap": reps, "seed": seed, "results": {}}
    # A/A for every configuration with at least two trials per case, then each candidate against the baseline
    loaded = {c: store.load(c) for c in spec["configs"]}
    loaded = {c: t for c, t in loaded.items() if t}
    pairs = [(f"{c} (A/A)", c, True) for c in loaded] + [(c, c, False) for c in loaded if c != base_name]
    for label, cand_name, aa in pairs:
        cand = loaded[cand_name]
        n_cand = min(len(ts) for ts in stats.by_case(cand).values())
        res["results"][label] = {}
        for k in ks:
            if (aa and 2 * k > n_cand) or (not aa and (k > n_base or k > n_cand)):
                continue
            rng = random.Random(f"{seed}:{label}:{k}")
            n_pass = n_mean = n_cases = 0
            reasons: Counter = Counter()
            for i in range(draws):
                if aa:
                    b, c = _split(cand, k, rng)
                else:
                    b, c = _draw(base, k, rng), _draw(cand, k, rng)
                d = gate.decide(b, c, p_rel if aa else p, seed=i)
                n_pass += d.passed
                reasons.update(d.failed())
                n_mean += naive_mean(b, c)
                n_cases += naive_cases(b, c)
            res["results"][label][str(k)] = {
                "gate_pass": round(n_pass / draws, 4),
                "naive_mean_pass": round(n_mean / draws, 4),
                "naive_cases_pass": round(n_cases / draws, 4),
                "fail_reasons": {r: round(n / draws, 4) for r, n in sorted(reasons.items())},
            }
    return res


def table(res: dict) -> str:
    lines = ["| candidate | k | gate PASS | naive_mean PASS | naive_cases PASS | most frequent FAIL reasons |",
             "|---|---|---|---|---|---|"]
    for label, by_k in res["results"].items():
        for k, r in by_k.items():
            top = sorted(r["fail_reasons"].items(), key=lambda x: -x[1])[:3]
            why = ", ".join(f"{n} {100 * v:.0f} %" for n, v in top) or "none"
            lines.append(f"| {label} | {k} | {100 * r['gate_pass']:.1f} % | {100 * r['naive_mean_pass']:.1f} % | "
                         f"{100 * r['naive_cases_pass']:.1f} % | {why} |")
    return "\n".join(lines)
