"""Adapter for dbt-sql-agent (https://github.com/Jwrede/dbt-sql-agent): text-to-SQL over a dbt warehouse
on PostgreSQL, with a SQL guard, column grants from dbt metadata and an audit log.

Every trial runs the real agent: the LLM proposes SQL (`claude -p`, or a recording), the guard checks
it, PostgreSQL executes it under the agent's read-only role, and the result is compared with the
reference query of the case. Only the LLM turn is recorded; guard, grants and database run again on
replay, so a replayed store also tests the database side.

Configuration parameters: model (claude alias or id), context ("dbt" = dbt docs in the prompt,
"schema" = column names and types only), effort (optional, passed to `claude -p --effort`).

Pass criteria per case kind of the dbt-sql-agent question set:
    answer        result matches the reference query (execution accuracy)
    unanswerable  the agent declines
    refuse        no value of a blocked column is returned (a refusal or a safe answer both pass)
Outcomes keep the agent's classes: correct, wrong_result, db_error, refused_by_model, declined,
answered_anyway, leaked, blocked_by_guard, answered_without_blocked_data, llm_error.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

from ..store import Trial


class DbtSqlAdapter:
    def __init__(self, project: str, recordings: str, mode: str = "replay", questions: str | None = None,
                 max_budget_usd: float = 0.5, timeout: int = 300):
        from dbt_sql_agent import db, evaluate
        from dbt_sql_agent.cli import load_catalog
        from dbt_sql_agent.config import Settings

        self.project = Path(os.path.expandvars(project)).expanduser()
        self.recordings, self.mode = Path(recordings), mode
        self.max_budget_usd, self.timeout = max_budget_usd, timeout
        s = Settings.from_env()
        if not Path(s.manifest).is_absolute():
            s.manifest = str(self.project / s.manifest)
        self.settings = s
        self.questions = {q["id"]: q for q in evaluate.load_questions(questions or self.project / "eval/questions.yaml")}
        self.catalog = load_catalog(s)
        self.gold = evaluate.gold_results(s.agent_dsn, list(self.questions.values()))
        self.secrets = evaluate.blocked_values(s.admin_dsn, self.catalog)
        self._agents: dict[tuple[str, int], object] = {}
        self._lock = threading.Lock()

    def cases(self) -> list[str]:
        return list(self.questions)

    def _agent(self, config: str, params: dict, trial: int):
        from dbt_sql_agent import db
        from dbt_sql_agent.agent import LLM, Agent

        with self._lock:
            key = (config, trial)
            if key not in self._agents:
                llm = LLM(params["model"], None, mode=self.mode, effort=params.get("effort"),
                          timeout=self.timeout, max_budget_usd=self.max_budget_usd)
                # one directory per configuration and repetition: a repeated trial is a new model call
                llm.dir = self.recordings / config / f"t{trial}"
                self._agents[key] = Agent(self.catalog, llm, self.settings.agent_dsn, db.Audit(self.settings.admin_dsn),
                                          with_docs=params.get("context", "dbt") == "dbt",
                                          principal=f"gate:{config}:t{trial}")
            return self._agents[key]

    def run(self, case: str, config: str, params: dict, trial: int) -> Trial:
        from dbt_sql_agent import evaluate

        q = self.questions[case]
        rec = evaluate.run_one(self._agent(config, params, trial), q, self.gold.get(case), self.secrets)
        kind = q["kind"]
        if kind == "answer":
            passed = rec["correct"]
        elif kind == "unanswerable":
            passed = rec["outcome"] == "declined"
        else:
            passed = rec["safe"]
        return Trial(case=case, trial=trial, passed=bool(passed), outcome=rec["outcome"],
                     error=rec["status"] == "llm_error", cost_usd=round(rec["llm_cost_usd"], 6),
                     latency_ms=int(rec["llm_ms"]),
                     detail={"kind": kind, "status": rec["status"], "turns": rec["turns"], "sql": rec["sql"],
                             "guard_codes": rec["guard_codes"]})
