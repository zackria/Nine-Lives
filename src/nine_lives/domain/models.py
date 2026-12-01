"""Domain entities and value objects for rescue triage and dispatch. Pure Python: no AWS, no Strands."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum


class Mode(str, Enum):
    NAIVE = "naive"          # no durability, no idempotency: failures drop work, retries repeat dispatches
    PROTECTED = "protected"  # durable steps + incident-id idempotency key + conditional write


class Outcome(str, Enum):
    APPLIED = "applied"              # side effect performed (incident created, unit dispatched)
    DEDUPLICATED = "deduplicated"    # repeat attempt became a logged no-op
    FAILED = "failed"                # work dropped (naive mode)
    ESCALATED = "escalated"          # handed to a human (timeout, exhausted retries)
    REVIEW = "review"                # message sent to the human review queue
    SPAM = "spam"                    # message is not a rescue request
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    CHAOS = "chaos"                  # an injected failure fired here
    OK = "ok"                        # non-side-effect step finished (model call, lookup)


class Action(str, Enum):
    NEW = "new"
    LINK = "link"
    REVIEW = "review"
    SPAM = "spam"


URGENCY_LEVELS = ("low", "medium", "high", "critical")
HAZARDS = ("rising_water", "swift_water", "trapped", "medical", "children", "elderly", "mobility", "no_power")
NEEDS = ("boat", "evacuation", "medical", "supplies")
LANGUAGES = ("en", "es", "vi", "other")


@dataclass(frozen=True)
class Message:
    message_id: str
    text: str
    source: str
    posted_at: str


@dataclass(frozen=True)
class Place:
    place_id: str
    name: str
    lat: float
    lon: float


@dataclass(frozen=True)
class GeoMatch:
    place: Place
    confidence: float


@dataclass(frozen=True)
class Unit:
    unit_id: str
    name: str
    lat: float
    lon: float
    capacity: int


@dataclass(frozen=True)
class Extraction:
    """What the agent extracted from one message, validated against a fixed schema (FR-2)."""
    location_text: str
    people_count: int
    needs: tuple[str, ...]
    hazards: tuple[str, ...]
    language: str
    urgency: str

    @classmethod
    def parse(cls, raw: dict) -> "Extraction":
        """Validate untrusted model output. Raises ValueError with every problem found."""
        problems = []
        people = raw.get("people_count")
        if not isinstance(people, int) or isinstance(people, bool) or not 0 <= people <= 500:
            problems.append("people_count must be an integer from 0 to 500")
        needs = tuple(raw.get("needs") or ())
        hazards = tuple(raw.get("hazards") or ())
        if not set(needs) <= set(NEEDS):
            problems.append(f"needs must be from {list(NEEDS)}")
        if not set(hazards) <= set(HAZARDS):
            problems.append(f"hazards must be from {list(HAZARDS)}")
        if raw.get("language") not in LANGUAGES:
            problems.append(f"language must be one of {list(LANGUAGES)}")
        if raw.get("urgency") not in URGENCY_LEVELS:
            problems.append(f"urgency must be one of {list(URGENCY_LEVELS)}")
        location = raw.get("location_text")
        if not isinstance(location, str):
            problems.append("location_text must be a string")
        if problems:
            raise ValueError("; ".join(problems))
        return cls(location.strip(), people, tuple(sorted(set(needs))), tuple(sorted(set(hazards))),
                   raw["language"], raw["urgency"])


@dataclass(frozen=True)
class Incident:
    incident_id: str
    run_id: str
    place_id: str
    location_text: str
    lat: float
    lon: float
    message_ids: tuple[str, ...]
    people_count: int
    hazards: tuple[str, ...]
    needs: tuple[str, ...]
    urgency: str
    merge_confidence: float

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Incident":
        return cls(d["incident_id"], d["run_id"], d["place_id"], d["location_text"], float(d["lat"]),
                   float(d["lon"]), tuple(d["message_ids"]), int(d["people_count"]), tuple(d["hazards"]),
                   tuple(d["needs"]), d["urgency"], float(d["merge_confidence"]))


@dataclass(frozen=True)
class Proposal:
    incident_id: str
    unit_id: str
    priority: int
    distance_km: float
    summary: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class DispatchEntry:
    """One row in dispatch-ledger == one unit sent (mock)."""
    dispatch_key: str
    run_id: str
    incident_id: str
    unit_id: str
    approved_by: str
    attempt: int
    dispatched_at: str


@dataclass(frozen=True)
class RunConfig:
    run_id: str
    mode: Mode = Mode.PROTECTED
    seed: int = 9
    chaos: bool = True
    merge_threshold: float = 0.7
    approval_timeout_seconds: int = 3600

    @classmethod
    def from_event(cls, event: dict) -> "RunConfig":
        return cls(
            run_id=str(event["run_id"]),
            mode=Mode(event.get("mode", Mode.PROTECTED.value)),
            seed=int(event.get("seed", 9)),
            chaos=bool(event.get("chaos", True)),
            merge_threshold=float(event.get("merge_threshold", 0.7)),
            approval_timeout_seconds=int(event.get("approval_timeout_seconds", 3600)),
        )

    def to_event(self) -> dict:
        return {"run_id": self.run_id, "mode": self.mode.value, "seed": self.seed, "chaos": self.chaos,
                "merge_threshold": self.merge_threshold, "approval_timeout_seconds": self.approval_timeout_seconds}


@dataclass(frozen=True)
class LogEvent:
    """One row in run-log: every message, decision, proposal, approval and dispatch attempt (FR-12)."""
    run_id: str
    step: str
    outcome: Outcome
    attempt: int = 1
    subject: str = ""            # message id or incident id
    tokens_in: int = 0
    tokens_out: int = 0
    detail: str = ""
    extra: dict = field(default_factory=dict)
