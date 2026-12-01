"""TriageDispatchWorkflow: triage every message -> rank incidents -> human approval -> exactly one dispatch.

AI proposes, rules rank, a human approves, and the database enforces one dispatch per incident.
"""
from __future__ import annotations

from typing import Protocol

from ..domain.models import Incident, LogEvent, Outcome, Proposal, RunConfig
from ..domain.ports import (ApprovalGate, ChaosPolicy, IncidentStore, MessageSource, RunLog, StepRunner,
                            TriageAgent, UnitRoster)
from .dispatch_service import DispatchService
from .rules import NearestAvailableUnit
from .triage_desk import TriageDesk


class FailurePolicy(Protocol):
    def handle(self, stage: str, subject: str, error: Exception) -> None: ...


class DropOnFailure:
    """Naive mode: an error loses the work item, the way a plain script with try/except/continue does."""

    def __init__(self, log: RunLog, run_id: str):
        self._log, self._run_id = log, run_id

    def handle(self, stage: str, subject: str, error: Exception) -> None:
        self._log.append(LogEvent(self._run_id, f"failure:{stage}:{subject}", Outcome.FAILED, subject=subject,
                                  detail=f"dropped: {error}"))


class EscalateOnFailure:
    """Protected mode: only reached when durable retries are exhausted; a human takes over."""

    def __init__(self, log: RunLog, run_id: str):
        self._log, self._run_id = log, run_id

    def handle(self, stage: str, subject: str, error: Exception) -> None:
        self._log.append(LogEvent(self._run_id, f"failure:{stage}:{subject}", Outcome.ESCALATED, subject=subject,
                                  detail=f"escalated to a coordinator: {error}"))


class TriageDispatchWorkflow:
    def __init__(self, config: RunConfig, messages: MessageSource, desk: TriageDesk, agent: TriageAgent,
                 incidents: IncidentStore, units: UnitRoster, planner: NearestAvailableUnit,
                 approvals: ApprovalGate, dispatcher: DispatchService, steps: StepRunner, log: RunLog,
                 chaos: ChaosPolicy, failures: FailurePolicy):
        self._cfg, self._messages, self._desk, self._agent = config, messages, desk, agent
        self._incidents, self._units, self._planner = incidents, units, planner
        self._approvals, self._dispatcher, self._steps = approvals, dispatcher, steps
        self._log, self._chaos, self._failures = log, chaos, failures

    def run(self) -> dict:
        self._triage_all()
        proposals = [Proposal(**p) for p in self._steps.run("plan-dispatch", self._plan)]
        waiting = self._request_approvals(proposals)
        results = self._decide_and_dispatch(waiting)
        return {"run_id": self._cfg.run_id, "mode": self._cfg.mode.value,
                "messages": len(self._desk.decisions), "proposals": len(proposals), "results": results}

    # ---------------------------------------------------------------- 1. triage
    def _triage_all(self) -> None:
        for message in self._messages.all():
            try:
                self._agent.run(message)
            except Exception as exc:          # durable suspension is a BaseException and passes through
                self._failures.handle("triage", message.message_id, exc)
                continue
            self._desk.route_to_review(message.message_id, "agent finished without a triage decision")

    # ---------------------------------------------------------------- 2. rank and choose units
    def _plan(self, attempt: int) -> list[dict]:
        incidents: list[Incident] = self._incidents.all(self._cfg.run_id)
        proposals = self._planner.plan(incidents, self._units.all())
        for p in proposals:
            outcome = Outcome.OK if p.unit_id else Outcome.ESCALATED
            self._log.append(LogEvent(self._cfg.run_id, f"proposal:{p.incident_id}", outcome, attempt,
                                      p.incident_id, detail=p.summary, extra=p.to_dict()))
        return [p.to_dict() for p in proposals]

    # ---------------------------------------------------------------- 3. human approval (no compute while waiting)
    def _request_approvals(self, proposals: list[Proposal]) -> list[tuple[int, Proposal, object]]:
        waiting = []
        for k, p in enumerate((p for p in proposals if p.unit_id), start=1):
            def on_requested(callback_id: str, p=p, k=k) -> None:
                self._log.append(LogEvent(self._cfg.run_id, f"approval-request:{p.incident_id}",
                                          Outcome.PENDING_APPROVAL, subject=p.incident_id, detail=p.summary,
                                          extra={**p.to_dict(), "callback_id": callback_id}))
                self._chaos.maybe_fail(f"approval-submit#{k}")
            try:
                handle = self._approvals.request(p.incident_id, on_requested)
            except Exception as exc:
                self._failures.handle("approval-request", p.incident_id, exc)
                continue
            waiting.append((k, p, handle))
        return waiting

    # ---------------------------------------------------------------- 4. decision, then exactly one dispatch
    def _decide_and_dispatch(self, waiting: list[tuple[int, Proposal, object]]) -> dict:
        results: dict[str, dict] = {}
        dispatches = 0
        for k, p, handle in waiting:
            decision = self._approvals.await_decision(handle)
            try:
                self._steps.run(f"approval-decision-{p.incident_id}",
                                lambda attempt, p=p, k=k, d=decision: self._record_decision(p, d, k, attempt))
            except Exception as exc:
                self._failures.handle("approval-decision", p.incident_id, exc)
                continue
            if not decision["approved"]:
                results[p.incident_id] = {"outcome": "escalated" if decision.get("timed_out") else "rejected"}
                continue
            dispatches += 1
            n = dispatches
            try:
                results[p.incident_id] = self._steps.run(
                    f"dispatch-{p.incident_id}",
                    lambda attempt, p=p, n=n, d=decision: self._dispatcher.dispatch(
                        self._cfg.run_id, p.incident_id, p.unit_id, d["approver"], attempt, f"dispatch#{n}"))
            except Exception as exc:
                self._failures.handle("dispatch", p.incident_id, exc)
        return results

    def _record_decision(self, p: Proposal, decision: dict, k: int, attempt: int) -> None:
        if decision.get("timed_out"):
            outcome = Outcome.ESCALATED
        else:
            outcome = Outcome.APPROVED if decision["approved"] else Outcome.REJECTED
        self._log.append(LogEvent(self._cfg.run_id, f"approval-decision:{p.incident_id}", outcome, attempt,
                                  p.incident_id, detail=f"by {decision.get('approver', '?')} {decision.get('reason', '')}"
                                  .strip()))
        self._chaos.maybe_fail(f"approval-resume#{k}")
