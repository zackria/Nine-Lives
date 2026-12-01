"""incidents adapter. Create is conditional; links store per-message facts in maps, so repeats are no-ops."""
from __future__ import annotations

from decimal import Decimal

from ..domain.models import Incident
from .dynamodb_ledger import _scan
from .in_memory import merge_facts


class DynamoDbIncidentStore:
    def __init__(self, table):
        self._table = table

    @staticmethod
    def _key(run_id: str, incident_id: str) -> str:
        return f"{run_id}#{incident_id}"

    def create(self, incident: Incident) -> bool:
        m = incident.message_ids[0]
        try:
            self._table.put_item(
                Item={"incident_key": self._key(incident.run_id, incident.incident_id),
                      "incident_id": incident.incident_id, "run_id": incident.run_id, "place_id": incident.place_id,
                      "location_text": incident.location_text, "lat": Decimal(str(incident.lat)),
                      "lon": Decimal(str(incident.lon)), "merge_confidence": Decimal(str(incident.merge_confidence)),
                      "facts": {m: _fact(incident.people_count, incident.hazards, incident.needs, incident.urgency)}},
                ConditionExpression="attribute_not_exists(incident_key)",
            )
            return True
        except self._table.meta.client.exceptions.ConditionalCheckFailedException:
            return False

    def link(self, run_id: str, incident_id: str, message_id: str, people: int, hazards: tuple[str, ...],
             needs: tuple[str, ...], urgency: str) -> None:
        self._table.update_item(
            Key={"incident_key": self._key(run_id, incident_id)},
            UpdateExpression="SET facts.#m = :f",
            ExpressionAttributeNames={"#m": message_id},
            ExpressionAttributeValues={":f": _fact(people, hazards, needs, urgency)},
            ConditionExpression="attribute_exists(incident_key)",
        )

    def all(self, run_id: str) -> list[Incident]:
        incidents = []
        for i in sorted(_scan(self._table, run_id), key=lambda x: x["incident_id"]):
            base = Incident(i["incident_id"], i["run_id"], i["place_id"], i["location_text"], float(i["lat"]),
                            float(i["lon"]), (), 0, (), (), "low", float(i["merge_confidence"]))
            facts = {m: (int(f["people"]), tuple(f["hazards"]), tuple(f["needs"]), f["urgency"])
                     for m, f in i["facts"].items()}
            incidents.append(merge_facts(base, facts))
        return incidents


def _fact(people: int, hazards, needs, urgency: str) -> dict:
    return {"people": people, "hazards": list(hazards), "needs": list(needs), "urgency": urgency}
