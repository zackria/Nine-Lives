#!/usr/bin/env python3
"""AC-5 evidence from Lambda's own execution history: while coordinators decided, no invocation ran.

  python cli/evidence.py <run_id>
"""
from __future__ import annotations

import sys
from collections import Counter

from _common import BOLD, GREEN, RESET, gateway

DONE = ("CallbackSucceeded", "CallbackFailed", "CallbackTimedOut")


def main(run_id: str) -> int:
    gw = gateway("aws")
    events = gw.history(run_id)
    if not events:
        print(f"no durable execution history for {run_id}")
        return 1
    counts = Counter(e["EventType"] for e in events)
    spans = [(d["StartTimestamp"], d["EndTimestamp"])
             for d in (e.get("InvocationCompletedDetails") for e in events) if d]
    print(f"{BOLD}Execution history for {run_id}{RESET}")
    print(f"  invocations: {counts['InvocationCompleted']}   steps succeeded: {counts['StepSucceeded']}   "
          f"step attempts failed (chaos/retries): {counts['StepFailed']}   "
          f"approval callbacks: {counts['CallbackStarted']}")
    started = [e["EventTimestamp"] for e in events if e["EventType"] == "CallbackStarted"]
    answered = [e["EventTimestamp"] for e in events if e["EventType"] in DONE]
    if not started or not answered:
        print("  approvals still pending: the run is suspended now")
        return 0
    window_start, window_end = min(started), max(answered)
    window = (window_end - window_start).total_seconds()
    running = sum(max(0.0, (min(end, window_end) - max(start, window_start)).total_seconds())
                  for start, end in spans)
    billed = sum((end - start).total_seconds() for start, end in spans)
    print(f"  approval window       {window_start:%H:%M:%S} -> {window_end:%H:%M:%S}  ({window:.1f} s)")
    print(f"  invocations running   {running:.1f} s of that window")
    print(f"{GREEN}  suspended {window - running:.1f} s while coordinators decided: no compute billed for it{RESET}")
    print(f"  billed duration, whole run: {billed:.1f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
