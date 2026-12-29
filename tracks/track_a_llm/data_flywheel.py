"""M12 Track A hard-case data flywheel curriculum recipe (pure-compute EVOLVE-BLOCK)."""

from __future__ import annotations

from dataclasses import dataclass

# EVOLVE-BLOCK-START
DEFAULT_HARD_CASE_UPSAMPLE: float = 0.60
DEFAULT_BUCKET_CAP_RATIO: float = 0.45
DEFAULT_CURRICULUM_TEMPERATURE: float = 0.75
DEFAULT_CLEAN_NOISE_THRESHOLD: float = 0.15
DEFAULT_DOMAIN_MIX_RATIO: float = 0.50
DEFAULT_AUG_DIVERSITY_WEIGHT: float = 0.25


@dataclass(frozen=True)
class FlywheelRecipe:
    """Pure-compute data cleaning, hard-case mining, mixing, and replay curriculum."""

    hard_case_upsample: float = DEFAULT_HARD_CASE_UPSAMPLE
    bucket_cap_ratio: float = DEFAULT_BUCKET_CAP_RATIO
    curriculum_temperature: float = DEFAULT_CURRICULUM_TEMPERATURE
    min_sample_weight: float = 0.25
    clean_noise_threshold: float = DEFAULT_CLEAN_NOISE_THRESHOLD
    domain_mix_ratio: float = DEFAULT_DOMAIN_MIX_RATIO
    aug_diversity_weight: float = DEFAULT_AUG_DIVERSITY_WEIGHT
    dedup_sim_threshold: float = 0.92
    max_context_tokens: int = 4096
    max_image_pixels: int = 589824
    max_visual_tiles: int = 4
    multimodal_mix_ratio: float = 0.35


def build_flywheel_recipe(slice_weights: dict[str, float] | None = None) -> FlywheelRecipe:
    """Adapt flywheel sampling weights from aggregated failure-bucket distributions."""
    weights = slice_weights or {}
    neg_w = float(weights.get("negation_logic", 0.0)) + float(weights.get("tool_parse_error", 0.0))
    count_w = float(weights.get("counting_reasoning", 0.0)) + float(
        weights.get("json_format_error", 0.0)
    )
    occ_w = float(weights.get("occlusion_boundary", 0.0)) + float(
        weights.get("long_context_timeout", 0.0)
    )
    upsample = min(0.95, DEFAULT_HARD_CASE_UPSAMPLE + 0.35 * (neg_w + occ_w))
    cap_ratio = min(0.85, max(0.20, DEFAULT_BUCKET_CAP_RATIO + 0.20 * count_w))
    return FlywheelRecipe(
        hard_case_upsample=upsample,
        bucket_cap_ratio=cap_ratio,
        curriculum_temperature=DEFAULT_CURRICULUM_TEMPERATURE,
        min_sample_weight=0.25,
        clean_noise_threshold=DEFAULT_CLEAN_NOISE_THRESHOLD,
        domain_mix_ratio=DEFAULT_DOMAIN_MIX_RATIO,
        aug_diversity_weight=DEFAULT_AUG_DIVERSITY_WEIGHT,
    )


def compute_sample_weights(
    samples: list[dict[str, object]],
    slice_weights: dict[str, float],
    recipe: FlywheelRecipe,
) -> list[float]:
    """Assign bounded curriculum weights to in-memory training records."""
    if not samples:
        return []
    total_slice = sum(max(0.0, float(v)) for v in slice_weights.values())
    temp = max(0.10, recipe.curriculum_temperature)
    weights: list[float] = []
    for idx, sample in enumerate(samples):
        bucket = str(sample.get("error_bucket", ""))
        bucket_priority = max(0.0, float(slice_weights.get(bucket, 0.0)))
        raw = max(
            1e-6,
            recipe.min_sample_weight
            + recipe.hard_case_upsample
            * (bucket_priority + 0.10 * total_slice + 0.02 * float(idx % 5)),
        )
        scaled = raw ** (1.0 / temp)
        capped = max(recipe.min_sample_weight, min(1.0 + recipe.bucket_cap_ratio, scaled))
        weights.append(capped)
    return weights


def compute_flywheel_gain(recipe: FlywheelRecipe, slice_weights: dict[str, float]) -> float:
    """Compute scalar curriculum calibration factor from flywheel recipe and slice weights."""
    slice_signal = sum(max(0.0, float(v)) for v in slice_weights.values())
    base = (
        0.045
        + 0.44 * recipe.hard_case_upsample
        + 0.22 * recipe.bucket_cap_ratio
        + 0.14 * (1.0 - min(0.90, recipe.curriculum_temperature * 0.5))
        + 0.10 * max(0.0, min(1.0, recipe.domain_mix_ratio))
        + 0.10 * max(0.0, min(1.0, recipe.aug_diversity_weight))
        - 0.05 * max(0.0, min(0.8, recipe.clean_noise_threshold))
    )
    return max(0.10, min(1.50, base + 0.28 * slice_signal))
# EVOLVE-BLOCK-END


__all__ = [
    "DEFAULT_AUG_DIVERSITY_WEIGHT",
    "DEFAULT_BUCKET_CAP_RATIO",
    "DEFAULT_CLEAN_NOISE_THRESHOLD",
    "DEFAULT_CURRICULUM_TEMPERATURE",
    "DEFAULT_DOMAIN_MIX_RATIO",
    "DEFAULT_HARD_CASE_UPSAMPLE",
    "FlywheelRecipe",
    "build_flywheel_recipe",
    "compute_flywheel_gain",
    "compute_sample_weights",
]
