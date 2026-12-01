"""ApprovalGate over durable callbacks (FR-7): the run suspends, with no compute billed, while people decide.

Every proposal gets its own callback up front, so coordinators can approve in any order; the run
resumes as each answer arrives.
"""
from __future__ import annotations

import json
from typing import Callable

from aws_durable_execution_sdk_python import CallbackError, CallbackTimeoutError, DurableContext
from aws_durable_execution_sdk_python.config import CallbackConfig, Duration

from ..domain.ports import StepRunner


class DurableApprovalGate:
    def __init__(self, ctx: DurableContext, steps: StepRunner, timeout_seconds: int):
        self._ctx, self._steps = ctx, steps
        self._config = CallbackConfig(timeout=Duration.from_seconds(timeout_seconds))

    def request(self, incident_id: str, on_requested: Callable[[str], None]):
        callback = self._ctx.create_callback(name=f"approval-{incident_id}", config=self._config)
        self._steps.run(f"approval-request-{incident_id}", lambda attempt: on_requested(callback.callback_id))
        return callback

    def await_decision(self, handle) -> dict:
        try:
            result = handle.result()
        except CallbackTimeoutError:
            return {"approved": False, "approver": "system", "reason": "approval timed out; escalated",
                    "timed_out": True}
        except CallbackError as exc:
            return {"approved": False, "approver": "system", "reason": f"approval failed: {exc}",
                    "timed_out": False}
        return _normalise(result)


def _normalise(result) -> dict:
    if isinstance(result, (bytes, str)):
        try:
            result = json.loads(result)
        except ValueError:
            result = {"approved": str(result).strip().lower() in {"approve", "approved", "true", "yes"}}
    if not isinstance(result, dict):
        result = {"approved": bool(result)}
    return {"approved": bool(result.get("approved")), "approver": str(result.get("approver", "coordinator")),
            "reason": str(result.get("reason", "")), "timed_out": False}
