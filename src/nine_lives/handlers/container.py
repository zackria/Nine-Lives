"""Composition root: the only module that knows concrete classes (DIP).

Environment selects adapters, so the same workflow runs on AWS (DynamoDB + Bedrock) and offline
(in-memory + scripted model). The mode selects the step runner, key strategy and failure policy:
the application layer never branches on mode.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from ..application.dispatch_service import DispatchService
from ..application.exactly_once import ExactlyOnce
from ..application.pricing import PriceTable
from ..application.rules import NearestAvailableUnit, PriorityRules
from ..application.triage_desk import TriageDesk
from ..application.workflow import DropOnFailure, EscalateOnFailure, TriageDispatchWorkflow
from ..domain.idempotency import PerAttemptKey, SubjectActionKey
from ..domain.models import Mode, RunConfig
from ..infrastructure.chaos.seeded_chaos_policy import ChaosPlan, NoChaos, SeededChaosPolicy
from ..infrastructure.clock import SystemClock
from ..infrastructure.in_memory import InMemoryDispatchLedger, InMemoryIncidentStore, InMemoryRunLog
from ..infrastructure.json_sources import JsonGazetteer, JsonMessageSource, JsonUnitRoster, load_labels


def _data_dir() -> Path:
    if os.environ.get("NINE_LIVES_DATA_DIR"):
        return Path(os.environ["NINE_LIVES_DATA_DIR"])
    here = Path(__file__).resolve()
    for root in (here.parents[2], here.parents[3]):   # Lambda zip root, or repo root
        if (root / "data" / "messages.json").exists():
            return root / "data"
    raise FileNotFoundError("data/messages.json not found; set NINE_LIVES_DATA_DIR")


@dataclass(frozen=True)
class Settings:
    backend: str = "dynamodb"            # dynamodb | memory
    model: str = "bedrock"               # bedrock | scripted
    model_id: str = "us.anthropic.claude-haiku-4-5-20251001-v1:0"
    region: str = "us-east-1"
    incidents_table: str = "nine-lives-incidents"
    ledger_table: str = "nine-lives-dispatch-ledger"
    run_log_table: str = "nine-lives-run-log"
    max_turns: int = 8
    max_total_tokens: int = 20_000

    @classmethod
    def from_env(cls) -> "Settings":
        e = os.environ
        return cls(
            backend=e.get("NINE_LIVES_BACKEND", cls.backend),
            model=e.get("NINE_LIVES_MODEL", cls.model),
            model_id=e.get("NINE_LIVES_MODEL_ID", cls.model_id),
            region=e.get("AWS_REGION", e.get("AWS_DEFAULT_REGION", cls.region)),
            incidents_table=e.get("NINE_LIVES_INCIDENTS_TABLE", cls.incidents_table),
            ledger_table=e.get("NINE_LIVES_LEDGER_TABLE", cls.ledger_table),
            run_log_table=e.get("NINE_LIVES_RUN_LOG_TABLE", cls.run_log_table),
            max_turns=int(e.get("NINE_LIVES_MAX_TURNS", cls.max_turns)),
            max_total_tokens=int(e.get("NINE_LIVES_MAX_TOTAL_TOKENS", cls.max_total_tokens)),
        )


_MEMORY_STORES: dict[str, object] = {}   # shared across in-process invocations (local durable runner)


class Container:
    def __init__(self, settings: Settings):
        self.settings = settings

    # --- data -------------------------------------------------------------------------------
    @cached_property
    def messages(self) -> JsonMessageSource:
        return JsonMessageSource(_data_dir() / "messages.json")

    @cached_property
    def labels(self) -> dict[str, str]:
        return load_labels(_data_dir() / "labels.json")

    @cached_property
    def gazetteer(self) -> JsonGazetteer:
        return JsonGazetteer(_data_dir() / "gazetteer.json")

    @cached_property
    def units(self) -> JsonUnitRoster:
        return JsonUnitRoster(_data_dir() / "units.json")

    @cached_property
    def prices(self) -> PriceTable:
        return PriceTable.load(_data_dir() / "prices.json")

    # --- stores -----------------------------------------------------------------------------
    @cached_property
    def incidents(self):
        if self.settings.backend == "memory":
            return _MEMORY_STORES.setdefault("incidents", InMemoryIncidentStore())
        from ..infrastructure.dynamodb_incidents import DynamoDbIncidentStore
        return DynamoDbIncidentStore(self._dynamodb.Table(self.settings.incidents_table))

    @cached_property
    def ledger(self):
        if self.settings.backend == "memory":
            return _MEMORY_STORES.setdefault("ledger", InMemoryDispatchLedger())
        from ..infrastructure.dynamodb_ledger import DynamoDbDispatchLedger
        return DynamoDbDispatchLedger(self._dynamodb.Table(self.settings.ledger_table))

    @cached_property
    def run_log(self):
        if self.settings.backend == "memory":
            return _MEMORY_STORES.setdefault("run_log", InMemoryRunLog())
        from ..infrastructure.dynamodb_run_log import DynamoDbRunLog
        return DynamoDbRunLog(self._dynamodb.Table(self.settings.run_log_table))

    @cached_property
    def _dynamodb(self):
        import boto3
        return boto3.resource("dynamodb", region_name=self.settings.region)

    # --- model --------------------------------------------------------------------------------
    def base_model(self):
        if self.settings.model == "scripted":
            from ..agent.scripted_model import ScriptedTriageModel
            return ScriptedTriageModel(_data_dir() / "scripted_extractions.json")
        from ..agent.triage_agent import build_bedrock_model
        return build_bedrock_model(self.settings.model_id, self.settings.region)

    @property
    def model_id(self) -> str:
        return "scripted" if self.settings.model == "scripted" else self.settings.model_id

    # --- per run ------------------------------------------------------------------------------
    def workflow(self, config: RunConfig, ctx) -> TriageDispatchWorkflow:
        from ..agent.durable_model import CallCounter, DurableModel
        from ..agent.triage_agent import StrandsTriageAgent
        from ..infrastructure.durable_approval_gate import DurableApprovalGate
        from ..infrastructure.durable_step_runner import DurableStepRunner
        from ..infrastructure.naive_approval_gate import NaiveApprovalGate
        from ..infrastructure.naive_step_runner import NaiveStepRunner

        protected = config.mode is Mode.PROTECTED
        steps = DurableStepRunner(ctx) if protected else NaiveStepRunner()
        keys = SubjectActionKey() if protected else PerAttemptKey()
        failures = (EscalateOnFailure if protected else DropOnFailure)(self.run_log, config.run_id)
        chaos = SeededChaosPolicy(ChaosPlan.build(config.seed), self.run_log, config.run_id) if config.chaos \
            else NoChaos()

        desk = TriageDesk(config, self.gazetteer, self.incidents, steps, self.run_log, chaos)
        base, counter = self.base_model(), CallCounter()
        agent = StrandsTriageAgent(
            lambda message_id: DurableModel(base, steps, self.run_log, chaos, config.run_id, message_id, counter),
            desk, self.settings.max_turns, self.settings.max_total_tokens)
        dispatcher = DispatchService(self.ledger, ExactlyOnce(keys, self.run_log, chaos), SystemClock())
        # A human approves every dispatch in both modes (NFR-4). Protected suspends on a durable callback
        # (no compute while waiting); naive blocks and polls, paying for the wait.
        approvals = DurableApprovalGate(ctx, steps, config.approval_timeout_seconds) if protected \
            else NaiveApprovalGate(self.run_log, config.run_id, config.approval_timeout_seconds)
        return TriageDispatchWorkflow(config, self.messages, desk, agent, self.incidents, self.units,
                                      NearestAvailableUnit(PriorityRules()), approvals, dispatcher, steps,
                                      self.run_log, chaos, failures)
