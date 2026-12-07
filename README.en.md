[简体中文](./README.md) | [English](./README.en.md)

# Dual-Track Asymmetric L4 RSI

> An auditable Recursive Self-Improvement system built on pure Python 3.11+, a five-layer acyclic architecture, dual-mode outer cognitive routing, and four closed loops with paired same-anchor equal-step A/B meta-evolution.

---

## 1. Requirements

| Dimension | Core Requirements & Constraints |
| :--- | :--- |
| **Dual-Mode Outer Routing** | Supports both native cloud REST APIs (OpenAI / Anthropic with `.env` credential precedence and pre-flight budget caps) and authenticated local CLI agents (`agy`/`claude`/`pi`/`gemini`/`custom` via empty-`cwd` isolation, tool-disable flags, and hard call caps). |
| **Heterogeneous Dual-Track & Axis-Lock** | Track A (LLM reasoning, 5+1 evolvable targets) and Track B (vision perception, 4 functional dimensions across 5 files) stay isolated; `runner.py` owns all I/O (`Scaffold-Owns-IO`), unlocking one axis and one file per benchmark cycle; strict `MIT` / `Apache-2.0` policy (zero `ultralytics` or copyleft packages). |
| **Anti-Leak Knowledge & Dual-Layer Eval** | Enforces fail-closed ISO 8601 temporal cutoffs, concept anonymization, and injection-safe FTS5 retrieval; evaluates against SHA256-anchored Layer A (`lineage_bench_*`) and Layer B (`ood_bench_*`) immutable benchmarks. |
| **Bounded L4 RSI & Anti-Cheating** | Explicit FSM and cooldown-guarded same-anchor equal-step paired A/B with zero-intercept OLS through `(0, s_0)`; two-phase train/infer sandbox separation, 100% pure-stdlib L1 judges, and 0-indent AST whitelist patch guards. |

---

## 2. Architecture Design

### 2.1 Five-Layer Acyclic Architecture (ADR-001 & `R-AUDIT-6`)

The core engine uses pure Python 3.11+, Pydantic v2, native `httpx`, and SQLite WAL, prohibiting heavy orchestration frameworks.

![Five-Layer Acyclic Architecture Overview](./docs/assets/architecture_overview.svg)

| Layer | Directory Scope | Allowed Imports & Dependencies | Runtime Permission |
| :--- | :--- | :--- | :--- |
| **L0** | `src/contracts/` | Python stdlib + `pydantic` / `pyyaml` only; zero upward imports of L2/L3/L4. | `[ABS-RO]` |
| **L1** | `eval_readonly/judges/`, `eval_readonly/datasets/` | Judges are 100% pure Python stdlib; zero third-party libs or `src.`/`tracks.`/`scripts.` imports. | `[ABS-RO]` |
| **L2** | `src/outer/` (S1), `src/knowledge_engine/` (S2), `src/orchestrator/` (S3), `src/runtime/` (S6) | Downward `src/contracts/` only; **zero cross-imports among the four subsystems**, coordinated via L0 `Protocol` injection. | `[ABS-RO]` |
| **L3** | `tracks/track_a_llm/` (S4), `tracks/track_b_vision/` (S5), `eval_readonly/baselines/` | Zero `src.`/`scripts.`/`eval_readonly.judges` imports; implements the unified `--phase train` / `--phase infer` CLI contract. | `runner.py` & baselines `[ABS-RO]`; axis files `[EVOLVE]` |
| **L4** | `src/cli.py`, `scripts/`, `configs/`, `harnesses/`, `knowledge/` | `src/cli.py` is the sole L2 composition root; `audit_consistency.py` and `audit_privacy.py` are 100% pure stdlib. | `cli.py` / `configs/` `[ABS-RO]`; `harnesses/` `[M3-RW]`; `knowledge/` `[OFF-RO]` |

### 2.2 Core 18 Modules (`M1`–`M18`) & Repository Layout (151 Tracked Files)

