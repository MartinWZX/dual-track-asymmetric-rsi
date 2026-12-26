# Track B Skill: Layer 1 — Vision Data & Training Optimization

Use this skill when `axis_id` is `"data_and_training"` (`tracks/track_b_vision/data_augment.py`, `tracks/track_b_vision/train_vision.py`). Track B has **no prompt layer** and **no export/deployment layer**.

## Guidelines

1. **Data Cleaning & Vision Augmentation (`data_augment.py`)**:
   - Tune dataset denoising score floors, small-object oversampling/crop-paste ratios, occlusion cutout, scale jitter, and low-light / rain-fog photometric augmentation to address hard failure slices.
2. **Training Mode & Learning Paradigm (`train_vision.py`)**:
   - Calibrate **training mode** (`full_ft`, `peft_lora`, `peft_adapter`) and **learning paradigm** (`supervised`, `reinforcement`, `unsupervised`, `self_supervised`).
   - Adjust EMA decay, warmup fraction, gradient clipping, pseudo-label confidence threshold, and contrastive temperature purely in memory without file I/O or export calls.
