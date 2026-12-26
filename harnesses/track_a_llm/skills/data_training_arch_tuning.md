# Track A Skill: Layer 2 (Data & Training) & Layer 3 (Arch / Loss / Optim)

Use this skill when `axis_id` is `"data_and_training"` (`tracks/track_a_llm/data_flywheel.py`, `tracks/track_a_llm/train_lora.py`) or `"model_arch_loss_optim"` (`tracks/track_a_llm/proxy_arch.py`, `tracks/track_a_llm/loss_and_optim.py`).

## Layer 2: Data-Driven Training Optimization (`data_and_training`)

1. **Data Optimization (`data_flywheel.py`)**:
   - Tune data cleaning, deduplication (`dedup_sim_threshold`), quality filtering, domain & text/VLM mix ratios (`multimodal_mix_ratio`), image resolution & dynamic tiling caps (`max_image_pixels`, `max_visual_tiles`), instruction/dialogue formatting, hard-case upsampling, and context-length distribution (`max_context_tokens`) from aggregated error-bucket proportions.
2. **Training Mode & Learning Paradigm (`train_lora.py`)**:
   - Choose and calibrate **training mode** (`full_ft`, `peft_lora`, `peft_qlora`, `peft_adapter`) and **learning paradigm** (`sft`, `rlhf`, `grpo`, `ppo`, `dpo`, `unsupervised`, `self_supervised`).
   - Respect single-GPU VRAM realities: 7B+ BF16 Full FT (~88GB VRAM) exceeds 24–48GB GPUs, so prioritize `peft_qlora`/`peft_lora` for >=7B and reserve `full_ft` for 0.5B–3B models. Train from clean base weights (no serial LoRA stacking, zero knowledge distillation).
   - Adjust LoRA rank/alpha, KL penalty, warmup ratio, `vision_encoder_freeze_policy` (`frozen`/`top_layers`/`full`), gradient accumulation (`grad_accum_steps`), mixed precision (`bf16`/`fp16`), `gradient_checkpointing`, and gradient clipping purely via AST-whitelisted compute primitives.

## Layer 3: Architecture, Loss & Optimizer (`model_arch_loss_optim`)

1. **Micro-Architecture (`proxy_arch.py`)**:
   - Tune VRAM-aware small-parameter architecture parameters (GQA KV sharing, SwiGLU expansion, gate mixing, context/depth settings, and VLM `vision_encoder_type` / `projector_type`) while keeping compute/memory balanced.
2. **Loss Function & Optimizer (`loss_and_optim.py`)**:
   - Adjust SFT cross-entropy, prompt-token & visual-placeholder loss masking (`loss_mask_prompt_tokens`, `loss_mask_visual_tokens`), differential `vision_encoder_lr_mult`, RL KL, and self-supervised loss weights, label smoothing, optimizer choice, weight decay, gradient clipping, and Warmup/Cosine/Linear LR schedules.
   - Track visual grounding accuracy, format compliance, hallucination rate, and general retention anti-forgetting alongside task accuracy. Do NOT introduce deployment optimization logic.
