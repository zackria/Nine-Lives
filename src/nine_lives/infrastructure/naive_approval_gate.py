"""NaiveApprovalGate (FR-10 baseline): blocks and polls for the coordinator's answer.

This is how a service without durable callbacks waits: the invocation stays alive, so compute is
billed for the whole wait, and nothing survives a crash. The coordinator's answer is written to
the run-log as an "approval-answer" event.
"""
from __future__ import annotations

import time
from typing import Callable

from ..domain.ports import RunLog

NAIVE_PREFIX = "naive:"


def naive_callback_id(run_id: str, incident_id: str) -> str:
    return f"{NAIVE_PREFIX}{run_id}:{incident_id}"


def parse_naive_callback_id(callback_id: str) -> tuple[str, str] | None:
    if not callback_id.startswith(NAIVE_PREFIX):
        return None
    run_id, _, incident_id = callback_id[len(NAIVE_PREFIX):].rpartition(":")
    return run_id, incident_id


class NaiveApprovalGate:
    def __init__(self, log: RunLog, run_id: str, timeout_seconds: int, poll_seconds: float = 0.5,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic):
        self._log, self._run_id = log, run_id
        self._timeout, self._poll, self._sleep, self._clock = timeout_seconds, poll_seconds, sleep, clock

    def request(self, incident_id: str, on_requested: Callable[[str], None]) -> str:
        on_requested(naive_callback_id(self._run_id, incident_id))
        return incident_id

    def await_decision(self, handle: str) -> dict:
        deadline = self._clock() + self._timeout
        while True:
            answer = next((e for e in reversed(self._log.events(self._run_id))
                           if e.step == f"approval-answer:{handle}"), None)
            if answer is not None:
                return {"approved": bool(answer.extra.get("approved")),
                        "approver": str(answer.extra.get("approver", "coordinator")), "reason": "",
                        "timed_out": False}
            if self._clock() >= deadline:
                return {"approved": False, "approver": "system", "reason": "approval timed out; escalated",
                        "timed_out": True}
            self._sleep(self._poll)
