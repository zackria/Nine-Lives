"""AwsGateway: drives the deployed durable function through the Lambda API."""
from __future__ import annotations

import json
import os

import boto3

from ..domain.models import RunConfig
from ..handlers.container import Container, Settings
from .base import GatewayQueries


class AwsGateway(GatewayQueries):
    def __init__(self, function_name: str | None = None, qualifier: str | None = None, region: str | None = None):
        settings = Settings.from_env()
        self.region = region or settings.region
        self.function_name = function_name or os.environ.get("NINE_LIVES_FUNCTION", "nine-lives-dispatch")
        self.qualifier = qualifier or os.environ.get("NINE_LIVES_QUALIFIER", "live")
        self._lambda = boto3.client("lambda", region_name=self.region)
        self._container = Container(Settings(**{**settings.__dict__, "backend": "dynamodb", "region": self.region}))
        self._arns: dict[str, str] = {}

    @property
    def prices(self):
        return self._container.prices

    @property
    def model_id(self) -> str:
        return self._container.settings.model_id

    def start(self, config: RunConfig) -> None:
        resp = self._lambda.invoke(FunctionName=self.function_name, Qualifier=self.qualifier,
                                   InvocationType="Event", DurableExecutionName=config.run_id,
                                   Payload=json.dumps(config.to_event()).encode())
        if resp.get("DurableExecutionArn"):
            self._arns[config.run_id] = resp["DurableExecutionArn"]

    def _arn(self, run_id: str) -> str | None:
        if run_id not in self._arns:
            page = self._lambda.list_durable_executions_by_function(
                FunctionName=self.function_name, DurableExecutionName=run_id)  # API rejects name+qualifier
            found = page.get("DurableExecutions", [])
            if found:
                self._arns[run_id] = found[0]["DurableExecutionArn"]
        return self._arns.get(run_id)

    def status(self, run_id: str) -> str:
        arn = self._arn(run_id)
        if not arn:
            return "STARTING"
        return self._lambda.get_durable_execution(DurableExecutionArn=arn)["Status"]

    def execution(self, run_id: str) -> dict:
        arn = self._arn(run_id)
        return self._lambda.get_durable_execution(DurableExecutionArn=arn) if arn else {}

    def history(self, run_id: str) -> list[dict]:
        arn = self._arn(run_id)
        if not arn:
            return []
        events, kwargs = [], {"DurableExecutionArn": arn}
        while True:
            page = self._lambda.get_durable_execution_history(**kwargs)
            events += page.get("Events", [])
            if not page.get("NextMarker"):
                return events
            kwargs["Marker"] = page["NextMarker"]

    def billed_duration_ms(self, run_id: str) -> int | None:
        """Sum of invocation run times from Lambda's own history: time spent suspended is not included."""
        spans = [e["InvocationCompletedDetails"] for e in self.history(run_id) if e.get("InvocationCompletedDetails")]
        if not spans:
            return None
        return int(sum((s["EndTimestamp"] - s["StartTimestamp"]).total_seconds() * 1000 for s in spans))

    def approve(self, callback_id: str, approved: bool, approver: str = "coordinator") -> None:
        if self._answer_naive(callback_id, approved, approver):
            return
        payload = json.dumps({"approved": approved, "approver": approver}).encode()
        self._lambda.send_durable_execution_callback_success(CallbackId=callback_id, Result=payload)

    def ledger(self, run_id: str):
        return self._container.ledger.entries(run_id)

    def incidents(self, run_id: str):
        return self._container.incidents.all(run_id)

    def events(self, run_id: str):
        return self._container.run_log.events(run_id)
