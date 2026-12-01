"""Strands tools: thin adapters onto TriageDesk, bound to one message. No business logic lives here (SRP)."""
from __future__ import annotations

import json

from strands import tool

from ..application.triage_desk import TriageDesk


def build_tools(desk: TriageDesk, message_id: str) -> list:
    @tool
    def geocode(location_text: str) -> str:
        """Resolve an address or place name (any language) against the town gazetteer.
        Returns found, place_id, name, lat, lon and confidence, or found=false when it cannot be located."""
        return json.dumps(desk.geocode(message_id, location_text))

    @tool
    def find_open_incidents(lat: float, lon: float) -> str:
        """List incidents already open within 250 m of a point, with place_id, people, hazards and
        how many messages each already has. Use it to decide whether this message is a duplicate."""
        return json.dumps(desk.find_open_incidents(message_id, lat, lon))

    @tool
    def submit_triage(action: str, location_text: str, people_count: int, needs: list[str], hazards: list[str],
                      language: str, urgency: str, confidence: float, reason: str,
                      place_id: str = "", incident_id: str = "") -> str:
        """Record the triage decision for this message. Call exactly once.
        action: "new" (new incident at place_id), "link" (same household as incident_id), "review"
        (cannot be located or unsure) or "spam" (not a rescue request). confidence is 0 to 1."""
        extraction = {"location_text": location_text, "people_count": people_count, "needs": needs,
                      "hazards": hazards, "language": language, "urgency": urgency}
        return json.dumps(desk.submit_triage(message_id, action, extraction, place_id, incident_id,
                                             confidence, reason))

    return [geocode, find_open_incidents, submit_triage]
