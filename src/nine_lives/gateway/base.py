"""RunGateway: how coordinators (CLI, Streamlit) start runs, watch them and approve dispatches.

Two adapters implement it: LocalGateway (in-process durable runner) and AwsGateway (real Lambda).
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Protocol

from ..application.report import RunReport, build_report
from ..domain.models import DispatchEntry, Incident, LogEvent, Outcome, RunConfig
from ..infrastructure.naive_approval_gate import parse_naive_callback_id

TERMINAL = {"SUCCEEDED", "FAILED", "TIMED_OUT", "STOPPED"}


@dataclass(frozen=True)
class PendingApproval:
    incident_id: str
    callback_id: str
    unit_id: str
    priority: int
    summary: str


class RunGateway(Protocol):
    def start(self, config: RunConfig) -> None: ...
    def status(self, run_id: str) -> str: ...
    def approve(self, callback_id: str, approved: bool, approver: str = "coordinator") -> None: ...
    def ledger(self, run_id: str) -> list[DispatchEntry]: ...
    def incidents(self, run_id: str) -> list[Incident]: ...
    def events(self, run_id: str) -> list[LogEvent]: ...
    def report(self, run_id: str) -> RunReport: ...


class GatewayQueries:
    """Read-side helpers shared by every gateway (needs ledger/incidents/events/container)."""

    @property
    def container(self):
        """Read-only access to the composition root: data sources, labels, prices and settings."""
        return self._container

    def _answer_naive(self, callback_id: str, approved: bool, approver: str) -> bool:
        """Naive runs poll the run-log for their answer instead of waiting on a durable callback."""
        parsed = parse_naive_callback_id(callback_id)
        if parsed is None:
            return False
        run_id, incident_id = parsed
        self._container.run_log.append(LogEvent(run_id, f"approval-answer:{incident_id}", Outcome.OK,
                                                subject=incident_id,
                                                extra={"approved": approved, "approver": approver}))
        return True

    def billed_duration_ms(self, run_id: str) -> int | None:
        del run_id  # only real Lambda runs have billed duration; AwsGateway overrides this
        return None

    def pending_approvals(self, run_id: str) -> list[PendingApproval]:
        events = self.events(run_id)
        decided = {e.subject for e in events if e.step.startswith("approval-decision:")}
        pending: dict[str, PendingApproval] = {}
        for e in events:
            if e.step.startswith("approval-request:") and e.outcome is Outcome.PENDING_APPROVAL and e.subject not in decided:
                x = e.extra
                pending[e.subject] = PendingApproval(e.subject, x.get("callback_id", ""), x.get("unit_id", ""),
                                                     int(x.get("priority", 0)), e.detail)
        return sorted(pending.values(), key=lambda p: -p.priority)

    def review_queue(self, run_id: str) -> list[LogEvent]:
        latest = {e.subject: e for e in self.events(run_id) if e.step.startswith("decision:")}
        return [e for e in latest.values() if e.outcome is Outcome.REVIEW]

    def proposals(self, run_id: str) -> list[dict]:
        latest = {e.subject: e.extra for e in self.events(run_id) if e.step.startswith("proposal:")}
        return sorted(latest.values(), key=lambda p: -p.get("priority", 0))

    def report(self, run_id: str) -> RunReport:
        c = self._container
        return build_report(run_id, c.messages.all(), c.labels, self.events(run_id), self.incidents(run_id),
                            self.ledger(run_id), c.prices, self.model_id, self.billed_duration_ms(run_id))

    def approve_all(self, run_id: str, approved: bool = True, approver: str = "coordinator") -> int:
        pending = self.pending_approvals(run_id)
        for p in pending:
            self.approve(p.callback_id, approved, approver)
        return len(pending)

    def wait(self, run_id: str, timeout: float = 900, auto_approve: bool | None = None,
             poll: float = 1.0, on_pending=None) -> str:
        """Block until the run ends. auto_approve=True/False answers approvals; None leaves them waiting."""
        deadline, answered = time.time() + timeout, set()
        while time.time() < deadline:
            status = self.status(run_id)
            if status in TERMINAL:
                return status
            fresh = [p for p in self.pending_approvals(run_id) if p.callback_id not in answered]
            if fresh and on_pending:
                on_pending(fresh)
            if auto_approve is not None:
                for p in fresh:
                    self.approve(p.callback_id, auto_approve, approver="auto")
                    answered.add(p.callback_id)
            time.sleep(poll)
        return self.status(run_id)
