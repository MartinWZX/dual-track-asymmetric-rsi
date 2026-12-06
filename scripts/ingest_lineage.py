"""L4 CLI and helper for ingesting sanitized seed lineages into SQLite FTS5."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from src.contracts.exceptions import RsiBaseError
from src.contracts.redactor import redact_exception_message
from src.contracts.schemas.config import load_system_config
from src.contracts.schemas.evolution_diff import (
    EvolutionDiffTriplet,
    PaperGenealogyNode,
    SanitizedKnowledgeBatch,
)
from src.knowledge_engine.diff_sanitizer import DiffSanitizer
from src.knowledge_engine.genealogy_parser import GenealogyParser
from src.knowledge_engine.retriever import KnowledgeRetriever


def run_ingest(
    seed_paths: Sequence[Path],
    db_path: Path,
    cutoff_date: str,
    *,
    drop_post_cutoff: bool = False,
) -> SanitizedKnowledgeBatch:
    """Parse, temporally sanitize, and index one or more seed lineage files."""
    if not seed_paths:
        raise ValueError("At least one seed file path must be provided")

    parser = GenealogyParser()
    all_nodes: list[PaperGenealogyNode] = []
    all_triplets: list[EvolutionDiffTriplet] = []
    for seed_path in seed_paths:
        nodes, triplets = parser.parse_file(seed_path)
        all_nodes.extend(nodes)
        all_triplets.extend(triplets)

    sanitizer = DiffSanitizer()
    batch = sanitizer.ingest_batch(
        all_nodes,
        all_triplets,
        cutoff_date,
        drop_post_cutoff=drop_post_cutoff,
    )
    retriever = KnowledgeRetriever(db_path)
    retriever.index_batch(batch)
    return batch


def _resolve_default_cutoff() -> str:
    default_cfg = Path("configs/system.yaml")
    if default_cfg.exists():
        return load_system_config(default_cfg).knowledge_cutoff_date
    return "2026-01-01"


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for ingesting curated lineage seeds with R-M6-TIME enforcement."""
    parser = argparse.ArgumentParser(
        description="Ingest paper genealogy seed files into SQLite WAL + FTS5"
    )
    parser.add_argument(
        "--seed-file",
        action="append",
        type=Path,
        default=[],
        dest="seed_files",
        help="Path to a seed lineage JSON file (repeatable)",
    )
    parser.add_argument(
        "--seed-dir",
        type=Path,
        default=None,
        help="Directory containing *.json seed lineage files",
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=Path("workspace/knowledge.sqlite"),
        help="Target SQLite FTS5 database path",
    )
    parser.add_argument(
        "--cutoff-date",
        type=str,
        default=None,
        help="Strict YYYY-MM-DD temporal cutoff (defaults to configs/system.yaml)",
    )
    parser.add_argument(
        "--drop-post-cutoff",
        action="store_true",
        help="Quarantine strictly post-cutoff nodes/triplets instead of aborting",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Emit machine-readable JSON summary to stdout",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    seed_paths: list[Path] = list(args.seed_files)
    if args.seed_dir is not None:
        if not args.seed_dir.is_dir():
            sys.stderr.write(f"Seed directory not found: {args.seed_dir}\n")
            return 1
        seed_paths.extend(sorted(args.seed_dir.glob("*.json")))

    if not seed_paths:
        sys.stderr.write("No seed files provided via --seed-file or --seed-dir\n")
        return 1

    cutoff_date: str = (
        args.cutoff_date if args.cutoff_date is not None else _resolve_default_cutoff()
    )

    try:
        batch = run_ingest(
            seed_paths,
            args.db_path,
            cutoff_date,
            drop_post_cutoff=bool(args.drop_post_cutoff),
        )
    except (RsiBaseError, OSError, ValueError) as exc:
        sys.stderr.write(f"Lineage ingest failed: {redact_exception_message(exc)}\n")
        return 1

    summary = {
        "nodes_count": len(batch.nodes),
        "triplets_count": len(batch.triplets),
        "cutoff_date": batch.cutoff_date,
        "quarantined_post_cutoff_count": batch.quarantined_post_cutoff_count,
    }
    if args.json_output:
        sys.stdout.write(json.dumps(summary) + "\n")
    else:
        sys.stdout.write(
            f"Ingested {summary['nodes_count']} nodes, "
            f"{summary['triplets_count']} triplets "
            f"(quarantined_post_cutoff={summary['quarantined_post_cutoff_count']})\n"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
