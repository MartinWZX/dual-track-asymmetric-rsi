"""S5 Track B Vision package (M14-M15)."""

from __future__ import annotations

from .data_augment import AugmentRecipe, augment_sample_features, build_augment_recipe
from .export_and_kernel import KernelRecipe, apply_soft_nms, decode_and_calibrate_boxes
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
    "KernelRecipe",
    "LossAndOptimConfig",
    "TrainRecipe",
    "VisionBlockConfig",
    "apply_soft_nms",
    "augment_sample_features",
    "build_augment_recipe",
    "compute_focal_box_loss",
    "cosine_lr_schedule",
    "decode_and_calibrate_boxes",
    "get_activation",
    "run_vision_training_loop",
]
