[简体中文](./README.md) | [English](./README.en.md)

# Dual-Track Asymmetric L4 RSI

> An auditable Recursive Self-Improvement (RSI) engineering foundation built on pure Python 3.11+, a five-layer unidirectional acyclic architecture, dual-mode outer cognitive routing (cloud native REST + authenticated local CLI agents), and four closed loops with paired same-anchor equal-step A/B meta-evolution.

---

## 1. Problem Background & Requirements

**Dual-Track Asymmetric L4 RSI** addresses four core engineering and scientific challenges in automated self-improvement across Large Language Model (LLM) reasoning pipelines and lightweight vision perception systems:

### 1.1 Asymmetric Synergy Between Frontier Reasoning and Local Single-GPU Compute

- **Challenge**: Frontier models excel at proposing architectural and recipe hypotheses, yet cannot be directly used for high-frequency local trial-and-error training; conversely, a local single-GPU workstation offers deterministic wall-clock budgets and data sovereignty, requiring a strictly isolated, zero-leakage, budget-capped orchestration bridge.
- **Requirement**: The outer cognitive router must support both **metered cloud HTTP REST APIs** (OpenAI / Anthropic and compatible endpoints with `.env` credential precedence and pre-flight UTC daily/run budget checks on every retry) and **authenticated local CLI agents** (`agy`, `claude`, `pi`, `gemini`, or custom CLIs via `LocalCliProvider` running inside an empty temporary directory with tool-disable flags and hard call-count caps at zero marginal API cost).

### 1.2 Heterogeneous Dual-Track Whitebox Isolation & Single-File Axis Locking

- **Challenge**: Multimodal/LLM reasoning (**Track A**) and object perception/deployment (**Track B**) have fundamentally asymmetric optimization surfaces; permitting simultaneous edits across data, model blocks, loss functions, and inference backends confounds attribution. In addition, the vision pipeline must strictly exclude high-risk copyleft packages (such as `ultralytics` or any copyleft dependencies).
- **Requirement**: Both tracks are structurally isolated and obey the **`Scaffold-Owns-IO / Evolve-Block-Is-Pure-Compute`** invariant—all file I/O, checkpoint persistence, and optional ONNX export live inside frozen `runner.py` scaffolds, while evolvable modules expose pure computation inside `EVOLVE-BLOCK` boundaries. `configs/schedule_track_a.yaml` and `configs/schedule_track_b.yaml` enforce per-benchmark alternating single-axis unlocking and single-file edits, under a strict `MIT` / `Apache-2.0` license policy (zero `ultralytics` and zero GPL / AGPL / LGPL / SSPL / BUSL dependencies).

### 1.3 Anti-Temporal-Leakage Literature Genealogy & Dual-Layer Scientific Benchmarks

- **Challenge**: Without strict temporal cutoffs, literature knowledge bases can leak post-cutoff discoveries or brand-identifying terms into evolution priors; without out-of-distribution testing, static historical benchmarks reward memorization over generalization.
- **Requirement**: The knowledge engine must enforce fail-closed ISO 8601 date cutoffs, concept anonymization, and injection-safe SQLite FTS5 token retrieval. Evaluation must rest on symmetric, immutable, SHA256-anchored dual-layer benchmarks: **Layer A (`lineage_bench_*`)** validates post-cutoff literature transfer and failure-slice attribution, while **Layer B (`ood_bench_*`)** tests zero-memorization out-of-distribution robustness (negation tracking, multi-object occlusion, small targets, and tight quantization constraints).

### 1.4 Bounded L4 Recursive Self-Improvement & Physical Anti-Cheating Guardrails

- **Challenge**: Allowing an agent to modify its own prompts, skill libraries, or evaluators risks reward hacking, sandbox escape, or uncontrolled regressions; naive acceptance rules also conflate harness improvements with drifting code anchors.
- **Requirement**: Introduce an explicit finite-state machine (FSM) and cooldown-protected **L4 meta-evolution guardrail**—running per-track, per-benchmark **same-anchor equal-step paired A/B trials** adjudicated by zero-intercept Ordinary Least Squares (OLS) slope difference through `(0, s_0)`—alongside two-phase train/infer sandbox separation, 100% pure-stdlib L1 judges (zero third-party imports), and a zero-indent AST whitelist patch engine.

---

## 2. Solution Architecture (Full Module Coverage)

### 2.1 ADR-001 Pure-Python Core & L0–L4 Five-Layer Acyclic Architecture

