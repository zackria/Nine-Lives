"""DurableModel: a Strands Model decorator that turns every model call into a checkpointed step.

On replay the step returns the recorded response, so finished model calls are never re-billed (AC-4).
Decorator pattern: wraps any Strands Model (Bedrock, scripted, ...) without changing it (OCP).
"""
from __future__ import annotations

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any, AsyncIterable

from strands.models.model import Model

from ..domain.models import LogEvent, Outcome
from ..domain.ports import ChaosPolicy, RunLog, StepRunner


class CallCounter:
    """Counts model calls across every agent in a run, so chaos points ("model#7") stay deterministic."""

    def __init__(self):
        self.value = 0

    def next(self) -> int:
        self.value += 1
        return self.value


class DurableModel(Model):
    def __init__(self, inner: Model, steps: StepRunner, log: RunLog, chaos: ChaosPolicy, run_id: str,
                 prefix: str = "", counter: CallCounter | None = None):
        self._inner, self._steps, self._log, self._chaos, self._run_id = inner, steps, log, chaos, run_id
        self._prefix = f"{prefix}-" if prefix else ""
        self._counter = counter or CallCounter()
        self._calls = 0

    # --- configuration is the inner model's -------------------------------------------------
    def update_config(self, **model_config: Any) -> None:
        self._inner.update_config(**model_config)

    def get_config(self) -> Any:
        return self._inner.get_config()

    def structured_output(self, output_model, prompt, system_prompt=None, **kwargs):
        return self._inner.structured_output(output_model, prompt, system_prompt=system_prompt, **kwargs)

    # --- the durable part --------------------------------------------------------------------
    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs) -> AsyncIterable:
        self._calls += 1
        n, k = self._calls, self._counter.next()
        name = f"model-{self._prefix}{n}"

        def call_model(attempt: int) -> list[dict]:
            events = _coalesce(_jsonable(_drain(self._inner, messages, tool_specs, system_prompt, kwargs)))
            usage = next((e["metadata"].get("usage", {}) for e in events if "metadata" in e), {})
            self._log.append(LogEvent(run_id=self._run_id, step=name, outcome=Outcome.OK, attempt=attempt,
                                      tokens_in=int(usage.get("inputTokens", 0)),
                                      tokens_out=int(usage.get("outputTokens", 0)),
                                      extra={"model_id": _model_id(self._inner)}))
            return events

        events = self._steps.run(name, call_model)
        # Crash *after* the model call was checkpointed: replay must not pay for it again.
        self._steps.run(f"{name}-after", lambda attempt: self._chaos.maybe_fail(f"model#{k}"))
        for event in events:
            yield event


def _model_id(model: Model) -> str:
    config = model.get_config()
    return str(config.get("model_id", "") if isinstance(config, dict) else getattr(config, "model_id", ""))


def _drain(model: Model, messages, tool_specs, system_prompt, kwargs) -> list[dict]:
    """Run the inner async stream to completion on a private loop (we are inside Strands' loop)."""
    async def collect():
        return [e async for e in model.stream(messages, tool_specs, system_prompt, **kwargs)]
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, collect()).result()


def _jsonable(events: list[dict]) -> list[dict]:
    return json.loads(json.dumps(events, default=str))


def _coalesce(events: list[dict]) -> list[dict]:
    """Merge consecutive text / tool-input deltas so checkpoints stay small."""
    out: list[dict] = []
    for e in events:
        delta = e.get("contentBlockDelta", {}).get("delta", {})
        prev = out[-1].get("contentBlockDelta", {}).get("delta", {}) if out else {}
        if "text" in delta and "text" in prev:
            prev["text"] += delta["text"]
        elif "toolUse" in delta and "toolUse" in prev:
            prev["toolUse"]["input"] += delta["toolUse"].get("input", "")
        else:
            out.append(e)
    return out
