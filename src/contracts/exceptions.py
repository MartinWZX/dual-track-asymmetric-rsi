"""Centralized domain exceptions for the Dual-Track Asymmetric RSI system."""

from __future__ import annotations


class RsiBaseError(Exception):
    """Common base exception for all RSI domain errors."""


class PricingNotFoundError(RsiBaseError):
    """Raised when a requested model is missing from configs/pricing.yaml (M1)."""


class BudgetExceededError(RsiBaseError):
    """Raised when an outbound LLM call would exceed daily or run budget (M1)."""


class CloudEgressPrivacyError(RsiBaseError):
    """Raised when an outbound cloud payload contains restricted raw/PII data (M1/M4)."""


class ReadOnlyViolationError(RsiBaseError):
    """Raised when a path or write operation violates read-only boundaries (M16/M18)."""


class IntegrityViolationError(RsiBaseError):
    """Raised when eval_readonly manifest verification fails or anchor is unset (M16/M17)."""


class TemporalLeakageError(RsiBaseError):
    """Raised on missing, malformed, or post-cutoff knowledge dates (M6)."""


class MetaStateTransitionError(RsiBaseError):
    """Raised on invalid outer meta-evolution FSM transitions (M3)."""


class MetaCooldownActiveError(RsiBaseError):
    """Raised when proposing a harness revision while cooldown is active (M3)."""


class PatchValidationError(RsiBaseError):
    """Raised when an evolved .py or .md patch violates AST or boundary rules (M9)."""


class SandboxExecutionError(RsiBaseError):
    """Raised when isolated sandbox execution or NVML probing fails (M16/M17)."""


__all__ = [
    "BudgetExceededError",
    "CloudEgressPrivacyError",
    "IntegrityViolationError",
    "MetaCooldownActiveError",
    "MetaStateTransitionError",
    "PatchValidationError",
    "PricingNotFoundError",
    "ReadOnlyViolationError",
    "RsiBaseError",
    "SandboxExecutionError",
    "TemporalLeakageError",
]
