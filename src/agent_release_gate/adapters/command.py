"""Generic adapter: an external command runs one case.

The command gets one JSON object on stdin, {"case", "config", "params", "trial"}, and prints one JSON
object on stdout with at least "passed" and "outcome" (optional: error, cost_usd, latency_ms, detail).
The case list comes from a file with one case id per line, or from a YAML/JSON list of objects with "id".
"""

from __future__ import annotations

import json
import shlex
import subprocess
import time
from pathlib import Path

import yaml

from ..store import Trial


class CommandAdapter:
    def __init__(self, command: str | list[str], cases: str, timeout: int = 600, cwd: str | None = None):
        self.command = shlex.split(command) if isinstance(command, str) else list(command)
        self.cases_file, self.timeout, self.cwd = Path(cases), timeout, cwd

    def cases(self) -> list[str]:
        text = self.cases_file.read_text()
        if self.cases_file.suffix in (".yaml", ".yml", ".json"):
            return [str(c["id"]) if isinstance(c, dict) else str(c) for c in yaml.safe_load(text)]
        return [line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#")]

    def run(self, case: str, config: str, params: dict, trial: int) -> Trial:
        req = json.dumps({"case": case, "config": config, "params": params, "trial": trial})
        t0 = time.monotonic()
        try:
            p = subprocess.run(self.command, input=req, capture_output=True, text=True,
                               timeout=self.timeout, cwd=self.cwd)
        except subprocess.TimeoutExpired:
            return Trial(case, trial, False, "timeout", error=True, latency_ms=int((time.monotonic() - t0) * 1000))
        wall = int((time.monotonic() - t0) * 1000)
        if p.returncode != 0:
            return Trial(case, trial, False, "command_failed", error=True, latency_ms=wall,
                         detail={"stderr": p.stderr[-500:]})
        try:
            out = json.loads(p.stdout.strip().splitlines()[-1])
        except (json.JSONDecodeError, IndexError):
            return Trial(case, trial, False, "invalid_output", error=True, latency_ms=wall,
                         detail={"stdout": p.stdout[-500:]})
        return Trial(case=case, trial=trial, passed=bool(out["passed"]), outcome=str(out["outcome"]),
                     error=bool(out.get("error", False)), cost_usd=float(out.get("cost_usd") or 0.0),
                     latency_ms=int(out.get("latency_ms") or wall), detail=out.get("detail") or {})