| Module | Subsystem | Source Path | Core Responsibility |
| :--- | :--- | :--- | :--- |
| `M1` | S1 | `src/outer/api_router.py`, `src/outer/local_cli_provider.py` | Native REST routing, dual-budget pre-flight, redaction & isolated local CLI provider |
| `M2` | S1 | `src/outer/harness_registry.py` | Per-track `harness_repo` (`active` + `cand-r<rev_id>`) sub-Git mirror management |
| `M3` | S1 | `src/outer/meta_evolver.py` | Same-anchor equal-step paired A/B, zero-intercept OLS, 3-step exit & cooldown |
| `M4` | S1 | `src/outer/planner.py` | Minimal cloud-egress filtering & single-axis single-file proposal generation |
| `M5` | S2 | `src/knowledge_engine/genealogy_parser.py` | 5D paper genealogy node & evolution-diff triplet parser |
| `M6` | S2 | `src/knowledge_engine/diff_sanitizer.py` | Fail-closed date cutoff, `--drop-post-cutoff` quarantine & concept anonymization |
| `M7` | S2 | `src/knowledge_engine/retriever.py` | SQLite WAL + FTS5 injection-safe double-quoted `OR` token retrieval |
| `M8` | S3 | `src/orchestrator/scheduler.py` | Explicit FSM per-benchmark axis-freeze scheduler, dual-repo self-heal & A/B driver |
| `M9` | S3 | `src/orchestrator/patch_engine.py` | `.py`/`.md` patch dispatch, 0-indent block lock & AST whitelist enforcement |
| `M10` | S3 | `src/orchestrator/island_ratchet.py` | `bootstrap` + per-benchmark `frontier-<benchmark_id>` worktree ratchet |
| `M11` | S4 | `tracks/track_a_llm/local_prompt.md`, `tracks/track_a_llm/local_harness.py` | Track A local system prompt & visual token pruning / retry harness |
| `M12` | S4 | `tracks/track_a_llm/data_flywheel.py`, `tracks/track_a_llm/train_lora.py`, `tracks/track_a_llm/proxy_arch.py` | Track A hard-case flywheel, LoRA/GRPO & proxy architecture ablation (gated by target Pareto eval) |
| `M13` | S4 | `tracks/track_a_llm/infra_config.py` | Track A paged KV-cache & INT4 groupwise quantization config |
| `M14` | S5 | `tracks/track_b_vision/data_augment.py`, `tracks/track_b_vision/model_blocks.py`, `tracks/track_b_vision/loss_and_optim.py`, `tracks/track_b_vision/train_vision.py` | Track B hard-case augmentation, micro-architecture blocks, focal/box loss & training recipe |
| `M15` | S5 | `tracks/track_b_vision/export_and_kernel.py` | Track B ONNX/INT8 export & pure-tensor box decoding/NMS operators (zero `ultralytics`) |
| `M16` | S6 | `src/runtime/hardware_monitor.py`, `src/runtime/sandbox_runner.py` | Manifest verification SSOT, cross-platform tree kill, NVML monitor & 2-phase sandbox |
| `M17` | S6 | `src/runtime/judge_adapter.py`, `eval_readonly/judges/` | 100% pure-stdlib 3-objective Pareto judges & hard-constraint veto gate |
| `M18` | S6 | `src/runtime/ledger.py` | 5-table SQLite WAL SSOT, atomic `CostStore`, dashboard formatter & safe pruning |

```text
<REPO_ROOT>/
├── AGENTS.md / LICENSE / Dockerfile.sandbox / pyproject.toml / uv.lock / .env.example
├── PROGRESS.md / PROJECT_READINESS_REPORT.md / README.md / README.en.md
├── .github/workflows/ci.yml   # Offline CI gate workflow
├── .githooks/                 # pre-commit and pre-push privacy hooks
├── .agents/roles/             # A0-A6 stateless agent role templates
├── configs/                   # system / pricing / schedule_track_{a,b} / extrapolation_bench
├── src/
│   ├── contracts/             # L0: exceptions, redactor, process_utils, Pydantic schemas & Protocols
│   ├── outer/                 # L2 S1: M1-M4
│   ├── knowledge_engine/      # L2 S2: M5-M7
│   ├── orchestrator/          # L2 S3: M8-M10
│   ├── runtime/               # L2 S6: M16-M18
│   └── cli.py                 # L4: sole composition root `rsi`
├── tracks/                    # L3: track_a_llm (M11-M13) & track_b_vision (M14-M15)
├── eval_readonly/             # L1 [ABS-RO]: integrity_manifest.sha256, judges/, baselines/, datasets/
├── harnesses/                 # L4 [M3-RW]: shared constitution, output contract & track prompts/skills
├── knowledge/seed_lineages/   # L4 [OFF-RO]: seed paper lineage JSON files
├── docs/                      # SPEC_MODULES, MILESTONE_PLAYBOOK, POC_VALIDATION_REPORT, assets/
├── scripts/                   # L4 operational CLIs, PoC, diagram generator & pure-stdlib auditors
└── tests/                     # unit/, security/, and integration/ suites
```

### 2.3 Four Closed Loops & Zero-Intercept OLS Meta-Evolution

![Four Closed Loops Workflow](./docs/assets/four_loops_workflow.svg)

