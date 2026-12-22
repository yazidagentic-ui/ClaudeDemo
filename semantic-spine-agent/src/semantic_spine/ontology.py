"""Layer 1: entity and relationship types."""
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field


class EntityType(BaseModel):
    required: list[str] = []
    system_of_record: str


class RelationshipType(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    source: str = Field(alias="from")
    target: str = Field(alias="to")


class Ontology(BaseModel):
    entities: dict[str, EntityType]
    relationships: dict[str, RelationshipType]

    @classmethod
    def load(cls, path: Path) -> "Ontology":
        ontology = cls.model_validate(yaml.safe_load(path.read_text("utf-8")))
        for name, rel in ontology.relationships.items():
            for end in (rel.source, rel.target):
                if end not in ontology.entities:
                    raise ValueError(f"{name} refers to unknown entity type {end}")
        return ontology
