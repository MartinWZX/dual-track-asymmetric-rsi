[简体中文](./README.md) | [English](./README.en.md)

# Dual-Track Asymmetric L4 RSI

> An auditable, anti-contamination, budget-bounded Recursive Self-Improvement system for LLM reasoning (Track A) and vision perception (Track B).

---

## 1. Requirements

- **Cost-Controlled Outer Cognitive Synergy**: Support both metered cloud REST APIs and authenticated local CLI agents under strict budget and call-count caps, while preventing raw samples or sensitive data from leaking.
- **Dual-Track Isolation & Single-Axis Evolution**: Keep language reasoning (Track A) and vision perception (Track B) isolated; unlock only one optimization axis and one target file per cycle to prevent confounded attribution.
- **Anti-Leakage Knowledge & Objective Evaluation**: Filter out post-cutoff papers and brand-identifying terms by strict calendar date; evaluate on immutable, checksum-anchored dual-layer benchmarks (temporal lineage and synthetic out-of-distribution).
- **Bounded Meta-Evolution & Anti-Cheating Guardrails**: Validate prompt and skill revisions via same-anchor paired A/B testing with rollback cooldown; block cheating or unauthorized execution through two-phase train/infer sandbox separation, pure-stdlib independent judges, and AST whitelists.

---

## 2. Solution

- **Dual-Mode Outer Routing & Egress Guard**: `src/outer/` provides a unified cognitive interface supporting native OpenAI / Anthropic REST APIs and isolated empty-directory local CLI agents (`agy`, `claude`, `pi`, `gemini`, `custom`), enforcing pre-flight daily, per-run, and call-count limits while blocking raw samples, truth files, and host paths.
- **Temporal-Cutoff Literature Retrieval**: `src/knowledge_engine/` parses paper evolution triplets, quarantines post-cutoff entries, anonymizes brand and benchmark names, and serves failure-slice guidance via injection-safe SQLite FTS5 token queries without leaking ground truth.
- **Axis-Locked Scheduling & Isolated Sandboxes**: `src/orchestrator/` and `src/runtime/` confine all file I/O to read-only `runner.py` scaffolds, permitting edits solely inside `EVOLVE-BLOCK` pure-compute regions verified by an AST whitelist; evaluation splits training (`--phase train`) and inference (`--phase infer`) into mutually blind phases scored by pure-stdlib judges under accuracy, FPS, and VRAM constraints, advancing winners via independent Git ratchets.
- **Same-Anchor Equal-Step Paired A/B Meta-Evolution**: Prompt and skill revisions are evaluated in temporary candidate branches against the active baseline on identical code anchors, adjudicated by zero-intercept OLS slope difference through `(0, s_0)` for merge, flat rejection, or rollback cooldown with crash-safe SQLite state persistence.
- **FastAPI Control Plane (`M19`–`M22`)**: `src/api/` exposes six domain APIs (System, Knowledge, Tracks, Ledger, Meta, Jobs) via pure ASGI middleware and a single-worker SQLite WAL job queue, featuring fail-closed Bearer auth, single-use job-bound `stream-ticket` tokens, resumable SSE streams, a `LIVE` double-confirmation gate, and a frozen OpenAPI 3.1 SSOT at `docs/openapi.json`.
- **Precision Lab Observatory Web Console (`M23`–`M25`)**: `frontend/` is built with React 19, TypeScript 5, Vite 6, Tailwind CSS v4, TanStack Query v5, and Apache ECharts (`renderer: 'svg'`), deriving 100% of DTO types from `docs/openapi.json` across six domain pages with dark/light themes, a resumable `SseDrawer`, and outer FSM / OLS slope charts.
- **Same-Origin Container Deployment & Full-Stack CI (`M26`–`M27`)**: Provides hardened read-only `docker-compose.yml` + `deploy/nginx.conf` deployment with an optional `docker-compose.gpu.yml` overlay, a 10-scenario real-browser Playwright E2E suite (`frontend/e2e/console.spec.ts` via `scripts/run_e2e_stack.py`), `scripts/smoke_deploy_check.py`, and a 5-job GitHub Actions workflow (`.github/workflows/ci.yml`).

### Architecture Diagrams

- ![Architecture Overview](./docs/assets/architecture_overview.svg)
- ![Four-Loop Evolution Workflow](./docs/assets/four_loops_workflow.svg)
- ![Permission Boundaries & Five-Layer Dependencies](./docs/assets/permission_boundaries.svg)

---

## 3. How to Use

### Installation

```bash
# Install CPU-only offline dependencies (or add --extra gpu for single-GPU CUDA)
uv sync --frozen --no-extra gpu
git config core.hooksPath .githooks
```

### Environment Configuration

