"""Run k trials per case and configuration, resumable, in parallel, under a cost budget.

Trials are scheduled repetition by repetition (all cases of trial 0 for every configuration, then
trial 1, ...), so a run stopped by the budget or by Ctrl-C leaves every configuration with the same
number of complete repetitions as far as possible. Trials already in the store are skipped.
"""

from __future__ import annotations

import math
import sys
import threading
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from .store import Store, Trial


class BudgetExceeded(Exception):
    pass


def plan(adapter, store: Store, configs: dict[str, dict], trials: dict[str, int]) -> list[tuple[str, str, int]]:
    cases = adapter.cases()
    todo = []
    done = {c: {(t.case, t.trial) for t in store.load(c)} for c in configs}
    kmax = max(trials[c] for c in configs)
    for k in range(kmax):
        for c in configs:
            if k >= trials[c]:
                continue
            todo += [(c, case, k) for case in cases if (case, k) not in done[c]]
    return todo


def run(adapter, store: Store, configs: dict[str, dict], trials: dict[str, int], parallel: int = 4,
        budget_usd: float | None = None, log=sys.stderr) -> dict:
    for name, params in configs.items():
        store.bind(name, params)
    todo = plan(adapter, store, configs, trials)
    spent, n_done, stopped = 0.0, 0, None
    lock = threading.Lock()

    def one(item):
        c, case, k = item
        t = adapter.run(case, c, configs[c], k)
        store.append(c, t)
        return t

    print(f"{len(todo)} trials to run", file=log)
    it = iter(todo)
    with ThreadPoolExecutor(max_workers=parallel) as ex:
        running = set()
        try:
            while True:
                while len(running) < parallel and stopped is None:
                    item = next(it, None)
                    if item is None:
                        break
                    running.add(ex.submit(one, item))
                if not running:
                    break
                fin, running = wait(running, return_when=FIRST_COMPLETED)
                for f in fin:
                    t: Trial = f.result()
                    with lock:
                        spent = math.fsum([spent, t.cost_usd])
                        n_done += 1
                    if n_done % 25 == 0 or n_done == len(todo):
                        print(f"  {n_done}/{len(todo)} trials, {spent:.2f} USD", file=log)
                    if budget_usd is not None and spent >= budget_usd and stopped is None:
                        stopped = f"budget of {budget_usd} USD reached after {n_done} trials"
                        print(stopped + "; finishing running trials", file=log)
        except KeyboardInterrupt:
            stopped = "interrupted"
            for f in running:
                f.cancel()
            raise
    for c in configs:
        store.compact(c)
    return {"trials_run": n_done, "cost_usd": round(spent, 4), "stopped": stopped}