- **L1 Baseline Calibration**: `M16` verifies `eval_readonly/integrity_manifest.sha256`, runs baselines through the two-phase sandbox, and records anchor `s_0` in `M18`.
- **L2 Axis-Locked Evolution**: `M8` self-heals on startup and unlocks one axis/file per cycle from `configs/schedule_track_{a,b}.yaml`, routing `M4` proposals through `M9` AST checks, `M16`/`M17` isolated evaluation, and `M10` `frontier-<benchmark_id>` ratcheting.
- **L3 Knowledge Feedback**: `M5`/`M6` enforce temporal cutoff sanitization while `M7` retrieves FTS5 strategies for `FailureSliceSummary` buckets with zero truth leakage.
- **L4 Paired A/B OLS**: `M3` locks `anchor_code_commit`, runs equal-step `base`/`cand` arms, computes zero-intercept OLS slope difference `delta_k = k_cand - k_base` through `(0, s_0)`, and executes crash-safe 3-step exit for `ACCEPT_MERGE`, `REJECT_FLAT`, or `ROLLBACK_REGRESSION` (`COOLDOWN`).

### 2.4 Security, Privacy Boundaries & Dual-Layer Benchmarks

![Security, Privacy and Isolation Boundaries](./docs/assets/permission_boundaries.svg)

- **Egress & Budget Firewall (`R-M1-COST` / `R-M4-EGRESS`)**: API keys travel strictly in HTTP headers; every retry pre-flights UTC daily and run USD caps; `LocalCliProvider` uses an isolated empty `cwd`, disables tools, and enforces `max_cli_calls_per_run`; raw samples and `*_truth.jsonl` are blocked.
- **Two-Phase Sandbox & AST Guard (`R-M16-SANDBOX` / `R-M9-AST`)**: `docker` runs `--read-only --network=none` with single-file `/inputs/<filename>` in Phase 2; `M9` enforces 0-indent `EVOLVE-BLOCK` boundaries and pure-compute AST whitelists.
- **Dual-Layer Immutable Benchmarks (`configs/extrapolation_bench.yaml`)**: `ci_mock_{a,b}` (offline CI), Layer A `lineage_bench_{llm,vision}` (temporal lineage transfer), and Layer B `ood_bench_{llm,vision}` (out-of-distribution generalization).

---

## 3. Basic Usage Guide

### 3.1 Installation & Configuration

```bash
# Install CPU-only offline dependencies, or add --extra gpu for single-GPU CUDA (zero ultralytics)
uv sync --frozen --no-extra gpu
uv sync --frozen --extra gpu
git config core.hooksPath .githooks
```

Configuration precedence follows **`CLI flags > os.environ > untracked .env > configs/system.yaml`**. Copy `.env.example` to `.env` (never commit `.env`) and configure as needed:

| Variable / Key | Description |
| :--- | :--- |
| `RSI_PROVIDER` | Outer cognitive backend: `mock`, `local_cli`, `openai`, or `anthropic` |
| `RSI_LOCAL_CLI_AGENT` / `RSI_LOCAL_CLI_BIN` | Local CLI preset (`agy`, `claude`, `pi`, `gemini`, `custom`) and optional binary path |
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `RSI_API_BASE_URL` | Metered cloud REST credentials and compatible base URL |
| `RSI_SANDBOX_MODE` / `RSI_RUNTIME_PROFILE` | Sandbox backend (`subprocess_pgroup` / `docker`) and profile (`ci_mock` / `live_gpu`) |

### 3.2 Core CLI & Gate Reference

```bash
# Primary workflow CLI (src/cli.py)
uv run --frozen rsi verify
uv run --frozen rsi ingest --drop-post-cutoff
uv run --frozen rsi baseline --track <track_a|track_b> --benchmark <benchmark_id> [--mock]
uv run --frozen rsi run --track <track_a|track_b> --benchmark <benchmark_id> --rounds <N> [--provider mock|local_cli|openai|anthropic] [--cli-agent <name>] [--model <name>] [--mock]
uv run --frozen rsi report [--track <track_a|track_b>] [--benchmark <benchmark_id>]

# Operational scripts and full verification gates
uv run --frozen python scripts/verify_readonly_hash.py --verify
uv run --frozen python scripts/export_pareto_dashboard.py --ledger-db workspace/ledger.sqlite
uv run --frozen python scripts/smoke_live_check.py --dry-run
uv run --frozen python scripts/poc_vertical_slice.py --mock
uv run --frozen ruff check src tracks eval_readonly scripts tests
uv run --frozen mypy --strict src tracks eval_readonly scripts && uv run --frozen mypy tests
uv run --frozen python scripts/audit_consistency.py --stage ms11 --base-ref HEAD --allowed-prefixes "" --deviation-log PROGRESS.md
uv run --frozen python scripts/audit_privacy.py --all
uv run --frozen pytest -v -m "not hardware and not live_api and not live_cli"
```
