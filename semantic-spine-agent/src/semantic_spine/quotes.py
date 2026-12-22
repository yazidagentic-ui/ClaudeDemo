"""The only write in the system. Repeating a request never creates a second quote."""
import json
from pathlib import Path


class QuoteStore:
    """Single-process file store. Use a database with a unique key in production."""

    def __init__(self, path: Path):
        self.path = path

    def create(self, key: str, quote: dict) -> tuple[dict, bool]:
        quotes = json.loads(self.path.read_text("utf-8")) if self.path.exists() else {}
        if key in quotes:
            same = all(quotes[key][k] == v for k, v in quote.items() if k != "approved_by")
            if not same:
                raise ValueError(f"request {key} was already used for a different quote")
            return quotes[key], False
        quotes[key] = quote
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(quotes, indent=2), "utf-8")
        temp.replace(self.path)
        return quote, True