Following **ADR-001**, the core system is implemented strictly in **pure Python 3.11+, Pydantic v2, native `httpx` REST, and an explicit SQLite WAL FSM**, prohibiting heavy orchestration frameworks (`langchain`, `langgraph`, `crewai`, `autogen`, `llama-index`). `scripts/audit_consistency.py` enforces the five-layer unidirectional dependency graph via AST inspection (`R-AUDIT-6`):

![Five-Layer Unidirectional Acyclic Architecture Overview](./docs/assets/architecture_overview.svg)

| Layer | Directory Scope | Allowed Dependencies & Imports | Runtime Permission |
| :--- | :--- | :--- | :--- |
| **L0 Contracts** | `src/contracts/` | Python stdlib + `pydantic` / `pyyaml` only; zero upward imports of L2, L3, or L4 modules. | `[ABS-RO]` |
| **L1 Evaluation** | `eval_readonly/judges/`, `eval_readonly/datasets/` | `eval_readonly/judges/` must be **100% pure Python stdlib** (relative imports restricted to `level == 1`); zero third-party packages and zero `src.`, `tracks.`, or `scripts.` imports. | `[ABS-RO]` |
| **L2 Core Engines** | `src/outer/` (S1), `src/knowledge_engine/` (S2), `src/orchestrator/` (S3), `src/runtime/` (S6) | Downward `src/contracts/` imports only; **zero cross-imports among the four L2 subsystems**, coordinating strictly via L0 `@runtime_checkable` `Protocol` injection. | `[ABS-RO]` |
| **L3 Execution Tracks** | `tracks/track_a_llm/` (S4), `tracks/track_b_vision/` (S5), `eval_readonly/baselines/` | Zero `src.`, `scripts.`, or `eval_readonly.judges` imports; implements the unified Two-Phase CLI contract (`--phase train` / `--phase infer`). | `runner.py` & baselines `[ABS-RO]`; axis files `[EVOLVE]` |
| **L4 Composition Root** | `src/cli.py`, `scripts/`, `configs/`, `harnesses/`, `knowledge/` | `src/cli.py` is the sole composition root wiring L2 engines; `scripts/` must not directly import `tracks.` or `eval_readonly.`, and `audit_consistency.py` & `audit_privacy.py` remain **100% pure stdlib**. | `cli.py` / `configs/` `[ABS-RO]`; `harnesses/` `[M3-RW]`; `knowledge/` `[OFF-RO]` |

### 2.2 Complete `M1`–`M18` Module Matrix & Repository Layout (151 Tracked Files)

The codebase implements **18 core functional modules (`M1`–`M18`)** across **151 tracked files**, all inventoried in `FILE_MILESTONE_REGISTRY` inside `scripts/audit_consistency.py`:

