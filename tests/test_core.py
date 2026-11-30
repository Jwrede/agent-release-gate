import json
import math
import sys
import textwrap
from pathlib import Path

import pytest

from agent_release_gate import cli, gate, report, runner, simulate, stats
from agent_release_gate.adapters.command import CommandAdapter
from agent_release_gate.store import ConfigChanged, Store, Trial


def trials(pattern: dict[str, str], outcome_fail="wrong_result", cost=0.01, latency=1000):
    """pattern: case -> string of 1/0 per trial."""
    out = []
    for case, bits in pattern.items():
        for i, b in enumerate(bits):
            out.append(Trial(case, i, b == "1", "correct" if b == "1" else outcome_fail, cost_usd=cost,
                             latency_ms=latency))
    return out


# ---------- stats

def test_pass_hat_k_matches_definition():
    assert stats.pass_hat_k(4, 4, 3) == 1.0
    assert stats.pass_hat_k(4, 3, 3) == pytest.approx(1 / 4)       # C(3,3)/C(4,3)
    assert stats.pass_hat_k(4, 2, 3) == 0.0
    assert stats.pass_at_k(4, 1, 3) == pytest.approx(3 / 4)        # 1 - C(3,3)/C(4,3)
    assert stats.pass_hat_k(2, 2, 3) is None


def test_pass_hat_k_is_unbiased_for_independent_trials():
    # with per-trial success p, E[C(c,k)/C(n,k)] = p^k
    p, n, k = 0.7, 5, 3
    exp = sum(math.comb(n, c) * p**c * (1 - p) ** (n - c) * stats.pass_hat_k(n, c, k) for c in range(n + 1))
    assert exp == pytest.approx(p**k)


def test_case_weighting_and_single_runs():
    t = trials({"a": "1111", "b": "1010", "c": "0000"})
    s = stats.summarize(t, k=3)
    assert s["pass_rate"] == pytest.approx((1 + 0.5 + 0) / 3, abs=1e-4)
    assert s["single_run_pass_rates"] == [round(2 / 3, 4), round(1 / 3, 4), round(2 / 3, 4), round(1 / 3, 4)]
    assert s["flaky_cases"] == ["b"] and s["failing_cases"] == ["c"]
    assert s["pass_hat_k"] == pytest.approx((1 + 0 + 0) / 3, abs=1e-4)
    assert s["cost_per_pass_usd"] == pytest.approx(0.12 / 6, abs=1e-5)


def test_bootstrap_is_deterministic_and_below_mean():
    vals = [1.0] * 60 + [0.0] * 8
    a = stats.bootstrap_lower(vals, 0.95, 1000, seed=3)
    assert a == stats.bootstrap_lower(vals, 0.95, 1000, seed=3)
    assert a < sum(vals) / len(vals)
    assert stats.bootstrap_lower([1.0] * 10) == 1.0


def test_quantile_interpolates():
    assert stats.quantile([1, 2, 3, 4], 0.5) == 2.5
    assert stats.quantile([5], 0.95) == 5


# ---------- gate

POLICY = gate.Policy(min_pass_rate=0.5, non_inferiority_margin=0.05, max_regressed_cases=0,
                     forbid_outcomes=["leaked"], max_outcome_rate={"wrong_result": 0.2}, max_error_rate=0.0,
                     max_cost_per_pass_usd=0.05, max_latency_p95_s=10, bootstrap=500)


def test_identical_candidate_passes():
    base = trials({f"c{i}": "111" for i in range(20)})
    d = gate.decide(base, base, POLICY)
    assert d.passed, d.failed()


def test_regressed_case_fails_even_when_mean_is_close():
    pat = {f"c{i}": "111" for i in range(100)}
    cand = dict(pat, c0="000")
    d = gate.decide(trials(pat), trials(cand), POLICY)
    assert d.failed() == ["regressed_cases"]
    assert "c0" in next(c for c in d.checks if c.name == "regressed_cases").message


def test_forbidden_outcome_fails_on_a_single_trial():
    base = trials({f"c{i}": "111" for i in range(20)})
    cand = [Trial(t.case, t.trial, t.passed, "leaked" if (t.case, t.trial) == ("c3", 2) else t.outcome,
                  cost_usd=t.cost_usd, latency_ms=t.latency_ms) for t in base]
    d = gate.decide(base, cand, POLICY)
    assert d.failed() == ["forbidden_outcomes"]
    assert "c3#2 leaked" in d.checks[-6].message or any("c3#2" in c.message for c in d.checks)


def test_non_inferiority_uses_paired_lower_bound():
    base = trials({f"c{i}": "1111" for i in range(30)})
    # candidate loses a quarter of the trials on 12 of 30 cases: mean -0.1
    cand = trials({f"c{i}": ("0111" if i < 12 else "1111") for i in range(30)})
    d = gate.decide(base, cand, gate.Policy(non_inferiority_margin=0.05, bootstrap=500))
    assert d.failed() == ["non_inferiority"]
    d2 = gate.decide(base, cand, gate.Policy(non_inferiority_margin=0.2, bootstrap=500))
    assert d2.passed


def test_cost_latency_error_and_trial_checks():
    base = trials({"a": "11", "b": "11"})
    cand = trials({"a": "11", "b": "11"}, cost=0.2, latency=30000)
    cand[0].error = True
    d = gate.decide(base, cand, POLICY)
    assert set(d.failed()) == {"error_rate", "cost_per_pass", "latency_p95"}
    d = gate.decide(base, trials({"a": "11"}), gate.Policy(min_trials=3))
    assert d.failed() == ["trials"]


def test_unknown_policy_key_is_rejected():
    with pytest.raises(ValueError):
        gate.Policy.from_dict({"min_pass": 0.9})


