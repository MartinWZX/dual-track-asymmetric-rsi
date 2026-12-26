[简体中文](./README.md) | [English](./README.en.md)

# Dual-Track Asymmetric RSI: Outer-Brain-Driven Automated Training Optimization Platform for SMEs

> Uses a **fixed, immutable frontier AI agent outer coordinator** (Claude Code / Antigravity `agy` / Codex + track-specific systematic prompts) to drive a **pure-training asymmetric dual-track framework** and a **unified external GitHub training repository adapter**.

---

## 1. Requirements & Core Design Principles

- **Part 1 (Stable Outer Coordinator — Completely Frozen)**: Invokes frontier AI agent CLIs (**Claude Code**, **Antigravity (`agy`)**, **Codex**, plus Web API compatibility) paired with fixed, track-specific systematic prompt suites. Locked by `outer_coordinator_frozen: true` to prevent outer/inner dual-variable coupling.
- **Part 2 (Local Asymmetric Dual-Track Training Framework — Pure Training Focus)**: Iterates strictly on model training and objective training/evaluation metrics (decoupled from downstream export/deployment). Supports **Full Fine-Tuning**, **PEFT (`LoRA` / `QLoRA` / `Adapter`)**, and **Supervised / Reinforcement / Unsupervised & Self-Supervised** paradigms.
- **External GitHub Training Repository Adapter**: Standardized mount interface integrating official or enterprise training repos (e.g., Qwen fine-tune/RL, DETR, SAM) directly into the generational comparison loop without rewriting original training code.
- **Objective Generational Comparison & License Hygiene**: Each generation is compared objectively against the incumbent baseline—promoted when strictly better, otherwise rolled back with full metrics fed back to Part 1. Vision defaults strictly to permissive open-source models (DETR / SAM; zero built-in AGPL `ultralytics` YOLO).

---

## 2. Two-Part Architecture & Asymmetric Layers

- **Track A: Local LLM Track (e.g., Qwen) — 3 Optimization Layers**:
  - `local_prompt_harness` (`tracks/track_a_llm/local_prompt.md`, `tracks/track_a_llm/local_harness.py`): Local system prompt, task templates, and local interaction harness (context/visual token pruning, tool-call fault tolerance & retry).
  - `data_and_training` (`tracks/track_a_llm/data_flywheel.py`, `tracks/track_a_llm/train_lora.py`): Data cleaning, hard-case mining/flywheel, sampling mix & augmentation paired with Full FT / PEFT (`LoRA`/`QLoRA`/`Adapter`) and SFT / RL (`GRPO`/`PPO`/`DPO`) / unsupervised learning.
  - `model_arch_loss_optim` (`tracks/track_a_llm/proxy_arch.py`, `tracks/track_a_llm/loss_and_optim.py`): Micro-architecture blocks, multi-objective loss design & weighting, optimizer choice, LR schedule, and regularization.
- **Track B: Local Foundation Vision Track (e.g., DETR / SAM) — 2 Layers (No Prompt Layer)**:
  - `data_and_training` (`tracks/track_b_vision/data_augment.py`, `tracks/track_b_vision/train_vision.py`): Dataset cleaning/denoising, hard-case mining, and vision augmentations (small-object crop-paste, low-light/rain-fog) paired with Full FT / PEFT and supervised / RL / unsupervised & self-supervised training.
  - `model_arch_loss_optim` (`tracks/track_b_vision/model_blocks.py`, `tracks/track_b_vision/loss_and_optim.py`): Backbone / Neck / Head micro-architecture, multi-task detection/segmentation losses, optimizer choice, and LR schedule.
- **External GitHub Training Repo Interface**: `configs/external_repos.yaml` + `src/contracts/schemas/external_repo.py` + `src/runtime/external_repo_adapter.py` + `src/api/routers/external_repos.py`, providing isolated mirroring, mount validation, training entrypoint execution, standardized metric mapping, and generational ratchet.
- **FastAPI Control Plane & Web Console**: `src/api/` exposes System, Knowledge, Tracks, Ledger, Outer Coordinator (read-only inspector + frozen guard), Jobs, and External Repos; `frontend/` ships the Precision Lab Observatory (dark/light themes) visualizing the frozen outer brain, asymmetric layers, and external repo runs.

### Architecture Diagrams