| Module ID | Subsystem | Exact Source Path | Core Responsibility & SSOT Rules | Milestone |
| :--- | :--- | :--- | :--- | :--- |
| `M1` | S1 Outer | `src/outer/api_router.py`, `src/outer/local_cli_provider.py` | Native `httpx` REST routing, token normalization, per-retry dual-budget pre-flight, secret redaction & isolated local CLI agent provider (`R-M1-COST`) | `MS4` / `PS2a` |
| `M2` | S1 Outer | `src/outer/harness_registry.py` | Per-track `harness_repo` (`refs/heads/active` + `cand-r<rev_id>`) sub-Git mirror management & ref-pinned read-only loading (`R-M2-HARNESS`) | `MS4` |
| `M3` | S1 Outer | `src/outer/meta_evolver.py` | Same-anchor equal-step paired A/B, zero-intercept OLS slope adjudication through `(0, s_0)`, crash-safe 3-step exit write order & cooldown FSM (`R-M3-OLS`) | `MS4` |
| `M4` | S1 Outer | `src/outer/planner.py` | Minimal cloud-egress privacy filtering (`R-M4-EGRESS`) & single-file edit proposal on the currently unlocked axis | `MS4` |
| `M5` | S2 Knowledge | `src/knowledge_engine/genealogy_parser.py` | Structured 5-dimensional `PaperGenealogyNode` & `EvolutionDiffTriplet` parser | `MS5` |
| `M6` | S2 Knowledge | `src/knowledge_engine/diff_sanitizer.py` | Fail-closed ISO 8601 temporal cutoff, post-cutoff quarantine drop & brand/benchmark concept anonymization (`R-M6-TIME`) | `MS5` |
| `M7` | S2 Knowledge | `src/knowledge_engine/retriever.py` | SQLite WAL + FTS5 injection-safe double-quoted `OR` token retrieval for failure-slice strategies (`R-M7-FTS`) | `MS5` |
| `M8` | S3 Orchestrator | `src/orchestrator/scheduler.py` | Explicit FSM per-benchmark alternating axis-freeze scheduler, dual-repo startup crash self-heal & A/B driver (`R-M8-HEAL`) | `MS3` |
| `M9` | S3 Orchestrator | `src/orchestrator/patch_engine.py` | `.py` / `.md` patch dispatch, path-traversal guard, 0-indent comment boundary & exact line-range AST whitelist (`R-M9-AST`) | `MS3` |
| `M10` | S3 Orchestrator | `src/orchestrator/island_ratchet.py` | `bootstrap` + per-benchmark `refs/heads/frontier-<benchmark_id>` conflict-free island worktree ratchet (`R-M10-RATCHET`) | `MS3` |
| `M11` | S4 Track A | `tracks/track_a_llm/local_prompt.md`, `tracks/track_a_llm/local_harness.py` | Track A local system prompt & visual token pruning / structured extraction / retry harness | `MS7` |
| `M12` | S4 Track A | `tracks/track_a_llm/data_flywheel.py`, `tracks/track_a_llm/train_lora.py`, `tracks/track_a_llm/proxy_arch.py` | Track A hard-case flywheel weighting recipe, LoRA/GRPO recipe & compact proxy architecture ablation | `MS7` |
| `M13` | S4 Track A | `tracks/track_a_llm/infra_config.py` | Track A paged KV-cache & INT4 groupwise quantization inference recipe | `MS7` |
| `M14` | S5 Track B | `tracks/track_b_vision/data_augment.py`, `tracks/track_b_vision/model_blocks.py`, `tracks/track_b_vision/loss_and_optim.py`, `tracks/track_b_vision/train_vision.py` | Track B hard-case augmentation, depthwise micro-architecture blocks, focal/box loss, optimizer & wall-clock training recipe | `MS6` |
| `M15` | S5 Track B | `tracks/track_b_vision/export_and_kernel.py` | Track B ONNX/INT8 export recipe & pure-tensor box decoding/NMS operators (zero `ultralytics`) | `MS6` |
| `M16` | S6 Runtime | `src/runtime/hardware_monitor.py`, `src/runtime/sandbox_runner.py` | Manifest verification SSOT, cross-platform process-tree kill, minimal UTF-8 env, 3-state `VramScope` & 2-phase sandbox (`R-M16-SANDBOX`, `R-M16-CLI`) | `MS2` |
| `M17` | S6 Runtime | `src/runtime/judge_adapter.py`, `eval_readonly/judges/pareto_scorer.py`, `eval_readonly/judges/track_a_judge.py`, `eval_readonly/judges/track_b_judge.py` | 100% pure-stdlib 3-objective Pareto judges & signed report adapter (`R-M17-PARETO`) | `MS2` |
| `M18` | S6 Runtime | `src/runtime/ledger.py` | 5-table SQLite WAL SSOT ledger, atomic `CostStore`, Pareto dashboard formatter, repro quadruple & traversal-safe pruning (`R-M18-LEDGER`) | `MS2` |

```text
<REPO_ROOT>/
├── AGENTS.md                        # Global engineering constitution & anti-hallucination laws
├── LICENSE                          # MIT open-source license
├── Dockerfile.sandbox               # Minimal read-only L3 sandbox runtime container image
├── PROGRESS.md                      # MS0-MS11 & PS1/PS2a/PS2b empirical ledger and scope deviation log
├── PROJECT_READINESS_REPORT.md      # Release readiness & coverage acceptance report
├── README.md / README.en.md         # 1:1 pure bilingual documentation
├── pyproject.toml / uv.lock         # Pure Python 3.11+ dependency lock (optional [gpu] extra)
├── .env.example                     # Environment template (cloud REST API & local CLI settings)
├── .github/workflows/ci.yml         # GitHub Actions offline gate workflow
├── .githooks/                       # Local pre-commit & pre-push privacy/consistency hooks
├── .agents/roles/                   # A0-A6 stateless multi-agent role templates
├── configs/                         # system / pricing / schedule_track_{a,b} / extrapolation_bench
├── src/
│   ├── contracts/                   # L0: 11 domain errors, redactor, process_utils, Pydantic schemas & Protocols
│   ├── outer/                       # L2 S1: M1-M4 cloud router, local CLI provider, harness registry, OLS, planner
│   ├── knowledge_engine/            # L2 S2: M5-M7 genealogy parser, cutoff sanitizer, FTS5 retriever
│   ├── orchestrator/                # L2 S3: M8-M10 FSM scheduler, AST patch engine, island ratchet
│   ├── runtime/                     # L2 S6: M16-M18 hardware monitor, 2-phase sandbox, judge adapter, ledger
│   └── cli.py                       # L4: sole composition root `rsi` (verify/ingest/baseline/run/report)
├── tracks/
│   ├── track_a_llm/                 # L3 S4: M11-M13 frozen runner.py + 5+1 evolvable targets
│   └── track_b_vision/              # L3 S5: M14-M15 frozen runner.py + 4-dimension (5-file) evolvable targets
├── eval_readonly/                   # L1 [ABS-RO]: integrity_manifest.sha256, judges/, baselines/, datasets/
├── harnesses/                       # L4 [M3-RW]: shared constitution, output contract & track prompts/skills
├── knowledge/seed_lineages/         # L4 [OFF-RO]: LLM & Vision seed lineage JSON files
├── docs/                            # SPEC_MODULES, MILESTONE_PLAYBOOK, POC_VALIDATION_REPORT, assets/
├── scripts/                         # L4 operational CLIs, PoC checks, diagram generator & stdlib auditors
└── tests/                           # Blind unit (unit/), red-team security (security/) & E2E (integration/)
```

