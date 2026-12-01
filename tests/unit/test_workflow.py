"""TriageDispatchWorkflow branches with fakes: failure policies, rejected and failed steps, no units."""
from pathlib import Path

from nine_lives.application.dispatch_service import DispatchService
from nine_lives.application.exactly_once import ExactlyOnce
from nine_lives.application.rules import NearestAvailableUnit, PriorityRules
from nine_lives.application.triage_desk import TriageDesk
from nine_lives.application.workflow import DropOnFailure, EscalateOnFailure, TriageDispatchWorkflow
from nine_lives.domain.idempotency import SubjectActionKey
from nine_lives.domain.models import Message, Outcome, RunConfig, Unit
from nine_lives.gateway.base import GatewayQueries
from nine_lives.infrastructure.chaos.seeded_chaos_policy import NoChaos
from nine_lives.infrastructure.clock import SystemClock
from nine_lives.infrastructure.in_memory import InMemoryDispatchLedger, InMemoryIncidentStore, InMemoryRunLog
from nine_lives.infrastructure.json_sources import JsonGazetteer

DATA = Path(__file__).resolve().parents[2] / "data"
EX = {"location_text": "x", "people_count": 2, "needs": ["boat"], "hazards": ["trapped"], "language": "en",
      "urgency": "high"}
PLACES = {"M01": "P01", "M05": "P02", "M12": "P03"}


class Steps:
    """Runs inline; steps whose name starts with a prefix in `fail` raise."""

    def __init__(self, fail=()):
        self.fail = fail

    def run(self, name, fn):
        if name.startswith(self.fail):
            raise RuntimeError(f"{name} failed")
        return fn(1)


class Agent:
    """Creates an incident per message; M99 crashes; M50 never decides."""

    def __init__(self, desk):
        self.desk = desk

    def run(self, message):
        if message.message_id == "M99":
            raise RuntimeError("model unavailable")
        if message.message_id in PLACES:
            self.desk.submit_triage(message.message_id, "new", EX, PLACES[message.message_id], "", 0.9, "test")
        return "done"


class Gate:
    def __init__(self, answers, fail_request=()):
        self.answers, self.fail_request = answers, fail_request

    def request(self, incident_id, on_requested):
        if incident_id in self.fail_request:
            raise RuntimeError("request lost")
        on_requested(f"cb-{incident_id}")
        return incident_id

    def await_decision(self, handle):
        return self.answers.get(handle, {"approved": True, "approver": "zoe", "reason": "", "timed_out": False})


def build(steps, gate, failures_cls=DropOnFailure, units=None, messages=("M01", "M05", "M12", "M50", "M99")):
    log, store, ledger = InMemoryRunLog(), InMemoryIncidentStore(), InMemoryDispatchLedger()
    cfg = RunConfig(run_id="r")
    desk = TriageDesk(cfg, JsonGazetteer(DATA / "gazetteer.json"), store, Steps(), log, NoChaos())
    units = units if units is not None else [Unit("BOAT-1", "b", 29.76, -95.37, 10)]
    wf = TriageDispatchWorkflow(
        cfg, type("Src", (), {"all": lambda self: [Message(m, "t", "s", "p") for m in messages]})(), desk,
        Agent(desk), store, type("Roster", (), {"all": lambda self: units})(), NearestAvailableUnit(PriorityRules()),
        gate, DispatchService(ledger, ExactlyOnce(SubjectActionKey(), log), SystemClock()), steps, log, NoChaos(),
        failures_cls(log, "r"))
    return wf, log, ledger


def by_step(log, prefix):
    return {e.step: e.outcome for e in log.events("r") if e.step.startswith(prefix)}


def test_failures_are_dropped_in_naive_mode():
    wf, log, ledger = build(Steps(fail=("approval-decision-INC-M05", "dispatch-INC-M12")),
                            Gate({}, fail_request=("INC-M01",)))
    wf.run()
    assert by_step(log, "failure:") == {
        "failure:triage:M99": Outcome.FAILED,
        "failure:approval-request:INC-M01": Outcome.FAILED,
        "failure:approval-decision:INC-M05": Outcome.FAILED,
        "failure:dispatch:INC-M12": Outcome.FAILED,
    }
    assert ledger.entries("r") == []
    assert by_step(log, "decision:M50") == {"decision:M50": Outcome.REVIEW}   # agent never decided


def test_exhausted_retries_escalate_in_protected_mode():
    wf, log, _ = build(Steps(fail=("dispatch-INC-M12",)), Gate({}), failures_cls=EscalateOnFailure)
    wf.run()
    assert by_step(log, "failure:") == {"failure:triage:M99": Outcome.ESCALATED,
                                        "failure:dispatch:INC-M12": Outcome.ESCALATED}


def test_rejections_timeouts_and_missing_units():
    answers = {"INC-M01": {"approved": False, "approver": "zoe", "reason": "no", "timed_out": False},
               "INC-M05": {"approved": False, "approver": "system", "reason": "late", "timed_out": True}}
    wf, log, ledger = build(Steps(), Gate(answers), units=[Unit("BOAT-1", "b", 29.76, -95.37, 2)])
    result = wf.run()
    assert result["results"]["INC-M01"] == {"outcome": "rejected"}
    assert result["results"]["INC-M05"] == {"outcome": "escalated"}
    assert by_step(log, "approval-decision:")["approval-decision:INC-M01"] is Outcome.REJECTED
    assert by_step(log, "approval-decision:")["approval-decision:INC-M05"] is Outcome.ESCALATED
    assert by_step(log, "proposal:")["proposal:INC-M12"] is Outcome.ESCALATED                 # no unit left
    assert ledger.entries("r") == []


def test_gateway_wait_returns_when_the_run_has_finished():
    class Done(GatewayQueries):
        def status(self, run_id):
            return "SUCCEEDED"
    assert Done().wait("r", timeout=1) == "SUCCEEDED"


def test_local_gateway_exposes_prices():
    from nine_lives.gateway.local import LocalGateway
    gw = LocalGateway()
    try:
        assert gw.prices.estimate("scripted", 10, 10) == 0.0
    finally:
        gw.close()
