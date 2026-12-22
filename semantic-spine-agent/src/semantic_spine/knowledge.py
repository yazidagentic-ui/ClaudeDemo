"""Layer 2: stable facts, with provenance and validity dates."""
import json
from datetime import date
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from .ontology import Ontology


class Node(BaseModel):
    id: str
    type: str
    props: dict
    aliases: list[str] = []


class Edge(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    source_id: str = Field(alias="from")
    type: str
    target_id: str = Field(alias="to")
    source: str
    valid_from: date | None = None
    valid_to: date | None = None

    def valid_on(self, day: date) -> bool:
        return (self.valid_from is None or self.valid_from <= day) and (
            self.valid_to is None or day <= self.valid_to
        )


class ResolutionError(ValueError):
    """A name matches no entity, or more than one."""


class KnowledgeGraph:
    """In-memory store. In production, back these methods with warehouse tables."""

    def __init__(self, ontology: Ontology, nodes: list[Node], edges: list[Edge]):
        self.nodes = {n.id: n for n in nodes}
        self.edges = edges
        if len(self.nodes) != len(nodes):
            raise ValueError("duplicate node id")
        for n in nodes:
            if n.type not in ontology.entities:
                raise ValueError(f"{n.id}: unknown entity type {n.type}")
            missing = [p for p in ontology.entities[n.type].required if p not in n.props]
            if missing:
                raise ValueError(f"{n.id}: missing {missing}")
        for e in edges:
            rel = ontology.relationships.get(e.type)
            if rel is None:
                raise ValueError(f"unknown relationship {e.type}")
            for node_id, expected in ((e.source_id, rel.source), (e.target_id, rel.target)):
                node = self.nodes.get(node_id)
                if node is None or node.type != expected:
                    raise ValueError(f"{e.type}: {node_id} is not a known {expected}")

    @classmethod
    def load(cls, ontology: Ontology, path: Path) -> "KnowledgeGraph":
        raw = json.loads(path.read_text("utf-8"))
        return cls(
            ontology,
            [Node.model_validate(n) for n in raw["nodes"]],
            [Edge.model_validate(e) for e in raw["edges"]],
        )

    def resolve(self, entity_type: str, text: str) -> Node:
        """Exact match on id, name or alias. Ambiguity is an error, not a guess."""
        wanted = text.strip().casefold()
        hits = [
            n for n in self.nodes.values()
            if n.type == entity_type
            and wanted in {s.casefold() for s in (n.id, n.props["name"], *n.aliases)}
        ]
        if len(hits) != 1:
            found = ", ".join(n.id for n in hits) or "no match"
            raise ResolutionError(f"cannot resolve {entity_type} {text!r}: {found}")
        return hits[0]

    def outgoing(self, node_id: str, types: set[str], day: date) -> list[Edge]:
        return [
            e for e in self.edges
            if e.source_id == node_id and e.type in types and e.valid_on(day)
        ]
