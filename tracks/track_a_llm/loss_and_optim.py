"""Track A LLM Layer 3 loss weighting, optimizer, and LR schedule (pure-compute EVOLVE-BLOCK)."""

from __future__ import annotations

import math
from dataclasses import dataclass

# EVOLVE-BLOCK-START
DEFAULT_SFT_CE_WEIGHT: float = 0.60
DEFAULT_RL_KL_WEIGHT: float = 0.25
DEFAULT_SELF_SUP_WEIGHT: float = 0.15
DEFAULT_LABEL_SMOOTHING: float = 0.05
DEFAULT_WEIGHT_DECAY: float = 0.01
DEFAULT_GRAD_CLIP_NORM: float = 1.00
DEFAULT_WARMUP_RATIO: float = 0.10
DEFAULT_MIN_LR_RATIO: float = 0.05


@dataclass(frozen=True)
class LlmLossAndOptimConfig:
    """Pure-compute multi-objective LLM training loss and optimizer configuration."""

    sft_ce_weight: float = DEFAULT_SFT_CE_WEIGHT
    rl_kl_weight: float = DEFAULT_RL_KL_WEIGHT
    self_sup_weight: float = DEFAULT_SELF_SUP_WEIGHT
    label_smoothing: float = DEFAULT_LABEL_SMOOTHING
    optimizer_name: str = "adamw"
    weight_decay: float = DEFAULT_WEIGHT_DECAY
    grad_clip_norm: float = DEFAULT_GRAD_CLIP_NORM
    lr_schedule: str = "cosine"
    warmup_ratio: float = DEFAULT_WARMUP_RATIO
    min_lr_ratio: float = DEFAULT_MIN_LR_RATIO
    loss_mask_prompt_tokens: bool = True
    loss_mask_visual_tokens: bool = True
    vision_encoder_lr_mult: float = 0.10


def compute_llm_training_loss(
    sft_loss: float,
    rl_kl_div: float,
    self_sup_loss: float,
    cfg: LlmLossAndOptimConfig,
) -> float:
    """Combine SFT, RL KL-regularized, and self-supervised loss terms."""
    smooth_factor = max(0.5, 1.0 - min(0.4, max(0.0, cfg.label_smoothing)))
    total = (
        max(0.0, cfg.sft_ce_weight) * smooth_factor * max(0.0, sft_loss)
        + max(0.0, cfg.rl_kl_weight) * max(0.0, rl_kl_div)
        + max(0.0, cfg.self_sup_weight) * max(0.0, self_sup_loss)
    )
    return max(0.0, total)


def compute_llm_lr_scale(
    step: int,
    total_steps: int,
    cfg: LlmLossAndOptimConfig,
) -> float:
    """Compute bounded warmup + cosine or linear learning-rate multiplier."""
    denom = float(max(1, total_steps))
    progress = min(1.0, max(0.0, float(step) / denom))
    warmup = max(0.01, min(0.50, cfg.warmup_ratio))
    floor = max(0.0, min(1.0, cfg.min_lr_ratio))
    if progress < warmup:
        return floor + (1.0 - floor) * (progress / warmup)
    decay_prog = (progress - warmup) / max(0.01, 1.0 - warmup)
    if cfg.lr_schedule == "linear":
        factor = max(0.0, 1.0 - decay_prog)
    else:
        factor = 0.5 * (1.0 + math.cos(math.pi * decay_prog))
    return floor + (1.0 - floor) * factor


def compute_llm_optim_alignment(cfg: LlmLossAndOptimConfig) -> float:
    """Compute bounded training-efficiency factor from loss weights and optimizer policy."""
    opt_bonus = 0.14 if cfg.optimizer_name in {"adamw", "lion", "adafactor"} else 0.10
    sched_bonus = 0.12 if cfg.lr_schedule == "cosine" else 0.08
    weight_sum = (
        0.48 * max(0.05, min(1.5, cfg.sft_ce_weight))
        + 0.30 * max(0.0, min(1.5, cfg.rl_kl_weight))
        + 0.22 * max(0.0, min(1.5, cfg.self_sup_weight))
    )
    reg_term = (
        0.10 * max(0.1, min(1.5, cfg.grad_clip_norm))
        - 0.12 * max(0.0, min(0.5, cfg.label_smoothing))
        - 0.08 * max(0.0, min(0.5, cfg.weight_decay))
    )
    return max(0.10, min(1.50, 0.3685 + 0.55 * weight_sum + reg_term + opt_bonus + sched_bonus))
# EVOLVE-BLOCK-END


__all__ = [
    "DEFAULT_GRAD_CLIP_NORM",
    "DEFAULT_LABEL_SMOOTHING",
    "DEFAULT_MIN_LR_RATIO",
    "DEFAULT_RL_KL_WEIGHT",
    "DEFAULT_SELF_SUP_WEIGHT",
    "DEFAULT_SFT_CE_WEIGHT",
    "DEFAULT_WARMUP_RATIO",
    "DEFAULT_WEIGHT_DECAY",
    "LlmLossAndOptimConfig",
    "compute_llm_lr_scale",
    "compute_llm_optim_alignment",
    "compute_llm_training_loss",
]
