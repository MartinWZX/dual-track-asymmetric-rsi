"""M14 Track B hard-case vision augmentation recipe (pure-compute EVOLVE-BLOCK)."""

from __future__ import annotations

import math
from dataclasses import dataclass

# EVOLVE-BLOCK-START
DEFAULT_SCALE_JITTER: float = 0.25
DEFAULT_SMALL_OBJECT_OVERSAMPLE: float = 0.40
DEFAULT_PHOTOMETRIC_JITTER: float = 0.15
DEFAULT_OCCLUSION_CUTOUT: float = 0.20
DEFAULT_HORIZONTAL_FLIP_PROB: float = 0.50
DEFAULT_DENOISE_SCORE_FLOOR: float = 0.15
DEFAULT_LOW_LIGHT_RAIN_FOG_PROB: float = 0.20


@dataclass(frozen=True)
class AugmentRecipe:
    """Pure-compute cleaning, denoising, and vision augmentation hyperparameters."""

    scale_jitter: float = DEFAULT_SCALE_JITTER
    small_object_oversample: float = DEFAULT_SMALL_OBJECT_OVERSAMPLE
    photometric_jitter: float = DEFAULT_PHOTOMETRIC_JITTER
    occlusion_cutout: float = DEFAULT_OCCLUSION_CUTOUT
    horizontal_flip_prob: float = DEFAULT_HORIZONTAL_FLIP_PROB
    denoise_score_floor: float = DEFAULT_DENOISE_SCORE_FLOOR
    low_light_rain_fog_prob: float = DEFAULT_LOW_LIGHT_RAIN_FOG_PROB
    mosaic_prob: float = 0.25
    mixup_prob: float = 0.15
    cutmix_prob: float = 0.15
    multi_scale_min_ratio: float = 0.80
    class_balance_power: float = 0.50
    concept_phrase_max_words: int = 4
    neg_concept_ratio: float = 0.30


def build_augment_recipe(slice_weights: dict[str, float] | None = None) -> AugmentRecipe:
    """Adapt augmentation recipe weights from aggregated failure-slice priorities."""
    weights = slice_weights or {}
    small_boost = min(0.35, float(weights.get("small_object_box", 0.0)) * 0.45)
    occ_boost = min(0.30, float(weights.get("occlusion_boundary", 0.0)) * 0.40)
    shape_boost = min(0.20, float(weights.get("shape_classification", 0.0)) * 0.25)
    return AugmentRecipe(
        scale_jitter=min(0.95, DEFAULT_SCALE_JITTER + shape_boost),
        small_object_oversample=min(0.95, DEFAULT_SMALL_OBJECT_OVERSAMPLE + small_boost),
        photometric_jitter=DEFAULT_PHOTOMETRIC_JITTER,
        occlusion_cutout=min(0.95, DEFAULT_OCCLUSION_CUTOUT + occ_boost),
        horizontal_flip_prob=DEFAULT_HORIZONTAL_FLIP_PROB,
        denoise_score_floor=DEFAULT_DENOISE_SCORE_FLOOR,
        low_light_rain_fog_prob=min(0.85, DEFAULT_LOW_LIGHT_RAIN_FOG_PROB + 0.15 * occ_boost),
    )


def augment_sample_features(
    features: list[list[float]],
    width: int,
    height: int,
    recipe: AugmentRecipe,
    seed: int = 42,
) -> list[list[float]]:
    """Apply deterministic in-memory feature perturbation matching recipe bounds."""
    aspect = float(max(1, width)) / float(max(1, height))
    phase_angle = float((seed % 97) + 1) * 0.03125
    scale_factor = 1.0 + (recipe.scale_jitter - 0.25) * 0.35 * math.cos(phase_angle)
    contrast_bias = (recipe.photometric_jitter - 0.15) * 0.25
    transformed: list[list[float]] = []
    for row_idx, row in enumerate(features):
        row_out: list[float] = []
        for col_idx, val in enumerate(row):
            shift = 0.02 * math.sin(phase_angle + float(row_idx + col_idx))
            adjusted = val * scale_factor * (0.95 + 0.05 * aspect) + contrast_bias + shift
            clamped = max(0.0, min(1.5, adjusted))
            row_out.append(clamped)
        transformed.append(row_out)
    return transformed


def compute_augment_gain(recipe: AugmentRecipe, slice_weights: dict[str, float]) -> float:
    """Compute scalar calibration factor from augmentation recipe and slice weights."""
    small_w = float(slice_weights.get("small_object_box", 0.0))
    occ_w = float(slice_weights.get("occlusion_boundary", 0.0))
    base = (
        0.38 * recipe.scale_jitter
        + 0.25 * recipe.small_object_oversample
        + 0.14 * recipe.occlusion_cutout
        + 0.08 * recipe.photometric_jitter
        + 0.10 * max(0.0, min(1.0, recipe.low_light_rain_fog_prob))
        + 0.05 * max(0.0, min(1.0, recipe.denoise_score_floor))
    )
    return max(0.05, min(1.5, base + 0.25 * small_w + 0.20 * occ_w))
# EVOLVE-BLOCK-END


__all__ = [
    "AugmentRecipe",
    "DEFAULT_DENOISE_SCORE_FLOOR",
    "DEFAULT_HORIZONTAL_FLIP_PROB",
    "DEFAULT_LOW_LIGHT_RAIN_FOG_PROB",
    "DEFAULT_OCCLUSION_CUTOUT",
    "DEFAULT_PHOTOMETRIC_JITTER",
    "DEFAULT_SCALE_JITTER",
    "DEFAULT_SMALL_OBJECT_OVERSAMPLE",
    "augment_sample_features",
    "build_augment_recipe",
    "compute_augment_gain",
]
