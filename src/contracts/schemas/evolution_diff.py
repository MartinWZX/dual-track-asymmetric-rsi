"""Paper genealogy and evolution-diff schemas for S2 knowledge engine (L0)."""

from __future__ import annotations

from pydantic import Field

from src.contracts.schemas.common import StrictContractModel, TrackId


class PaperGenealogyNode(StrictContractModel):
    """Five-dimensional paper genealogy node before or after temporal sanitization."""

    node_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    published_date: str | None = None
    track_id: TrackId
    architecture_dim: str = Field(min_length=1)
    objective_dim: str = Field(min_length=1)
    data_dim: str = Field(min_length=1)
    training_dim: str = Field(min_length=1)
    inference_dim: str = Field(min_length=1)
    failure_modes_addressed: tuple[str, ...] = ()
    source_concept: str = ""


class EvolutionDiffTriplet(StrictContractModel):
    """Sanitized evolution-diff triplet indexed in SQLite FTS5."""

    triplet_id: str = Field(min_length=1)
    parent_node_id: str = Field(min_length=1)
    child_node_id: str = Field(min_length=1)
    track_id: TrackId
    axis_hint: str = Field(min_length=1)
    problem_slice: str = Field(min_length=1)
    mechanism_delta: str = Field(min_length=1)
    expected_tradeoff: str = Field(min_length=1)
    published_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


class SanitizedKnowledgeBatch(StrictContractModel):
    """Output of M6 temporal & concept sanitization over an ingested batch."""

    nodes: tuple[PaperGenealogyNode, ...]
    triplets: tuple[EvolutionDiffTriplet, ...]
    cutoff_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    quarantined_post_cutoff_count: int = Field(default=0, ge=0)


__all__ = [
    "EvolutionDiffTriplet",
    "PaperGenealogyNode",
    "SanitizedKnowledgeBatch",
]
