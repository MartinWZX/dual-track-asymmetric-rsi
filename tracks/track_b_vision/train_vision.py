"""M14 Track B wall-clock vision training loop (pure-compute EVOLVE-BLOCK)."""

from __future__ import annotations

import math
from dataclasses import dataclass

# EVOLVE-BLOCK-START
DEFAULT_EMA_DECAY: float = 0.92
DEFAULT_WARMUP_FRACTION: float = 0.15
DEFAULT_GRAD_CLIP_RATIO: float = 0.80


@dataclass(frozen=True)
class TrainRecipe:
    """Pure-compute Full FT / PEFT and supervised/RL/self-supervised training recipe."""

    training_mode: str = "full_ft"
    learning_paradigm: str = "supervised"
    epochs: int = 4
    batch_size: int = 8
    base_lr: float = 0.001
    ema_decay: float = DEFAULT_EMA_DECAY
    warmup_fraction: float = DEFAULT_WARMUP_FRACTION
    grad_clip_ratio: float = DEFAULT_GRAD_CLIP_RATIO
    pseudo_label_threshold: float = 0.75
    contrastive_temp: float = 0.07
    backbone_lr_mult: float = 0.10
    freeze_backbone_epochs: int = 1
    freeze_text_encoder_epochs: int = 2
    drop_path_rate: float = 0.10
    use_amp: bool = True


def run_vision_training_loop(
    samples: list[dict[str, object]],
    slice_weights: dict[str, float],
    recipe: TrainRecipe,
    seed: int = 42,
) -> dict[str, float]:
    """Run deterministic in-memory training calibration returning scalar model state."""
    total_steps = max(1, recipe.epochs * max(1, len(samples)))
    ema_state = 0.50
    running_loss = 0.85
    slice_signal = sum(float(v) for v in slice_weights.values())
    bucket_bias = (
        0.18 * float(slice_weights.get("small_object_box", 0.0))
        + 0.14 * float(slice_weights.get("occlusion_boundary", 0.0))
        + 0.10 * float(slice_weights.get("shape_classification", 0.0))
        + 0.08 * float(slice_weights.get("counting_reasoning", 0.0))
    )

    for step in range(total_steps):
        progress = float(step + 1) / float(total_steps)
        decay_denom = max(1e-6, 1.0 - recipe.warmup_fraction)
        decay_progress = min(1.0, max(0.0, (progress - recipe.warmup_fraction) / decay_denom))
        lr_scale = (
            progress / max(0.05, recipe.warmup_fraction)
            if progress < recipe.warmup_fraction
            else 0.5 * (1.0 + math.cos(math.pi * decay_progress))
        )
        step_target = 0.72 + 0.08 * math.sin(float(seed + step) * 0.25) + 0.15 * bucket_bias
        grad = (step_target - ema_state) * min(1.0, recipe.grad_clip_ratio)
        step_val = ema_state + 0.25 * lr_scale * grad
        ema_state = recipe.ema_decay * ema_state + (1.0 - recipe.ema_decay) * step_val
        running_loss = 0.85 * running_loss + 0.15 * abs(step_target - ema_state)

    mode_bonus = 0.04 if recipe.training_mode == "full_ft" else 0.02
    paradigm_bonus = (
        0.04
        if recipe.learning_paradigm in {"self_supervised", "unsupervised"}
        else (0.03 if recipe.learning_paradigm == "reinforcement" else 0.0)
    )
    ssl_term = 0.05 * max(0.1, min(1.0, recipe.pseudo_label_threshold)) - 0.02 * min(
        1.0, max(0.01, recipe.contrastive_temp)
    )
    box_scale = max(
        0.45,
        min(
            1.45,
            0.55 + 0.45 * ema_state + 0.12 * bucket_bias + mode_bonus + paradigm_bonus + ssl_term,
        ),
    )
    box_shift_x = max(-0.20, min(0.20, (recipe.warmup_fraction - 0.15) * 0.4 + 0.06 * slice_signal))
    box_shift_y = max(-0.20, min(0.20, (recipe.grad_clip_ratio - 0.80) * 0.3 - 0.04 * bucket_bias))
    confidence_bias = max(0.05, min(0.95, 0.5 * recipe.ema_decay + 0.15 * bucket_bias))
    return {
        "box_scale": box_scale,
        "box_shift_x": box_shift_x,
        "box_shift_y": box_shift_y,
        "confidence_bias": confidence_bias,
        "train_loss": running_loss,
    }
# EVOLVE-BLOCK-END


__all__ = [
    "DEFAULT_EMA_DECAY",
    "DEFAULT_GRAD_CLIP_RATIO",
    "DEFAULT_WARMUP_FRACTION",
    "TrainRecipe",
    "run_vision_training_loop",
]
