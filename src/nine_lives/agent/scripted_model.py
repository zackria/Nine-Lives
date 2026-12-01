"""ScriptedTriageModel: a deterministic, offline Strands Model for tests and no-network rehearsal.

Extraction comes from a fixture (data/scripted_extractions.json): what a reader would pull from each
message. Merge decisions are made only from tool results (geocode place, open incidents), never from
labels, so the merge logic is exercised for real. Decisions follow from the conversation, so replay
behaves identically. Never used for the real demo, which runs on Amazon Bedrock.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from strands.models.model import Model

MESSAGE_ID = re.compile(r"Message ID: (\S+)")


class ScriptedTriageModel(Model):
    def __init__(self, extractions_path: str | Path):
        self._extractions = json.loads(Path(extractions_path).read_text())["extractions"]
        self._config = {"model_id": "scripted"}

    def update_config(self, **model_config: Any) -> None:
        self._config.update(model_config)

    def get_config(self) -> Any:
        return self._config

    async def structured_output(self, output_model, prompt, system_prompt=None, **kwargs):
        raise NotImplementedError("scripted model has no structured output")

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        message_id = _message_id(messages)
        ex = self._extractions[message_id]
        results = _tool_results(messages)
        turn = sum(1 for m in messages if m["role"] == "assistant")
        yield {"messageStart": {"role": "assistant"}}
        call = _next_call(ex, results)
        if call is None:
            yield {"contentBlockDelta": {"delta": {"text": f"{message_id}: {results['submit_triage']['decision']}"}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "end_turn"}}
        else:
            name, args = call
            yield {"contentBlockStart": {"start": {"toolUse": {"toolUseId": f"{name}-{message_id}-{turn}",
                                                               "name": name}}}}
            yield {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(args)}}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "tool_use"}}
        yield _usage(messages, 40 if call else 12)


def _next_call(ex: dict, results: dict) -> tuple[str, dict] | None:
    submitted = results.get("submit_triage")
    if submitted and submitted.get("ok"):
        return None
    fields = {k: ex[k] for k in ("location_text", "people_count", "needs", "hazards", "language", "urgency")}
    if not ex["is_request"]:
        return "submit_triage", {**fields, "action": "spam", "confidence": 0.95, "reason": "not a rescue request"}
    if not ex["location_text"]:
        return "submit_triage", {**fields, "action": "review", "confidence": 0.2, "reason": "no location given"}
    geo = results.get("geocode")
    if geo is None:
        return "geocode", {"location_text": ex["location_text"]}
    if not geo["found"]:
        return "submit_triage", {**fields, "action": "review", "confidence": 0.3,
                                 "reason": "location could not be found in the gazetteer"}
    nearby = results.get("find_open_incidents")
    if nearby is None:
        return "find_open_incidents", {"lat": geo["lat"], "lon": geo["lon"]}
    same = [i for i in nearby if i["place_id"] == geo["place_id"]]
    if same:
        return "submit_triage", {**fields, "action": "link", "place_id": geo["place_id"],
                                 "incident_id": same[0]["incident_id"], "confidence": 0.93,
                                 "reason": f"same place as {same[0]['incident_id']}"}
    return "submit_triage", {**fields, "action": "new", "place_id": geo["place_id"], "confidence": 0.9,
                             "reason": "no open incident at this place"}


def _message_id(messages) -> str:
    first = next(c["text"] for m in messages if m["role"] == "user" for c in m["content"] if "text" in c)
    return MESSAGE_ID.search(first).group(1)


def _tool_results(messages) -> dict:
    """Latest parsed result per tool name."""
    names = {c["toolUse"]["toolUseId"]: c["toolUse"]["name"]
             for m in messages if m["role"] == "assistant" for c in m["content"] if "toolUse" in c}
    results = {}
    for m in messages:
        for c in m["content"]:
            if "toolResult" in c:
                text = next((x["text"] for x in c["toolResult"]["content"] if "text" in x), "null")
                results[names[c["toolResult"]["toolUseId"]]] = json.loads(text)
    return results


def _usage(messages, out_tokens: int) -> dict:
    tokens_in = len(json.dumps(messages, default=str)) // 4
    return {"metadata": {"usage": {"inputTokens": tokens_in, "outputTokens": out_tokens,
                                   "totalTokens": tokens_in + out_tokens}, "metrics": {"latencyMs": 1}}}
