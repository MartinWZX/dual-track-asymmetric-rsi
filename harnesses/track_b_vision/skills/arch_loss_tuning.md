# Track B Skill: Layer 2 — Vision Architecture, Loss & Optimizer Tuning

Use this skill when `axis_id` is `"model_arch_loss_optim"` (`tracks/track_b_vision/model_blocks.py`, `tracks/track_b_vision/loss_and_optim.py`).

## Guidelines

1. **Backbone / Neck / Head Micro-Architecture (`model_blocks.py`)**:
   - Design lightweight depthwise-separable, residual, or attention-gated blocks (`backbone_family`, `neck_channels`, `head_type`, `residual_gate_alpha`, `channel_reduction`, `dropout_rate`) optimized for representation quality and training stability.
   - Always use zero-arg `super().__init__()`, avoid leading `_` on block helper methods/attributes, and use `named_children()` or `parameters()` (never `modules()`).
2. **Multi-Task Loss & Optimizer (`loss_and_optim.py`)**:
   - Balance focal classification, box L1, GIoU, and segmentation mask Dice losses alongside label smoothing, optimizer choice, weight decay, and cosine LR scheduling.
   - Preserve exact tensor/list input-output shapes expected by `tracks/track_b_vision/runner.py`.
