"""run-log adapter. pk=run_id, sk=seq ("<ns>-<rand>" for events, "marker#..." for fire-once claims)."""
from __future__ import annotations

import json
import time
import uuid

from boto3.dynamodb.conditions import Key

from ..domain.models import LogEvent, Outcome

MARKER_PREFIX = "marker#"


class DynamoDbRunLog:
    def __init__(self, table):
        self._table = table

    def append(self, event: LogEvent) -> None:
        self._table.put_item(Item={
            "run_id": event.run_id, "seq": f"{time.time_ns():020d}-{uuid.uuid4().hex[:6]}",
            "step": event.step, "outcome": event.outcome.value, "attempt": event.attempt,
            "subject": event.subject, "tokens_in": event.tokens_in, "tokens_out": event.tokens_out,
            "detail": event.detail, "extra": json.dumps(event.extra),
        })

    def events(self, run_id: str) -> list[LogEvent]:
        items, kwargs = [], {"KeyConditionExpression": Key("run_id").eq(run_id) & Key("seq").lt(MARKER_PREFIX),
                             "ConsistentRead": True}
        while True:
            page = self._table.query(**kwargs)
            items += page.get("Items", [])
            if "LastEvaluatedKey" not in page:
                break
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        return [LogEvent(run_id=i["run_id"], step=i["step"], outcome=Outcome(i["outcome"]),
                         attempt=int(i.get("attempt", 1)), subject=i.get("subject", ""),
                         tokens_in=int(i.get("tokens_in", 0)), tokens_out=int(i.get("tokens_out", 0)),
                         detail=i.get("detail", ""), extra=json.loads(i.get("extra", "{}")))
                for i in items]

    def claim_once(self, run_id: str, marker: str) -> bool:
        try:
            self._table.put_item(Item={"run_id": run_id, "seq": MARKER_PREFIX + marker},
                                 ConditionExpression="attribute_not_exists(seq)")
            return True
        except self._table.meta.client.exceptions.ConditionalCheckFailedException:
            return False
