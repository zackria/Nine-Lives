"""In-memory adapters: same contracts as DynamoDB (LSP), used by tests and the offline demo."""
from __future__ import annotations

import threading

from ..domain.errors import DuplicateEffect
from ..domain.models import URGENCY_LEVELS, DispatchEntry, Incident, LogEvent


class InMemoryDispatchLedger:
    def __init__(self):
        self._rows: dict[str, DispatchEntry] = {}
        self._lock = threading.Lock()

    def apply(self, entry: DispatchEntry) -> None:
        with self._lock:
            if entry.dispatch_key in self._rows:   # same semantics as attribute_not_exists
                raise DuplicateEffect(entry.dispatch_key)
            self._rows[entry.dispatch_key] = entry

    def entries(self, run_id: str) -> list[DispatchEntry]:
        return sorted((e for e in self._rows.values() if e.run_id == run_id), key=lambda e: e.dispatched_at)


class InMemoryIncidentStore:
    """Keeps per-message facts so links are idempotent and the incident view is derived."""

    def __init__(self):
        self._base: dict[tuple[str, str], Incident] = {}
        self._facts: dict[tuple[str, str], dict[str, tuple]] = {}
        self._lock = threading.Lock()

    def create(self, incident: Incident) -> bool:
        key = (incident.run_id, incident.incident_id)
        with self._lock:
            if key in self._base:
                return False
            self._base[key] = incident
            self._facts[key] = {incident.message_ids[0]: (incident.people_count, incident.hazards,
                                                          incident.needs, incident.urgency)}
            return True

    def link(self, run_id: str, incident_id: str, message_id: str, people: int, hazards: tuple[str, ...],
             needs: tuple[str, ...], urgency: str) -> None:
        with self._lock:
            self._facts[(run_id, incident_id)][message_id] = (people, tuple(hazards), tuple(needs), urgency)

    def all(self, run_id: str) -> list[Incident]:
        with self._lock:
            return [merge_facts(base, self._facts[key]) for key, base in sorted(self._base.items())
                    if key[0] == run_id]


def merge_facts(base: Incident, facts: dict[str, tuple]) -> Incident:
    """Fold per-message facts into one incident: max people, union of flags, highest urgency."""
    people = max(f[0] for f in facts.values())
    hazards = tuple(sorted({h for f in facts.values() for h in f[1]}))
    needs = tuple(sorted({n for f in facts.values() for n in f[2]}))
    urgency = max((f[3] for f in facts.values()), key=URGENCY_LEVELS.index)
    return Incident(base.incident_id, base.run_id, base.place_id, base.location_text, base.lat, base.lon,
                    tuple(sorted(facts)), people, hazards, needs, urgency, base.merge_confidence)


class InMemoryRunLog:
    def __init__(self):
        self._events: list[LogEvent] = []
        self._markers: set[tuple[str, str]] = set()
        self._lock = threading.Lock()

    def append(self, event: LogEvent) -> None:
        with self._lock:
            self._events.append(event)

    def events(self, run_id: str) -> list[LogEvent]:
        return [e for e in self._events if e.run_id == run_id]

    def claim_once(self, run_id: str, marker: str) -> bool:
        with self._lock:
            if (run_id, marker) in self._markers:
                return False
            self._markers.add((run_id, marker))
            return True
