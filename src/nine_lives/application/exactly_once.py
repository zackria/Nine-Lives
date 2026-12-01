"""exactly_once: make any side-effecting call safe to retry. (FR-8, FR-17; reads in one sitting, NFR-11)

Durable steps run *at least once*: if the process dies after a side effect but before the step's
checkpoint is written, the step runs again on replay. This wrapper closes that window:

  1. derive an idempotency key from stable inputs (run, subject, action) - never from time/attempt;
  2. hand the key to the side-effect sink, which must enforce it atomically
     (DynamoDB conditional put, a payment API's Idempotency-Key header, ...);
  3. a repeat attempt raises DuplicateEffect in the sink and becomes a logged no-op.

Usage on any Strands tool (three steps, see README):

    guard = ExactlyOnce(SubjectActionKey(), run_log, chaos)
    @tool
    @exactly_once(guard, action="send_email", subject_arg="user_id", run_id=lambda: RUN_ID)
    def send_email(user_id: str, body: str, *, idempotency_key: str) -> str:
        mailer.send(user_id, body, idempotency_key=idempotency_key)   # sink enforces the key
"""
from __future__ import annotations

import functools
from dataclasses import dataclass
from typing import Callable

from ..domain.errors import DuplicateEffect
from ..domain.idempotency import IdempotencyKeyStrategy
from ..domain.models import LogEvent, Outcome
from ..domain.ports import ChaosPolicy, RunLog


@dataclass(frozen=True)
class EffectOutcome:
    outcome: Outcome
    key: str


class ExactlyOnce:
    def __init__(self, keys: IdempotencyKeyStrategy, log: RunLog, chaos: ChaosPolicy | None = None):
        self._keys, self._log, self._chaos = keys, log, chaos

    def execute(self, *, run_id: str, subject_id: str, action: str, attempt: int,
                effect: Callable[[str], None], chaos_point: str | None = None) -> EffectOutcome:
        key = self._keys.key(run_id, subject_id, action)
        try:
            effect(key)
            outcome = Outcome.APPLIED
        except DuplicateEffect:
            outcome = Outcome.DEDUPLICATED
        self._log.append(LogEvent(run_id=run_id, step=f"{action}:{subject_id}", outcome=outcome,
                                  attempt=attempt, subject=subject_id, detail=key))
        if self._chaos:
            # The dangerous window: effect done, checkpoint not yet written.
            self._chaos.maybe_fail(chaos_point or f"{action}:{subject_id}")
        return EffectOutcome(outcome, key)


def exactly_once(guard: ExactlyOnce, *, action: str, subject_arg: str,
                 run_id: Callable[[], str], attempt: Callable[[], int] = lambda: 1):
    """Decorator form. The wrapped function receives `idempotency_key=` and must pass it to its sink."""
    def decorate(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            subject = str(kwargs[subject_arg])
            result: dict = {}

            def effect(key: str) -> None:
                result["value"] = fn(*args, idempotency_key=key, **kwargs)

            out = guard.execute(run_id=run_id(), subject_id=subject, action=action,
                                attempt=attempt(), effect=effect)
            return result.get("value", f"{action} for {subject} already applied ({out.outcome.value})")
        return wrapper
    return decorate
