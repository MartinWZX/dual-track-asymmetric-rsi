"""M12 Track A proxy architecture ablation block (pure-compute EVOLVE-BLOCK).

Proxy-to-Target Transfer Limitations (Explicit Design Disclosure):
1. Scale & Emergence Gap: Compact proxy transformers (narrower hidden width, fewer layers,
   and shorter sequence windows) cannot reliably reproduce emergent multi-step tool calling,
   negation tracking, or long-context retrieval transitions in full-scale target LLMs.
2. KV-Cache & Quantization Sensitivity Divergence: Activation outlier magnitudes and
   attention-sink distributions shift with model width and depth; a GQA ratio or INT4 group
   size tuned on proxy blocks may fail to extrapolate and can induce target quant_drop.
3. Non-Monotonic Hyperparameter Scaling: Optimal learning rates, LoRA rank/alpha ratios, and
   KL penalties do not transfer linearly without width-aware rescaling and target validation.
4. Gating Policy: Proxy architecture metrics serve solely as a fast directional ablation
   filter inside M12; promotion remains gated by full target-runner Pareto evaluation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# EVOLVE-BLOCK-START
DEFAULT_PROXY_GATE_ALPHA: float = 0.62
DEFAULT_GQA_KV_RATIO: float = 0.25
DEFAULT_SWIGLU_EXPANSION: float = 2.5


@dataclass(frozen=True)
class ProxyArchConfig:
    """Hyperparameters for lightweight GQA + SwiGLU proxy ablation blocks."""

    proxy_gate_alpha: float = DEFAULT_PROXY_GATE_ALPHA
    gqa_kv_ratio: float = DEFAULT_GQA_KV_RATIO
    swiglu_expansion: float = DEFAULT_SWIGLU_EXPANSION
    hidden_dim: int = 64
    num_proxy_layers: int = 2
    sliding_window_tokens: int = 256
    vision_encoder_type: str = "vit_l"
    projector_type: str = "mlp_2x"


class ProxyAttentionMixer:
    """Pure-compute surrogate GQA/SwiGLU feature mixer for fast M12 directional ablations."""

    def __init__(self, config: ProxyArchConfig | None = None) -> None:
        self.config = config if config is not None else ProxyArchConfig()

    def forward_vector(self, vector: list[float]) -> list[float]:
        """Project a 1D salience vector through gated SwiGLU-style residual mixing."""
        if not vector:
            return []
        alpha = max(0.05, min(0.99, self.config.proxy_gate_alpha))
        kv_ratio = max(0.10, min(1.0, self.config.gqa_kv_ratio))
        mean_val = sum(vector) / float(len(vector))
        projected: list[float] = []
        for idx, val in enumerate(vector):
            mixed = val * (1.0 - 0.5 * kv_ratio) + mean_val * (0.5 * kv_ratio) + 0.02 * float(
                idx % 4
            )
            clamped = max(-20.0, min(20.0, mixed))
            silu = clamped / (1.0 + math.exp(-clamped))
            gated = silu * (0.5 + 0.2 * min(4.0, self.config.swiglu_expansion))
            projected.append(alpha * gated + (1.0 - alpha) * val)
        return projected


def compute_proxy_capacity_factor(config: ProxyArchConfig) -> float:
    """Compute bounded proxy capacity factor reflecting GQA sharing and gate mixing."""
    depth_term = min(1.0, float(max(1, config.num_proxy_layers)) / 4.0)
    expansion_term = min(1.0, max(0.2, config.swiglu_expansion / 4.0))
    return max(
        0.10,
        min(
            1.50,
            0.55 * config.proxy_gate_alpha
            + 0.25 * (1.0 - config.gqa_kv_ratio)
            + 0.20 * expansion_term * depth_term,
        ),
    )
# EVOLVE-BLOCK-END


__all__ = [
    "DEFAULT_GQA_KV_RATIO",
    "DEFAULT_PROXY_GATE_ALPHA",
    "DEFAULT_SWIGLU_EXPANSION",
    "ProxyArchConfig",
    "ProxyAttentionMixer",
    "compute_proxy_capacity_factor",
]
