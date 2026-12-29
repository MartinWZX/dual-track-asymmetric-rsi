[简体中文](./README.md) | [English](./README.en.md)

# Dual-Track Asymmetric RSI: Outer-Brain-Driven Automated Training Optimization Platform for SMEs

> Uses a **fixed, immutable frontier AI agent outer coordinator** (Claude Code / Antigravity `agy` / Codex + track-specific systematic prompts) to drive a **pure-training asymmetric dual-track framework** and a **unified external GitHub training repository adapter**.

---

## 1. Requirements & Core Design Principles

- **Part 1 (Stable Outer Coordinator — Completely Frozen)**: Invokes frontier AI agent CLIs (**Claude Code**, **Antigravity (`agy`)**, **Codex**, **Pi**, plus Web API compatibility with Anthropic Prompt Caching on fixed system prompts) paired with fixed, track-specific systematic prompt suites. Locked by `outer_coordinator_frozen: true` to prevent outer/inner dual-variable coupling.
- **Part 2 (Local Asymmetric Dual-Track Training Framework — Pure Training, Zero Knowledge Distillation)**: Iterates strictly on model training and objective training/evaluation metrics (decoupled from downstream export/deployment and with **zero knowledge distillation** on both tracks). Supports **Full Fine-Tuning** (0.5B–3B on 24–48GB single GPU; 7B+ ~88GB VRAM defaults to PEFT), **PEFT (`LoRA` / `QLoRA` / `Adapter`)**, and **Supervised / Reinforcement (`RLHF` / `DPO` / `GRPO`) / Unsupervised & Self-Supervised** paradigms.
  - > **Execution Scope Note**: The built-in `tracks/track_a_llm/` and `tracks/track_b_vision/` tracks are **pure-Python deterministic local simulation & calibration harnesses** (zero PyTorch/CUDA dependencies, designed for offline CI, evolution-loop verification, sandbox guardrails, and Pareto ratchet regression). **Real PyTorch / CUDA single-GPU training & evaluation** executes via the **External GitHub Training Repository Adapter** below.
- **External GitHub Training Repository Adapter**: Standardized mount interface integrating official or enterprise training repos (built-in templates for **LLaMA-Factory** text/VLM, **Axolotl/TRL**, **Unsloth/TRL** fixed wrapper, Qwen, DETR, **SAM 3** (`SAM-License`), **SigLIP**, ViT, Apache-2.0 YOLOX, and **MMDetection**) with copyleft/forbidden-package mount guards directly into real GPU training, generational comparison, and promotion/rollback loops without rewriting original training code.
- **Single-GPU Exclusive Lock, Smoke OOM Backoff, Sealed Holdout & Active-Learning Feedback**: All live (`mock=False`) Track A, Track B, and external repo jobs share a global `gpu:exclusive` lock so only one track occupies the GPU at a time; CUDA OOM during either `smoke_entrypoint` dry-run or full training triggers bounded local backoff (halving batch size, doubling grad accumulation, tightening image pixels/resolution) without wasting external API calls; external eval scripts support `eval_script_sha256` integrity locking and mutable-path isolation; promotion requires beating `min_promotion_delta`, optional multi-seed confirmation (`confirm_seeds`), and local VRAM/time/hallucination/retention gates, with `POST /api/v1/external-repos/{repo_id}/holdout` strictly outside the loop. Each run exports sanitized `hard_case_feedback.json` to guide targeted human annotation, and converged models export directly. Vision defaults forbid built-in AGPL `ultralytics` YOLO.

---

## 2. Two-Part Architecture & Asymmetric Layers

- **Track A: Local Lightweight LLM & Multimodal VLM Track (e.g., Qwen / Qwen-VL / InternVL / LLaVA) — 3 Optimization Layers**:
  - `local_prompt_harness` (`tracks/track_a_llm/local_prompt.md`, `tracks/track_a_llm/local_harness.py`): Local system prompt, task templates (with visual-grounding anti-hallucination and refusal cues), and local interaction harness (context/visual token pruning, tool-call fault tolerance & retry).
  - `data_and_training` (`tracks/track_a_llm/data_flywheel.py`, `tracks/track_a_llm/train_lora.py`): Human-collected text/multimodal cleaning, hard-case mining/flywheel, text/VLM mix ratios, image resolution/dynamic tiling (`max_image_pixels`, `max_visual_tiles`) paired with Full FT / PEFT (`LoRA`/`QLoRA`/`Adapter`), vision encoder freeze policy, and SFT / RL (`GRPO`/`PPO`/`DPO`/`RLHF`) / unsupervised learning.
  - `model_arch_loss_optim` (`tracks/track_a_llm/proxy_arch.py`, `tracks/track_a_llm/loss_and_optim.py`): Micro-architecture blocks, vision encoder/projector configuration, prompt/visual-token loss masking, differential `vision_encoder_lr_mult`, optimizer choice, LR schedule, and regularization.
