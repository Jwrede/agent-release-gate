"""Command line: run, check, report, simulate."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import yaml

from . import adapters, gate, report, runner, simulate, stats
from .store import Store


def load_gate_file(path: str | Path) -> dict:
    path = Path(path)
    spec = yaml.safe_load(path.read_text())
    spec["_dir"] = path.parent.resolve()
    return spec


def _rel(spec: dict, p: str) -> Path:
    p = Path(os.path.expandvars(p)).expanduser()
    return p if p.is_absolute() else spec["_dir"] / p


def _store(spec: dict, override: str | None) -> Store:
    return Store(override or _rel(spec, spec.get("store", "trials")))


def _trials(spec: dict) -> dict[str, int]:
    t = spec.get("trials", 3)
    if isinstance(t, int):
        return {c: t for c in spec["configs"]}
    return {c: int(t.get(c, t.get("default", 3))) for c in spec["configs"]}


def _adapter(spec: dict, mode: str | None):
    opts = dict(spec.get("adapter_options") or {})
    for key in ("recordings", "cases", "project", "questions", "cwd"):
        if key in opts and isinstance(opts[key], str):
            opts[key] = str(_rel(spec, opts[key]))
    if mode:
        opts["mode"] = mode
    return adapters.load(spec["adapter"], opts)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="agent-release-gate",
                                 description="Repeated evaluation runs and a statistical release gate for LLM agents")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run k trials per case and configuration (resumable)")
    r.add_argument("gate_file")
    r.add_argument("--config", action="append", help="only these configurations (default: all)")
    r.add_argument("--mode", choices=["record", "replay"], help="override adapter mode")
    r.add_argument("--parallel", type=int, default=4)
    r.add_argument("--budget-usd", type=float, default=None, help="stop scheduling trials once this much is spent")
    r.add_argument("--store", default=None, help="trial store directory (default from the gate file)")
    for name, h in (("check", "apply the gate policy to every candidate against the baseline"),
                    ("report", "write the Markdown report (and optionally JUnit XML and JSON)")):
        p = sub.add_parser(name, help=h)
        p.add_argument("gate_file")
        p.add_argument("--store", default=None)
        p.add_argument("--candidate", action="append", help="only these candidates")
        p.add_argument("--markdown", default=None, help="write the Markdown report here ('-' = stdout)")
        p.add_argument("--junit", default=None, help="write JUnit XML here (one test per check)")
        p.add_argument("--json", default=None, help="write the full result as JSON here")
    s = sub.add_parser("simulate", help="how often the gate decides correctly with k trials (resampling the store)")
    s.add_argument("gate_file")
    s.add_argument("--store", default=None)
    s.add_argument("--k", type=int, action="append", help="trials per case to simulate (default 1, 2, 3)")
    s.add_argument("--draws", type=int, default=500)
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--json", default=None)
    args = ap.parse_args(argv)
    spec = load_gate_file(args.gate_file)
    store = _store(spec, args.store)

    if args.cmd == "run":
        configs = {c: p for c, p in spec["configs"].items() if not args.config or c in args.config}
        trials = _trials(spec)
        res = runner.run(_adapter(spec, args.mode), store, configs, trials, args.parallel, args.budget_usd)
        print(json.dumps(res))
        return 0

    policy = gate.Policy.from_dict(spec.get("policy") or {})
    base = spec["baseline"]
    if args.cmd in ("check", "report"):
        cands = [c for c in spec["configs"] if c != base and (not args.candidate or c in args.candidate)]
        summaries = {c: stats.summarize(store.load(c), policy.k) for c in [base] + cands}
        decisions = {c: gate.decide(store.load(base), store.load(c), policy, base, c) for c in cands}
        md = report.markdown(spec, store, summaries, decisions, base)
        if args.markdown == "-" or (args.cmd == "report" and not args.markdown):
            print(md)
        elif args.markdown:
            Path(args.markdown).write_text(md)
        if args.junit:
            Path(args.junit).write_text(report.junit(decisions))
        if args.json:
            Path(args.json).write_text(json.dumps({"summaries": summaries,
                                                   "decisions": {c: d.to_dict() for c, d in decisions.items()}},
                                                  indent=1, sort_keys=True) + "\n")
        if args.cmd == "check":
            for c, d in decisions.items():
                print(f"{c}: {'PASS' if d.passed else 'FAIL'}" +
                      "".join(f"\n  - {x.name}: {x.message}" for x in d.checks if not x.passed))
            gated = spec.get("gated") or cands
            return 0 if all(decisions[c].passed for c in cands if c in gated) else 1
        return 0

    if args.cmd == "simulate":
        res = simulate.run(store, spec, policy, ks=args.k or [1, 2, 3], draws=args.draws, seed=args.seed)
        out = json.dumps(res, indent=1, sort_keys=True)
        if args.json:
            Path(args.json).write_text(out + "\n")
        print(simulate.table(res))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
