# Track B Skill: Architecture Blocks & Loss/Optimizer Tuning

Use this skill when `axis_id` is `"model_and_loss"` (`tracks/track_b_vision/model_blocks.py`, `tracks/track_b_vision/loss_and_optim.py`, `tracks/track_b_vision/train_vision.py`).

## Guidelines

1. **Micro-Architecture Blocks (`model_blocks.py`)**:
   - Design lightweight depthwise-separable, residual, or attention-gated `nn.Module` blocks that maximize representational efficiency per FLOP and per MB of VRAM.
   - Always use zero-arg `super().__init__()`, avoid leading `_` on block helper methods/attributes, and use `named_children()` or `parameters()` (never `modules()`).
2. **Loss & Optimizer (`loss_and_optim.py`, `train_vision.py`)**:
   - Refine focal/smooth-L1/cosine-annealing schedules, gradient clipping, or label smoothing using pure `torch` and `torch.nn.functional` operators.
   - Preserve exact tensor input/output shapes expected by `tracks/track_b_vision/runner.py`.