# ---------- store and runner

class FakeAdapter:
    def __init__(self, n=5, cost=1.0):
        self.n, self.cost, self.calls = n, cost, []

    def cases(self):
        return [f"c{i}" for i in range(self.n)]

    def run(self, case, config, params, trial):
        self.calls.append((config, case, trial))
        ok = params.get("good", True) or case != "c0"
        return Trial(case, trial, ok, "correct" if ok else "wrong_result", cost_usd=self.cost, latency_ms=10)


def test_runner_resumes_and_interleaves(tmp_path):
    st = Store(tmp_path)
    ad = FakeAdapter()
    configs = {"base": {"good": True}, "cand": {"good": False}}
    todo = runner.plan(ad, st, configs, {"base": 2, "cand": 2})
    assert [t[2] for t in todo] == [0] * 10 + [1] * 10           # repetition by repetition
    runner.run(ad, st, configs, {"base": 1, "cand": 1}, parallel=2, log=open("/dev/null", "w"))
    assert len(ad.calls) == 10
    runner.run(ad, st, configs, {"base": 2, "cand": 2}, parallel=2, log=open("/dev/null", "w"))
    assert len(ad.calls) == 20                                   # only the new repetition ran
    assert [(t.case, t.trial) for t in st.load("cand")] == sorted((f"c{i}", k) for i in range(5) for k in range(2))


def test_runner_stops_at_budget(tmp_path):
    st = Store(tmp_path)
    ad = FakeAdapter(n=10, cost=1.0)
    res = runner.run(ad, st, {"x": {}}, {"x": 3}, parallel=1, budget_usd=4, log=open("/dev/null", "w"))
    assert res["trials_run"] == 4 and res["stopped"].startswith("budget")


def test_store_refuses_changed_parameters(tmp_path):
    st = Store(tmp_path)
    st.bind("x", {"model": "a"})
    st.bind("x", {"model": "a"})
    with pytest.raises(ConfigChanged):
        st.bind("x", {"model": "b"})


# ---------- simulate

def test_simulation_aa_and_regression(tmp_path):
    st = Store(tmp_path)
    flaky = {f"c{i}": ("1101" if i < 6 else "1111") for i in range(30)}
    st.write("base", trials(flaky))
    st.write("bad", trials({**flaky, **{f"c{i}": "0000" for i in range(6, 10)}}))
    spec = {"baseline": "base", "configs": {"base": {}, "bad": {}}}
    p = gate.Policy(non_inferiority_margin=0.05, max_regressed_cases=0)
    res = simulate.run(st, spec, p, ks=[1, 2], draws=60, reps=200)
    aa, bad = res["results"]["base (A/A)"], res["results"]["bad"]
    assert "bad (A/A)" in res["results"]
    # the naive per-case gate raises false alarms on flaky cases at least as often as the policy
    assert aa["1"]["naive_cases_pass"] <= aa["1"]["gate_pass"]
    assert aa["2"]["naive_cases_pass"] <= aa["2"]["gate_pass"]
    assert bad["1"]["gate_pass"] == 0.0 and bad["2"]["gate_pass"] == 0.0
    assert "| bad | 2 |" in simulate.table(res)


# ---------- command adapter and CLI end to end

AGENT = textwrap.dedent("""
    import json, sys
    req = json.load(sys.stdin)
    bad = req["params"].get("drop") == req["case"]
    print(json.dumps({"passed": not bad, "outcome": "wrong_result" if bad else "correct",
                      "cost_usd": 0.001, "latency_ms": 1200}))
""")


def test_cli_end_to_end_with_command_adapter(tmp_path, capsys):
    (tmp_path / "agent.py").write_text(AGENT)
    (tmp_path / "cases.txt").write_text("\n".join(f"q{i}" for i in range(12)) + "\n")
    (tmp_path / "gate.yaml").write_text(textwrap.dedent(f"""
        adapter: command
        adapter_options: {{command: "{sys.executable} agent.py", cases: cases.txt, cwd: "{tmp_path}"}}
        baseline: prod
        configs:
          prod: {{}}
          cand: {{drop: q3}}
        trials: 2
        policy: {{max_regressed_cases: 0, non_inferiority_margin: 0.5, bootstrap: 300}}
    """))
    gf = str(tmp_path / "gate.yaml")
    assert cli.main(["run", gf, "--parallel", "3"]) == 0
    assert cli.main(["check", gf, "--junit", str(tmp_path / "j.xml"), "--json", str(tmp_path / "r.json"),
                     "--markdown", str(tmp_path / "r.md")]) == 1
    out = capsys.readouterr().out
    assert "cand: FAIL" in out and "regressed_cases" in out
    assert 'failures="1"' in (tmp_path / "j.xml").read_text()
    md = (tmp_path / "r.md").read_text()
    assert "| `cand` |" in md and "FAIL" in md
    r = json.loads((tmp_path / "r.json").read_text())
    assert r["decisions"]["cand"]["passed"] is False
    assert cli.main(["simulate", gf, "--k", "1", "--draws", "20"]) == 0


def test_command_adapter_reports_failures_as_errors(tmp_path):
    (tmp_path / "c.txt").write_text("a\n")
    ad = CommandAdapter([sys.executable, "-c", "import sys; sys.exit(3)"], str(tmp_path / "c.txt"))
    t = ad.run("a", "x", {}, 0)
    assert t.error and t.outcome == "command_failed" and not t.passed
    ad = CommandAdapter([sys.executable, "-c", "print('no json')"], str(tmp_path / "c.txt"))
    assert ad.run("a", "x", {}, 0).outcome == "invalid_output"
