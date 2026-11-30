"""Adapters connect the gate to an agent: they list the cases and run one case under one configuration.

An adapter is any object with

    cases() -> list[str]
    run(case: str, config: str, params: dict, trial: int) -> Trial

`load(name, options)` returns the built-in adapters by name.
"""

from __future__ import annotations


def load(name: str, options: dict):
    if name == "command":
        from .command import CommandAdapter
        return CommandAdapter(**options)
    if name == "dbt_sql":
        from .dbt_sql import DbtSqlAdapter
        return DbtSqlAdapter(**options)
    raise ValueError(f"unknown adapter {name!r} (built in: command, dbt_sql)")
