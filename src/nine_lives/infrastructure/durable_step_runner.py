"""StepRunner over the Lambda durable execution SDK (FR-2): every unit of work is a checkpoint."""
from __future__ import annotations

from typing import Callable

from aws_durable_execution_sdk_python import DurableContext
from aws_durable_execution_sdk_python.config import Duration, StepConfig
from aws_durable_execution_sdk_python.retries import RetryDecision


MAX_ATTEMPTS = 4


def retry_strategy(error: Exception, attempts_made: int) -> RetryDecision:
    """Retry any failure (injected or transient) after 1s, up to MAX_ATTEMPTS."""
    if attempts_made < MAX_ATTEMPTS:
        return RetryDecision.retry(Duration.from_seconds(1))
    return RetryDecision.no_retry()


class DurableStepRunner:
    def __init__(self, ctx: DurableContext):
        self._ctx = ctx
        self._config = StepConfig(retry_strategy=retry_strategy)

    def run[T](self, name: str, fn: Callable[[int], T]) -> T:
        return self._ctx.step(lambda step_ctx: fn(step_ctx.attempt), name=name, config=self._config)