Copy `.env.example` to an untracked `.env` file (never commit `.env`), resolved in precedence `CLI flags > os.environ > .env > configs/system.yaml`:
- `RSI_PROVIDER`: Cognitive backend (`mock`, `local_cli`, `openai`, `anthropic`)
- `RSI_LOCAL_CLI_AGENT`: Local CLI preset (`agy`, `claude`, `pi`, `gemini`, `custom`)
- `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `RSI_API_BASE_URL`: Cloud API credentials and compatible endpoint
- `RSI_SANDBOX_MODE` / `RSI_RUNTIME_PROFILE`: Sandbox mode (`subprocess_pgroup` / `docker`) and runtime profile (`ci_mock` / `live_gpu`)
- `RSI_API_TOKEN` / `RSI_API_HOST` / `RSI_API_PORT` / `RSI_API_ENABLE_DOCS` / `RSI_API_CORS_ORIGINS`: FastAPI control-plane Bearer token, bind host/port, docs toggle, and explicit CORS origins
- `RSI_WEB_BIND_IP` / `RSI_WEB_PORT`: Docker/Nginx Web Console bind interface and port (defaults to local loopback interface only)

### Core Commands

```bash
# 1. Verify read-only evaluation manifest and ingest cutoff-sanitized literature
uv run --frozen rsi verify
uv run --frozen rsi ingest --drop-post-cutoff

# 2. Run baseline evaluation, track evolution rounds, and inspect the Pareto dashboard
uv run --frozen rsi baseline --track <track_a|track_b> --benchmark <benchmark_id> [--mock]
uv run --frozen rsi run --track <track_a|track_b> --benchmark <benchmark_id> --rounds <N> [--provider mock|local_cli|openai|anthropic] [--cli-agent <name>] [--model <name>] [--mock]
uv run --frozen rsi report [--track <track_a|track_b>] [--benchmark <benchmark_id>]

# 3. Run static checks, privacy/consistency audits, and offline test suite
uv run --frozen ruff check src tracks eval_readonly scripts tests
uv run --frozen mypy --strict src tracks eval_readonly scripts && uv run --frozen mypy tests
uv run --frozen python scripts/audit_consistency.py --stage ms16 --base-ref HEAD --allowed-prefixes "" --deviation-log PROGRESS.md
uv run --frozen python scripts/audit_privacy.py --all
uv run --frozen pytest -v -m "not hardware and not live_api and not live_cli"
```

### FastAPI Control Plane & Web Console

- **Control Plane & OpenAPI SSOT**: Governed by [`docs/API_SPEC.md`](./docs/API_SPEC.md) and the frozen [`docs/openapi.json`](./docs/openapi.json); launched as a single-worker service via `rsi serve`, with deterministic schema check/export via `rsi export-openapi`.
- **Web Console (`frontend/`)**: Follows [`docs/FRONTEND_SPEC.md`](./docs/FRONTEND_SPEC.md), [`docs/UI_DESIGN_SPEC.md`](./docs/UI_DESIGN_SPEC.md), and [`docs/FRONTEND_INTEGRATION.en.md`](./docs/FRONTEND_INTEGRATION.en.md), providing Overview, Tracks Studio, Pareto & Ledger, Meta & Harness, Knowledge, and Jobs & Stream plus a resumable SSE drawer.

```bash
# Verify OpenAPI 3.1 SSOT parity and start the control plane
uv run --frozen rsi export-openapi --check --output docs/openapi.json
RSI_API_TOKEN="<your_token>" uv run --frozen rsi serve --host localhost --port 8000

# Install frontend dependencies and run OpenAPI type check, typecheck, lint, Vitest, and build
cd frontend && npm ci
npm run check:api && npm run typecheck && npm run lint && npm run test -- --run && npm run build
```

### Playwright E2E & Docker Same-Origin Deployment

- **10-Scenario Real-Browser E2E (`frontend/e2e/console.spec.ts`)**: Orchestrated by pure-stdlib `scripts/run_e2e_stack.py` using dynamic ephemeral ports and an isolated temporary workspace against the real FastAPI + Vite preview stack with zero route mocking.
- **Docker Compose + Nginx Same-Origin Deployment**: `docker-compose.yml` exposes only the `web` gateway via `deploy/nginx.conf` (private `api` with zero host ports, unbuffered SSE routing, strict offline CSP, and `404` on `/docs`), with an optional `docker-compose.gpu.yml` overlay for single-GPU NVIDIA execution.

```bash
# Run isolated full-stack Playwright 10-scenario E2E verification
uv run --frozen python scripts/run_e2e_stack.py --build-frontend

# Static and containerized deployment smoke validation (including optional GPU overlay)
docker compose -f docker-compose.yml config --quiet
docker compose -f docker-compose.yml -f docker-compose.gpu.yml config --quiet
uv run --frozen python scripts/smoke_deploy_check.py --auto
```

### 5-Job GitHub Actions CI (`.github/workflows/ci.yml`)

| Job | Dependencies | Gate Coverage |
| :--- | :--- | :--- |
| `backend-gates` | — | `ruff`, `mypy --strict`, `audit_consistency.py`, `audit_privacy.py`, `verify_readonly_hash.py`, `export_openapi.py --check`, `smoke_deploy_check.py --static-only`, offline `pytest` |
| `frontend-gates` | — | `npm ci`, `npm run check:api`, `typecheck`, `lint`, `test -- --run`, `build` |
| `playwright-e2e` | `backend-gates`, `frontend-gates` | Installs Chromium and runs `scripts/run_e2e_stack.py`, uploading Playwright reports on failure |
| `deploy-smoke` | `backend-gates`, `frontend-gates` | Validates `docker compose` (with GPU overlay) and executes `scripts/smoke_deploy_check.py --live` (including `nginx -t`) |
| `ci-gate-summary` | All 4 upstream jobs | `if: always()` gate aggregator exiting `0` iff all upstream jobs succeed |
