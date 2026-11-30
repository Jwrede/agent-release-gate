"""Replay of the recorded dbt-sql-agent trials against a real PostgreSQL warehouse.

Needs a dbt-sql-agent checkout with a built warehouse (DSA_DIR) and its database (DSA_PG* variables);
runs when AEG_DBT=1. Only the LLM turns come from the recordings: the SQL guard, the column grants and
PostgreSQL run again, and the trial store must come out byte for byte as committed.
"""

import os
import shutil
from pathlib import Path

import pytest

from agent_release_gate import cli

EX = Path(__file__).resolve().parent.parent / "examples" / "dbt-sql-agent"

pytestmark = pytest.mark.skipif(os.environ.get("AEG_DBT") != "1", reason="set AEG_DBT=1 and DSA_DIR")


def test_replay_reproduces_committed_trials(tmp_path):
    store = tmp_path / "trials"
    # the parameter files bind each configuration; copy them so the replay checks the same parameters
    store.mkdir()
    for f in (EX / "trials").glob("*.config.json"):
        shutil.copy(f, store / f.name)
    assert cli.main(["run", str(EX / "gate.yaml"), "--mode", "replay", "--store", str(store), "--parallel", "4"]) == 0
    committed = sorted(p.name for p in (EX / "trials").glob("*.jsonl"))
    assert committed and committed == sorted(p.name for p in store.glob("*.jsonl"))
    for name in committed:
        assert (store / name).read_text() == (EX / "trials" / name).read_text(), name
