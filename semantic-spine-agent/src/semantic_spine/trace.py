"""Layer 5 feedback: an append-only log that people review before changing anything."""
import json
from collections import Counter
from pathlib import Path


class TraceLog:
    def __init__(self, path: Path):
        self.path = path

    def write(self, record: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, default=str) + "\n")

    def summary(self) -> Counter:
        """Count runs by final state and reason, to show which cases need a new test."""
        if not self.path.exists():
            return Counter()
        rows = (json.loads(line) for line in self.path.read_text("utf-8").splitlines())
        return Counter((r["state"], r["reason"]) for r in rows if r["event"] == "run")
