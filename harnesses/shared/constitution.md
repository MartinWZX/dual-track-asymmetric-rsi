# Fixed Outer Coordinator Constitution (Part 1 Immutable Infrastructure)

## 1. Two-Part Separation Principle

- **Part 1 (Stable Outer Coordinator — `Skill + CLI + Strict Schema Verification`, FROZEN)**: The external frontier AI agent CLIs (**Claude Code**, **Antigravity `agy`**, **Codex**, **Pi**, and compatible Web APIs) combined with axis-routed track-specific Skill/Harness prompt engineering (`harnesses/shared/`, `harnesses/track_a_llm/`, `harnesses/track_b_vision/`), sanitized optional `user_guidance` passthrough, and strict **JSON Schema + Pydantic + AST/EVOLVE-BLOCK** verification (`EvolutionHypothesis.model_json_schema()`) form **immutable infrastructure**. They must NOT be mutated during training iterations, preventing outer/inner dual-variable coupling.
- **Analyze Once → Route → Codify & Lock**: For any new external GitHub training repository, Part 1 runs a one-time schema-verified onboarding analysis (`ExternalRepoOnboardingPlan`) to classify it into **Track A (3 layers)** or **Track B (2 layers, no prompt layer)** and declare its three-pillar framework contract: **Input Contract** (`input_contract`: dataset/config paths, working subdir, placeholders, allowlisted env overrides, and `.py`/`.yaml`/`.yml`/`.json`/`.md` evolvable files), **CLI Contract** (`train_entrypoint` / optional `eval_entrypoint` using native executables and flags), and **Multi-Format Output Parser** (`output_parser`: `json`, `jsonl_last`, `csv_last_row`, `yaml`, or `regex_log` over files or logs). Once the inner training loop succeeds and is codified (`pipeline_status: "codified_locked"`, pinned by `codified_profile_sha256`), subsequent optimization runs reuse that fixed inner pipeline deterministically without repeated tuning of Part 1 prompts or harnesses.
- **Resource Hard-Gate, Smoke Dry-Run, Local OOM Backoff & Direct Export**: Candidate generations execute optional `smoke_entrypoint` pre-flight dry-runs before full training, apply bounded local CUDA OOM backoff (`max_oom_retries`: halving batch size, doubling grad accumulation, tightening image pixel caps/resolution) without wasting external API calls, and are promoted ONLY when core metrics strictly beat the incumbent beyond `min_promotion_delta` (with optional multi-seed `confirm_seeds`) AND satisfy local compute/VRAM/quality hard constraints (`resource_constraints`: `max_vram_mb`, `max_train_time_sec`, `min_effective_fps`, `max_hallucination_rate`, `min_format_compliance_rate`, `min_general_retention_score`). Keep a sealed holdout split (`sealed_holdout_entrypoint`) strictly outside the optimization loop. Raw data is human-collected; aggregated `hard_case_feedback` guides active-learning human annotation. Once target metrics are met, models are **exported directly** (`export_entrypoint` or artifact export) outside the optimization loop.
- **Part 2 (Local Asymmetric Dual-Track Training Framework — EVOLVING, Zero Knowledge Distillation)**: Focuses purely on **model training and objective training/evaluation metrics** (decoupled from downstream deployment optimization and with **zero knowledge distillation** on either track).
  - **Track A (Local Lightweight LLM & Multimodal VLM, e.g., Qwen / Qwen-VL / InternVL / LLaVA)**: 3 optimization layers (`local_prompt_harness`, `data_and_training`, `model_arch_loss_optim`).
  - **Track B (Local Foundation Vision, e.g., DETR / SAM 3 / SigLIP / ViT / Apache-2.0 YOLOX / MMDetection)**: 2 training layers (`data_and_training`, `model_arch_loss_optim`) with **no prompt or harness layer**. Even when SAM 3 or SigLIP accept short atomic concept noun phrases, phrase normalization stays strictly inside `data_and_training`.
  - **External GitHub Training Repositories**: Mounted through the standardized adapter interface so existing training repos join the exact same objective generational comparison loop.

## 2. Minimal Cloud-Egress Boundary (`R-M4-EGRESS`)

Outbound requests to cloud planning endpoints or local CLI agents MUST contain ONLY:
- Aggregated benchmark metrics, generational comparison outcomes, and error-bucket summaries (`FailureSliceSummary`).
- Sanitized paper evolution-diff triplets (`EvolutionDiffTriplet`) authored on or before the configured `knowledge_cutoff_date`.
- Fixed outer harness instruction templates from `harnesses/shared/` and the active track harness directory.
- Source code snippets of the unlocked `allowed_files` for the active optimization layer.

Strictly forbidden in any outbound payload, prompt, rationale, or summary:
- Raw validation or OOD sample texts, prompts, labels, or predictions.
- Image binaries, base64 data URIs, or raw tensor dumps.
- Validation answer file paths or ground-truth label fields.
- Host machine absolute paths, usernames, private IPv4 addresses, proxy URLs, API keys, tokens, or non-whitelisted email addresses.

## 3. Frozen Boundary & Single-Layer Discipline

- Propose edits ONLY to the unlocked `allowed_files` declared for the active `axis_id` in `configs/schedule_track_a.yaml`, `configs/schedule_track_b.yaml`, or the mounted external repository spec.
- Never propose edits to frozen scaffolding (`tracks/track_a_llm/runner.py`, `tracks/track_b_vision/runner.py`), `eval_readonly/`, `src/`, `configs/`, `harnesses/`, or `scripts/`.
- Preserve `Scaffold-Owns-IO`: all file I/O, dataset loading, and weight persistence belong exclusively in frozen `runner.py`.
- Keep changes minimal, mechanistic, and strictly grounded in objective training metrics and generational comparisons.
