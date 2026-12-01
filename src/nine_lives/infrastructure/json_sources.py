"""Synthetic data sources (NFR-5: fictional town, no real people or addresses)."""
from __future__ import annotations

import json
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

from ..domain.models import GeoMatch, Message, Place, Unit

MATCH_THRESHOLD = 0.72


class JsonMessageSource:
    def __init__(self, path: str | Path):
        raw = json.loads(Path(path).read_text())
        self._messages = [Message(**m) for m in raw["messages"]]

    def all(self) -> list[Message]:
        return list(self._messages)


class JsonUnitRoster:
    def __init__(self, path: str | Path):
        self._units = [Unit(**u) for u in json.loads(Path(path).read_text())["units"]]

    def all(self) -> list[Unit]:
        return list(self._units)


def load_labels(path: str | Path) -> dict[str, str]:
    return dict(json.loads(Path(path).read_text())["labels"])


def normalise(text: str) -> str:
    """Lower-case, fold accents (Vietnamese and Spanish), keep letters, digits and single spaces."""
    text = text.replace("đ", "d").replace("Đ", "D")
    folded = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", folded.lower()).split())


class JsonGazetteer:
    """Fuzzy lookup over place aliases in three languages. Different house numbers never match."""

    def __init__(self, path: str | Path, threshold: float = MATCH_THRESHOLD):
        raw = json.loads(Path(path).read_text())["places"]
        self._places = {p["place_id"]: Place(p["place_id"], p["name"], p["lat"], p["lon"]) for p in raw}
        self._aliases = [(normalise(a), p["place_id"]) for p in raw for a in [p["name"], *p["aliases"]]]
        self._threshold = threshold

    def place(self, place_id: str) -> Place | None:
        return self._places.get(place_id)

    def geocode(self, location_text: str) -> GeoMatch | None:
        query = normalise(location_text)
        if not query:
            return None
        number = _house_number(query)
        best: tuple[float, str] | None = None
        for alias, place_id in self._aliases:
            alias_number = _house_number(alias)
            if number and alias_number and number != alias_number:
                continue
            ratio = SequenceMatcher(None, query, alias).ratio()
            if best is None or ratio > best[0]:
                best = (ratio, place_id)
        if best is None or best[0] < self._threshold:
            return None
        return GeoMatch(self._places[best[1]], best[0])


def _house_number(text: str) -> str:
    match = re.search(r"\b\d+\b", text)
    return match.group(0) if match else ""
