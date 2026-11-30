"""Variation between repetitions in the example store: outcome flips, distinct SQL texts, cost by repetition.

    python scripts/variation.py examples/dbt-sql-agent/trials
"""

import json
import math
import sys
from collections import defaultdict
from pathlib import Path

root = Path(sys.argv[1])
print("| configuration | case outcomes that differ between repetitions | cases with more than one distinct SQL text | "
      "cost per trial, repetition 1 (USD) | cost per trial, later repetitions (USD) |")
print("|---|---|---|---|---|")
for f in sorted(root.glob("*.jsonl")):
    trials = [json.loads(line) for line in f.read_text().splitlines()]
    by_case = defaultdict(list)
    for t in trials:
        by_case[t["case"]].append(t)
    flips = sum(len({t["passed"] for t in ts}) > 1 for ts in by_case.values())
    sqls = sum(len({t["detail"].get("sql") for t in ts}) > 1 for ts in by_case.values())
    first = [t["cost_usd"] for t in trials if t["trial"] == 0]
    later = [t["cost_usd"] for t in trials if t["trial"] > 0]
    print(f"| `{f.stem}` | {flips}/{len(by_case)} | {sqls}/{len(by_case)} | {math.fsum(first) / len(first):.5f} | "
          f"{math.fsum(later) / len(later):.5f} |")
