"""DynamoDB adapters against a stubbed client (no AWS calls): conditional writes are the guarantee."""
import json

import boto3
import pytest
from botocore.stub import ANY, Stubber

from nine_lives.domain.errors import DuplicateEffect
from nine_lives.domain.models import DispatchEntry, Incident, LogEvent, Outcome
from nine_lives.infrastructure.dynamodb_incidents import DynamoDbIncidentStore
from nine_lives.infrastructure.dynamodb_ledger import DynamoDbDispatchLedger
from nine_lives.infrastructure.dynamodb_run_log import MARKER_PREFIX, DynamoDbRunLog


@pytest.fixture
def table_factory():
    session = boto3.Session(aws_access_key_id="test", aws_secret_access_key="test", region_name="us-east-1")
    resource = session.resource("dynamodb")
    stubbers = []

    def make(name):
        table = resource.Table(name)
        stubber = Stubber(table.meta.client)
        stubber.activate()
        stubbers.append(stubber)
        return table, stubber

    yield make
    for s in stubbers:
        s.assert_no_pending_responses()
        s.deactivate()


ENTRY = DispatchEntry("r#INC-M01#dispatch", "r", "INC-M01", "BOAT-1", "zoe", 1, "2026-11-30T06:40:00+00:00")
INCIDENT = Incident("INC-M01", "r", "P01", "1420 Bayou Lane", 29.7601, -95.3701, ("M01",), 5, ("trapped",),
                    ("boat",), "critical", 0.9)


# ------------------------------------------------------------------ dispatch-ledger
def test_ledger_apply_uses_conditional_put(table_factory):
    table, stub = table_factory("ledger")
    stub.add_response("put_item", {}, {"TableName": "ledger", "Item": ANY,
                                       "ConditionExpression": "attribute_not_exists(dispatch_key)"})
    DynamoDbDispatchLedger(table).apply(ENTRY)


def test_ledger_repeat_raises_duplicate_effect(table_factory):
    table, stub = table_factory("ledger")
    stub.add_client_error("put_item", service_error_code="ConditionalCheckFailedException")
    ledger = DynamoDbDispatchLedger(table)
    with pytest.raises(DuplicateEffect) as exc:
        ledger.apply(ENTRY)
    assert exc.value.key == ENTRY.dispatch_key


def test_ledger_entries_paginates_and_sorts(table_factory):
    table, stub = table_factory("ledger")
    row = {"dispatch_key": {"S": "k2"}, "run_id": {"S": "r"}, "incident_id": {"S": "INC-2"},
           "unit_id": {"S": "BOAT-2"}, "approved_by": {"S": "zoe"}, "attempt": {"N": "2"},
           "dispatched_at": {"S": "b"}}
    first = {**row, "dispatch_key": {"S": "k1"}, "incident_id": {"S": "INC-1"}, "dispatched_at": {"S": "a"}}
    stub.add_response("scan", {"Items": [row], "LastEvaluatedKey": {"dispatch_key": {"S": "k2"}}})
    stub.add_response("scan", {"Items": [first]})
    entries = DynamoDbDispatchLedger(table).entries("r")
    assert [e.incident_id for e in entries] == ["INC-1", "INC-2"]
    assert entries[1].attempt == 2


# ------------------------------------------------------------------ incidents
def test_incident_create_is_conditional(table_factory):
    table, stub = table_factory("incidents")
    stub.add_response("put_item", {}, {"TableName": "incidents", "Item": ANY,
                                       "ConditionExpression": "attribute_not_exists(incident_key)"})
    stub.add_client_error("put_item", service_error_code="ConditionalCheckFailedException")
    store = DynamoDbIncidentStore(table)
    assert store.create(INCIDENT) is True
    assert store.create(INCIDENT) is False


def test_incident_link_sets_per_message_facts(table_factory):
    table, stub = table_factory("incidents")
    stub.add_response("update_item", {}, {
        "TableName": "incidents", "Key": {"incident_key": "r#INC-M01"}, "UpdateExpression": "SET facts.#m = :f",
        "ExpressionAttributeNames": {"#m": "M02"},
        "ExpressionAttributeValues": {":f": {"people": 6, "hazards": ["children"], "needs": ["boat"],
                                             "urgency": "high"}},
        "ConditionExpression": "attribute_exists(incident_key)"})
    DynamoDbIncidentStore(table).link("r", "INC-M01", "M02", 6, ("children",), ("boat",), "high")


def test_incidents_all_folds_facts(table_factory):
    table, stub = table_factory("incidents")
    fact = lambda p, h, u: {"M": {"people": {"N": str(p)}, "hazards": {"L": [{"S": x} for x in h]},
                                  "needs": {"L": [{"S": "boat"}]}, "urgency": {"S": u}}}
    stub.add_response("scan", {"Items": [{
        "incident_key": {"S": "r#INC-M01"}, "incident_id": {"S": "INC-M01"}, "run_id": {"S": "r"},
        "place_id": {"S": "P01"}, "location_text": {"S": "1420 Bayou Lane"}, "lat": {"N": "29.7601"},
        "lon": {"N": "-95.3701"}, "merge_confidence": {"N": "0.9"},
        "facts": {"M": {"M01": fact(5, ["trapped"], "critical"), "M02": fact(6, ["children"], "high")}}}]})
    [inc] = DynamoDbIncidentStore(table).all("r")
    assert inc.message_ids == ("M01", "M02")
    assert (inc.people_count, inc.hazards, inc.urgency) == (6, ("children", "trapped"), "critical")


# ------------------------------------------------------------------ run-log
def test_run_log_append_and_paginated_read(table_factory):
    table, stub = table_factory("log")
    stub.add_response("put_item", {}, {"TableName": "log", "Item": ANY})
    item = {"run_id": {"S": "r"}, "step": {"S": "model-M01-1"}, "outcome": {"S": "ok"}}
    stub.add_response("query", {"Items": [{**item, "seq": {"S": "0001"}, "tokens_in": {"N": "10"},
                                           "extra": {"S": json.dumps({"model_id": "m"})}}],
                                "LastEvaluatedKey": {"run_id": {"S": "r"}, "seq": {"S": "0001"}}})
    stub.add_response("query", {"Items": [{**item, "seq": {"S": "0002"}, "outcome": {"S": "chaos"}}]})
    log = DynamoDbRunLog(table)
    log.append(LogEvent("r", "model-M01-1", Outcome.OK, tokens_in=10, extra={"model_id": "m"}))
    events = log.events("r")
    assert [e.outcome for e in events] == [Outcome.OK, Outcome.CHAOS]
    assert events[0].extra == {"model_id": "m"}
    assert events[1].subject == ""


def test_run_log_claim_once(table_factory):
    table, stub = table_factory("log")
    stub.add_response("put_item", {}, {"TableName": "log", "Item": {"run_id": "r", "seq": MARKER_PREFIX + "chaos#x"},
                                       "ConditionExpression": "attribute_not_exists(seq)"})
    stub.add_client_error("put_item", service_error_code="ConditionalCheckFailedException")
    log = DynamoDbRunLog(table)
    assert log.claim_once("r", "chaos#x") is True
    assert log.claim_once("r", "chaos#x") is False
