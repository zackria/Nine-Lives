"""DispatchService: the single place a rescue unit is sent (mock). SRP: one dispatch, nothing else."""
from __future__ import annotations

from ..domain.models import DispatchEntry
from ..domain.ports import Clock, DispatchLedger
from .exactly_once import ExactlyOnce


class DispatchService:
    ACTION = "dispatch"

    def __init__(self, ledger: DispatchLedger, guard: ExactlyOnce, clock: Clock):
        self._ledger, self._guard, self._clock = ledger, guard, clock

    def dispatch(self, run_id: str, incident_id: str, unit_id: str, approved_by: str, attempt: int,
                 chaos_point: str) -> dict:
        def effect(key: str) -> None:
            self._ledger.apply(DispatchEntry(key, run_id, incident_id, unit_id, approved_by, attempt,
                                             self._clock.now_iso()))

        out = self._guard.execute(run_id=run_id, subject_id=incident_id, action=self.ACTION, attempt=attempt,
                                  effect=effect, chaos_point=chaos_point)
        return {"incident_id": incident_id, "unit_id": unit_id, "outcome": out.outcome.value, "key": out.key}