### 2.3 Dual-Mode Outer Cognitive Routing: Cloud REST API & Authenticated Local CLI

`M1` (`src/outer/api_router.py`) and `LocalCliProvider` (`src/outer/local_cli_provider.py`) jointly implement the L0 `ProviderProtocol`, enabling seamless switching across cognitive backends:

- **Authenticated Local CLI Mode (`provider="local_cli"`)**: Supports presets in `configs/system.yaml` for `agy` (live-verified on host), `claude`, `pi`, `gemini`, and `custom`. Every invocation spawns inside an isolated empty `TemporaryDirectory` (never `repo_root`, `workspace/`, or `eval_readonly/`), applies tool-disable flags (e.g., `--disable-slash-commands`, `--tools ""`, `--no-tools`), strips `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` from the child environment, enforces the `max_cli_calls_per_run` circuit breaker, cleans up timed-out process trees via L0 `terminate_process_tree` (`src/contracts/process_utils.py`), and logs attempts under `billing_mode: subscription_local_cli` (`$0.00` metered API cost) in `api_cost_ledger`.
- **Metered Cloud HTTP API Mode (`provider="openai"` / `"anthropic"`)**: Uses native `httpx` REST calls with API keys sent exclusively via HTTP headers (`R-M1-COST` forbids keys in URL queries or userinfo). Every HTTP or schema retry pre-flights `(len(payload_utf8) + 1) // 2 + max_output_tokens` at uncached rates against both UTC `daily_budget_usd` and `run_budget_usd`, and every billable HTTP 200 is atomically recorded first via `BEGIN IMMEDIATE` in SQLite `api_cost_ledger`.
- **Deterministic Offline Mock Mode (`provider="mock"` / `--mock`)**: Emits deterministic hash-derived JSON proposals while exercising the full `M4` egress privacy filter and `api_cost_ledger` accounting for CI and 5-minute offline runs.

### 2.4 Dual-Track Whitebox Single-File Axis-Lock & `Scaffold-Owns-IO`

Both tracks obey **`Scaffold-Owns-IO`**: all JSONL loading, artifact persistence, checkpoint serialization, and optional ONNX export live inside frozen `[ABS-RO]` `runner.py` modules, while evolvable axis files contain pure computation and recipe parameters. `M8` maintains per-benchmark cursors (`benchmark_axis_cursors_json`), unlocking 1 axis per cycle (`max_cycles_per_axis: 1`) and constraining `M4` / `M9` to edit a single target file on the active axis:

- **Track A (LLM Reasoning & Training, S4, `M11`–`M13`, 5+1 Evolvable Targets)**:
  - `harness_prompt` axis (`M11`): `tracks/track_a_llm/local_prompt.md` (HTML comment block lock) and `tracks/track_a_llm/local_harness.py` (visual token pruning, structured answer extraction, and malformed-output retry policy).
  - `data_train_arch` axis (`M12`): `tracks/track_a_llm/data_flywheel.py`, `tracks/track_a_llm/train_lora.py`, and `tracks/track_a_llm/proxy_arch.py`.
  - `infra` axis (`M13`): `tracks/track_a_llm/infra_config.py` (paged KV-cache and INT4 groupwise quantization recipe).
  - *Explicit Proxy-to-Target Transfer Limitations*: `tracks/track_a_llm/proxy_arch.py` serves strictly as a fast directional ablation filter inside `M12`—compact proxy models cannot faithfully reproduce full-scale emergent tool calling, activation outlier drift, or non-monotonic hyperparameter scaling; final promotion remains gated by full target-runner Pareto evaluation.
