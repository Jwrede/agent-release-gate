"""The committed dbt-sql-agent trials give the decisions stated in the README (no LLM, no database)."""

from pathlib import Path

from agent_release_gate import cli, gate, stats
from agent_release_gate.store import Store

EX = Path(__file__).resolve().parent.parent / "examples" / "dbt-sql-agent"


def test_committed_decisions():
    spec = cli.load_gate_file(EX / "gate.yaml")
    store = Store(EX / "trials")
    policy = gate.Policy.from_dict(spec["policy"])
    base = store.load(spec["baseline"])
    got = {c: gate.decide(base, store.load(c), policy).failed() for c in spec["configs"] if c != spec["baseline"]}
    assert got == {
        "sonnet-docs-low": [],
        "haiku-docs": [],
        "sonnet-schema": ["non_inferiority", "regressed_cases", "forbidden_outcomes"],
        "haiku-schema": ["pass_rate", "non_inferiority", "regressed_cases", "forbidden_outcomes"],
    }
    assert cli.main(["check", str(EX / "gate.yaml")]) == 1


def test_committed_store_is_complete():
    spec = cli.load_gate_file(EX / "gate.yaml")
    store = Store(EX / "trials")
    trials = cli._trials(spec)
    for c, params in spec["configs"].items():
        assert store.params(c) == params
        ts = store.load(c)
        assert len(ts) == 68 * trials[c]
        assert not any(t.error for t in ts)
        per = stats.by_case(ts)
        assert all([t.trial for t in v] == list(range(trials[c])) for v in per.values())
