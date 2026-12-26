"""S5 Track B (Local Foundation Vision, e.g., DETR / SAM) 2-layer pure-training package."""

from __future__ import annotations

from .data_augment import AugmentRecipe, augment_sample_features, build_augment_recipe
from .loss_and_optim import LossAndOptimConfig, compute_focal_box_loss, cosine_lr_schedule
from .model_blocks import (
    ACTIVATION_REGISTRY,
    DepthwiseMixBlock,
    VisionBlockConfig,
    get_activation,
)
from .train_vision import TrainRecipe, run_vision_training_loop

__all__ = [
    "ACTIVATION_REGISTRY",
    "AugmentRecipe",
    "DepthwiseMixBlock",
    "LossAndOptimConfig",
    "TrainRecipe",
    "VisionBlockConfig",
    "augment_sample_features",
    "build_augment_recipe",
    "compute_focal_box_loss",
    "cosine_lr_schedule",
    "get_activation",
    "run_vision_training_loop",
]