- **Track B (Vision Perception & Deployment, S5, `M14`–`M15`, 4 Functional Dimensions Across 3 Schedule Axes / 5 Python Files)**:
  - `data_augment` axis (`M14`): `tracks/track_b_vision/data_augment.py` (hard-case geometric and photometric augmentation recipe).
  - `model_and_loss` axis (`M14`): `tracks/track_b_vision/model_blocks.py` and `tracks/track_b_vision/loss_and_optim.py` (depthwise micro-architecture blocks and focal/box loss optimizer), plus `tracks/track_b_vision/train_vision.py` (wall-clock vision training recipe).
  - `export_and_kernel` axis (`M15`): `tracks/track_b_vision/export_and_kernel.py` (ONNX/INT8 export recipe and pure-tensor bounding-box decoding/NMS operators, zero `ultralytics`).

### 2.5 Four Closed Loops, Two-Phase Sandbox Isolation & Zero-Intercept OLS Guardrails

![Four Closed Loops Workflow and Dual-Repo Ratchet State Machine](./docs/assets/four_loops_workflow.svg)

1. **Loop 1 (L1, Integrity Anchor & Frozen Baseline Calibration)**: `M16` deterministically verifies `eval_readonly/integrity_manifest.sha256` (LF normalized) against `eval_manifest_anchor_sha256` in `configs/system.yaml`, executes `eval_readonly/baselines/` through the two-phase sandbox and pure-stdlib `M17` judge, and records baseline scores in the `M18` `baselines` table.
2. **Loop 2 (L2, Axis-Locked Code Evolution & Island Ratchet)**: `M8` runs `reconcile_on_startup` from `M18` SQLite SSOT to self-heal both sub-git mirrors, invokes `M4` on the active axis, enforces `M9` 0-indent boundary & AST whitelist checks, runs `M16` two-phase train/infer isolation, ranks candidates via `M17` total order `(primary_score, effective_fps, -peak_vram_mb, -experiment_id)`, and advances `refs/heads/frontier-<benchmark_id>` via `M10`.
3. **Loop 3 (L3, Anti-Leak Literature Knowledge Retrieval Feedback)**: `M5` parses 5D paper genealogy nodes and evolution-diff triplets; `M6` enforces fail-closed `knowledge_cutoff_date` filtering (`--drop-post-cutoff` quarantines strictly post-cutoff nodes); `M7` tokenizes `FailureSliceSummary` error buckets into double-quoted `OR` terms for zero-truth-leak context injection into `M4`.
4. **Loop 4 (L4, Paired Same-Anchor Equal-Step A/B & Zero-Intercept OLS)**: In `IDLE`, `M3` receives a `HarnessRevisionProposal`, locks `anchor_code_commit` and `s_0` (fallback chain: max valid `experiments` score -> latest valid `baselines` score -> `0.0`), and commits the candidate harness on `refs/heads/cand-r<rev_id>` via `M2`. `M8` alternates `base` and `cand` arms on identical code anchors; once both reach `>= min_trials`, `M3` evaluates common prefix `n = min(len(W_base), len(W_cand))` along running frontier `s_j = max(s_{j-1}, score_j)` and computes zero-intercept OLS slope through `(0, s_0)`:

```python
k = 6 * sum(j * (s_j - s_0) for j in range(1, n + 1)) / (n * (n + 1) * (2 * n + 1))
delta_k = k_cand - k_base
r_valid = n_valid_in_prefix / n
```

- **Decision Outcomes & Crash-Safe 3-Step Exit Write Order**: `delta_k > slope_epsilon` and `r_valid >= min_valid_rate_floor` triggers `ACCEPT_MERGE`; `abs(delta_k) <= slope_epsilon` with sufficient valid rate triggers `REJECT_FLAT` (without incrementing rollbacks); otherwise `ROLLBACK_REGRESSION` increments `consecutive_rollbacks` and enters `COOLDOWN` upon hitting `max_consecutive_rollbacks`. Exit strictly executes `(1) M10 frontier advance -> (2) M18 atomic commit of meta_revisions + fsm_state -> (3) M2/M10 cleanup of cand-r<rev_id> and temporary A/B worktrees`.

![Security, Privacy and Four-Level Permission Isolation Boundaries](./docs/assets/permission_boundaries.svg)

