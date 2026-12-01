"""dispatch-ledger adapter. The conditional put on the incident's key IS the exactly-once guarantee (FR-8)."""
from __future__ import annotations

from boto3.dynamodb.conditions import Attr

from ..domain.errors import DuplicateEffect
from ..domain.models import DispatchEntry


class DynamoDbDispatchLedger:
    def __init__(self, table):
        self._table = table   # boto3 dynamodb Table resource

    def apply(self, entry: DispatchEntry) -> None:
        try:
            self._table.put_item(
                Item={"dispatch_key": entry.dispatch_key, "run_id": entry.run_id, "incident_id": entry.incident_id,
                      "unit_id": entry.unit_id, "approved_by": entry.approved_by, "attempt": entry.attempt,
                      "dispatched_at": entry.dispatched_at},
                ConditionExpression="attribute_not_exists(dispatch_key)",
            )
        except self._table.meta.client.exceptions.ConditionalCheckFailedException as exc:
            raise DuplicateEffect(entry.dispatch_key) from exc

    def entries(self, run_id: str) -> list[DispatchEntry]:
        items = _scan(self._table, run_id)
        rows = [DispatchEntry(i["dispatch_key"], i["run_id"], i["incident_id"], i["unit_id"], i["approved_by"],
                              int(i["attempt"]), i["dispatched_at"]) for i in items]
        return sorted(rows, key=lambda e: e.dispatched_at)


def _scan(table, run_id: str) -> list[dict]:
    items, kwargs = [], {"FilterExpression": Attr("run_id").eq(run_id), "ConsistentRead": True}
    while True:
        page = table.scan(**kwargs)
        items += page.get("Items", [])
        if "LastEvaluatedKey" not in page:
            return items
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
