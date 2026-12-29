"""M12 Track A LoRA and GRPO policy calibration recipe (pure-compute EVOLVE-BLOCK)."""

from __future__ import annotations

import math
from dataclasses import dataclass

# EVOLVE-BLOCK-START
DEFAULT_KL_PENALTY_BETA: float = 0.50
DEFAULT_WARMUP_RATIO: float = 0.15
DEFAULT_GRAD_CLIP_NORM: float = 0.85


@dataclass(frozen=True)
class LoraTrainRecipe:
    """Pure-compute Full FT / PEFT and SFT / RL / self-supervised training recipe."""

    training_mode: str = "peft_lora"
    learning_paradigm: str = "sft"
    lora_rank: int = 16
    lora_alpha: float = 32.0
    kl_penalty_beta: float = DEFAULT_KL_PENALTY_BETA
    warmup_ratio: float = DEFAULT_WARMUP_RATIO
    grad_clip_norm: float = DEFAULT_GRAD_CLIP_NORM
    epochs: int = 3
    base_lr: float = 0.0005
    grad_accum_steps: int = 4
    mixed_precision: str = "bf16"
    gradient_checkpointing: bool = True
    vision_encoder_freeze_policy: str = "frozen"


def run_lora_training_loop(
    samples: list[dict[str, object]],
    slice_weights: dict[str, float],
    recipe: LoraTrainRecipe,
    seed: int = 42,
) -> dict[str, float]:
    """Run deterministic in-memory LoRA/GRPO calibration returning scalar adapter state."""
    total_steps = max(1, recipe.epochs * max(1, len(samples)))
    rank_ratio = recipe.lora_alpha / float(max(1, recipe.lora_rank))
    slice_signal = sum(max(0.0, float(v)) for v in slice_weights.values())
    priority_bias = (
        0.20 * float(slice_weights.get("negation_logic", 0.0))
        + 0.18 * float(slice_weights.get("spatial_localization", 0.0))
        + 0.16 * float(slice_weights.get("occlusion_boundary", 0.0))
        + 0.14 * float(slice_weights.get("counting_reasoning", 0.0))
    )

    policy_state = 0.50
    running_loss = 0.80
    for step in range(total_steps):
        progress = float(step + 1) / float(total_steps)
        decay_denom = max(1e-6, 1.0 - recipe.warmup_ratio)
        decay_progress = min(1.0, max(0.0, (progress - recipe.warmup_ratio) / decay_denom))
        lr_scale = (
            progress / max(0.05, recipe.warmup_ratio)
            if progress < recipe.warmup_ratio
            else 0.5 * (1.0 + math.cos(math.pi * decay_progress))
        )
        target = 0.70 + 0.06 * math.sin(float(seed + step) * 0.25) + 0.16 * priority_bias
        raw_grad = (target - policy_state) * min(1.0, recipe.grad_clip_norm)
        kl_reg = recipe.kl_penalty_beta * (policy_state - 0.50) * 0.25
        policy_state = policy_state + 0.25 * lr_scale * (raw_grad - kl_reg)
        running_loss = 0.85 * running_loss + 0.15 * abs(target - policy_state)

    mode_bonus = 0.02 if recipe.training_mode == "full_ft" else 0.0
    paradigm_bonus = (
        0.04
        if recipe.learning_paradigm in {"grpo", "ppo", "dpo", "rlhf"}
        else (0.02 if recipe.learning_paradigm in {"unsupervised", "self_supervised"} else 0.0)
    )
    adapter_scale = max(
        0.20,
        min(
            1.50,
            0.45 * recipe.kl_penalty_beta
            + 0.30 * policy_state
            + 0.10 * rank_ratio
            + mode_bonus
            + paradigm_bonus,
        ),
    )
    kl_alignment = max(
        0.10,
        min(1.40, 0.50 + 0.35 * (1.0 - abs(recipe.kl_penalty_beta - 0.35)) + 0.15 * slice_signal),
    )
    confidence_bias = max(
        0.10,
        min(0.95, 0.48 * policy_state + 0.25 * recipe.warmup_ratio + 0.20 * priority_bias),
    )
    return {
        "adapter_scale": adapter_scale,
        "kl_alignment": kl_alignment,
        "confidence_bias": confidence_bias,
        "train_loss": running_loss,
    }
# EVOLVE-BLOCK-END


__all__ = [
    "DEFAULT_GRAD_CLIP_NORM",
    "DEFAULT_KL_PENALTY_BETA",
    "DEFAULT_WARMUP_RATIO",
    "LoraTrainRecipe",
    "run_lora_training_loop",
]