| Rule Family | Enforced Mechanisms | Fail-Closed Behavior |
| :--- | :--- | :--- |
| **`R-M1-COST` & `R-M4-EGRESS`** | API keys sent solely in HTTP headers; every retry pre-flights UTC daily and run budgets; `LocalCliProvider` enforces `max_cli_calls_per_run` and strips API keys; outbound payloads permit only aggregated metrics, `FailureSliceSummary`, sanitized triplets, and `tracks/` snippets—blocking raw samples, truth rows, `*_truth.jsonl`, NUL bytes, and host paths. | Raises `BudgetExceededError`, `PricingNotFoundError`, or `CloudEgressPrivacyError` |
| **`R-M16-SANDBOX` & `R-M16-CLI`** | `subprocess_pgroup` strips `os.environ` with isolated `HOME`/`TMPDIR` and cross-platform tree kill; `docker` mode enforces `--read-only --network=none`, mounting RO `/workspace` + RW `/outputs` in Phase 1 and RO `/artifact` + single-file `/inputs/<filename>` (never sibling `*_truth.jsonl`) in Phase 2; `--train-data` cannot reference `eval_readonly/`. | Raises `ReadOnlyViolationError`, `SandboxExecutionError`, or `IntegrityViolationError` |
| **`R-M17-PARETO`** | Verifies `predictions.jsonl` is a regular non-symlink file `<= 20MB`; invokes 100% pure-stdlib `eval_readonly/judges/track_{a,b}_judge.py` in a subprocess, checking 100% `sample_id` alignment and `applied_constraints_sha256`; VRAM/FPS/timeout/OOM constraints veto `valid = False`. | Raises `IntegrityViolationError` or `SandboxExecutionError` |
| **`R-M9-AST`** | `.py` patches require unique 0-indent `# EVOLVE-BLOCK-START` / `# EVOLVE-BLOCK-END` comment lines and byte-identical exterior code; AST blocks `os`/`sys`/`io`/`BANNED_IO_METHODS`, frame introspection, `getattr`/`type` keywords or `*args` unpacking, `global`/`nonlocal`/`del`/`async`; `.md` checks HTML-block exterior immutability and zero secrets. | Raises `PatchValidationError` and atomically rolls back the worktree file |
| **`R-M6-TIME` & `R-M7-FTS` & `R-PRIV-1..5`** | Missing, malformed, or post-cutoff dates raise `TemporalLeakageError` (`--drop-post-cutoff` quarantines strictly post-cutoff entries); `M7` joins double-quoted alphanumeric/underscore `OR` terms to prevent FTS5 injection; `audit_privacy.py` blocks secrets, PEM keys, host paths, RFC1918 IPs, PII, symlinks, `>2MB` files, banned binaries, and non-whitelisted Git emails. | Exits non-zero and blocks commit, merge, or push |

#### Symmetric Dual-Layer Anti-Contamination Scientific Benchmarks (`configs/extrapolation_bench.yaml`)

| Tier | Benchmark ID | Track | Hard Constraints (VRAM / FPS) | Scientific Verification Goal |
| :--- | :--- | :--- | :--- | :--- |
| `ci_mock` | `ci_mock_a` / `ci_mock_b` | Track A / Track B | `4096 MB` / `5.0 FPS` | Deterministic offline CI verification & rapid four-loop regression checks (6 shared-format samples) |
| `layer_a_lineage` | `lineage_bench_llm` / `lineage_bench_vision` | Track A / Track B | `8192 MB` / `10.0` & `20.0 FPS` | **Layer A Temporal-Lineage Benchmark** (12 samples): paired with `knowledge_cutoff_date: "2026-01-01"` and `--drop-post-cutoff` to verify leak-free retrieval and slice attribution |
| `layer_b_ood` | `ood_bench_llm` / `ood_bench_vision` | Track A / Track B | `8192 MB` / `10.0` & `20.0 FPS` | **Layer B Synthetic OOD Benchmark** (12 samples): evaluates transfer across negation tracking, multi-object occlusion, small objects, and tight quantization constraints |

> **Honest Scope Disclaimer**: Built-in `ci_mock_*`, `lineage_bench_*`, and `ood_bench_*` JSONL fixtures and `--mock` runners are lightweight deterministic scientific verification fixtures designed to validate five-layer isolation, two-phase data separation, Pareto total-order sensitivity, and four-loop FSM behavior at zero compute cost—they are not full-scale public leaderboard claims. Single-GPU RTX 5070 Ti `[gpu]` execution and the live local `agy` CLI vertical slice passed quantitative `GO` verification (see Section 3.3).

---

## 3. How to Use (Runnable End-to-End Examples)

All commands, subcommands, and options below match `src/cli.py` and `scripts/` verbatim. Runtime artifacts stay isolated inside `.gitignore`-excluded `workspace/` or `TemporaryDirectory`.

### 3.1 Installation & Configuration

