"""Seeded chaos (FR-11): nine failures per run across model calls, geocoding, merges, dispatches and the
approval wait, reproducible by seed.

Points are named by kind and occurrence ("dispatch#2" = the second dispatch). Occurrences are counted
outside steps, so they replay identically. Each selected point fires exactly once per run: a
conditional marker in the run-log survives process death and replay, so the retry is a clean attempt.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass

from ...domain.errors import InjectedFailure
from ...domain.models import LogEvent, Outcome
from ...domain.ports import RunLog

FAILURES_PER_RUN = 9
# (candidate points, how many to pick). Ranges stay within what every run is guaranteed to reach.
QUOTA = (
    ([f"model#{k}" for k in range(1, 21)], 2),
    ([f"geocode#{k}" for k in range(1, 13)], 1),
    ([f"merge#{k}" for k in range(1, 13)], 2),
    ([f"dispatch#{k}" for k in range(1, 4)], 2),
    ([f"approval-submit#{k}" for k in range(1, 4)] + [f"approval-resume#{k}" for k in range(1, 4)], 2),
)


@dataclass(frozen=True)
class ChaosPlan:
    points: tuple[str, ...]

    @classmethod
    def build(cls, seed: int, n: int = FAILURES_PER_RUN) -> "ChaosPlan":
        chosen: list[str] = []
        for candidates, k in QUOTA:
            chosen += _seeded_order(seed, candidates)[:k]
        return cls(tuple(chosen[:n]))


def _seeded_order(seed: int, items: list[str]) -> list[str]:
    """Deterministic, seed-dependent ordering: rank each item by SHA-256(seed:item).

    The same seed always yields the same chaos schedule (reproducible runs), different seeds yield
    different schedules, and no random-number generator is involved. This only decides *which
    steps fail*; it never produces keys, identifiers or decisions.
    """
    return sorted(items, key=lambda item: hashlib.sha256(f"{seed}:{item}".encode()).hexdigest())


class SeededChaosPolicy:
    def __init__(self, plan: ChaosPlan, log: RunLog, run_id: str):
        self.plan, self._log, self._run_id = plan, log, run_id

    def maybe_fail(self, point: str) -> None:
        if point in self.plan.points and self._log.claim_once(self._run_id, f"chaos#{point}"):
            self._log.append(LogEvent(run_id=self._run_id, step=f"chaos:{point}", outcome=Outcome.CHAOS,
                                      detail="injected failure after work, before checkpoint"))
            raise InjectedFailure(point)


class NoChaos:
    plan = ChaosPlan(())

    def maybe_fail(self, point: str) -> None:
        del point  # the no-op policy never fails
