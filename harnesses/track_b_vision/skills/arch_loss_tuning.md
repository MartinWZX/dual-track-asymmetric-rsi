# Track B Skill: Layer 2 — Vision Architecture, Loss & Optimizer Tuning

Use this skill when `axis_id` is `"model_arch_loss_optim"` (`tracks/track_b_vision/model_blocks.py`, `tracks/track_b_vision/loss_and_optim.py`).

## Guidelines

1. **Backbone / Neck / Head Micro-Architecture (`model_blocks.py`)**:
   - Design/prune lightweight depthwise-separable, residual, or attention-gated feature-fusion blocks (`backbone_family`, `neck_channels`, `head_type`, `residual_gate_alpha`, `channel_reduction`, `dropout_rate`, `text_encoder_type`, `presence_head_enabled`) for DETR / SAM 3 / SigLIP / ViT / MMDetection / Apache-2.0 YOLOX tasks (zero knowledge distillation).
   - Always use zero-arg `super().__init__()`, avoid leading `_` on block helper methods/attributes, and use `named_children()` or `parameters()` (never `modules()`).
2. **Task-Specific Loss & Optimizer (`loss_and_optim.py`)**:
   - Match and balance **CIoU / GIoU, Focal Loss, Dice Loss, Cross-Entropy**, **SigLIP pairwise Sigmoid contrastive loss** (`sigmoid_contrastive_weight`, small-batch friendly), and **SAM 3 presence loss** (`presence_loss_weight`), label smoothing, optimizer choice, weight decay, and cosine LR scheduling alongside AMP.
   - Preserve exact tensor/list input-output shapes expected by `tracks/track_b_vision/runner.py`.
