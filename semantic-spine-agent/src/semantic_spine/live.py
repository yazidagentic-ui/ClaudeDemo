"""Live state. Replace SampleGateway with calls to your API gateway."""
import json
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel


class LiveFact(BaseModel):
    value: Decimal
    source: str
    as_of: datetime

    def age_seconds(self) -> float:
        return (datetime.now(timezone.utc) - self.as_of).total_seconds()


class LiveGateway(Protocol):
    def stock(self, branch_id: str, product_id: str) -> LiveFact: ...
    def net_price(self, customer_id: str, product_id: str) -> LiveFact: ...
    def unit_cost(self, product_id: str) -> LiveFact: ...
    def credit_available(self, customer_id: str) -> LiveFact: ...


class SampleGateway:
    def __init__(self, data: dict):
        self.data = data

    @classmethod
    def load(cls, path: Path) -> "SampleGateway":
        return cls(json.loads(path.read_text("utf-8")))

    def _fact(self, value, source: str) -> LiveFact:
        return LiveFact(value=value, source=source, as_of=datetime.now(timezone.utc))

    def stock(self, branch_id, product_id):
        return self._fact(self.data["stock"][branch_id].get(product_id, 0), "stock-api")

    def net_price(self, customer_id, product_id):
        return self._fact(self.data["price"][customer_id][product_id], "pricing-api")

    def unit_cost(self, product_id):
        return self._fact(self.data["cost"][product_id], "cost-api")

    def credit_available(self, customer_id):
        return self._fact(self.data["credit_available"][customer_id], "credit-api")
