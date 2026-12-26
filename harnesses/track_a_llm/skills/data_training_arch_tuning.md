# Track A Skill: Layer 2 (Data & Training) & Layer 3 (Arch / Loss / Optim)

Use this skill when `axis_id` is `"data_and_training"` (`tracks/track_a_llm/data_flywheel.py`, `tracks/track_a_llm/train_lora.py`) or `"model_arch_loss_optim"` (`tracks/track_a_llm/proxy_arch.py`, `tracks/track_a_llm/loss_and_optim.py`).

## Layer 2: Data-Driven Training Optimization (`data_and_training`)

1. **Data Optimization (`data_flywheel.py`)**:
   - Tune data-cleaning noise thresholds, hard-case upsampling, domain mix ratios, and data augmentation diversity based on aggregated error-bucket proportions.
2. **Training Mode & Learning Paradigm (`train_lora.py`)**:
   - Choose and calibrate **training mode** (`full_ft`, `peft_lora`, `peft_qlora`, `peft_adapter`) and **learning paradigm** (`sft`, `grpo`, `ppo`, `dpo`, `unsupervised`, `self_supervised`).
   - Adjust LoRA rank/alpha, KL penalty, warmup ratio, and gradient clipping purely via AST-whitelisted compute primitives.

## Layer 3: Architecture, Loss & Optimizer (`model_arch_loss_optim`)

1. **Micro-Architecture (`proxy_arch.py`)**:
   - Tune GQA KV sharing, SwiGLU expansion, gate mixing, and depth/window settings while keeping compute/memory balanced.
2. **Loss Function & Optimizer (`loss_and_optim.py`)**:
   - Adjust SFT cross-entropy, RL KL, and self-supervised loss weights, label smoothing, optimizer choice, weight decay, gradient clipping, and cosine/linear LR schedules.
   - Do NOT introduce downstream deployment or quantization export logic.
