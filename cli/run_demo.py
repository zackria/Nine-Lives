#!/usr/bin/env python3
"""One-command demo (NFR-9): naive vs protected on the same chaos seed, human approval, run reports.

  python cli/run_demo.py --target aws                  # real Lambda durable function + Bedrock + DynamoDB
  python cli/run_demo.py --target local                # offline rehearsal (local durable runner, scripted model)
  python cli/run_demo.py --target aws --approve ui     # approve from Streamlit or infra/approve.sh instead
"""
from __future__ import annotations

import argparse
import json
import time
from collections import Counter

from _common import BOLD, DIM, GREEN, RED, RESET, ROOT, YELLOW, gateway, render_ledger

from nine_lives.application.report import render
from nine_lives.domain.models import Mode, RunConfig


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", choices=["local", "aws"], default="local")
    ap.add_argument("--seed", type=int, default=9)
    ap.add_argument("--approve", choices=["prompt", "auto", "ui"], default="prompt",
                    help="how the coordinator approves dispatch proposals (FR-14 command-line path: prompt)")
    ap.add_argument("--timeout", type=int, default=1800)
    args = ap.parse_args()

    gw = gateway(args.target)
    messages = gw.container.messages.all()
    langs = Counter(m.text.isascii() for m in messages)
    print(f"{BOLD}Calder Bay flood: {len(messages)} incoming messages{RESET} "
          f"{DIM}(synthetic; English, Spanish, Vietnamese; {langs[False]} with non-ASCII text){RESET}")
    stamp = time.strftime("%H%M%S")
    results = {}

    for step, mode in enumerate((Mode.NAIVE, Mode.PROTECTED), start=1):
        run_id = f"demo-{stamp}-{mode.value}"
        print(f"\n{BOLD}[{step}] {mode.value.upper()} run {run_id}  seed={args.seed}  chaos=9 failures{RESET}")
        gw.start(RunConfig(run_id=run_id, mode=mode, seed=args.seed, chaos=True))
        status = _drive(gw, run_id, args)
        report = gw.report(run_id)
        print(render_ledger(f"Dispatch ledger ({mode.value})", gw, run_id))
        bad = report.duplicate_dispatches or report.missed_incidents
        print(f"{RED if bad else GREEN}{render(report, gw.prices.source)}{RESET}")
        print(f"{DIM}  execution status: {status}{RESET}")
        results[mode.value] = report.to_dict()

    naive, prot = results["naive"], results["protected"]
    ok = (naive["duplicate_dispatches"] >= 1 and len(naive["missed_incidents"]) >= 1
          and prot["duplicate_dispatches"] == 0 and not prot["missed_incidents"])
    print(f"\n{BOLD}Verdict:{RESET} naive sent {naive['duplicate_dispatches']} duplicate unit(s) and missed "
          f"{len(naive['missed_incidents'])} household(s); Nine Lives survived {prot['chaos_fired']} injected "
          f"failures with {prot['duplicate_dispatches']} duplicates and {len(prot['missed_incidents'])} missed.")
    print(f"{GREEN if ok else RED}{'PASS' if ok else 'FAIL'}{RESET}  "
          "AI proposes, the database enforces, a human approves.")
    out = ROOT / "docs" / f"run-{stamp}.json"
    out.write_text(json.dumps(results, indent=2))
    print(f"{DIM}  saved {out.relative_to(ROOT)}{RESET}")
    return 0 if ok else 1


def _drive(gw, run_id: str, args) -> str:
    shown: set[str] = set()

    def on_pending(pending):
        fresh = [p for p in pending if p.callback_id not in shown]
        if not fresh:
            return
        shown.update(p.callback_id for p in fresh)
        print(f"{YELLOW}  WAITING FOR COORDINATOR: {len(fresh)} dispatch proposal(s), highest priority first{RESET}")
        for p in fresh:
            print(f"{YELLOW}    {p.incident_id:<9} priority {p.priority:>3}  {p.unit_id:<8} {p.summary}{RESET}")
        if args.approve == "ui":
            print(f"{DIM}  approve in Streamlit, or: infra/approve.sh <callback_id> approve{RESET}")
        elif args.approve == "prompt":
            answer = input(f"  Approve all {len(fresh)}? [Y/n] ").strip().lower()
            for p in fresh:
                gw.approve(p.callback_id, answer in {"", "y", "yes"}, approver="coordinator")

    auto = True if args.approve == "auto" else None
    return gw.wait(run_id, timeout=args.timeout, auto_approve=auto, poll=1.0, on_pending=on_pending)


if __name__ == "__main__":
    raise SystemExit(main())
