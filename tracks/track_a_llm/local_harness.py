"""M11 Track A visual-token pruning and bounded retry harness (pure-compute EVOLVE-BLOCK)."""

from __future__ import annotations

import re
from dataclasses import dataclass

# EVOLVE-BLOCK-START
DEFAULT_VISUAL_TOKEN_BUDGET_RATIO: float = 0.65
DEFAULT_RETRY_CONFIDENCE_FLOOR: float = 0.55
DEFAULT_MAX_RETRY_ATTEMPTS: int = 2


@dataclass(frozen=True)
class HarnessConfig:
    """Pure-compute configuration for context token pruning and structured retry."""

    visual_token_budget_ratio: float = DEFAULT_VISUAL_TOKEN_BUDGET_RATIO
    retry_confidence_floor: float = DEFAULT_RETRY_CONFIDENCE_FLOOR
    max_retry_attempts: int = DEFAULT_MAX_RETRY_ATTEMPTS
    strip_markdown_fences: bool = True


def prune_visual_tokens(
    features: list[list[float]],
    config: HarnessConfig,
) -> list[list[float]]:
    """Retain highest-salience visual feature rows within the configured token budget."""
    if not features:
        return [[0.5, 0.5, 0.4, 0.4]]
    ratio = max(0.10, min(1.0, config.visual_token_budget_ratio))
    keep_count = max(1, min(len(features), int(round(float(len(features)) * ratio))))
    scored: list[tuple[float, int, list[float]]] = []
    for idx, row in enumerate(features):
        energy = sum(abs(v) for v in row) / float(max(1, len(row)))
        scored.append((energy, idx, row))
    scored.sort(key=lambda item: (-item[0], item[1]))
    kept = sorted(scored[:keep_count], key=lambda item: item[1])
    return [item[2] for item in kept]


def extract_structured_answer(raw_text: str, config: HarnessConfig) -> str:
    """Clean candidate output text using regex normalization without banned helpers."""
    cleaned = raw_text.strip()
    if config.strip_markdown_fences:
        cleaned = re.sub(r"```[a-zA-Z0-9_-]*", " ", cleaned)
        cleaned = cleaned.replace("```", " ")
    match = re.search(r'"answer_text"\s*:\s*"([^"]+)"', cleaned)
    if match is not None:
        cleaned = match.group(1)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned if cleaned else "unknown"


def should_retry_answer(
    answer_text: str,
    confidence: float,
    attempt: int,
    config: HarnessConfig,
) -> bool:
    """Determine whether a single-step diagnostic retry is warranted within budget."""
    if attempt >= max(0, config.max_retry_attempts):
        return False
    if not answer_text.strip() or answer_text.strip().lower() == "unknown":
        return True
    return confidence < config.retry_confidence_floor


def compute_harness_score(config: HarnessConfig, prompt_directives: str) -> float:
    """Compute bounded calibration score from harness hyperparameters and prompt cues."""
    lowered = prompt_directives.lower()
    directive_bonus = 0.0
    if "count" in lowered or "quantity" in lowered:
        directive_bonus += 0.04
    if "color" in lowered or "negation" in lowered or "spatial" in lowered:
        directive_bonus += 0.08
    if "minimal" in lowered or "single-word" in lowered:
        directive_bonus -= 0.12
    base = (
        0.48 * max(0.05, min(1.0, config.visual_token_budget_ratio))
        + 0.34 * max(0.05, min(1.0, config.retry_confidence_floor))
        + 0.08 * float(min(4, max(1, config.max_retry_attempts)))
        + directive_bonus
    )
    return max(0.10, min(1.40, base))
# EVOLVE-BLOCK-END


__all__ = [
    "DEFAULT_MAX_RETRY_ATTEMPTS",
    "DEFAULT_RETRY_CONFIDENCE_FLOOR",
    "DEFAULT_VISUAL_TOKEN_BUDGET_RATIO",
    "HarnessConfig",
    "compute_harness_score",
    "extract_structured_answer",
    "prune_visual_tokens",
    "should_retry_answer",
]
