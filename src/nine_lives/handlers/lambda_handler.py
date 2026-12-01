"""Lambda durable function entry point (FR-9).

Event: {"run_id": "...", "mode": "protected"|"naive", "seed": 9, "chaos": true}
"""
from __future__ import annotations

import logging

from aws_durable_execution_sdk_python import DurableContext, durable_execution

from ..domain.models import RunConfig
from .container import Container, Settings

logging.getLogger().setLevel(logging.INFO)
container = Container(Settings.from_env())   # reused across warm invocations


@durable_execution
def handler(event: dict, context: DurableContext) -> dict:
    config = RunConfig.from_event(event)
    context.logger.info("nine-lives run %s mode=%s seed=%s chaos=%s",
                        config.run_id, config.mode.value, config.seed, config.chaos)
    return container.workflow(config, context).run()