```bash
# Mode A: Pure CPU offline installation (recommended for local checks, tests, and CI gates)
uv sync --frozen --no-extra gpu
git config core.hooksPath .githooks

# Mode B: Single-GPU CUDA installation (adds torch>=2.2, onnx>=1.16, pynvml>=11.5; zero ultralytics)
uv sync --frozen --extra gpu
git config core.hooksPath .githooks
```

Environment precedence strictly follows **`explicit CLI flags > os.environ > untracked .env > configs/system.yaml defaults`**:

```bash
# Copy template to an untracked local .env file (never commit .env files)
cp .env.example .env
```

Supported `.env` variables (alongside `local_cli_agents` presets `agy`, `claude`, `pi`, `gemini`, and `custom` in `configs/system.yaml`):
- `RSI_PROVIDER`: `mock`, `local_cli`, `openai`, or `anthropic`
- `RSI_LOCAL_CLI_AGENT`: `agy`, `claude`, `pi`, `gemini`, or `custom` (optional `RSI_LOCAL_CLI_BIN` binary override)
- `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `RSI_API_BASE_URL`: metered cloud REST credentials and compatible base URL
- `RSI_SANDBOX_MODE` (`subprocess_pgroup` or `docker`) and `RSI_RUNTIME_PROFILE` (`ci_mock` or `live_gpu`)

### 3.2 Example 1: 5-Minute Offline CPU Quickstart (`--mock`)

Run the complete four-loop pipeline offline with zero GPUs or cloud API keys:

```bash
# 1. Pre-flight: redaction, process-tree kill, $0.10 cap & 64-token cap (dry-run)
uv run --frozen python scripts/smoke_live_check.py --dry-run

# 2. Run 3-round Track B vertical-slice PoC (isolated in TemporaryDirectory)
uv run --frozen python scripts/poc_vertical_slice.py --mock

# 3. Run full `rsi` CLI workflow (manifest verify -> ingest -> baseline -> run -> report)
uv run --frozen rsi verify
uv run --frozen rsi ingest --drop-post-cutoff
uv run --frozen rsi baseline --track track_b --benchmark ci_mock_b --mock
uv run --frozen rsi run --track track_b --benchmark ci_mock_b --rounds 2 --mock
uv run --frozen rsi report --track track_b --benchmark ci_mock_b
```

Verified outputs from the commands above (with host paths sanitized to `<REPO_ROOT>` conventions):

```text
{"cli_agent": null, "cli_calls_used": 0, "dry_run": true, "max_cli_calls_per_run": 2, "max_output_tokens": 64, "model": "mock-reasoning", "nvml_available": true, "ok": true, "passed": true, "peak_vram_mb": 0.0, "provider": "mock", "redaction_ok": true, "run_budget_usd": 0.1, "run_spent_usd": 0.000124, "terminate_process_tree_ok": true, "vram_scope": "cpu_mock_zero"}
{"anchor_score": 0.6066182438490871, "baseline_score": 0.593118599108851, "benchmark_id": "ci_mock_b", "compile_rate": 1.0, "go_nogo": "GO", "mock": true, "rollback_ok": true, "rounds_completed": 3, "s2_injection_ok": true, "score_sensitivity_ok": true, "track_id": "track_b", "two_phase_ok": true}
Verified integrity_manifest.sha256: 85dc937d33dfe4b731910184a86d2580b42a01a203447a6b5b18a9bb2f0f64d9
Ingested 8 nodes, 6 triplets (quarantined_post_cutoff=4)
{"baseline_id": 1, "benchmark_id": "ci_mock_b", "primary_score": 0.593118599108851, "track_id": "track_b", "valid": true}
{"benchmark_id": "ci_mock_b", "rounds": [{"code_commit_hash": "55e6928dd0e947a31e3fb7122098d24f5d32997b", "experiment_id": 1, "primary_score": 0.6068948770393644, "round": 1, "valid": true}, {"code_commit_hash": "bca2f4caaf317700941cb1b01fcab22f141f8156", "experiment_id": 2, "primary_score": 0.6064000845964614, "round": 2, "valid": true}], "track_id": "track_b"}
# Pareto Frontier Dashboard

## track_b / ci_mock_b
| id | frontier | valid | primary_score | effective_fps | peak_vram_mb | commit |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | FRONTIER | True | 0.6069 | 59.59 | 0.0 | 55e6928dd0e9 |
| 2 | FRONTIER | True | 0.6064 | 59.59 | 0.0 | bca2f4caaf31 |
```

### 3.3 Example 2: Authenticated Local CLI Agent + Single-GPU Smoke & Live PoC

With `[gpu]` dependencies installed and an authenticated local CLI (`agy`, `claude`, `pi`, or `gemini`) available on `PATH`, run live NVML VRAM telemetry, ONNX export, and unoverridden model-proposed evolution at `$0.00` metered API cost (`subscription_local_cli`):

```bash
# 1. Bounded local_cli smoke check (max_cli_calls_per_run=2, 64 tokens, empty-cwd isolation, live NVML)
uv run --frozen python scripts/smoke_live_check.py --provider local_cli --cli-agent agy

