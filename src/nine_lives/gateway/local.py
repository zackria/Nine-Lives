"""LocalGateway: runs the real durable handler in-process with the SDK's local durable runner.

Same checkpoint/replay/callback semantics as Lambda; in-memory tables; scripted model unless
NINE_LIVES_MODEL=bedrock. Used for tests, the 20-run harness, and offline rehearsal.
"""
from __future__ import annotations

import json
import os

from ..domain.models import RunConfig
from .base import GatewayQueries


class LocalGateway(GatewayQueries):
    def __init__(self, skip_time: bool = True):
        os.environ.setdefault("NINE_LIVES_BACKEND", "memory")
        os.environ.setdefault("NINE_LIVES_MODEL", "scripted")
        from aws_durable_execution_sdk_python_testing.runner import DurableFunctionTestRunner

        from ..handlers.lambda_handler import container, handler

        self._container = container
        self._runner = DurableFunctionTestRunner(handler=handler, skip_time=skip_time, poll_interval=0.2)
        self._arns: dict[str, str] = {}

    @property
    def prices(self):
        return self._container.prices

    @property
    def model_id(self) -> str:
        return self._container.model_id

    def start(self, config: RunConfig) -> None:
        self._arns[config.run_id] = self._runner.run_async(
            input=json.dumps(config.to_event()), execution_name=config.run_id, execution_timeout=7200)

    def status(self, run_id: str) -> str:
        execution = self._runner._executor.get_execution(self._arns[run_id])
        if not execution.is_complete:
            return "RUNNING"
        return execution.close_status.value if execution.close_status else "SUCCEEDED"

    def approve(self, callback_id: str, approved: bool, approver: str = "coordinator") -> None:
        if self._answer_naive(callback_id, approved, approver):
            return
        payload = json.dumps({"approved": approved, "approver": approver}).encode()
        self._runner.send_callback_success(callback_id, result=payload)

    def ledger(self, run_id: str):
        return self._container.ledger.entries(run_id)

    def incidents(self, run_id: str):
        return self._container.incidents.all(run_id)

    def events(self, run_id: str):
        return self._container.run_log.events(run_id)

    def close(self) -> None:
        self._runner.close()
