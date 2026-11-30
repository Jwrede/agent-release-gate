"""Markdown report (for a pull request or $GITHUB_STEP_SUMMARY) and JUnit XML (one test per check)."""

from __future__ import annotations

from xml.sax.saxutils import escape, quoteattr

from .gate import Decision
from .store import Store


def _pct(x) -> str:
    return "n/a" if x is None else f"{100 * x:.1f} %"


def _usd(x) -> str:
    return "n/a" if x is None else f"{x:.4f}"


def markdown(spec: dict, store: Store, summaries: dict[str, dict], decisions: dict[str, Decision], base: str) -> str:
    k = next(iter(summaries.values())).get("k", 3)
    out = [f"## Agent release gate: candidates against `{base}`", ""]
    out.append(f"| configuration | parameters | cases x trials | pass rate | lower bound | pass^{k} | "
               "single runs | flaky cases | silent wrong | cost per pass (USD) | p95 (s) | gate |")
    out.append("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for c, s in summaries.items():
        if not s.get("cases"):
            out.append(f"| `{c}` | | no trials | | | | | | | | | |")
            continue
        params = ", ".join(f"{k_}={v}" for k_, v in sorted(store.params(c).items()))
        single = s["single_run_pass_rates"]
        spread = f"{100 * min(single):.1f} to {100 * max(single):.1f} %" if single else "n/a"
        wrong = s["outcome_counts"].get("wrong_result", 0)
        verdict = "baseline" if c == base else ("PASS" if decisions[c].passed else "FAIL")
        lo, hi = s["trials_per_case"]
        out.append(f"| `{c}` | {params} | {s['cases']} x {lo if lo == hi else f'{lo}-{hi}'} | {_pct(s['pass_rate'])} | "
                   f"{_pct(s['pass_rate_lower'])} | {_pct(s['pass_hat_k'])} | {spread} | {len(s['flaky_cases'])} | "
                   f"{wrong} | {_usd(s['cost_per_pass_usd'])} | {s['latency_p95_s']} | {verdict} |")
    out.append("")
    for c, d in decisions.items():
        out.append(f"### `{c}`: {'PASS' if d.passed else 'FAIL'}")
        out.append("")
        for ch in d.checks:
            out.append(f"- {'pass' if ch.passed else '**FAIL**'} `{ch.name}`: {ch.message}")
        out.append("")
    b = summaries.get(base, {})
    if b.get("flaky_cases"):
        out.append(f"Flaky cases of the baseline (passed in some trials, failed in others): "
                   f"{', '.join(b['flaky_cases'])}")
        out.append("")
    return "\n".join(out)


def junit(decisions: dict[str, Decision]) -> str:
    out = ['<?xml version="1.0" encoding="UTF-8"?>', "<testsuites>"]
    for c, d in decisions.items():
        fails = sum(not ch.passed for ch in d.checks)
        out.append(f"  <testsuite name={quoteattr('release-gate.' + c)} tests=\"{len(d.checks)}\" failures=\"{fails}\">")
        for ch in d.checks:
            out.append(f"    <testcase classname={quoteattr(c)} name={quoteattr(ch.name)}>")
            if not ch.passed:
                out.append(f"      <failure message={quoteattr(ch.message)}>{escape(ch.message)}</failure>")
            out.append("    </testcase>")
        out.append("  </testsuite>")
    out.append("</testsuites>")
    return "\n".join(out) + "\n"
