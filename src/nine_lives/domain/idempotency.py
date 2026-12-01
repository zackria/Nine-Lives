"""Idempotency key strategies (OCP: swap strategy, never edit the service)."""
from __future__ import annotations

import uuid
from typing import Protocol


class IdempotencyKeyStrategy(Protocol):
    def key(self, run_id: str, subject_id: str, action: str) -> str: ...


class SubjectActionKey:
    """Protected mode: the same (run, incident, action) always yields the same key."""

    def key(self, run_id: str, subject_id: str, action: str) -> str:
        return f"{run_id}#{subject_id}#{action}"


class PerAttemptKey:
    """Naive mode: a fresh key every attempt, so a retried side effect lands twice."""

    def key(self, run_id: str, subject_id: str, action: str) -> str:
        return f"{run_id}#{subject_id}#{action}#{uuid.uuid4().hex[:8]}"
