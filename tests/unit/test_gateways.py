"""Operator gateways: shared queries and wait loop, naive answers, and AwsGateway against a stubbed client."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from botocore.stub import ANY, Stubber

from nine_lives.application.pricing import PriceTable
from nine_lives.domain.models import DispatchEntry, LogEvent, Message, Mode, Outcome, RunConfig
from nine_lives.gateway.base import GatewayQueries
from nine_lives.infrastructure.in_memory import InMemoryDispatchLedger, InMemoryIncidentStore, InMemoryRunLog

ARN = "arn:aws:lambda:us-east-1:000000000000:function:fn:1/durable-execution/run-1/abc"
NOW = datetime(2026, 11, 30, tzinfo=timezone.utc)


def container(log=None):
    return SimpleNamespace(run_log=log or InMemoryRunLog(), ledger=InMemoryDispatchLedger(),
                           incidents=InMemoryIncidentStore(), prices=PriceTable({}), labels={"M01": "I01"},
                           messages=SimpleNamespace(all=lambda: [Message("M01", "t", "s", "p")]),
                           settings=SimpleNamespace(model_id="m"))


# ------------------------------------------------------------------ GatewayQueries
class StuckGateway(GatewayQueries):
    """A run that never finishes, with two pending approvals and a review item."""
    prices, model_id = PriceTable({}), "m"

    def __init__(self):
        self._container = container()
        self.log, self.approved = self._container.run_log, []
        for iid, prio in (("INC-M05", 40), ("INC-M01", 70)):
            self.log.append(LogEvent("r", f"approval-request:{iid}", Outcome.PENDING_APPROVAL, subject=iid,
                                     detail="summary", extra={"callback_id": f"cb-{iid}", "unit_id": "BOAT-1",
                                                              "priority": prio}))
            self.log.append(LogEvent("r", f"proposal:{iid}", Outcome.OK, subject=iid, extra={"priority": prio}))
        self.log.append(LogEvent("r", "decision:M23", Outcome.REVIEW, subject="M23", detail="unknown place"))
        self.log.append(LogEvent("r", "decision:M01", Outcome.APPLIED, subject="M01"))

    def status(self, run_id):
        return "RUNNING"

    def events(self, run_id):
        return self.log.events(run_id)

    def ledger(self, run_id):
        return []

    def incidents(self, run_id):
        return []

    def approve(self, callback_id, approved, approver="coordinator"):
        self.approved.append(callback_id)


def test_pending_approvals_are_ranked_and_queues_are_derived():
    gw = StuckGateway()
    assert [p.incident_id for p in gw.pending_approvals("r")] == ["INC-M01", "INC-M05"]
    assert [p["priority"] for p in gw.proposals("r")] == [70, 40]
    assert [e.subject for e in gw.review_queue("r")] == ["M23"]
    assert gw.billed_duration_ms("r") is None
    assert gw.report("r").messages_in == 1
    assert gw.container is gw._container


def test_wait_reports_pending_without_answering_and_times_out():
    gw, seen = StuckGateway(), []
    assert gw.wait("r", timeout=0.05, auto_approve=None, poll=0.01, on_pending=seen.append) == "RUNNING"
    assert [p.callback_id for p in seen[0]] == ["cb-INC-M01", "cb-INC-M05"]
    assert gw.approved == []


def test_wait_auto_approves_each_callback_once_and_approve_all():
    gw = StuckGateway()
    gw.wait("r", timeout=0.05, auto_approve=True, poll=0.01)
    assert gw.approved == ["cb-INC-M01", "cb-INC-M05"]
    assert gw.approve_all("r") == 2


def test_naive_answers_are_written_to_the_run_log():
    gw = StuckGateway()
    assert gw._answer_naive("naive:r:INC-M01", True, "zoe") is True
    assert gw._answer_naive("durable-id", True, "zoe") is False
    [answer] = [e for e in gw.log.events("r") if e.step == "approval-answer:INC-M01"]
    assert answer.extra == {"approved": True, "approver": "zoe"}


# ------------------------------------------------------------------ AwsGateway
@pytest.fixture
def aws(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    from nine_lives.gateway.aws import AwsGateway
    gw = AwsGateway(function_name="fn", qualifier="live", region="us-east-1")
    gw._container = container()
    stub = Stubber(gw._lambda)
    stub.activate()
    yield gw, stub
    stub.assert_no_pending_responses()
    stub.deactivate()


def execution(status):
    return {"DurableExecutionArn": ARN, "DurableExecutionName": "run-1", "FunctionArn": "arn:fn",
            "StartTimestamp": NOW, "Status": status}


def test_aws_start_invokes_durable_execution_and_remembers_arn(aws):
    gw, stub = aws
    stub.add_response("invoke", {"StatusCode": 202, "DurableExecutionArn": ARN}, {
        "FunctionName": "fn", "Qualifier": "live", "InvocationType": "Event",
        "DurableExecutionName": "run-1", "Payload": ANY})
    stub.add_response("get_durable_execution", execution("SUCCEEDED"), {"DurableExecutionArn": ARN})
    gw.start(RunConfig(run_id="run-1", mode=Mode.PROTECTED))
    assert gw.status("run-1") == "SUCCEEDED"


def test_aws_looks_up_arn_by_name_when_not_cached(aws):
    gw, stub = aws
    stub.add_response("invoke", {"StatusCode": 202}, None)
    stub.add_response("list_durable_executions_by_function", {"DurableExecutions": [execution("RUNNING")]},
                      {"FunctionName": "fn", "DurableExecutionName": "run-1"})
    stub.add_response("get_durable_execution", execution("RUNNING"), {"DurableExecutionArn": ARN})
    gw.start(RunConfig(run_id="run-1"))
    assert gw.execution("run-1")["Status"] == "RUNNING"


def test_aws_unknown_run(aws):
    gw, stub = aws
    for _ in range(4):
        stub.add_response("list_durable_executions_by_function", {"DurableExecutions": []}, None)
    assert gw.status("ghost") == "STARTING"
    assert gw.execution("ghost") == {}
    assert gw.history("ghost") == []
    assert gw.billed_duration_ms("ghost") is None


def test_aws_billed_duration_sums_invocations_across_pages(aws):
    gw, stub = aws
    gw._arns["run-1"] = ARN
    span = lambda s, e: {"EventType": "InvocationCompleted", "EventId": 1, "EventTimestamp": NOW,
                         "InvocationCompletedDetails": {"StartTimestamp": NOW + timedelta(seconds=s),
                                                        "EndTimestamp": NOW + timedelta(seconds=e),
                                                        "RequestId": "x"}}
    stub.add_response("get_durable_execution_history", {"Events": [span(0, 1.5)], "NextMarker": "m"},
                      {"DurableExecutionArn": ARN})
    stub.add_response("get_durable_execution_history",
                      {"Events": [span(60, 60.5), {"EventType": "CallbackStarted", "EventId": 2,
                                                   "EventTimestamp": NOW}]},
                      {"DurableExecutionArn": ARN, "Marker": "m"})
    assert gw.billed_duration_ms("run-1") == 2000


def test_aws_approve_sends_callback_or_naive_answer(aws):
    gw, stub = aws
    stub.add_response("send_durable_execution_callback_success", {},
                      {"CallbackId": "cb", "Result": b'{"approved": false, "approver": "ui"}'})
    gw.approve("cb", False, approver="ui")
    gw.approve("naive:run-1:INC-M01", True, approver="ui")       # no Lambda call: written to the run-log
    assert gw.events("run-1")[0].step == "approval-answer:INC-M01"


def test_aws_reads_tables_prices_and_model(aws):
    gw, _ = aws
    gw._container.ledger.apply(DispatchEntry("k", "run-1", "INC-M01", "BOAT-1", "zoe", 1, "t"))
    assert [e.incident_id for e in gw.ledger("run-1")] == ["INC-M01"]
    assert gw.incidents("run-1") == []
    assert gw.model_id == "m"
    assert gw.prices.estimate("m", 1, 1) is None