- ![Architecture Overview](./docs/assets/architecture_overview.svg)
- ![Four Loops Workflow](./docs/assets/four_loops_workflow.svg)
- ![Permission Boundaries](./docs/assets/permission_boundaries.svg)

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
- `RSI_LOCAL_CLI_AGENT`: Local AI agent CLI preset (`agy`, `claude`, `codex`, `gemini`, `pi`, `custom`)
- `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `RSI_API_BASE_URL`: Optional Web API credentials & compatible endpoint
- `RSI_SANDBOX_MODE` / `RSI_RUNTIME_PROFILE`: Sandbox mode (`subprocess_pgroup` / `docker`) and profile (`ci_mock` / `live_gpu`)
- `RSI_API_TOKEN` / `RSI_API_HOST` / `RSI_API_PORT` / `RSI_API_ENABLE_DOCS` / `RSI_API_CORS_ORIGINS`: FastAPI control plane Bearer auth, bind address, docs flag, and CORS origins
- `RSI_WEB_BIND_IP` / `RSI_WEB_PORT`: Docker/Nginx Web console bind interface and port (defaults to loopback)

### Basic Commands (Web-Only Operations)

> All operational actions (manifest verification, knowledge ingestion, dual-track baseline/evolution runs, external GitHub repo mount & execution, Pareto dashboard & report export) are strictly restricted to the **WebUI**. The CLI exposes only the server launcher `rsi serve`.

```bash
# 1. One-click launch local WebUI directly (no login screen, FastAPI serves frontend/dist by default)
./start.sh

# 2. Or launch directly via the sole CLI entrypoint (auto-detects frontend/dist, direct access)
uv run --frozen rsi serve

# 3. Run static checks, consistency & privacy audits, and offline test suite
uv run --frozen ruff check src tracks eval_readonly scripts tests
uv run --frozen mypy --strict src tracks eval_readonly scripts && uv run --frozen mypy tests
uv run --frozen python scripts/audit_consistency.py --stage ms16 --base-ref HEAD --allowed-prefixes "" --deviation-log PROGRESS.md
uv run --frozen python scripts/audit_privacy.py --all
uv run --frozen pytest -v -m "not hardware and not live_api and not live_cli"
```

### FastAPI Control Plane & Web Console

- **Control Plane & OpenAPI SSOT**: Governed by [`docs/API_SPEC.md`](./docs/API_SPEC.md) and frozen [`docs/openapi.json`](./docs/openapi.json). Launch single-worker server via `rsi serve`; check or export schema via `scripts/export_openapi.py`.
- **Web Console (`frontend/`)**: Follows [`docs/FRONTEND_SPEC.md`](./docs/FRONTEND_SPEC.md), [`docs/UI_DESIGN_SPEC.md`](./docs/UI_DESIGN_SPEC.md), and [`docs/FRONTEND_INTEGRATION.en.md`](./docs/FRONTEND_INTEGRATION.en.md), providing Overview, Tracks Studio (with External GitHub Repo mount & run), Pareto & Ledger, Outer Coordinator (frozen Part 1 & read-only prompt inspector), Knowledge, and Jobs & Stream.

```bash
# Verify OpenAPI 3.1 SSOT and launch the single-process WebUI server
uv run --frozen python scripts/export_openapi.py --check --output docs/openapi.json
uv run --frozen rsi serve --host localhost --port 8000

# Install frontend deps, verify generated API types, lint, test, and build
cd frontend && npm ci
npm run check:api && npm run typecheck && npm run lint && npm run test -- --run && npm run build
```

### Playwright E2E & Docker Same-Origin Deployment

- **Real-Browser Full-Stack E2E (`frontend/e2e/console.spec.ts`)**: Pure-stdlib `scripts/run_e2e_stack.py` allocates ephemeral ports and an isolated workspace to exercise real buttons, frozen Part 1 enforcement, and external repo flows.
- **Docker Compose + Nginx Same-Origin Deployment**: `docker-compose.yml` exposes only `web` via `deploy/nginx.conf` (private `api` zero host ports, unbuffered SSE proxy, offline CSP, `404 /docs`), with optional `docker-compose.gpu.yml`.

```bash
# Run isolated full-stack Playwright E2E suite
uv run --frozen python scripts/run_e2e_stack.py --build-frontend

# Static & container deployment smoke checks (with optional GPU override)
docker compose -f docker-compose.yml config --quiet
docker compose -f docker-compose.yml -f docker-compose.gpu.yml config --quiet
uv run --frozen python scripts/smoke_deploy_check.py --auto
```

### Five-Job GitHub Actions CI (`.github/workflows/ci.yml`)

| Job | Dependencies | Core Gates |
| :--- | :--- | :--- |
| `backend-gates` | — | `ruff`, `mypy --strict`, `audit_consistency.py`, `audit_privacy.py`, `verify_readonly_hash.py`, `export_openapi.py --check`, `smoke_deploy_check.py --static-only`, offline `pytest` |
| `frontend-gates` | — | `npm ci`, `npm run check:api`, `typecheck`, `lint`, `test -- --run`, `build` |
| `playwright-e2e` | `backend-gates`, `frontend-gates` | Install Chromium & run `scripts/run_e2e_stack.py`; archive Playwright report on failure |
| `deploy-smoke` | `backend-gates`, `frontend-gates` | `docker compose` (incl. GPU override) config checks & `scripts/smoke_deploy_check.py --live` (`nginx -t`) |
| `ci-gate-summary` | All 4 upstream jobs | `if: always()` aggregate verdict exiting 0 only when every upstream job succeeds |