- **Track B: Local Foundation Vision Track (DETR / SAM 3 / SigLIP / ViT / Apache-2.0 YOLOX / MMDetection) — 2 Layers (No Prompt Layer)**:
  - `data_and_training` (`tracks/track_b_vision/data_augment.py`, `tracks/track_b_vision/train_vision.py`): Human-labeled dataset cleaning/denoising, hard-case mining, vision augmentations (Mosaic/MixUp/CutMix, small-object crop-paste, low-light/rain-fog), and **SAM 3 / SigLIP short atomic concept noun-phrase normalization & negative pairing** strictly inside data engineering (zero conversational prompt or harness layer), paired with Full FT / PEFT, backbone/text-encoder freeze schedule, and supervised / RL / unsupervised & self-supervised training.
  - `model_arch_loss_optim` (`tracks/track_b_vision/model_blocks.py`, `tracks/track_b_vision/loss_and_optim.py`): Backbone / Neck / Head, lightweight text branch & Presence Head micro-architecture, CIoU/GIoU/Focal/Dice/Cross-Entropy, **SigLIP pairwise Sigmoid contrastive loss** (small-batch friendly), SAM 3 presence loss, optimizer choice, and LR schedule.
- **External GitHub Training Repo Interface**: `configs/external_repos.yaml` + `src/contracts/schemas/external_repo.py` + `src/runtime/external_repo_adapter.py` + `src/api/routers/external_repos.py`, providing isolated mirroring, mount validation, training entrypoint execution, standardized metric mapping, and generational ratchet.
- **FastAPI Control Plane & Web Console**: `src/api/` exposes System, Knowledge, Tracks, Ledger, Outer Coordinator (read-only inspector + frozen guard), Jobs, and External Repos; `frontend/` ships the Precision Lab Observatory (dark/light themes) visualizing the frozen outer brain, asymmetric layers, and external repo runs.

---

## 3. How to Use

### Installation

```bash
# Install CPU-only offline dependencies (or append --extra gpu for single-GPU CUDA extras)
uv sync --frozen --no-extra gpu
git config core.hooksPath .githooks
```

### Environment Configuration

Copy `.env.example` to an untracked `.env` file (never commit `.env`). Precedence: `CLI flags > environment > .env > configs/system.yaml`:
- `RSI_PROVIDER`: Outer coordinator backend (`local_cli`, `openai`, `anthropic`, `mock`)
- `RSI_LOCAL_CLI_AGENT` / `RSI_LOCAL_CLI_TIMEOUT_SEC`: Local AI agent CLI preset (`agy`, `claude`, `codex`, `gemini`, `pi`, `custom`) and optional CLI timeout in seconds
- `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `RSI_API_BASE_URL`: Optional Web API credentials & compatible endpoint
- `RSI_SANDBOX_MODE` / `RSI_RUNTIME_PROFILE`: Sandbox mode (`subprocess_pgroup` / `docker`) and profile (`ci_mock` / `live_gpu`)
- `RSI_API_TOKEN` / `RSI_API_HOST` / `RSI_API_PORT` / `RSI_API_ENABLE_DOCS` / `RSI_API_CORS_ORIGINS`: FastAPI control plane Bearer auth (required when binding non-loopback hosts; WebUI automatically opens the Token Unlock panel on HTTP 401), bind address, docs flag, and CORS origins

### Basic Commands (Web-Only Operations)

> All operational actions (manifest verification, knowledge ingestion, dual-track baseline/evolution runs, external GitHub repo mount & execution, Pareto dashboard & report export) are strictly restricted to the **WebUI**. The CLI exposes only the server launcher `rsi serve`.

```bash
# 1. One-click launch local WebUI directly (no login screen, FastAPI serves frontend/dist by default)
./start.sh

# 2. Or launch directly via the sole CLI entrypoint (auto-detects frontend/dist, direct access)
uv run --frozen rsi serve

# 3. Run static checks, readonly manifest verification, privacy audit, and offline test suite
uv run --frozen ruff check src tracks eval_readonly scripts tests
uv run --frozen mypy --strict src tracks eval_readonly scripts && uv run --frozen mypy tests
uv run --frozen python -m scripts.export_openapi --check --output docs/openapi.json
uv run --frozen python -m scripts.verify_readonly_hash --verify
uv run --frozen python -m scripts.audit_privacy --all
uv run --frozen pytest -v -m "not hardware and not live_api and not live_cli"
```

### FastAPI Control Plane & Web Console

- **Control Plane & OpenAPI SSOT**: Governed by frozen [`docs/openapi.json`](./docs/openapi.json). Launch single-worker server via `rsi serve`; check or export schema via `python -m scripts.export_openapi`.
- **Web Console (`frontend/`)**: Provides Overview, Tracks Studio (with External GitHub Repo mount & run), Pareto & Ledger, Outer Coordinator (frozen Part 1 & read-only prompt inspector), Knowledge, and Jobs & Stream.

```bash
# Verify OpenAPI 3.1 SSOT and launch the single-process WebUI server
uv run --frozen python -m scripts.export_openapi --check --output docs/openapi.json
uv run --frozen rsi serve --host localhost --port 8000

# Install frontend deps, verify generated API types, lint, test, and build
cd frontend && npm ci
npm run check:api && npm run typecheck && npm run lint && npm run test -- --run && npm run build
```
