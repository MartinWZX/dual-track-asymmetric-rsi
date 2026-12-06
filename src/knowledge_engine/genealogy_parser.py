"""M5 5-dimensional paper genealogy and evolution-diff parser."""

from __future__ import annotations

import json
from pathlib import Path

from src.contracts.schemas.evolution_diff import (
    EvolutionDiffTriplet,
    PaperGenealogyNode,
)


class GenealogyParser:
    """Parse structured seed lineage JSON files into L0 genealogy schemas."""

    def parse_file(
        self,
        path: Path,
    ) -> tuple[tuple[PaperGenealogyNode, ...], tuple[EvolutionDiffTriplet, ...]]:
        """Read and validate a genealogy seed JSON file into typed node and triplet tuples."""
        raw_text = path.read_text(encoding="utf-8")
        payload = json.loads(raw_text)
        if not isinstance(payload, dict):
            raise ValueError(f"Seed payload in {path.name} must be a JSON object")

        expected_keys = {"nodes", "triplets"}
        if set(payload.keys()) != expected_keys:
            raise ValueError(
                f"Seed payload in {path.name} must contain exactly keys {sorted(expected_keys)}"
            )

        raw_nodes = payload["nodes"]
        raw_triplets = payload["triplets"]
        if not isinstance(raw_nodes, list):
            raise ValueError(f"Seed field 'nodes' in {path.name} must be a JSON array")
        if not isinstance(raw_triplets, list):
            raise ValueError(f"Seed field 'triplets' in {path.name} must be a JSON array")

        nodes = tuple(PaperGenealogyNode.model_validate(item) for item in raw_nodes)
        triplets = tuple(EvolutionDiffTriplet.model_validate(item) for item in raw_triplets)
        return nodes, triplets


__all__ = ["GenealogyParser"]
