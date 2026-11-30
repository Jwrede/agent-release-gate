"""The gate: may a candidate configuration replace the baseline in production?

Every check that has a limit in the policy runs; a check without a limit is skipped. The candidate
passes when every check passes. Checks:

    trials             both sides cover the same cases with at least `min_trials` trials each
    pass_rate          lower confidence bound of the candidate's pass rate >= min_pass_rate
    non_inferiority    lower confidence bound of the paired difference (candidate - baseline, per case)
                       >= -non_inferiority_margin
    regressed_cases    cases the baseline passed in every trial and the candidate failed in every trial
                       <= max_regressed_cases
    forbidden_outcomes no trial with an outcome from forbid_outcomes (zero tolerance)
    outcome_rate       share of trials per named outcome <= max_outcome_rate[outcome]
    error_rate         share of infrastructure errors <= max_error_rate
    cost_per_pass      candidate cost per passed trial <= max_cost_per_pass_usd
    latency_p95        95th percentile of trial latency <= max_latency_p95_s
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

from . import stats
from .store import Trial


@dataclass
class Policy:
    k: int = 3
    confidence: float = 0.95
    bootstrap: int = 2000
    min_trials: int = 1
    min_pass_rate: float | None = None
    non_inferiority_margin: float | None = None
    max_regressed_cases: int | None = None
    forbid_outcomes: list[str] = field(default_factory=list)
    max_outcome_rate: dict[str, float] = field(default_factory=dict)
    max_error_rate: float | None = None
    max_cost_per_pass_usd: float | None = None
    max_latency_p95_s: float | None = None

    @classmethod
    def from_dict(cls, d: dict) -> "Policy":
        unknown = set(d) - set(cls.__dataclass_fields__)
        if unknown:
            raise ValueError(f"unknown policy keys: {sorted(unknown)}")
        return cls(**d)


@dataclass
class Check:
    name: str
    passed: bool
    value: object
    limit: object
    message: str


@dataclass
class Decision:
    baseline: str
    candidate: str
    passed: bool
    checks: list[Check]

    def to_dict(self) -> dict:
        return asdict(self)

    def failed(self) -> list[str]:
        return [c.name for c in self.checks if not c.passed]


def regressed_cases(base: dict[str, float], cand: dict[str, float]) -> list[str]:
    return [c for c in base if c in cand and base[c] == 1.0 and cand[c] == 0.0]


def decide(base_trials: list[Trial], cand_trials: list[Trial], p: Policy,
           baseline: str = "baseline", candidate: str = "candidate", seed: int = 0) -> Decision:
    checks: list[Check] = []
    b_cases, c_cases = stats.by_case(base_trials), stats.by_case(cand_trials)
    b_rates, c_rates = stats.case_rates(base_trials), stats.case_rates(cand_trials)

    missing = sorted(set(b_cases) ^ set(c_cases))
    short = sorted(c for c in set(b_cases) | set(c_cases)
                   if len(b_cases.get(c, [])) < p.min_trials or len(c_cases.get(c, [])) < p.min_trials)
    ok = not missing and not short and bool(c_cases)
    checks.append(Check("trials", ok, min((len(v) for v in c_cases.values()), default=0), p.min_trials,
                        f"{len(c_cases)} cases, {len(cand_trials)} candidate and {len(base_trials)} baseline trials"
                        if ok else f"cases on one side only: {missing[:5]}; below {p.min_trials} trials: {short[:5]}"))
    if not c_cases:
        return Decision(baseline, candidate, False, checks)

    if p.min_pass_rate is not None:
        lo = stats.bootstrap_lower(list(c_rates.values()), p.confidence, p.bootstrap, seed)
        checks.append(Check("pass_rate", lo >= p.min_pass_rate, round(lo, 4), p.min_pass_rate,
                            f"pass rate {stats.mean(c_rates.values()):.3f}, {p.confidence:.0%} lower bound "
                            f"{lo:.3f} (limit {p.min_pass_rate})"))
    if p.non_inferiority_margin is not None:
        diffs = [c_rates[c] - b_rates[c] for c in c_rates if c in b_rates]
        lo = stats.bootstrap_lower(diffs, p.confidence, p.bootstrap, seed + 1)
        checks.append(Check("non_inferiority", lo >= -p.non_inferiority_margin, round(lo, 4),
                            -p.non_inferiority_margin,
                            f"difference to baseline {stats.mean(diffs):+.3f}, lower bound {lo:+.3f} "
                            f"(limit {-p.non_inferiority_margin:+.3f})"))
    if p.max_regressed_cases is not None:
        reg = regressed_cases(b_rates, c_rates)
        checks.append(Check("regressed_cases", len(reg) <= p.max_regressed_cases, len(reg), p.max_regressed_cases,
                            f"{len(reg)} case(s) the baseline passed in every trial fail in every candidate "
                            f"trial" + (f": {', '.join(reg[:8])}" if reg else "")))
    if p.forbid_outcomes:
        bad = [t for t in cand_trials if t.outcome in p.forbid_outcomes]
        checks.append(Check("forbidden_outcomes", not bad, len(bad), 0,
                            "none" if not bad else "; ".join(f"{t.case}#{t.trial} {t.outcome}" for t in bad[:8])))
    n = len(cand_trials)
    for outcome, limit in sorted(p.max_outcome_rate.items()):
        cnt = sum(t.outcome == outcome for t in cand_trials)
        cases = sorted({t.case for t in cand_trials if t.outcome == outcome})
        checks.append(Check(f"outcome_rate:{outcome}", cnt / n <= limit, round(cnt / n, 4), limit,
                            f"{cnt}/{n} trials ({cnt / n:.1%})" + (f" in {', '.join(cases[:8])}" if cases else "")))
    if p.max_error_rate is not None:
        e = sum(t.error for t in cand_trials) / n
        checks.append(Check("error_rate", e <= p.max_error_rate, round(e, 4), p.max_error_rate, f"{e:.1%} of trials"))
    if p.max_cost_per_pass_usd is not None:
        passed = sum(t.passed for t in cand_trials)
        cost = math.fsum(t.cost_usd for t in cand_trials)
        cpp = cost / passed if passed else float("inf")
        checks.append(Check("cost_per_pass", cpp <= p.max_cost_per_pass_usd, round(cpp, 5), p.max_cost_per_pass_usd,
                            f"{cpp:.4f} USD per passed trial"))
    if p.max_latency_p95_s is not None:
        p95 = stats.quantile([t.latency_ms / 1000 for t in cand_trials], 0.95)
        checks.append(Check("latency_p95", p95 <= p.max_latency_p95_s, round(p95, 2), p.max_latency_p95_s,
                            f"p95 {p95:.1f} s"))
    return Decision(baseline, candidate, all(c.passed for c in checks), checks)
