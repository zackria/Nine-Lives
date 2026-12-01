"""TriageDesk, DispatchService and the exactly-once wrapper, with in-memory fakes."""
from pathlib import Path

import pytest

from nine_lives.application.dispatch_service import DispatchService
from nine_lives.application.exactly_once import ExactlyOnce, exactly_once
from nine_lives.application.triage_desk import TriageDesk
from nine_lives.domain.errors import DuplicateEffect, InjectedFailure
from nine_lives.domain.idempotency import PerAttemptKey, SubjectActionKey
from nine_lives.domain.models import Outcome, RunConfig
from nine_lives.infrastructure.chaos.seeded_chaos_policy import NoChaos
from nine_lives.infrastructure.clock import SystemClock
from nine_lives.infrastructure.in_memory import InMemoryDispatchLedger, InMemoryIncidentStore, InMemoryRunLog
from nine_lives.infrastructure.json_sources import JsonGazetteer

DATA = Path(__file__).resolve().parents[2] / "data"
EX = {"location_text": "1420 Bayou Lane", "people_count": 5, "needs": ["boat"], "hazards": ["trapped"],
      "language": "en", "urgency": "critical"}


class InlineSteps:
    def __init__(self):
        self.names: list[str] = []

    def run(self, name, fn):
        self.names.append(name)
        return fn(1)


class FailOnce:
    def __init__(self, point=None):
        self.point, self.fired = point, False

    def maybe_fail(self, point):
        if not self.fired and (self.point is None or point == self.point):
            self.fired = True
            raise InjectedFailure(point)


def desk(threshold=0.7):
    store, log, steps = InMemoryIncidentStore(), InMemoryRunLog(), InlineSteps()
    d = TriageDesk(RunConfig(run_id="r", merge_threshold=threshold), JsonGazetteer(DATA / "gazetteer.json"),
                   store, steps, log, NoChaos())
    return d, store, log, steps


def outcomes(log):
    return {e.subject: e.outcome for e in log.events("r") if e.step.startswith("decision:")}


# ------------------------------------------------------------------ triage desk (FR-2, FR-3, FR-4)
def test_geocode_tool_reports_match_and_miss():
    d, *_ = desk()
    hit = d.geocode("M01", "1420 bayu lane")
    assert hit["found"] is True
    assert hit["place_id"] == "P01"
    assert d.geocode("M23", "near the big church") == {"found": False, "location_text": "near the big church"}


def test_new_then_link_builds_one_incident():
    d, store, log, _ = desk()
    assert d.submit_triage("M01", "new", EX, "P01", "", 0.9, "first")["incident_id"] == "INC-M01"
    nearby = d.find_open_incidents("M02", 29.7601, -95.3701)
    assert [n["incident_id"] for n in nearby] == ["INC-M01"]
    assert d.find_open_incidents("M02", 29.80, -95.30) == []
    d.submit_triage("M02", "link", {**EX, "people_count": 6, "hazards": ["children"]}, "P01", "INC-M01", 0.93, "same")
    [inc] = store.all("r")
    assert inc.message_ids == ("M01", "M02")
    assert inc.people_count == 6
    assert inc.hazards == ("children", "trapped")
    assert outcomes(log) == {"M01": Outcome.APPLIED, "M02": Outcome.APPLIED}


def test_spam_and_review_are_recorded():
    d, store, log, _ = desk()
    d.submit_triage("M26", "spam", {}, "", "", 0.95, "prayers")
    d.submit_triage("M23", "review", {**EX, "location_text": "near the church"}, "", "", 0.3, "unknown place")
    assert outcomes(log) == {"M26": Outcome.SPAM, "M23": Outcome.REVIEW}
    assert store.all("r") == []


def test_low_confidence_never_merges_silently():
    d, store, log, _ = desk(threshold=0.8)
    result = d.submit_triage("M04", "new", EX, "P01", "", 0.6, "typo, unsure")
    assert result["decision"] == "review"
    assert "below 0.8" in result["reason"]
    assert store.all("r") == []


def test_link_without_place_uses_the_incident_place():
    d, store, _, _ = desk()
    d.submit_triage("M01", "new", EX, "P01", "", 0.9, "first")
    assert d.submit_triage("M02", "link", EX, "", "INC-M01", 0.9, "same household")["decision"] == "link"
    assert store.all("r")[0].message_ids == ("M01", "M02")


