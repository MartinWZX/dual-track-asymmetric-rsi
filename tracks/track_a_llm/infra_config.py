"""M13 Track A quantization and KV-cache inference recipe (pure-compute EVOLVE-BLOCK)."""

from __future__ import annotations

from dataclasses import dataclass

# EVOLVE-BLOCK-START
DEFAULT_KV_SINK_RETENTION_RATIO: float = 0.55
DEFAULT_KV_EVICTION_THRESHOLD: float = 0.80
DEFAULT_QUANT_CALIBRATION_SCALE: float = 0.88


@dataclass(frozen=True)
class InfraRecipe:
    """Pure-data quantization, attention-sink retention, and KV-cache paging configuration."""

    weight_bits: int = 4
    kv_cache_dtype: str = "int8"
    kv_group_size: int = 64
    sink_retention_ratio: float = DEFAULT_KV_SINK_RETENTION_RATIO
    eviction_threshold: float = DEFAULT_KV_EVICTION_THRESHOLD
    quant_calibration_scale: float = DEFAULT_QUANT_CALIBRATION_SCALE
    prefill_chunk_tokens: int = 512
    max_batch_tokens: int = 2048


def compute_infra_efficiency(recipe: InfraRecipe) -> float:
    """Compute bounded inference efficiency factor from quantization and KV-cache policy."""
    dtype_bonus = 0.15 if recipe.kv_cache_dtype == "int8" else 0.10
    bits_term = 0.25 if recipe.weight_bits <= 4 else 0.18
    score = (
        0.45 * max(0.05, min(1.0, recipe.sink_retention_ratio))
        + 0.20 * max(0.05, min(1.0, recipe.eviction_threshold))
        + 0.15 * max(0.10, min(1.2, recipe.quant_calibration_scale))
        + dtype_bonus
        + bits_term
    )
    return max(0.10, min(1.50, score))
# EVOLVE-BLOCK-END


__all__ = [
    "DEFAULT_KV_EVICTION_THRESHOLD",
    "DEFAULT_KV_SINK_RETENTION_RATIO",
    "DEFAULT_QUANT_CALIBRATION_SCALE",
    "InfraRecipe",
    "compute_infra_efficiency",
]
