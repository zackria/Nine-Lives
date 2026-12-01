"""Ports (interfaces). Application code depends on these; adapters implement them (DIP, ISP)."""
from __future__ import annotations

from typing import Any, Callable, Protocol

from .models import DispatchEntry, GeoMatch, Incident, LogEvent, Message, Place, Unit


class MessageSource(Protocol):
    def all(self) -> list[Message]: ...


class Gazetteer(Protocol):
    def geocode(self, location_text: str) -> GeoMatch | None: ...
    def place(self, place_id: str) -> Place | None: ...


class UnitRoster(Protocol):
    def all(self) -> list[Unit]: ...


class IncidentStore(Protocol):
    def create(self, incident: Incident) -> bool:
        """Insert if absent. Return False when the incident already exists (a retried create)."""
    def link(self, run_id: str, incident_id: str, message_id: str, people: int, hazards: tuple[str, ...],
             needs: tuple[str, ...], urgency: str) -> None:
        """Attach a message to an incident. Idempotent: linking the same message twice changes nothing."""
    def all(self, run_id: str) -> list[Incident]: ...


class DispatchLedger(Protocol):
    def apply(self, entry: DispatchEntry) -> None:
        """Write the entry. Raise DuplicateEffect if its dispatch key already exists."""
    def entries(self, run_id: str) -> list[DispatchEntry]: ...


class RunLog(Protocol):
    def append(self, event: LogEvent) -> None: ...
    def events(self, run_id: str) -> list[LogEvent]: ...
    def claim_once(self, run_id: str, marker: str) -> bool:
        """Return True exactly once per (run_id, marker), across processes and replays."""


class ChaosPolicy(Protocol):
    def maybe_fail(self, point: str) -> None:
        """Raise InjectedFailure if this point is selected and has not fired yet."""


class StepRunner(Protocol):
    """Runs a unit of work as a step. fn receives the attempt number."""
    def run[T](self, name: str, fn: Callable[[int], T]) -> T: ...


class ApprovalGate(Protocol):
    def request(self, incident_id: str, on_requested: Callable[[str], None]) -> Any:
        """Open an approval request; on_requested(callback_id) records it. Returns a handle."""
    def await_decision(self, handle: Any) -> dict:
        """Suspend until decided. Returns {"approved", "approver", "reason", "timed_out"}."""


class TriageAgent(Protocol):
    """Any agent that triages one message through the TriageDesk tools."""
    def run(self, message: Message) -> str: ...


class Clock(Protocol):
    def now_iso(self) -> str: ...
