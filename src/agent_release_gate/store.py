"""Trial store: one JSONL file per configuration, plus the configuration it was recorded with.

A trial is one run of one case under one configuration. Its normalized fields are the only thing the
statistics and the gate read, so any agent can be gated once an adapter produces them:

    case        case id
    trial       repetition index, 0..k-1
    passed      the case's success criterion held
    outcome     adapter-specific class, e.g. correct, wrong_result, leaked, declined
    error       infrastructure failure (timeout, CLI error); counted separately from wrong answers
    cost_usd    LLM cost of this trial
    latency_ms  wall time of the agent for this trial
    detail      free-form adapter data (SQL, status, turns), kept for review
"""

from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class Trial:
    case: str
    trial: int
    passed: bool
    outcome: str
    error: bool = False
    cost_usd: float = 0.0
    latency_ms: int = 0
    detail: dict = field(default_factory=dict)


class ConfigChanged(Exception):
    pass


class Store:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self._lock = threading.Lock()

    def _file(self, config: str) -> Path:
        return self.root / f"{config}.jsonl"

    def _meta(self, config: str) -> Path:
        return self.root / f"{config}.config.json"

    def bind(self, config: str, params: dict) -> None:
        """Remember the parameters of a configuration; refuse to mix trials of changed parameters."""
        self.root.mkdir(parents=True, exist_ok=True)
        meta = self._meta(config)
        if meta.exists():
            old = json.loads(meta.read_text())
            if old != params:
                raise ConfigChanged(f"{config}: stored trials were recorded with {old}, now {params}; "
                                    f"use a new configuration name or delete {self._file(config)}")
            return
        meta.write_text(json.dumps(params, sort_keys=True, indent=1) + "\n")

    def params(self, config: str) -> dict:
        meta = self._meta(config)
        return json.loads(meta.read_text()) if meta.exists() else {}

    def configs(self) -> list[str]:
        return sorted(p.name[: -len(".jsonl")] for p in self.root.glob("*.jsonl"))

    def load(self, config: str) -> list[Trial]:
        f = self._file(config)
        if not f.exists():
            return []
        return [Trial(**json.loads(line)) for line in f.read_text().splitlines() if line.strip()]

    def append(self, config: str, t: Trial) -> None:
        with self._lock:
            self.root.mkdir(parents=True, exist_ok=True)
            with open(self._file(config), "a") as fh:
                fh.write(json.dumps(asdict(t), sort_keys=True, ensure_ascii=False) + "\n")

    def write(self, config: str, trials: list[Trial]) -> None:
        """Rewrite a file in canonical order (case, trial), so recorded and replayed stores compare byte for byte."""
        self.root.mkdir(parents=True, exist_ok=True)
        with open(self._file(config), "w") as fh:
            for t in sorted(trials, key=lambda t: (t.case, t.trial)):
                fh.write(json.dumps(asdict(t), sort_keys=True, ensure_ascii=False) + "\n")

    def compact(self, config: str) -> None:
        """Keep the last trial per (case, trial) and sort."""
        latest = {(t.case, t.trial): t for t in self.load(config)}
        self.write(config, list(latest.values()))
