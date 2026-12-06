"""Pure-stdlib Track A LLM evaluation judge (exact match + token F1)."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from .pareto_scorer import (
    build_judge_output_dict,
    canonicalize_constraints,
    load_jsonl_rows,
)

_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)


def _normalize_tokens(text: str) -> list[str]:
    cleaned = _PUNCT_RE.sub(" ", text.lower())
    return [tok for tok in cleaned.split() if tok]


def _token_f1(pred_tokens: list[str], truth_tokens: list[str]) -> float:
    if not pred_tokens and not truth_tokens:
        return 1.0
    if not pred_tokens or not truth_tokens:
        return 0.0
    common = sum((Counter(pred_tokens) & Counter(truth_tokens)).values())
    if common == 0:
        return 0.0
    precision = common / len(pred_tokens)
    recall = common / len(truth_tokens)
    return 2.0 * precision * recall / (precision + recall)


def _extract_answer_text(container: object) -> str:
    if isinstance(container, dict):
        val = container.get("answer_text", "")
        return str(val) if val is not None else ""
    if container is None:
        return ""
    return str(container)


def evaluate_track_a(
    *,
    predictions_path: Path,
    truth_path: Path,
    constraints_json: str,
) -> dict[str, object]:
    """Score Track A predictions against truth JSONL using pure Python stdlib."""
    _constraints, constraints_sha = canonicalize_constraints(constraints_json)
    truth_rows = load_jsonl_rows(truth_path)
    pred_rows = load_jsonl_rows(predictions_path)

    pred_by_id: dict[str, dict[str, object]] = {}
    pred_sample_ids: list[str] = []
    for row in pred_rows:
        sid = str(row["sample_id"])
        pred_sample_ids.append(sid)
        pred_by_id[sid] = row

    error_buckets: dict[str, int] = {}
    em_scores: list[float] = []
    f1_scores: list[float] = []
    sample_scores: list[float] = []

    for truth_row in truth_rows:
        sid = str(truth_row["sample_id"])
        truth_text = _extract_answer_text(truth_row.get("target"))
        truth_tokens = _normalize_tokens(truth_text)
        bucket_tag = str(truth_row.get("error_bucket") or "answer_mismatch")

        pred_row = pred_by_id.get(sid)
        if pred_row is None:
            em_scores.append(0.0)
            f1_scores.append(0.0)
            sample_scores.append(0.0)
            error_buckets["missing_prediction"] = error_buckets.get("missing_prediction", 0) + 1
            continue

        pred_text = _extract_answer_text(pred_row.get("prediction"))
        pred_tokens = _normalize_tokens(pred_text)

        em = 1.0 if pred_tokens == truth_tokens else 0.0
        f1 = _token_f1(pred_tokens, truth_tokens)
        score = 0.5 * em + 0.5 * f1

        em_scores.append(em)
        f1_scores.append(f1)
        sample_scores.append(score)

        if em < 1.0:
            error_buckets[bucket_tag] = error_buckets.get(bucket_tag, 0) + 1

    count = len(truth_rows)
    if count > 0:
        primary_score = sum(sample_scores) / count
        avg_em = sum(em_scores) / count
        avg_f1 = sum(f1_scores) / count
    else:
        primary_score = 0.0
        avg_em = 0.0
        avg_f1 = 0.0

    return build_judge_output_dict(
        primary_score=primary_score,
        sample_count=len(pred_sample_ids),
        error_buckets=error_buckets,
        applied_constraints_sha256=constraints_sha,
        sample_ids=pred_sample_ids,
        details={"exact_match": avg_em, "token_f1": avg_f1},
    )


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for Track A pure-stdlib judge."""
    parser = argparse.ArgumentParser(description="Track A pure-stdlib judge")
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--truth", type=Path, required=True)
    parser.add_argument("--constraints-json", type=str, required=True)
    args = parser.parse_args(list(argv) if argv is not None else None)

    result = evaluate_track_a(
        predictions_path=args.predictions,
        truth_path=args.truth,
        constraints_json=args.constraints_json,
    )
    sys.stdout.write(json.dumps(result, sort_keys=True, ensure_ascii=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
