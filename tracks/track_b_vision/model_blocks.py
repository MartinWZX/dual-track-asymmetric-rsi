"""M14 Track B micro-architecture blocks with frozen ACTIVATION_REGISTRY scaffold."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass


def _act_relu(x: float) -> float:
    return x if x > 0.0 else 0.0


def _act_silu(x: float) -> float:
    clamped = max(-30.0, min(30.0, x))
    return x / (1.0 + math.exp(-clamped))


def _act_gelu(x: float) -> float:
    clamped = max(-30.0, min(30.0, x))
    return 0.5 * x * (1.0 + math.tanh(math.sqrt(2.0 / math.pi) * (clamped + 0.044715 * clamped**3)))


def _act_leaky_relu(x: float) -> float:
    return x if x >= 0.0 else 0.1 * x


def _act_identity(x: float) -> float:
    return x


ACTIVATION_REGISTRY: dict[str, Callable[[float], float]] = {
    "relu": _act_relu,
    "silu": _act_silu,
    "gelu": _act_gelu,
    "leaky_relu": _act_leaky_relu,
    "identity": _act_identity,
}


def get_activation(name: str) -> Callable[[float], float]:
    """Return canonical pure-compute activation callable from frozen ACTIVATION_REGISTRY."""
    key = name.strip().lower()
    if key not in ACTIVATION_REGISTRY:
        raise ValueError(f"Unsupported activation {name!r}; expected {sorted(ACTIVATION_REGISTRY)}")
    return ACTIVATION_REGISTRY[key]


# EVOLVE-BLOCK-START
DEFAULT_RESIDUAL_GATE_ALPHA: float = 0.65
DEFAULT_CHANNEL_REDUCTION: float = 0.25
DEFAULT_DROPOUT_RATE: float = 0.10


@dataclass(frozen=True)
class VisionBlockConfig:
    """Configuration for lightweight Backbone/Neck/Head vision foundation blocks."""

    backbone_family: str = "detr_fpn"
    neck_channels: int = 32
    head_type: str = "detr_sam_head"
    activation_name: str = "silu"
    residual_gate_alpha: float = DEFAULT_RESIDUAL_GATE_ALPHA
    channel_reduction: float = DEFAULT_CHANNEL_REDUCTION
    dropout_rate: float = DEFAULT_DROPOUT_RATE
    hidden_channels: int = 32
    num_scales: int = 3
    text_encoder_type: str = "none"
    presence_head_enabled: bool = False


class DepthwiseMixBlock:
    """Pure-compute multi-scale gated mixing block compatible with CPU mock and tensor flows."""

    def __init__(self, config: VisionBlockConfig | None = None) -> None:
        self.config = config if config is not None else VisionBlockConfig()
        self.activation = ACTIVATION_REGISTRY.get(
            self.config.activation_name.strip().lower(),
            ACTIVATION_REGISTRY["silu"],
        )

    def forward_vector(self, vector: list[float]) -> list[float]:
        """Project a 1D feature vector through gated residual mixing."""
        if not vector:
            return []
        alpha = max(0.05, min(0.99, self.config.residual_gate_alpha))
        reduction = max(0.05, min(0.95, self.config.channel_reduction))
        mean_val = sum(vector) / float(len(vector))
        projected: list[float] = []
        for idx, val in enumerate(vector):
            mixed = val * (1.0 - reduction) + mean_val * reduction + 0.03 * float(idx % 3)
            activated = self.activation(mixed)
            out = alpha * activated + (1.0 - alpha) * val
            projected.append(out)
        return projected


def compute_block_capacity_factor(config: VisionBlockConfig) -> float:
    """Compute bounded capacity factor driven by block hyperparameters."""
    scale_term = min(1.0, float(max(1, config.num_scales)) / 4.0)
    return max(
        0.1,
        min(
            1.5,
            0.55 * config.residual_gate_alpha
            + 0.25 * (1.0 - config.channel_reduction)
            + 0.20 * (1.0 - config.dropout_rate) * scale_term,
        ),
    )
# EVOLVE-BLOCK-END


__all__ = [
    "ACTIVATION_REGISTRY",
    "DEFAULT_CHANNEL_REDUCTION",
    "DEFAULT_DROPOUT_RATE",
    "DEFAULT_RESIDUAL_GATE_ALPHA",
    "DepthwiseMixBlock",
    "VisionBlockConfig",
    "compute_block_capacity_factor",
    "get_activation",
]
