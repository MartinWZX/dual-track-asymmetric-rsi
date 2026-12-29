"""Pure-stdlib Pareto dominance and shared JSONL/constraints utilities for L1 judges."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Sequence
from pathlib import Path


def canonicalize_constraints(constraints_json: str) -> tuple[dict[str, object], str]:
    """Parse constraints JSON, canonicalize keys/separators, and return (dict, sha256_hex)."""
    parsed = json.loads(constraints_json)
    if not isinstance(parsed, dict):
        raise ValueError("constraints-json must decode to a JSON object")
    canonical_str = json.dumps(parsed, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    digest = hashlib.sha256(canonical_str.encode("utf-8")).hexdigest()
    return {str(k): v for k, v in parsed.items()}, digest


def load_jsonl_rows(path: Path) -> list[dict[str, object]]:
    """Load non-empty JSONL object rows from path."""
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected regular JSONL file: {path}")
    rows: list[dict[str, object]] = []
    for line_no, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        obj = json.loads(stripped)
        if not isinstance(obj, dict):
            raise ValueError(f"Line {line_no} in {path} is not a JSON object")
        sample_id = obj.get("sample_id")
        if not isinstance(sample_id, str) or not sample_id:
            raise ValueError(f"Line {line_no} in {path} missing valid string sample_id")
        rows.append({str(k): v for k, v in obj.items()})
    return rows


def build_judge_output_dict(
    *,
    primary_score: float,
    sample_count: int,
    error_buckets: dict[str, int],
    applied_constraints_sha256: str,
    sample_ids: Sequence[str],
    details: dict[str, float],
) -> dict[str, object]:
    """Construct a JSON-serializable payload matching L0 JudgeOutput schema."""
    return {
        "primary_score": float(primary_score),
        "sample_count": int(sample_count),
        "error_buckets": {str(k): int(v) for k, v in sorted(error_buckets.items())},
        "applied_constraints_sha256": applied_constraints_sha256,
        "sample_ids": list(sample_ids),
        "details": {str(k): float(v) for k, v in sorted(details.items())},
    }


def _is_finite_triple(triple: tuple[float, float, float]) -> bool:
    return all(math.isfinite(val) for val in triple)


def is_pareto_dominated(
    cand: tuple[float, float, float],
    other: tuple[float, float, float],
) -> bool:
    """Return True iff (score, fps, peak_vram) cand is Pareto-dominated by other."""
    if not _is_finite_triple(cand) or not _is_finite_triple(other):
        return False
    c_score, c_fps, c_vram = cand
    o_score, o_fps, o_vram = other
    ge_all = o_score >= c_score and o_fps >= c_fps and o_vram <= c_vram
    gt_one = o_score > c_score or o_fps > c_fps or o_vram < c_vram
    return ge_all and gt_one


def non_dominated_indices(
    objectives: Sequence[tuple[float, float, float]],
) -> list[int]:
    """Return indices of Pareto non-dominated entries from (score, fps, peak_vram) triples."""
    frontier: list[int] = []
    for idx, cand in enumerate(objectives):
        if not _is_finite_triple(cand):
            continue
        dominated = any(
            idx != other_idx and is_pareto_dominated(cand, other)
            for other_idx, other in enumerate(objectives)
        )
        if not dominated:
            frontier.append(idx)
    return frontier


__all__ = [
    "build_judge_output_dict",
    "canonicalize_constraints",
    "is_pareto_dominated",
    "load_jsonl_rows",
    "non_dominated_indices",
]
