"""M15 Track B quantization recipe and pure-compute box post-processing operators."""

from __future__ import annotations

import math
from dataclasses import dataclass

# EVOLVE-BLOCK-START
DEFAULT_INT8_CALIBRATION_SCALE: float = 0.85
DEFAULT_CONFIDENCE_THRESHOLD: float = 0.35
DEFAULT_NMS_IOU_THRESHOLD: float = 0.50
DEFAULT_SOFT_NMS_SIGMA: float = 0.40


@dataclass(frozen=True)
class KernelRecipe:
    """Pure-data serialization/quantization parameters and NMS thresholds."""

    opset_version: int = 17
    quant_bits: int = 8
    dynamic_batch: bool = True
    int8_calibration_scale: float = DEFAULT_INT8_CALIBRATION_SCALE
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD
    nms_iou_threshold: float = DEFAULT_NMS_IOU_THRESHOLD
    soft_nms_sigma: float = DEFAULT_SOFT_NMS_SIGMA
    top_k: int = 5


def cxcywh_to_xyxy(box: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    """Convert center-x, center-y, width, height into corner xyxy coordinates."""
    cx, cy, w, h = box
    half_w = max(1.0, w) * 0.5
    half_h = max(1.0, h) * 0.5
    return (cx - half_w, cy - half_h, cx + half_w, cy + half_h)


def compute_pairwise_iou(
    box_a: tuple[float, float, float, float],
    box_b: tuple[float, float, float, float],
) -> float:
    """Compute Intersection-over-Union between two xyxy bounding boxes."""
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b
    ix1 = max(ax1, bx1)
    iy1 = max(ay1, by1)
    ix2 = min(ax2, bx2)
    iy2 = min(ay2, by2)
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0.0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = area_a + area_b - inter
    return inter / union if union > 0.0 else 0.0


def apply_soft_nms(
    boxes: list[tuple[float, float, float, float]],
    scores: list[float],
    recipe: KernelRecipe,
) -> list[tuple[tuple[float, float, float, float], float]]:
    """Run Gaussian Soft-NMS and threshold filtering over candidate xyxy boxes."""
    candidates: list[tuple[tuple[float, float, float, float], float]] = [
        (box, float(score))
        for box, score in zip(boxes, scores, strict=True)
    ]
    kept: list[tuple[tuple[float, float, float, float], float]] = []
    sigma = max(0.05, recipe.soft_nms_sigma)

    while candidates and len(kept) < max(1, recipe.top_k):
        best_idx = 0
        best_score = -1.0
        for idx, (_, score_val) in enumerate(candidates):
            if score_val > best_score:
                best_score = score_val
                best_idx = idx
        best_box, _ = candidates.pop(best_idx)
        if best_score < recipe.confidence_threshold and kept:
            continue
        kept.append((best_box, best_score))

        updated: list[tuple[tuple[float, float, float, float], float]] = []
        for other_box, other_score in candidates:
            iou = compute_pairwise_iou(best_box, other_box)
            if iou > recipe.nms_iou_threshold:
                decay = math.exp(-(iou * iou) / sigma)
                other_score *= decay
            if other_score >= recipe.confidence_threshold * 0.5:
                updated.append((other_box, other_score))
        candidates = updated

    return kept


def decode_and_calibrate_boxes(
    raw_boxes: list[tuple[float, float, float, float]],
    raw_scores: list[float],
    width: float,
    height: float,
    recipe: KernelRecipe,
) -> list[list[float]]:
    """Scale, clip, and filter decoded boxes using INT8 calibration and Soft-NMS."""
    cal_scale = max(0.25, min(1.5, recipe.int8_calibration_scale))
    xyxy_boxes: list[tuple[float, float, float, float]] = []
    for cx, cy, bw, bh in raw_boxes:
        x1, y1, x2, y2 = cxcywh_to_xyxy((cx, cy, bw * cal_scale, bh * cal_scale))
        clipped = (
            round(max(0.0, min(width - 1.0, x1)), 3),
            round(max(0.0, min(height - 1.0, y1)), 3),
            round(max(1.0, min(width, x2)), 3),
            round(max(1.0, min(height, y2)), 3),
        )
        if clipped[2] <= clipped[0]:
            clipped = (clipped[0], clipped[1], min(width, clipped[0] + 2.0), clipped[3])
        if clipped[3] <= clipped[1]:
            clipped = (clipped[0], clipped[1], clipped[2], min(height, clipped[1] + 2.0))
        xyxy_boxes.append(clipped)

    filtered = apply_soft_nms(xyxy_boxes, raw_scores, recipe)
    return [[box[0], box[1], box[2], box[3]] for box, _ in filtered]
# EVOLVE-BLOCK-END


__all__ = [
    "DEFAULT_CONFIDENCE_THRESHOLD",
    "DEFAULT_INT8_CALIBRATION_SCALE",
    "DEFAULT_NMS_IOU_THRESHOLD",
    "DEFAULT_SOFT_NMS_SIGMA",
    "KernelRecipe",
    "apply_soft_nms",
    "compute_pairwise_iou",
    "cxcywh_to_xyxy",
    "decode_and_calibrate_boxes",
]
