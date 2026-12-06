"""L0 Protocol interfaces for S2 genealogy knowledge engine subsystem."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol, runtime_checkable

from src.contracts.schemas.common import TrackId
from src.contracts.schemas.evolution_diff import (
    EvolutionDiffTriplet,
    PaperGenealogyNode,
    SanitizedKnowledgeBatch,
)


@runtime_checkable
class GenealogyParserProtocol(Protocol):
    """Protocol for M5 5-dimensional paper genealogy parser."""

    def parse_file(
        self,
        path: Path,
    ) -> tuple[tuple[PaperGenealogyNode, ...], tuple[EvolutionDiffTriplet, ...]]: ...


@runtime_checkable
class DiffSanitizerProtocol(Protocol):
    """Protocol for M6 fail-closed temporal cutoff and concept anonymizer."""

    def sanitize_node(
        self,
        node: PaperGenealogyNode,
        cutoff_date: str,
    ) -> PaperGenealogyNode: ...

    def ingest_batch(
        self,
        nodes: Sequence[PaperGenealogyNode],
        triplets: Sequence[EvolutionDiffTriplet],
        cutoff_date: str,
        *,
        drop_post_cutoff: bool = False,
    ) -> SanitizedKnowledgeBatch: ...


@runtime_checkable
class KnowledgeRetrieverProtocol(Protocol):
    """Protocol for M7 SQLite WAL + FTS5 strategy retriever."""

    def index_batch(self, batch: SanitizedKnowledgeBatch) -> int: ...

    def retrieve_for_slice(
        self,
        query_text: str,
        *,
        track_id: TrackId | None = None,
        limit: int = 5,
    ) -> list[EvolutionDiffTriplet]: ...


__all__ = [
    "DiffSanitizerProtocol",
    "GenealogyParserProtocol",
    "KnowledgeRetrieverProtocol",
]
