#!/usr/bin/env python3
"""Chaos harness (AC-7, NFR-1, NFR-2): N seeded runs x 9 injected failures, both modes.

Pass criteria: protected -> 0 duplicate dispatches, 0 missed incidents, 0 repaid model calls, 9 chaos
fired on every seed; naive -> at least one duplicate and at least one missed incident on every seed.

  python cli/chaos_harness.py --target local --runs 20
  python cli/chaos_harness.py --target aws --runs 20      # runs execute concurrently on Lambda
"""
from __future__ import annotations

import argparse
import json
import time

from _common import BOLD, GREEN, RED, RESET, ROOT, gateway

from nine_lives.domain.models import Mode, RunConfig


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", choices=["local", "aws"], default="local")
    ap.add_argument("--runs", type=int, default=20)
    ap.add_argument("--seed-start", type=int, default=0)
    ap.add_argument("--modes", default="protected,naive")
    ap.add_argument("--timeout", type=int, default=3600)
    args = ap.parse_args()

    gw = gateway(args.target)
    stamp = time.strftime("%H%M%S")
    modes = [Mode(m) for m in args.modes.split(",")]
    runs = [(mode, seed, f"chaos-{stamp}-{mode.value}-{seed}")
            for mode in modes for seed in range(args.seed_start, args.seed_start + args.runs)]

    for mode, seed, run_id in runs:          # start everything, then wait (parallel on Lambda)
        gw.start(RunConfig(run_id=run_id, mode=mode, seed=seed, chaos=True))
        if args.target == "local":
            gw.wait(run_id, timeout=args.timeout, auto_approve=True, poll=0.05)

    rows, ok = [], True
    for mode, seed, run_id in runs:
        status = gw.wait(run_id, timeout=args.timeout, auto_approve=True, poll=2.0)
        r = gw.report(run_id)
        missed = len(r.missed_incidents)
        passed = _passed(mode, status, r)
        ok &= passed
        rows.append({"mode": mode.value, "seed": seed, "status": status, "chaos": r.chaos_fired,
                     "incidents": r.incidents_found, "precision": r.merge_precision, "recall": r.merge_recall,
                     "accuracy": r.assignment_accuracy, "review": r.review_count,
                     "dispatch_rows": r.dispatch_rows, "duplicates": r.duplicate_dispatches, "missed": missed,
                     "model_calls": r.model_calls, "repaid": r.model_calls_repaid,
                     "tokens": r.tokens_in + r.tokens_out, "cost": r.est_cost_usd, "pass": passed})
        print(f"{GREEN if passed else RED}{mode.value:<10} seed={seed:<3} {status:<10} chaos={r.chaos_fired} "
              f"incidents={r.incidents_found} dispatched={r.dispatch_rows} dup={r.duplicate_dispatches} "
              f"missed={missed} model={r.model_calls} repaid={r.model_calls_repaid}{RESET}")

    _summary(rows)
    print(f"{GREEN if ok else RED}{'PASS' if ok else 'FAIL'}{RESET}")
    out = ROOT / "docs" / f"chaos-{args.target}-{stamp}.json"
    out.write_text(json.dumps(rows, indent=2))
    print(f"  saved {out.relative_to(ROOT)}")
    return 0 if ok else 1


def _passed(mode: Mode, status: str, r) -> bool:
    missed = len(r.missed_incidents)
    if mode is Mode.PROTECTED:
        return (status == "SUCCEEDED" and r.duplicate_dispatches == 0 and missed == 0
                and r.model_calls_repaid == 0 and r.chaos_fired == 9)
    return r.duplicate_dispatches >= 1 and missed >= 1


def _summary(rows: list[dict]) -> None:
    prot = [r for r in rows if r["mode"] == "protected"]
    naive = [r for r in rows if r["mode"] == "naive"]
    print(f"\n{BOLD}Summary{RESET}")
    if prot:
        print(f"  protected: {len(prot)} runs, {sum(r['chaos'] for r in prot)} injected failures, "
              f"{sum(r['duplicates'] for r in prot)} duplicate dispatches, {sum(r['missed'] for r in prot)} missed, "
              f"{sum(r['repaid'] for r in prot)} repaid model calls")
    if naive:
        print(f"  naive:     {len(naive)} runs, {sum(r['duplicates'] for r in naive)} duplicate dispatches, "
              f"{sum(r['missed'] for r in naive)} missed; {sum(r['pass'] for r in naive)}/{len(naive)} runs "
              f"showed both failures")


if __name__ == "__main__":
    raise SystemExit(main())
