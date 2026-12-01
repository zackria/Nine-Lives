"""List-price table for cost *estimates* (NFR-3). Prices live in data/prices.json, not code."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Price:
    input_per_mtok: float
    output_per_mtok: float


class PriceTable:
    def __init__(self, prices: dict[str, Price], source: str = ""):
        self._prices, self.source = prices, source

    @classmethod
    def load(cls, path: str | Path) -> "PriceTable":
        raw = json.loads(Path(path).read_text())
        prices = {k: Price(v["input_per_mtok"], v["output_per_mtok"]) for k, v in raw["models"].items()}
        return cls(prices, raw.get("source", ""))

    def estimate(self, model_id: str, tokens_in: int, tokens_out: int) -> float | None:
        p = self._prices.get(model_id)
        if p is None:
            return None
        return tokens_in / 1e6 * p.input_per_mtok + tokens_out / 1e6 * p.output_per_mtok
