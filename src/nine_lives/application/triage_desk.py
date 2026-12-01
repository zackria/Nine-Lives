"""TriageDesk: the use-case facade behind the agent's tools (FR-2, FR-3, FR-4).

The agent proposes; the desk validates, enforces the confidence threshold and performs every write as a
step. Counters live outside steps so they replay identically, which keeps chaos points and step names
deterministic.
"""
from __future__ import annotations

from ..domain.geo import distance_km
from ..domain.models import Action, Extraction, Incident, LogEvent, Outcome, RunConfig
from ..domain.ports import ChaosPolicy, Gazetteer, IncidentStore, RunLog, StepRunner

NEARBY_RADIUS_KM = 0.25
MAX_INVALID_SUBMISSIONS = 2   # first invalid output is retried once, the second goes to human review


class TriageDesk:
    def __init__(self, config: RunConfig, gazetteer: Gazetteer, incidents: IncidentStore,
                 steps: StepRunner, log: RunLog, chaos: ChaosPolicy):
        self._cfg, self._gaz, self._incidents = config, gazetteer, incidents
        self._steps, self._log, self._chaos = steps, log, chaos
        self._geocodes = 0
        self._merges = 0
        self._lookups: dict[str, int] = {}
        self._invalid: dict[str, int] = {}
        self.decisions: dict[str, dict] = {}     # message_id -> final decision, rebuilt on replay

    # ---------------------------------------------------------------- tools
    def geocode(self, message_id: str, location_text: str) -> dict:
        self._geocodes += 1
        k = self._geocodes

        def do(attempt: int) -> dict:
            match = self._gaz.geocode(location_text)
            self._chaos.maybe_fail(f"geocode#{k}")
            if match is None:
                return {"found": False, "location_text": location_text}
            p = match.place
            return {"found": True, "place_id": p.place_id, "name": p.name, "lat": p.lat, "lon": p.lon,
                    "confidence": round(match.confidence, 2)}
        return self._steps.run(f"geocode-{message_id}-{k}", do)

    def find_open_incidents(self, message_id: str, lat: float, lon: float) -> list[dict]:
        n = self._lookups[message_id] = self._lookups.get(message_id, 0) + 1

        def do(attempt: int) -> list[dict]:
            nearby = []
            for inc in self._incidents.all(self._cfg.run_id):
                d = distance_km(lat, lon, inc.lat, inc.lon)
                if d <= NEARBY_RADIUS_KM:
                    nearby.append({"incident_id": inc.incident_id, "place_id": inc.place_id,
                                   "location": inc.location_text, "people": inc.people_count,
                                   "hazards": list(inc.hazards), "messages": len(inc.message_ids),
                                   "distance_m": round(d * 1000)})
            return sorted(nearby, key=lambda x: x["distance_m"])
        return self._steps.run(f"find-{message_id}-{n}", do)

    def submit_triage(self, message_id: str, action: str, extraction: dict, place_id: str,
                      incident_id: str, confidence: float, reason: str) -> dict:
        if message_id in self.decisions:
            return {"ok": True, "already_decided": True, **self.decisions[message_id]}
        try:
            act = Action(action)
        except ValueError:
            return self._invalid_output(message_id, f"action must be one of {[a.value for a in Action]}")
        if act is Action.SPAM:
            return self._record(message_id, Outcome.SPAM, act, "", confidence, reason)
        try:
            parsed = Extraction.parse(extraction)
        except ValueError as exc:
            return self._invalid_output(message_id, str(exc))
        if act is Action.REVIEW:
            return self._record(message_id, Outcome.REVIEW, act, "", confidence, reason)
        place = self._gaz.place(place_id) if place_id else None
        if act is Action.NEW and place is None:
            return self._record(message_id, Outcome.REVIEW, Action.REVIEW, "", confidence,
                                f"no located place for a new incident; {reason}")
        if confidence < self._cfg.merge_threshold:
            return self._record(message_id, Outcome.REVIEW, Action.REVIEW, "", confidence,
                                f"confidence {confidence:.2f} below {self._cfg.merge_threshold}; {reason}")
        return self._merge(message_id, act, parsed, place, incident_id, confidence, reason)

    def route_to_review(self, message_id: str, reason: str) -> None:
        if message_id not in self.decisions:
            self._record(message_id, Outcome.REVIEW, Action.REVIEW, "", 0.0, reason)

    # ---------------------------------------------------------------- internals
    def _invalid_output(self, message_id: str, problem: str) -> dict:
        self._invalid[message_id] = self._invalid.get(message_id, 0) + 1
        if self._invalid[message_id] < MAX_INVALID_SUBMISSIONS:
            return {"ok": False, "error": problem, "retry": "fix the fields and call submit_triage again"}
        return self._record(message_id, Outcome.REVIEW, Action.REVIEW, "", 0.0,
                            f"invalid model output twice: {problem}")

    def _merge(self, message_id: str, act: Action, ex: Extraction, place, incident_id: str,
               confidence: float, reason: str) -> dict:
        self._merges += 1
        k = self._merges
        run_id = self._cfg.run_id
        if act is Action.LINK:
            # A link takes its place from the target incident. A place the model names must agree with it.
            known = self._steps.run(f"known-{message_id}", lambda attempt: {
                i.incident_id: i.place_id for i in self._incidents.all(run_id)})
            if incident_id not in known:
                return self._record(message_id, Outcome.REVIEW, Action.REVIEW, "", confidence,
                                    f"link target {incident_id or '(none)'} does not exist; {reason}")
            if place is not None and place.place_id != known[incident_id]:
                return self._record(message_id, Outcome.REVIEW, Action.REVIEW, "", confidence,
                                    f"place {place.place_id} does not match {incident_id}; {reason}")
        target = incident_id if act is Action.LINK else f"INC-{message_id}"

        def do(attempt: int) -> str:
            if act is Action.NEW:
                created = self._incidents.create(Incident(
                    target, run_id, place.place_id, place.name, place.lat, place.lon, (message_id,),
                    ex.people_count, ex.hazards, ex.needs, ex.urgency, confidence))
                outcome = Outcome.APPLIED if created else Outcome.DEDUPLICATED
            else:
                self._incidents.link(run_id, target, message_id, ex.people_count, ex.hazards, ex.needs, ex.urgency)
                outcome = Outcome.APPLIED
            self._log.append(LogEvent(run_id, f"decision:{message_id}", outcome, attempt, message_id,
                                      detail=reason, extra={"action": act.value, "incident_id": target,
                                                            "confidence": confidence, "language": ex.language}))
            self._chaos.maybe_fail(f"merge#{k}")      # after the write, before the checkpoint
            return outcome.value
        self._steps.run(f"merge-{message_id}", do)
        return self._decided(message_id, act, target, confidence, reason)

    def _record(self, message_id: str, outcome: Outcome, act: Action, incident_id: str,
                confidence: float, reason: str) -> dict:
        self._steps.run(f"decide-{message_id}", lambda attempt: self._log.append(LogEvent(
            self._cfg.run_id, f"decision:{message_id}", outcome, attempt, message_id, detail=reason,
            extra={"action": act.value, "incident_id": incident_id, "confidence": confidence})))
        return self._decided(message_id, act, incident_id, confidence, reason)

    def _decided(self, message_id: str, act: Action, incident_id: str, confidence: float, reason: str) -> dict:
        decision = {"decision": act.value, "incident_id": incident_id, "confidence": confidence, "reason": reason}
        self.decisions[message_id] = decision
        return {"ok": True, **decision}
