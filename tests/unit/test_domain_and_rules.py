"""Pure domain, rules and gazetteer: no AWS, no Strands."""
from pathlib import Path

import pytest

from nine_lives.application.rules import NearestAvailableUnit, PriorityRules
from nine_lives.domain.geo import distance_km
from nine_lives.domain.idempotency import PerAttemptKey, SubjectActionKey
from nine_lives.domain.models import Extraction, Incident, Mode, Proposal, RunConfig, Unit
from nine_lives.infrastructure.json_sources import JsonGazetteer, JsonMessageSource, JsonUnitRoster, load_labels, normalise

DATA = Path(__file__).resolve().parents[2] / "data"
VALID = {"location_text": " 1420 Bayou Lane ", "people_count": 5, "needs": ["boat", "boat"],
         "hazards": ["trapped", "children"], "language": "en", "urgency": "critical"}


def incident(iid="INC-1", hazards=(), people=1, urgency="low", lat=29.76, lon=-95.37):
    return Incident(iid, "r", "P01", "somewhere", lat, lon, ("M01",), people, hazards, (), urgency, 0.9)


# ------------------------------------------------------------------ extraction schema (FR-2)
def test_extraction_parses_and_normalises():
    ex = Extraction.parse(VALID)
    assert ex.location_text == "1420 Bayou Lane"
    assert ex.needs == ("boat",)
    assert ex.hazards == ("children", "trapped")


@pytest.mark.parametrize("field, value", [
    ("people_count", "five"), ("people_count", True), ("people_count", -1), ("needs", ["helicopter"]),
    ("hazards", ["lava"]), ("language", "fr"), ("urgency", "urgent"), ("location_text", None),
])
def test_extraction_rejects_bad_fields(field, value):
    with pytest.raises(ValueError):
        Extraction.parse({**VALID, field: value})


def test_run_config_round_trips_through_event():
    cfg = RunConfig(run_id="r1", mode=Mode.NAIVE, seed=4, chaos=False, merge_threshold=0.8, approval_timeout_seconds=60)
    assert RunConfig.from_event(cfg.to_event()) == cfg
    assert RunConfig.from_event({"run_id": "r2"}).mode is Mode.PROTECTED


def test_incident_round_trips_through_dict():
    inc = incident(hazards=("trapped",), people=3)
    assert Incident.from_dict(inc.to_dict()) == inc


def test_distance_km_is_symmetric_and_zero_at_origin():
    assert distance_km(29.76, -95.37, 29.76, -95.37) == 0
    d = distance_km(29.76, -95.37, 29.77, -95.36)
    assert d == pytest.approx(distance_km(29.77, -95.36, 29.76, -95.37))
    assert 1.0 < d < 1.6


def test_key_strategies():
    assert SubjectActionKey().key("r", "INC-1", "dispatch") == "r#INC-1#dispatch"
    per_attempt = PerAttemptKey()
    first = per_attempt.key("r", "INC-1", "dispatch")
    second = per_attempt.key("r", "INC-1", "dispatch")
    assert first != second


# ------------------------------------------------------------------ priority and units (FR-5, FR-6)
def test_urgency_only_raises_priority():
    rules = PriorityRules()
    strong = incident(hazards=("swift_water", "trapped"), people=4, urgency="low")
    assert rules.score(strong).value == 35 + 30 + 4          # model said "low": cannot lower the rule score
    weak = incident(hazards=("no_power",), people=1, urgency="critical")
    assert rules.score(weak).value == 70                      # model said "critical": raises it


def test_planner_ranks_by_priority_and_picks_nearest_unit_with_capacity():
    units = [Unit("NEAR", "near", 29.760, -95.370, 1), Unit("FAR", "far", 29.800, -95.300, 5)]
    high = incident("INC-HIGH", hazards=("trapped",), people=10)
    low = incident("INC-LOW", people=1)
    proposals = NearestAvailableUnit(PriorityRules()).plan([low, high], units)
    assert [p.incident_id for p in proposals] == ["INC-HIGH", "INC-LOW"]
    assert [p.unit_id for p in proposals] == ["NEAR", "FAR"]   # NEAR's capacity of 1 is used by the higher priority
    assert proposals[0].distance_km == 0.0


def test_planner_leaves_unit_empty_when_none_available():
    [p] = NearestAvailableUnit(PriorityRules()).plan([incident()], [])
    assert p == Proposal("INC-1", "", 1, 0.0, "somewhere: 1 person, no hazards flagged")


# ------------------------------------------------------------------ synthetic data and gazetteer (FR-1, FR-3)
def test_synthetic_batch_shape():
    messages = JsonMessageSource(DATA / "messages.json").all()
    labels = load_labels(DATA / "labels.json")
    assert len(messages) == 30
    assert {m.message_id for m in messages} == set(labels)
    assert len({v for v in labels.values() if v.startswith("I")}) == 12
    assert len(JsonUnitRoster(DATA / "units.json").all()) == 6


def test_normalise_folds_vietnamese_and_spanish():
    assert normalise("Số 1420 Đường Bayou!") == "so 1420 duong bayou"
    assert normalise("Residencia Calder Bay, ¡ayuda!") == "residencia calder bay ayuda"


@pytest.mark.parametrize("text, place", [
    ("1420 Bayou Lane", "P01"), ("1420 bayu lane", "P01"), ("số 1420 đường Bayou", "P01"),
    ("1420 calle Bayou", "P01"), ("1428 calle Bayou", "P02"), ("Chung cư Pine Hollow tòa C", "P05"),
    ("Residencia Calder Bay", "P10"), ("Westfield Elementary", "P07"),
])
def test_gazetteer_matches_across_languages_and_typos(text, place):
    match = JsonGazetteer(DATA / "gazetteer.json").geocode(text)
    assert match is not None
    assert match.place.place_id == place


@pytest.mark.parametrize("text", ["near the big church", "cerca del puente", "", "1500 Bayou Lane"])
def test_gazetteer_refuses_unknown_places_and_other_house_numbers(text):
    assert JsonGazetteer(DATA / "gazetteer.json").geocode(text) is None


def test_gazetteer_place_lookup():
    gaz = JsonGazetteer(DATA / "gazetteer.json")
    assert gaz.place("P03").name == "88 Magnolia Court"
    assert gaz.place("P99") is None
