"""Durable and naive adapters, the Strands model wrapper and the scripted triage model, with fakes."""
import asyncio
import json
from pathlib import Path

import pytest
from aws_durable_execution_sdk_python import CallbackError, CallbackTimeoutError

from nine_lives.agent import durable_model
from nine_lives.agent.durable_model import CallCounter, DurableModel, _coalesce
from nine_lives.agent.scripted_model import ScriptedTriageModel
from nine_lives.agent.triage_agent import build_bedrock_model, prompt_for
from nine_lives.domain.models import LogEvent, Message, Outcome
from nine_lives.infrastructure.chaos.seeded_chaos_policy import NoChaos
from nine_lives.infrastructure.durable_approval_gate import DurableApprovalGate, _normalise
from nine_lives.infrastructure.durable_step_runner import MAX_ATTEMPTS, DurableStepRunner, retry_strategy
from nine_lives.infrastructure.in_memory import InMemoryRunLog
from nine_lives.infrastructure.naive_approval_gate import (NaiveApprovalGate, naive_callback_id,
                                                           parse_naive_callback_id)
from nine_lives.infrastructure.naive_step_runner import NaiveStepRunner

DATA = Path(__file__).resolve().parents[2] / "data"


class InlineSteps:
    def run(self, name, fn):
        return fn(1)


# ------------------------------------------------------------------ durable step runner
def test_retry_until_max_attempts_then_stop():
    assert retry_strategy(RuntimeError(), 1).should_retry is True
    assert retry_strategy(RuntimeError(), MAX_ATTEMPTS).should_retry is False


def test_durable_step_runner_passes_attempt_number():
    class Ctx:
        def step(self, func, name, config):
            return func(type("StepCtx", (), {"attempt": 3})())
    assert DurableStepRunner(Ctx()).run("s", lambda attempt: attempt * 2) == 6


# ------------------------------------------------------------------ naive step runner
def test_naive_runner_does_not_retry_ordinary_steps():
    calls = []

    def boom(attempt):
        calls.append(attempt)
        raise RuntimeError("x")
    with pytest.raises(RuntimeError):
        NaiveStepRunner().run("geocode-M01-1", boom)
    assert calls == [1]


def test_naive_runner_retries_dispatch_once():
    calls = []

    def flaky(attempt):
        calls.append(attempt)
        if attempt == 1:
            raise RuntimeError("timeout after send")
        return "sent"
    assert NaiveStepRunner().run("dispatch-INC-M01", flaky) == "sent"
    assert calls == [1, 2]


def test_naive_runner_gives_up_after_its_retry():
    def down(attempt):
        raise RuntimeError("down")
    with pytest.raises(RuntimeError):
        NaiveStepRunner().run("dispatch-INC-M02", down)


# ------------------------------------------------------------------ durable approval gate
class FakeCallback:
    def __init__(self, outcome):
        self.callback_id, self.outcome = "cb-1", outcome

    def result(self):
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


class FakeCtx:
    def __init__(self, outcome):
        self.outcome = outcome

    def create_callback(self, name, config):
        return FakeCallback(self.outcome)


def test_durable_gate_requests_then_decides():
    seen = []
    gate = DurableApprovalGate(FakeCtx('{"approved": true, "approver": "zoe"}'), InlineSteps(), 60)
    handle = gate.request("INC-M01", seen.append)
    assert seen == ["cb-1"]
    assert gate.await_decision(handle) == {"approved": True, "approver": "zoe", "reason": "", "timed_out": False}


def test_durable_gate_timeout_escalates_and_failure_denies():
    gate = DurableApprovalGate(FakeCtx(None), InlineSteps(), 60)
    timed_out = gate.await_decision(FakeCallback(CallbackTimeoutError("late")))
    assert timed_out["timed_out"] is True
    assert timed_out["approved"] is False
    failed = gate.await_decision(FakeCallback(CallbackError("boom")))
    assert failed["timed_out"] is False
    assert "approval failed" in failed["reason"]


@pytest.mark.parametrize("payload, approved", [
    (b'{"approved": true}', True), ('{"approved": false}', False), ("approve", True), ("nope", False),
    (True, True), ({"approved": 1}, True),
])
def test_normalise_accepts_common_payloads(payload, approved):
    assert _normalise(payload)["approved"] is approved


# ------------------------------------------------------------------ naive approval gate
def test_naive_callback_ids_round_trip():
    cid = naive_callback_id("run-1", "INC-M01")
    assert parse_naive_callback_id(cid) == ("run-1", "INC-M01")
    assert parse_naive_callback_id("durable-callback-id") is None


def test_naive_gate_polls_until_answered():
    log, sleeps = InMemoryRunLog(), []

    def answer_on_first_poll(seconds):
        sleeps.append(seconds)
        log.append(LogEvent("r", "approval-answer:INC-M01", Outcome.OK, extra={"approved": True, "approver": "zoe"}))
    gate = NaiveApprovalGate(log, "r", 60, poll_seconds=0.01, sleep=answer_on_first_poll)
    seen = []
    handle = gate.request("INC-M01", seen.append)
    assert seen == ["naive:r:INC-M01"]
    decision = gate.await_decision(handle)
    assert decision["approved"] is True
    assert decision["approver"] == "zoe"
    assert sleeps == [0.01]


def test_naive_gate_times_out():
    ticks = iter([0, 5, 11])
    gate = NaiveApprovalGate(InMemoryRunLog(), "r", 10, sleep=lambda s: None, clock=lambda: next(ticks))
    assert gate.await_decision("INC-M01")["timed_out"] is True


