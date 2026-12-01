"""The Nine Lives triage agent (FR-2, FR-4, FR-16). Implements the domain TriageAgent port."""
from __future__ import annotations

from typing import Callable

from strands import Agent
from strands.models.model import Model
from strands.tools.executors import SequentialToolExecutor

from ..application.triage_desk import TriageDesk
from ..domain.models import HAZARDS, LANGUAGES, NEEDS, URGENCY_LEVELS, Message
from .tools import build_tools

SYSTEM_PROMPT = f"""You triage rescue requests during a flood in the fictional town of Calder Bay.
Messages arrive in English, Spanish or Vietnamese and are often messy, misspelled or repeated.

For each message:
1. If it is not a request for rescue or help (prayers, news, ads, questions), call submit_triage with action "spam".
2. Otherwise extract the location text exactly as written and call geocode.
3. If geocode cannot find it, call submit_triage with action "review".
4. If it is found, call find_open_incidents with its lat and lon.
5. Call submit_triage once:
   - "link" with incident_id when an open incident has the same place_id: same household, even if the
     language, spelling or people count differ;
   - "new" with place_id when no open incident has that place_id. A different house number is a different household;
   - "review" when you are unsure. Never guess a merge.

Field rules: people_count is an integer (0 if unknown); needs from {list(NEEDS)}; hazards from {list(HAZARDS)};
language from {list(LANGUAGES)}; urgency from {list(URGENCY_LEVELS)}; confidence from 0 to 1.
Use only the tools. One tool call at a time. Be brief."""


def prompt_for(message: Message) -> str:
    return (f"Message ID: {message.message_id}\nSource: {message.source}\nPosted: {message.posted_at}\n"
            f"Text: {message.text}\n\nTriage this message.")


class StrandsTriageAgent:
    """A fresh, small conversation per message keeps context short and replay deterministic."""

    def __init__(self, model_for: Callable[[str], Model], desk: TriageDesk, max_turns: int = 8,
                 max_total_tokens: int = 20_000):
        self._model_for, self._desk = model_for, desk
        self._limits = {"turns": max_turns, "total_tokens": max_total_tokens}

    def run(self, message: Message) -> str:
        agent = Agent(
            model=self._model_for(message.message_id),
            tools=build_tools(self._desk, message.message_id),
            system_prompt=SYSTEM_PROMPT,
            callback_handler=None,
            # Sequential is required: the concurrent executor swallows durable suspension signals,
            # and a deterministic tool order keeps replay step ids stable.
            tool_executor=SequentialToolExecutor(),
        )
        return str(agent(prompt_for(message), limits=self._limits)).strip()


def build_bedrock_model(model_id: str, region: str, max_tokens: int = 1024) -> Model:
    from strands.models.bedrock import BedrockModel
    return BedrockModel(model_id=model_id, region_name=region, max_tokens=max_tokens)
