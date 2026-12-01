"""NaiveStepRunner (FR-10): the baseline without durability.

Nothing is checkpointed. A failure in most steps propagates and the work item is dropped. Dispatch
calls use the common "retry on error" loop, which re-sends a unit when the failure happened after
the send: the classic duplicate.
"""
from __future__ import annotations

from typing import Callable

RETRIED_PREFIXES = ("dispatch-",)
NAIVE_ATTEMPTS = 2


class NaiveStepRunner:
    def run[T](self, name: str, fn: Callable[[int], T]) -> T:
        attempts = NAIVE_ATTEMPTS if name.startswith(RETRIED_PREFIXES) else 1
        for attempt in range(1, attempts + 1):
            try:
                return fn(attempt)
            except Exception:
                if attempt == attempts:
                    raise
        raise AssertionError("unreachable")   # pragma: no cover
