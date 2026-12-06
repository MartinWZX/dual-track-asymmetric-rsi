# Track A Skill: LoRA, Data Flywheel & Infra Tuning

Use this skill when `axis_id` is `"data_train_arch"` (`tracks/track_a_llm/data_flywheel.py`, `tracks/track_a_llm/train_lora.py`, `tracks/track_a_llm/proxy_arch.py`) or `"infra"` (`tracks/track_a_llm/infra_config.py`).

## Guidelines

1. **Hard-Case Flywheel (`data_flywheel.py`)**:
   - Re-weight or curate pure in-memory training/curriculum examples based on aggregated failure-bucket proportions rather than overfitting single examples.
2. **LoRA / GRPO & Proxy Architecture (`train_lora.py`, `proxy_arch.py`)**:
   - Tune LoRA rank/alpha, learning-rate warmup/cosine schedules, KL penalty, or proxy attention/MLP scaling purely via `torch` / `torch.nn` / `torch.optim` primitives.
   - Always call zero-arg `super().__init__()` and traverse submodules via `named_children()` or `parameters()` (never `modules()`).
3. **Quantization & KV-Cache Infra (`infra_config.py`)**:
   - Return pure configuration dictionaries/dataclasses controlling quantization bits, KV-cache eviction policy, or batching thresholds that improve `effective_fps` while staying below `max_vram_mb`.