def test_link_with_a_different_place_goes_to_review():
    d, store, _, _ = desk()
    d.submit_triage("M01", "new", EX, "P01", "", 0.9, "first")
    result = d.submit_triage("M05", "link", EX, "P02", "INC-M01", 0.9, "neighbour")
    assert result["decision"] == "review"
    assert "does not match" in result["reason"]
    assert store.all("r")[0].message_ids == ("M01",)


def test_missing_place_or_unknown_link_goes_to_review():
    d, store, log, _ = desk()
    assert d.submit_triage("M01", "new", EX, "", "", 0.9, "no place")["decision"] == "review"
    assert d.submit_triage("M02", "link", EX, "P01", "INC-NOPE", 0.9, "bad target")["decision"] == "review"
    assert store.all("r") == []


def test_invalid_output_is_retried_once_then_reviewed():
    d, _, log, _ = desk()
    first = d.submit_triage("M01", "new", {**EX, "urgency": "urgent"}, "P01", "", 0.9, "x")
    assert first["ok"] is False
    assert "urgency" in first["error"]
    second = d.submit_triage("M01", "new", {**EX, "urgency": "urgent"}, "P01", "", 0.9, "x")
    assert second["decision"] == "review"
    assert "invalid model output twice" in second["reason"]


def test_unknown_action_counts_as_invalid_output():
    d, *_ = desk()
    assert d.submit_triage("M01", "merge", EX, "P01", "", 0.9, "x")["ok"] is False


def test_decisions_are_final_and_route_to_review_is_idempotent():
    d, _, log, steps = desk()
    d.submit_triage("M01", "new", EX, "P01", "", 0.9, "first")
    again = d.submit_triage("M01", "spam", {}, "", "", 0.9, "changed mind")
    assert again["already_decided"] is True
    d.route_to_review("M01", "no decision")          # already decided: no-op
    d.route_to_review("M09", "agent gave up")
    d.route_to_review("M09", "agent gave up")
    assert outcomes(log)["M09"] is Outcome.REVIEW
    assert steps.names.count("decide-M09") == 1


def test_retried_create_is_logged_as_deduplicated():
    store, log, steps = InMemoryIncidentStore(), InMemoryRunLog(), InlineSteps()
    d = TriageDesk(RunConfig(run_id="r"), JsonGazetteer(DATA / "gazetteer.json"), store, steps, log,
                   FailOnce("merge#1"))
    with pytest.raises(InjectedFailure):          # crash after the create, before the checkpoint
        d.submit_triage("M01", "new", EX, "P01", "", 0.9, "first")
    d.submit_triage("M01", "new", EX, "P01", "", 0.9, "retry")
    assert [e.outcome for e in log.events("r")] == [Outcome.APPLIED, Outcome.DEDUPLICATED]
    assert len(store.all("r")) == 1


# ------------------------------------------------------------------ exactly-once dispatch (FR-8)
def dispatcher(keys, chaos=None):
    ledger, log = InMemoryDispatchLedger(), InMemoryRunLog()
    return DispatchService(ledger, ExactlyOnce(keys, log, chaos), SystemClock()), ledger, log


def test_protected_retry_after_dispatch_is_deduplicated():
    svc, ledger, log = dispatcher(SubjectActionKey(), FailOnce())
    with pytest.raises(InjectedFailure):
        svc.dispatch("r", "INC-M01", "BOAT-1", "zoe", 1, "dispatch#1")
    assert svc.dispatch("r", "INC-M01", "BOAT-1", "zoe", 2, "dispatch#1")["outcome"] == "deduplicated"
    assert len(ledger.entries("r")) == 1


def test_naive_retry_sends_a_second_unit():
    svc, ledger, _ = dispatcher(PerAttemptKey(), FailOnce())
    with pytest.raises(InjectedFailure):
        svc.dispatch("r", "INC-M01", "BOAT-1", "zoe", 1, "dispatch#1")
    svc.dispatch("r", "INC-M01", "BOAT-1", "zoe", 2, "dispatch#1")
    assert len(ledger.entries("r")) == 2


def test_exactly_once_decorator_passes_key_and_dedupes():
    sent: set[str] = set()

    @exactly_once(ExactlyOnce(SubjectActionKey(), InMemoryRunLog()), action="sms", subject_arg="to",
                  run_id=lambda: "r1")
    def send_sms(to: str, *, idempotency_key: str) -> str:
        if idempotency_key in sent:
            raise DuplicateEffect(idempotency_key)
        sent.add(idempotency_key)
        return "sent"

    assert send_sms(to="u1") == "sent"
    assert "already applied" in send_sms(to="u1")
    assert sent == {"r1#u1#sms"}