# ------------------------------------------------------------------ DurableModel
class RecordingModel(ScriptedTriageModel):
    def __init__(self):
        super().__init__(DATA / "scripted_extractions.json")
        self.structured_calls = []

    def structured_output(self, output_model, prompt, system_prompt=None, **kwargs):
        self.structured_calls.append((output_model, system_prompt))
        return "sentinel"


def test_durable_model_delegates_configuration_and_counts_across_messages():
    inner, counter = RecordingModel(), CallCounter()
    model = DurableModel(inner, InlineSteps(), InMemoryRunLog(), NoChaos(), "r", "M01", counter)
    model.update_config(max_tokens=5)
    assert model.get_config()["max_tokens"] == 5
    assert model.structured_output(dict, [], system_prompt="s") == "sentinel"
    assert inner.structured_calls == [(dict, "s")]
    assert counter.next() == 1
    assert DurableModel(inner, InlineSteps(), InMemoryRunLog(), NoChaos(), "r")._prefix == ""


def test_coalesce_merges_consecutive_text_and_tool_input():
    merged = _coalesce([
        {"contentBlockDelta": {"delta": {"text": "Hel"}}}, {"contentBlockDelta": {"delta": {"text": "lo"}}},
        {"contentBlockStop": {}},
        {"contentBlockDelta": {"delta": {"toolUse": {"input": '{"a"'}}}},
        {"contentBlockDelta": {"delta": {"toolUse": {"input": ': 1}'}}}},
        {"contentBlockDelta": {"delta": {"toolUse": {}}}},
    ])
    assert merged[0]["contentBlockDelta"]["delta"]["text"] == "Hello"
    assert merged[2]["contentBlockDelta"]["delta"]["toolUse"]["input"] == '{"a": 1}'
    assert len(merged) == 3


def test_model_id_reads_object_configs():
    class ObjConfig(ScriptedTriageModel):
        def get_config(self):
            return type("Cfg", (), {"model_id": "obj-model"})()
    assert durable_model._model_id(ObjConfig(DATA / "scripted_extractions.json")) == "obj-model"


# ------------------------------------------------------------------ scripted model
def run_stream(model, messages):
    async def collect():
        return [e async for e in model.stream(messages)]
    return asyncio.run(collect())


def tool_call(events):
    start = next(e for e in events if "contentBlockStart" in e)["contentBlockStart"]["start"]["toolUse"]
    args = json.loads(next(e for e in events if "contentBlockDelta" in e)["contentBlockDelta"]["delta"]["toolUse"]["input"])
    return start["name"], args


def convo(message_id, *results):
    msgs = [{"role": "user", "content": [{"text": prompt_for(Message(message_id, "t", "social", "now"))}]}]
    for i, (name, result) in enumerate(results):
        msgs.append({"role": "assistant", "content": [{"toolUse": {"toolUseId": f"t{i}", "name": name, "input": {}}}]})
        msgs.append({"role": "user", "content": [{"toolResult": {"toolUseId": f"t{i}", "status": "success",
                                                                 "content": [{"text": json.dumps(result)}]}}]})
    return msgs


GEO = ("geocode", {"found": True, "place_id": "P01", "lat": 1.0, "lon": 2.0})


def test_scripted_model_spam_and_unlocatable():
    m = ScriptedTriageModel(DATA / "scripted_extractions.json")
    assert tool_call(run_stream(m, convo("M26")))[1]["action"] == "spam"
    assert tool_call(run_stream(m, convo("M25")))[1]["action"] == "review"          # no location at all
    assert tool_call(run_stream(m, convo("M23", ("geocode", {"found": False}))))[1]["action"] == "review"


def test_scripted_model_geocodes_then_looks_up_then_decides():
    m = ScriptedTriageModel(DATA / "scripted_extractions.json")
    assert tool_call(run_stream(m, convo("M01"))) == ("geocode", {"location_text": "1420 Bayou Lane"})
    assert tool_call(run_stream(m, convo("M01", GEO)))[0] == "find_open_incidents"
    assert tool_call(run_stream(m, convo("M01", GEO, ("find_open_incidents", []))))[1]["action"] == "new"
    linked = tool_call(run_stream(m, convo("M02", GEO, ("find_open_incidents",
                                                         [{"incident_id": "INC-M01", "place_id": "P01"}]))))
    assert linked[1]["action"] == "link"
    assert linked[1]["incident_id"] == "INC-M01"


def test_scripted_model_finishes_after_a_successful_submit():
    m = ScriptedTriageModel(DATA / "scripted_extractions.json")
    done = run_stream(m, convo("M01", ("submit_triage", {"ok": True, "decision": "new"})))
    assert done[1]["contentBlockDelta"]["delta"]["text"] == "M01: new"


def test_scripted_model_config_and_no_structured_output():
    m = ScriptedTriageModel(DATA / "scripted_extractions.json")
    m.update_config(temperature=0)
    assert m.get_config()["temperature"] == 0
    pending = m.structured_output(dict, [])
    with pytest.raises(NotImplementedError):
        asyncio.run(pending)


# ------------------------------------------------------------------ Bedrock factory
def test_build_bedrock_model_configures_model(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    config = build_bedrock_model("us.anthropic.example", "us-east-1", max_tokens=64).get_config()
    assert config["model_id"] == "us.anthropic.example"
    assert config["max_tokens"] == 64