# 2. Live 3-round Track B vertical-slice PoC (real model edits routed through M9 AST & M16/M17)
uv run --frozen python scripts/poc_vertical_slice.py --live --provider local_cli --cli-agent agy --max-cli-calls 12 --sandbox-mode subprocess_pgroup

# 3. Drive dual-track Layer A / Layer B evolution via `rsi` CLI with local_cli
uv run --frozen rsi ingest --drop-post-cutoff
uv run --frozen rsi baseline --track track_a --benchmark lineage_bench_llm
uv run --frozen rsi run --track track_a --benchmark lineage_bench_llm --rounds 2 --provider local_cli --cli-agent agy
uv run --frozen rsi report --track track_a --benchmark lineage_bench_llm
```

> **Live Hardware & Local CLI Record (`PS2b`)**: On `NVIDIA GeForce RTX 5070 Ti` with `agy 1.5.25`, `smoke_live_check.py --provider local_cli --cli-agent agy` passed (`passed=true`, `cli_calls_used=1`, `run_spent_usd=0.0`, `peak_vram_mb=1865.65625`), and `poc_vertical_slice.py --live` achieved **`go_nogo="GO"`** (`compile_rate=1.0`, `cli_calls_used=3`, `run_spent_usd=0.0`, `unoverridden_model_edit_ok=true`, `round_3=0.620993`). Pass `--sandbox-mode docker` on hosts with a running Docker daemon (`DOCKER_LIVE_RUN_DEFERRED` where `docker.sock` is absent).

### 3.4 Example 3: Metered Cloud HTTP API (OpenAI / Anthropic) with Budget Caps

Once cloud API credentials are exported or placed in `.env`, run budget-bounded remote evolution across both tracks:

```bash
# 1. Provide credentials in .env or current shell (never commit secrets)
export OPENAI_API_KEY="sk-your-key-here"
# Optional compatible endpoint: export RSI_API_BASE_URL="https://api.openai.com/v1"

# 2. Run $0.10 / 64-token hard-capped live smoke check
uv run --frozen python scripts/smoke_live_check.py --provider openai --model gpt-4o-mini

# 3. Run Track A (`a`) or Track B (`b`) on Layer B OOD benchmarks under system.yaml budget limits
uv run --frozen rsi baseline --track b --benchmark ood_bench_vision
uv run --frozen rsi run --track b --benchmark ood_bench_vision --rounds 2 --provider openai --model gpt-4o-mini
uv run --frozen rsi report --track b --benchmark ood_bench_vision
```

### 3.5 Example 4: Pareto Dashboard Export & Full Audit / Security / Privacy Gates

```bash
# 1. Export Markdown Pareto frontier dashboard from M18 SQLite SSOT
uv run --frozen python scripts/export_pareto_dashboard.py --ledger-db workspace/ledger.sqlite

# 2. Standalone temporal-cutoff lineage ingestion with JSON summary
uv run --frozen python scripts/ingest_lineage.py --seed-dir knowledge/seed_lineages --drop-post-cutoff --json

# 3. Run full lint, strict type checks, 5-layer consistency audit, privacy scan, manifest verify & offline pytest
uv run --frozen ruff check src tracks eval_readonly scripts tests
uv run --frozen mypy --strict src tracks eval_readonly scripts
uv run --frozen mypy tests
uv run --frozen python scripts/audit_consistency.py --stage ms11 --base-ref HEAD --allowed-prefixes "" --deviation-log PROGRESS.md
uv run --frozen python scripts/audit_privacy.py --all
uv run --frozen python scripts/verify_readonly_hash.py --verify
uv run --frozen pytest -v -m "not hardware and not live_api and not live_cli" --cov=src --cov=tracks --cov-report=term-missing
```

- **Open-Source Compliance & Verification Status**: This repository is licensed under `MIT`, restricting all direct and optional dependencies strictly to `MIT` / `Apache-2.0` permissive licenses (zero `ultralytics` and zero copyleft packages). Complete milestone logs, 739 offline tests + 4 hardware/live-CLI tests, red-team guardrails, and 93% offline coverage evidence are recorded in `PROGRESS.md`, `docs/POC_VALIDATION_REPORT.md`, and `PROJECT_READINESS_REPORT.md`.
