"""M14 Track B focal classification + box regression loss and optimizer recipe."""

from __future__ import annotations

import math
from dataclasses import dataclass

# EVOLVE-BLOCK-START
DEFAULT_FOCAL_ALPHA: float = 0.25
DEFAULT_BOX_L1_WEIGHT: float = 0.55
DEFAULT_GIOU_WEIGHT: float = 0.45
DEFAULT_MASK_DICE_WEIGHT: float = 0.20
DEFAULT_LABEL_SMOOTHING: float = 0.05
DEFAULT_WEIGHT_DECAY: float = 0.01


@dataclass(frozen=True)
class LossAndOptimConfig:
    """Pure-compute multi-task detection/segmentation loss and optimizer configuration."""

    focal_alpha: float = DEFAULT_FOCAL_ALPHA
    focal_gamma: float = 2.0
    box_l1_weight: float = DEFAULT_BOX_L1_WEIGHT
    giou_weight: float = DEFAULT_GIOU_WEIGHT
    ciou_weight: float = 0.25
    mask_dice_weight: float = DEFAULT_MASK_DICE_WEIGHT
    cross_entropy_weight: float = 0.20
    sigmoid_contrastive_weight: float = 0.0
    presence_loss_weight: float = 0.0
    label_smoothing: float = DEFAULT_LABEL_SMOOTHING
    optimizer_name: str = "adamw"
    weight_decay: float = DEFAULT_WEIGHT_DECAY
    min_lr_ratio: float = 0.05


def compute_focal_box_loss(
    pred_logits: list[float],
    target_idx: int,
    pred_box: list[float],
    target_box: list[float],
    cfg: LossAndOptimConfig,
) -> float:
    """Compute scalar focal cross-entropy + L1 box loss on pure float sequences."""
    if not pred_logits:
        cls_loss = 1.0
    else:
        max_logit = max(pred_logits)
        exps = [math.exp(max(-30.0, min(30.0, v - max_logit))) for v in pred_logits]
        denom = max(1e-9, sum(exps))
        probs = [e / denom for e in exps]
        safe_idx = min(max(0, target_idx), len(probs) - 1)
        p_t = max(1e-6, min(1.0 - 1e-6, probs[safe_idx]))
        smooth_target = 1.0 - cfg.label_smoothing
        cls_loss = (
            -cfg.focal_alpha
            * smooth_target
            * ((1.0 - p_t) ** cfg.focal_gamma)
            * math.log(p_t)
        )

    if len(pred_box) == 4 and len(target_box) == 4:
        l1 = sum(abs(p - t) for p, t in zip(pred_box, target_box, strict=True)) / 4.0
        px1, py1, px2, py2 = pred_box
        tx1, ty1, tx2, ty2 = target_box
        iw = max(0.0, min(px2, tx2) - max(px1, tx1))
        ih = max(0.0, min(py2, ty2) - max(py1, ty1))
        inter = iw * ih
        area_p = max(0.0, px2 - px1) * max(0.0, py2 - py1)
        area_t = max(0.0, tx2 - tx1) * max(0.0, ty2 - ty1)
        union = max(1e-6, area_p + area_t - inter)
        iou = inter / union
        cx1 = min(px1, tx1)
        cy1 = min(py1, ty1)
        cx2 = max(px2, tx2)
        cy2 = max(py2, ty2)
        enclosing = max(1e-6, max(0.0, cx2 - cx1) * max(0.0, cy2 - cy1))
        giou = iou - max(0.0, enclosing - union) / enclosing
        box_loss = cfg.box_l1_weight * l1 + cfg.giou_weight * (1.0 - giou)
    else:
        box_loss = 1.0

    return cls_loss + box_loss


def cosine_lr_schedule(
    step: int,
    total_steps: int,
    base_lr: float,
    min_lr_ratio: float = 0.05,
) -> float:
    """Evaluate cosine learning-rate decay with safe step clamping."""
    if total_steps <= 1:
        return base_lr
    progress = min(1.0, max(0.0, float(step) / float(total_steps)))
    cosine = 0.5 * (1.0 + math.cos(math.pi * progress))
    floor_lr = base_lr * max(0.0, min(1.0, min_lr_ratio))
    return floor_lr + (base_lr - floor_lr) * cosine


def compute_optim_alignment(cfg: LossAndOptimConfig) -> float:
    """Compute scalar calibration weight from multi-task loss and regularization parameters."""
    opt_bonus = 0.05 if cfg.optimizer_name in {"adamw", "lion", "sgd"} else 0.02
    return max(
        0.1,
        min(
            1.5,
            0.45 * cfg.focal_alpha
            + 0.25 * cfg.box_l1_weight
            + 0.18 * cfg.giou_weight
            + 0.12 * max(0.0, min(1.0, cfg.mask_dice_weight))
            + opt_bonus
            - 0.15 * cfg.label_smoothing,
        ),
    )
# EVOLVE-BLOCK-END


__all__ = [
    "DEFAULT_BOX_L1_WEIGHT",
    "DEFAULT_FOCAL_ALPHA",
    "DEFAULT_GIOU_WEIGHT",
    "DEFAULT_LABEL_SMOOTHING",
    "DEFAULT_MASK_DICE_WEIGHT",
    "DEFAULT_WEIGHT_DECAY",
    "LossAndOptimConfig",
    "compute_focal_box_loss",
    "compute_optim_alignment",
    "cosine_lr_schedule",
]
