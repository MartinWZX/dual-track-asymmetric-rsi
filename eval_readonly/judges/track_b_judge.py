"""Pure-stdlib Track B Vision evaluation judge (label accuracy + bounding-box IoU)."""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Sequence
from pathlib import Path

from .pareto_scorer import (
    build_judge_output_dict,
    canonicalize_constraints,
    load_jsonl_rows,
)


def _parse_boxes(raw_boxes: object) -> list[tuple[float, float, float, float]]:
    if not isinstance(raw_boxes, list):
        return []
    parsed: list[tuple[float, float, float, float]] = []
    for box in raw_boxes:
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        if any(isinstance(coord, bool) for coord in box):
            continue
        try:
            x1, y1, x2, y2 = (float(box[0]), float(box[1]), float(box[2]), float(box[3]))
        except (TypeError, ValueError):
            continue
        if not all(math.isfinite(val) for val in (x1, y1, x2, y2)):
            continue
        parsed.append((x1, y1, x2, y2))
    return parsed


def _box_iou(
    box_a: tuple[float, float, float, float],
    box_b: tuple[float, float, float, float],
) -> float:
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b
    ix1 = max(ax1, bx1)
    iy1 = max(ay1, by1)
    ix2 = min(ax2, bx2)
    iy2 = min(ay2, by2)
    iw = max(0.0, ix2 - ix1)
    ih = max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = area_a + area_b - inter
    if union <= 0.0:
        return 0.0
    return inter / union


def _mean_box_iou(
    pred_boxes: list[tuple[float, float, float, float]],
    truth_boxes: list[tuple[float, float, float, float]],
) -> float:
    if not pred_boxes and not truth_boxes:
        return 1.0
    if not pred_boxes or not truth_boxes:
        return 0.0
    total_slots = max(len(pred_boxes), len(truth_boxes))
    used_pred: set[int] = set()
    iou_sum = 0.0
    for t_box in truth_boxes:
        best_iou = 0.0
        best_idx = -1
        for idx, p_box in enumerate(pred_boxes):
            if idx in used_pred:
                continue
            val = _box_iou(p_box, t_box)
            if val > best_iou:
                best_iou = val
                best_idx = idx
        if best_idx >= 0:
            used_pred.add(best_idx)
        iou_sum += best_iou
    return iou_sum / total_slots


_MAP_IOU_THRESHOLDS: tuple[float, ...] = tuple(0.50 + 0.05 * i for i in range(10))


def evaluate_track_b(
    *,
    predictions_path: Path,
    truth_path: Path,
    constraints_json: str,
) -> dict[str, object]:
    """Score Track B predictions against truth JSONL using pure Python stdlib."""
    _constraints, constraints_sha = canonicalize_constraints(constraints_json)
    truth_rows = load_jsonl_rows(truth_path)
    pred_rows = load_jsonl_rows(predictions_path)

    pred_by_id: dict[str, dict[str, object]] = {}
    pred_sample_ids: list[str] = []
    error_buckets: dict[str, int] = {}
    for row in pred_rows:
        sid = str(row["sample_id"])
        pred_sample_ids.append(sid)
        if sid in pred_by_id:
            error_buckets["duplicate_sample_id"] = error_buckets.get("duplicate_sample_id", 0) + 1
            continue
        pred_by_id[sid] = row

    label_scores: list[float] = []
    iou_scores: list[float] = []
    sample_scores: list[float] = []
    map50_scores: list[float] = []
    map50_95_scores: list[float] = []
    dice_scores: list[float] = []

    for truth_row in truth_rows:
        sid = str(truth_row["sample_id"])
        target_raw = truth_row.get("target")
        target = target_raw if isinstance(target_raw, dict) else {}
        truth_label = str(target.get("label", "")).strip().lower()
        truth_boxes = _parse_boxes(target.get("boxes"))
        bucket_tag = str(truth_row.get("error_bucket") or "")

        pred_row = pred_by_id.get(sid)
        if pred_row is None:
            label_scores.append(0.0)
            iou_scores.append(0.0)
            sample_scores.append(0.0)
            map50_scores.append(0.0)
            map50_95_scores.append(0.0)
            dice_scores.append(0.0)
            error_buckets["missing_prediction"] = error_buckets.get("missing_prediction", 0) + 1
            continue

        pred_raw = pred_row.get("prediction")
        pred = pred_raw if isinstance(pred_raw, dict) else {}
        pred_label = str(pred.get("label", "")).strip().lower()
        pred_boxes = _parse_boxes(pred.get("boxes"))

        label_acc = 1.0 if pred_label == truth_label and truth_label != "" else 0.0
        iou = _mean_box_iou(pred_boxes, truth_boxes)
        score = 0.5 * label_acc + 0.5 * iou
        ap_50 = 1.0 if (label_acc >= 1.0 and iou >= 0.50) else 0.0
        ap_50_95 = sum(
            1.0 if (label_acc >= 1.0 and iou >= thr) else 0.0 for thr in _MAP_IOU_THRESHOLDS
        ) / len(_MAP_IOU_THRESHOLDS)
        dice = (2.0 * iou / (1.0 + iou)) if iou > 0.0 else 0.0

        label_scores.append(label_acc)
        iou_scores.append(iou)
        sample_scores.append(score)
        map50_scores.append(ap_50)
        map50_95_scores.append(ap_50_95)
        dice_scores.append(dice)

        if label_acc < 1.0:
            key = bucket_tag if bucket_tag else "label_mismatch"
            error_buckets[key] = error_buckets.get(key, 0) + 1
        elif iou < 0.5:
            key = bucket_tag if bucket_tag else "low_iou"
            error_buckets[key] = error_buckets.get(key, 0) + 1

    count = len(truth_rows)
    if count > 0:
        primary_score = sum(sample_scores) / count
        avg_label = sum(label_scores) / count
        avg_iou = sum(iou_scores) / count
        avg_map50 = sum(map50_scores) / count
        avg_map50_95 = sum(map50_95_scores) / count
        avg_dice = sum(dice_scores) / count
    else:
        primary_score = 0.0
        avg_label = 0.0
        avg_iou = 0.0
        avg_map50 = 0.0
        avg_map50_95 = 0.0
        avg_dice = 0.0

    return build_judge_output_dict(
        primary_score=primary_score,
        sample_count=len(pred_sample_ids),
        error_buckets=error_buckets,
        applied_constraints_sha256=constraints_sha,
        sample_ids=pred_sample_ids,
        details={
            "label_accuracy": avg_label,
            "mean_iou": avg_iou,
            "map_50": avg_map50,
            "map_50_95": avg_map50_95,
            "mean_dice": avg_dice,
            "top1_accuracy": avg_label,
        },
    )


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for Track B pure-stdlib judge."""
    parser = argparse.ArgumentParser(description="Track B pure-stdlib judge")
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--truth", type=Path, required=True)
    parser.add_argument("--constraints-json", type=str, required=True)
    args = parser.parse_args(list(argv) if argv is not None else None)

    result = evaluate_track_b(
        predictions_path=args.predictions,
        truth_path=args.truth,
        constraints_json=args.constraints_json,
    )
    sys.stdout.write(json.dumps(result, sort_keys=True, ensure_ascii=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
