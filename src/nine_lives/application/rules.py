"""Deterministic rules: priority (FR-5) and unit choice (FR-6). Auditable, testable, no model involved."""
from __future__ import annotations

from dataclasses import dataclass

from ..domain.geo import distance_km
from ..domain.models import Incident, Proposal, Unit

HAZARD_POINTS = {"swift_water": 35, "trapped": 30, "medical": 25, "rising_water": 15,
                 "children": 10, "elderly": 10, "mobility": 10, "no_power": 5}
URGENCY_FLOOR = {"low": 0, "medium": 30, "high": 50, "critical": 70}
PEOPLE_POINTS_CAP = 30


@dataclass(frozen=True)
class PriorityScore:
    rule_score: int
    urgency_floor: int

    @property
    def value(self) -> int:
        # The model's urgency may only raise the score, never lower it.
        return max(self.rule_score, self.urgency_floor)


class PriorityRules:
    def score(self, incident: Incident) -> PriorityScore:
        rule = sum(HAZARD_POINTS.get(h, 0) for h in incident.hazards) + min(incident.people_count, PEOPLE_POINTS_CAP)
        return PriorityScore(rule, URGENCY_FLOOR.get(incident.urgency, 0))


class NearestAvailableUnit:
    """Highest priority first; each incident gets the nearest unit with capacity left."""

    def __init__(self, rules: PriorityRules):
        self._rules = rules

    def plan(self, incidents: list[Incident], units: list[Unit]) -> list[Proposal]:
        remaining = {u.unit_id: u.capacity for u in units}
        ranked = sorted(incidents, key=lambda i: (-self._rules.score(i).value, i.incident_id))
        proposals = []
        for incident in ranked:
            options = sorted((distance_km(incident.lat, incident.lon, u.lat, u.lon), u.unit_id)
                             for u in units if remaining[u.unit_id] > 0)
            priority = self._rules.score(incident).value
            people = f"{incident.people_count} {'person' if incident.people_count == 1 else 'people'}"
            summary = f"{incident.location_text}: {people}, {', '.join(incident.hazards) or 'no hazards flagged'}"
            if not options:
                proposals.append(Proposal(incident.incident_id, "", priority, 0.0, summary))
                continue
            dist, unit_id = options[0]
            remaining[unit_id] -= 1
            proposals.append(Proposal(incident.incident_id, unit_id, priority, round(dist, 2), summary))
        return proposals
