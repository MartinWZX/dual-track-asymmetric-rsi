[简体中文](./README.md) | [English](./README.en.md)

# Dual-Track Asymmetric L4 RSI

> A pure Python 3.11+ Dual-Track Asymmetric L4 Recursive Self-Improvement (RSI) system built on a five-layer acyclic architecture and four closed loops with paired same-anchor equal-step A/B meta-evolution.

---

## 1. Project Overview & Four Core Development Requirements

**Dual-Track Asymmetric L4 RSI** provides an auditable, anti-contamination, budget-bounded recursive self-improvement foundation across an LLM reasoning track (**Track A**) and a vision perception track (**Track B**). The engineering design enforces four core requirements:

1. **Pure Python 3.11+ Core & Zero Heavy Orchestration Frameworks (ADR-001)**: The core engine relies strictly on the Python 3.11+ standard library, Pydantic v2, native `httpx` REST, and an explicit SQLite WAL finite-state machine (FSM). Heavy orchestration frameworks (`langchain`, `langgraph`, `crewai`, `autogen`, `llama-index`) are strictly prohibited.
2. **Dual-Track Asymmetric Co-Evolution & Single-File Axis Lock**: Track A (`M11`–`M13`, 5+1 evolvable targets) and Track B (`M14`–`M15`, 4 evolvable targets) evolve along asymmetric axes; `configs/schedule_track_a.yaml` and `configs/schedule_track_b.yaml` enforce alternating single-axis unlocking while frozen `runner.py` files own all I/O (`Scaffold-Owns-IO`).
3. **Four Closed Loops & Zero-Intercept OLS L4 Meta-Evolution**: Integrates baseline calibration (L1), axis-locked code evolution with island ratcheting (L2), anti-leak literature genealogy feedback (L3), and paired same-anchor equal-step A/B meta-evolution (L4) judged by zero-intercept OLS slope difference through `(0, s_0)`.
4. **Defense-in-Depth Security, Privacy & Open-Source Hygiene**: Enforces cloud-egress redaction and dual-budget caps (`R-M1-COST`, `R-M4-EGRESS`), two-phase isolated sandboxes and pure-stdlib judges (`R-M16-SANDBOX`, `R-M17-PARETO`), 0-indent AST whitelist patch guards (`R-M9-AST`), fail-closed temporal cutoffs (`R-M6-TIME`), privacy and Git metadata checks (`R-PRIV-1..5`), and a strict `MIT` / `Apache-2.0` license policy (zero `ultralytics` or copyleft packages).

---

## 2. Architecture Overview

![Architecture Overview](./docs/assets/architecture_overview.svg)

### Five-Layer Unidirectional Dependency Matrix (`R-AUDIT-6`)

`scripts/audit_consistency.py` enforces a five-layer unidirectional dependency graph via AST inspection, preventing dependency cycles and horizontal coupling across L2 subsystems:

| Layer | Directory Scope | Allowed Imports | Runtime Permission |
| :--- | :--- | :--- | :--- |
| **L0** | `src/contracts/` | Python stdlib + `pydantic` / `pyyaml` only; zero upward imports of L2/L3/L4. | `[ABS-RO]` |
| **L1** | `eval_readonly/judges/`, `eval_readonly/datasets/` | `eval_readonly/judges/` must be **100% pure Python stdlib** (relative imports restricted to `level == 1`); zero third-party libs and zero `src.`, `tracks.`, or `scripts.` imports. | `[ABS-RO]` |
| **L2** | `src/outer/` (S1), `src/knowledge_engine/` (S2), `src/orchestrator/` (S3), `src/runtime/` (S6) | Downward `src/contracts/` imports only; **zero cross-imports among the four L2 subsystems**, coordinating strictly via L0 `@runtime_checkable` `Protocol` injection. | `[ABS-RO]` |
| **L3** | `tracks/track_a_llm/` (S4), `tracks/track_b_vision/` (S5), `eval_readonly/baselines/` | Zero `src.`, `scripts.`, or `eval_readonly.judges` imports; implements the unified Two-Phase CLI contract (`--phase train` / `--phase infer`). | `runner.py` / baselines `[ABS-RO]`; axis files `[EVOLVE]` |
| **L4** | `src/cli.py`, `scripts/`, `configs/`, `harnesses/`, `knowledge/` | `src/cli.py` is the sole composition root wiring L2 engines; `scripts/` must not directly import `tracks.` or `eval_readonly.`, while `audit_consistency.py` and `audit_privacy.py` remain **100% pure stdlib**. | `cli.py` / `configs/` `[ABS-RO]`; `harnesses/` `[M3-RW]`; `knowledge/` `[OFF-RO]` |

### Core 18 Modules (`M1`–`M18`) Coverage Table

| Module | Subsystem | Exact File Path | Core Responsibility | Milestone |
| :--- | :--- | :--- | :--- | :--- |
| `M1` | S1 | `src/outer/api_router.py` | Native `httpx` REST routing, token normalization, per-retry dual-budget pre-flight & redaction (`R-M1-COST`) | `MS4` |
| `M2` | S1 | `src/outer/harness_registry.py` | Per-track `harness_repo` (`refs/heads/active` + `cand-r<rev_id>`) mirror management & ref-pinned read-only loading (`R-M2-HARNESS`) | `MS4` |
| `M3` | S1 | `src/outer/meta_evolver.py` | Same-anchor equal-step paired A/B, zero-intercept OLS through `(0, s_0)`, crash-safe 3-step exit & cooldown (`R-M3-OLS`) | `MS4` |
| `M4` | S1 | `src/outer/planner.py` | Minimal cloud-egress filtering (`R-M4-EGRESS`) & single-file edit proposal on the unlocked axis | `MS4` |
| `M5` | S2 | `src/knowledge_engine/genealogy_parser.py` | 5-dimensional `PaperGenealogyNode` & `EvolutionDiffTriplet` parser | `MS5` |
| `M6` | S2 | `src/knowledge_engine/diff_sanitizer.py` | Fail-closed ISO date cutoff, batch quarantine drop & concept anonymization (`R-M6-TIME`) | `MS5` |
| `M7` | S2 | `src/knowledge_engine/retriever.py` | SQLite WAL + FTS5 safe token-quoted failure-slice strategy retrieval (`R-M7-FTS`) | `MS5` |
| `M8` | S3 | `src/orchestrator/scheduler.py` | Explicit FSM alternating axis-freeze scheduler, dual-repo crash self-heal & A/B driver (`R-M8-HEAL`) | `MS3` |
| `M9` | S3 | `src/orchestrator/patch_engine.py` | `.py` / `.md` dispatch, path traversal guard, 0-indent comment boundary & exact line-range AST whitelist (`R-M9-AST`) | `MS3` |
| `M10` | S3 | `src/orchestrator/island_ratchet.py` | `bootstrap` + per-benchmark `refs/heads/frontier-<benchmark_id>` conflict-free island worktree ratchet (`R-M10-RATCHET`) | `MS3` |
| `M11` | S4 | `tracks/track_a_llm/local_prompt.md`, `tracks/track_a_llm/local_harness.py` | Track A local system prompt & visual token pruning / tool retry harness | `MS7` |
| `M12` | S4 | `tracks/track_a_llm/data_flywheel.py`, `tracks/track_a_llm/train_lora.py`, `tracks/track_a_llm/proxy_arch.py` | Track A hard-case flywheel recipe, LoRA/GRPO training recipe & proxy architecture ablation | `MS7` |
| `M13` | S4 | `tracks/track_a_llm/infra_config.py` | Track A quantization & KV-cache inference recipe | `MS7` |
| `M14` | S5 | `tracks/track_b_vision/data_augment.py`, `tracks/track_b_vision/model_blocks.py`, `tracks/track_b_vision/loss_and_optim.py`, `tracks/track_b_vision/train_vision.py` | Track B hard-case augmentation, micro-architecture, loss/optim & wall-clock vision training recipe | `MS6` |
| `M15` | S5 | `tracks/track_b_vision/export_and_kernel.py` | Track B ONNX/INT8 export recipe & pure-tensor post-processing operators | `MS6` |
| `M16` | S6 | `src/runtime/hardware_monitor.py`, `src/runtime/sandbox_runner.py` | Manifest verification SSOT, cross-platform process-tree kill, minimal UTF-8 env, 3-state `VramScope` & 2-phase sandbox (`R-M16-SANDBOX`, `R-M16-CLI`) | `MS2` |
| `M17` | S6 | `src/runtime/judge_adapter.py`, `eval_readonly/judges/pareto_scorer.py`, `eval_readonly/judges/track_a_judge.py`, `eval_readonly/judges/track_b_judge.py` | 100% pure-stdlib 3-objective Pareto judges & signed report adapter (`R-M17-PARETO`) | `MS2` |
| `M18` | S6 | `src/runtime/ledger.py` | 5-table SQLite WAL, atomic `CostStore`, Pareto dashboard formatter, repro quadruple & traversal-safe pruning (`R-M18-LEDGER`) | `MS2` |

---

## 3. Dual-Track Asymmetric Co-Evolution & Axis-Lock Design (`M11`–`M15`)

Both tracks are deliberately asymmetric and obey `Scaffold-Owns-IO / Evolve-Block-Is-Pure-Compute`: all file I/O, weight persistence, and optional ONNX export live exclusively in frozen `[ABS-RO]` `runner.py` modules, while evolvable axis files restrict mutations strictly inside `EVOLVE-BLOCK` boundaries.

### Track A (LLM Reasoning & Training, S4, `M11`–`M13`, 5+1 Evolvable Targets)

- **`harness_prompt` axis (`M11`)**: `tracks/track_a_llm/local_prompt.md` (HTML comment block lock) and `tracks/track_a_llm/local_harness.py` (visual token pruning, structured answer extraction, and malformed-output retry policy).
- **`data_train_arch` axis (`M12`)**: `tracks/track_a_llm/data_flywheel.py` (hard-case reweighting from `FailureSliceSummary`), `tracks/track_a_llm/train_lora.py` (LoRA/GRPO optimization recipe), and `tracks/track_a_llm/proxy_arch.py` (compact GQA/SwiGLU proxy architecture ablation).
- **`infra` axis (`M13`)**: `tracks/track_a_llm/infra_config.py` (paged KV-cache and INT4 groupwise quantization recipe).

> **Explicit Proxy-to-Target Transfer Limitations (`tracks/track_a_llm/proxy_arch.py`)**:
> 1. **Scale & Emergence Gap**: Compact proxy networks (narrower hidden width, fewer layers, shorter context windows) cannot reliably reproduce emergent multi-step tool calling, negation tracking, or long-context retrieval transitions in full-scale LLMs.
> 2. **KV-Cache & Quantization Sensitivity Divergence**: Activation outlier distributions and attention sinks shift with model width and depth; GQA ratios or INT4 group sizes tuned on proxy blocks may fail to extrapolate and can induce target quantization drop.
> 3. **Non-Monotonic Hyperparameter Scaling**: Learning rates, LoRA `rank/alpha`, and KL penalties require width-aware rescaling and target validation rather than linear transfer.
> 4. **Gating Policy**: `proxy_arch.py` acts solely as a fast directional ablation filter inside `M12`; candidate promotion remains gated by full target-runner Pareto evaluation.

### Track B (Vision Perception & Deployment, S5, `M14`–`M15`, 4 Evolvable Axis Files)

- **`data_augment` axis (`M14`)**: `tracks/track_b_vision/data_augment.py` (hard-case geometric and photometric augmentation recipe).
- **`model_and_loss` axis (`M14`)**: `tracks/track_b_vision/model_blocks.py`, `tracks/track_b_vision/loss_and_optim.py`, and `tracks/track_b_vision/train_vision.py` (depthwise mixing blocks, focal/box loss, optimizer, and wall-clock-budgeted training).
- **`export_and_kernel` axis (`M15`)**: `tracks/track_b_vision/export_and_kernel.py` (ONNX/INT8 export recipe and pure-tensor box decoding/NMS post-processing, with zero `ultralytics` dependency).

### Single-File Axis-Lock Schedule (`configs/schedule_track_{a,b}.yaml`)

`M8` maintains per-benchmark cursors (`benchmark_axis_cursors_json`), unlocking only one axis per cycle (`max_cycles_per_axis: 1`), while `M4` and `M9` restrict each evolution proposal to a single target file on the unlocked axis to prevent confounded multi-axis edits.

---

## 4. Four Closed Loops (`L1`–`L4`) & Zero-Intercept OLS L4 Meta-Evolution

![Four Loops Workflow](./docs/assets/four_loops_workflow.svg)

1. **Loop 1 (L1, Integrity Anchor & Frozen Baseline Calibration)**: `M16` deterministically verifies `eval_readonly/integrity_manifest.sha256` (LF normalized) against `eval_manifest_anchor_sha256` in `configs/system.yaml`, executes `eval_readonly/baselines/` through the two-phase sandbox and pure-stdlib `M17` judge, and records the baseline score in the `M18` `baselines` table.
2. **Loop 2 (L2, Axis-Locked Code Evolution & Island Ratchet)**: `M8` starts with `reconcile_on_startup` using `M18` SQLite as SSOT to self-heal both sub-git mirrors, calls `M4` on the active axis, enforces `M9` 0-indent boundary & AST whitelist checks, runs `M16` two-phase train/infer isolation, ranks outcomes via `M17` total order `(primary_score, effective_fps, -peak_vram_mb, -experiment_id)`, and advances `refs/heads/frontier-<benchmark_id>` via `M10`.
3. **Loop 3 (L3, Anti-Leak Literature Knowledge Feedback)**: `M5` parses 5D paper genealogy nodes and evolution-diff triplets; `M6` enforces fail-closed `knowledge_cutoff_date` filtering and `--drop-post-cutoff` quarantine; `M7` tokenizes `FailureSliceSummary` error buckets into alphanumeric/underscore terms joined with quoted `OR` clauses for zero-truth-leak context injection into `M4`.
4. **Loop 4 (L4, Paired Same-Anchor Equal-Step A/B & Zero-Intercept OLS)**: In `IDLE`, `M3` receives a `HarnessRevisionProposal`, locks `anchor_code_commit` and `s_0` (fallback chain: max valid `experiments` score -> latest valid `baselines` score -> `0.0`), and commits the candidate harness on `refs/heads/cand-r<rev_id>` via `M2`. `M8` drives alternating `base` and `cand` arms on identical code anchors; once both arms reach `>= min_trials`, `M3` takes common prefix `n = min(len(W_base), len(W_cand))`, tracks running frontier `s_j = max(s_{j-1}, score_j)` on `valid=True`, and computes zero-intercept OLS slope through `(0, s_0)`:

```python
k = 6 * sum(j * (s_j - s_0) for j in range(1, n + 1)) / (n * (n + 1) * (2 * n + 1))
delta_k = k_cand - k_base
r_valid = n_valid_in_prefix / n
```

- **Decision Outcomes**: `delta_k > slope_epsilon` and `r_valid >= min_valid_rate_floor` -> `ACCEPT_MERGE` (promotes `active_harness_commit`, resets `consecutive_rollbacks`); `abs(delta_k) <= slope_epsilon` with sufficient valid rate -> `REJECT_FLAT` (rolls back without incrementing rollback counter); `delta_k < -slope_epsilon` or insufficient valid rate -> `ROLLBACK_REGRESSION` (increments `consecutive_rollbacks`, entering `COOLDOWN` upon reaching `max_consecutive_rollbacks`).
- **Crash-Safe 3-Step Exit Write Order**: `(1)` `M10` advances `frontier-<benchmark_id>` if a strictly better valid code candidate emerged during the A/B window; `(2)` `M18` atomically commits `meta_revisions` + `fsm_state`; `(3)` `M2` and `M10` align `refs/heads/active` and prune `cand-r<rev_id>` and temporary A/B worktrees.

---

## 5. Security, Privacy & Isolation Boundaries

![Permission Boundaries](./docs/assets/permission_boundaries.svg)

| Rule Family | Enforced Controls | Fail-Closed Behavior |
| :--- | :--- | :--- |
| **`R-M1-COST` & `R-M4-EGRESS`** | API keys transmitted strictly via HTTP headers, never URL query strings; every HTTP/schema retry pre-flights `(len(payload_utf8)+1)//2 + max_output_tokens` against UTC daily and run budgets; billable HTTP 200 responses are logged first via `BEGIN IMMEDIATE` in `api_cost_ledger`; outbound payloads allow only aggregated metrics, `FailureSliceSummary`, sanitized triplets, and `tracks/` code snippets. | Exceeding budget raises `BudgetExceededError`; unknown models raise `PricingNotFoundError`; leaked paths/truth/secrets/NUL bytes raise `CloudEgressPrivacyError`. |
| **`R-M16-SANDBOX` & `R-M16-CLI`** | `subprocess_pgroup` strips `os.environ` to a minimal whitelist with isolated `HOME`/`TMPDIR` and cross-platform process-tree termination; `docker` mode enforces `--read-only --network=none`, mounting RO `/workspace` + RW `/outputs` in Phase 1 and RO `/artifact` + single-file `/inputs/<file>` (never sibling `*_truth.jsonl`) in Phase 2; `--train-data` cannot target `eval_readonly/`; `live_gpu` requires NVML. | Unauthorized eval access raises `ReadOnlyViolationError`; sandbox/manifest violations raise `SandboxExecutionError` / `IntegrityViolationError`. |
| **`R-M17-PARETO`** | Verifies `predictions.jsonl` is a regular non-symlink file `<= 20MB`; invokes pure-stdlib `eval_readonly/judges/track_{a,b}_judge.py` in a subprocess, checking 100% `sample_id` alignment and `applied_constraints_sha256`; hard VRAM/FPS/timeout/OOM constraints veto `valid = False`. | Forged IDs or constraint hash mismatches raise `IntegrityViolationError` / `SandboxExecutionError`. |
| **`R-M9-AST`** | `.py` patches require unique 0-indent `# EVOLVE-BLOCK-START` / `# EVOLVE-BLOCK-END` comment lines with byte-identical exterior code; AST blocks `os`/`sys`/`io`/`BANNED_IO_METHODS`, frame introspection, `getattr`/`type` keywords or `*args` unpacking, `global`/`nonlocal`/`del`/`async`, and non-whitelisted dunders; `.md` checks HTML-comment exterior immutability, UTF-8, and zero secrets. | Any failure raises `PatchValidationError` and atomically rolls back the worktree file. |
| **`R-M6-TIME` & `R-M7-FTS`** | Missing, malformed, or post-cutoff dates raise `TemporalLeakageError` (`--drop-post-cutoff` quarantines strictly post-cutoff entries before SQLite insertion); `M7` extracts alphanumeric/underscore tokens and joins quoted `OR` terms, neutralizing FTS5 syntax injection. | Blocks temporal contamination and FTS5 query errors. |
| **`R-M18-LEDGER` & `R-PRIV-1..5` & `R-AUDIT-1..7`** | `prune_non_frontier_artifacts` enforces `is_relative_to(workspace_root)`; `audit_privacy.py` scans secret prefixes, PEM keys, host paths, RFC1918 IPs, proxy URLs, PII, symlinks, `>2MB` files, banned binary extensions, and whitelisted Git commit/tag/trailer emails; `audit_consistency.py` blocks stubs, unread args, unfinished placeholder markers, unregistered paths, and layer violations. | Any gate failure exits non-zero and blocks commit, merge, or push. |

---

## 6. Dual-Layer Anti-Contamination Scientific Benchmark (Layer A vs. Layer B)

`configs/extrapolation_bench.yaml` registers 6 immutable benchmarks across 3 tiers, all anchored by `eval_readonly/integrity_manifest.sha256`:

| Tier | Benchmark ID | Track | Hard Constraints (VRAM / FPS) | Scientific Verification Goal |
| :--- | :--- | :--- | :--- | :--- |
| `ci_mock` | `ci_mock_a` / `ci_mock_b` | Track A / Track B | `4096 MB` / `5.0 FPS` | Deterministic offline CI verification & rapid four-loop regression checks (6 shared-format samples) |
| `layer_a_lineage` | `lineage_bench_llm` / `lineage_bench_vision` | Track A / Track B | `8192 MB` / `10.0` & `20.0 FPS` | **Layer A Temporal-Lineage Benchmark** (12 samples): paired with `knowledge_cutoff_date: "2026-01-01"` and `--drop-post-cutoff` to verify leak-free retrieval and failure-slice attribution |
| `layer_b_ood` | `ood_bench_llm` / `ood_bench_vision` | Track A / Track B | `8192 MB` / `10.0` & `20.0 FPS` | **Layer B Out-of-Distribution Benchmark** (12 samples): evaluates transfer across negation tracking, multi-object occlusion, small objects, and tight quantization budgets |

> **Honest Parameter-Prior & Benchmark Scope Disclaimer**: The built-in `ci_mock_*`, `ood_bench_*`, and `lineage_bench_*` JSONL fixtures and `--mock` runners are lightweight deterministic scientific verification fixtures designed to validate five-layer isolation, two-phase data separation, Pareto total-order sensitivity, and four-loop FSM mechanics at zero external compute cost; they do not constitute full-scale empirical accuracy claims on large production weights or external public leaderboards. Single-GPU RTX 5070 Ti `[gpu]` execution and the live local `agy` CLI vertical slice passed quantitative `GO` verification in `PS2b` (see Section 9).

---

## 7. Repository Layout (151 Files) & Naming Conventions

`FILE_MILESTONE_REGISTRY` in `scripts/audit_consistency.py` inventories all **151** tracked files across `MS0`–`MS11` and `PS1`–`PS2b` post-release hardening:

```text
<REPO_ROOT>/
├── AGENTS.md                        # Global engineering constitution & anti-hallucination laws
├── LICENSE                          # MIT open-source license
├── Dockerfile.sandbox               # Minimal read-only L3 sandbox runtime image
├── PROGRESS.md                      # MS0-MS11 & PS empirical ledger and scope deviation log
├── PROJECT_READINESS_REPORT.md      # Release readiness & coverage verification report
├── README.md / README.en.md         # 1:1 bilingual documentation
├── pyproject.toml / uv.lock         # Pure Python 3.11+ dependency lock (optional [gpu] extra)
├── .github/workflows/ci.yml         # GitHub Actions offline CI gate workflow
├── .githooks/                       # Local pre-commit & pre-push audit hooks
├── .agents/roles/                   # A0-A6 stateless multi-agent role templates
├── configs/                         # system / pricing / schedule_track_{a,b} / extrapolation_bench
├── src/
│   ├── contracts/                   # L0: 11 exceptions, redactor, Pydantic schemas & Protocols
│   ├── outer/                       # L2 S1: M1-M4 cloud router, harness registry, OLS meta-evolver, planner
│   ├── knowledge_engine/            # L2 S2: M5-M7 genealogy parser, cutoff sanitizer, FTS5 retriever
│   ├── orchestrator/                # L2 S3: M8-M10 FSM scheduler, AST patch engine, island ratchet
│   ├── runtime/                     # L2 S6: M16-M18 hardware monitor, 2-phase sandbox, judge adapter, ledger
│   └── cli.py                       # L4: sole composition root `rsi` (verify/ingest/baseline/run/report)
├── tracks/
│   ├── track_a_llm/                 # L3 S4: M11-M13 frozen runner.py + 5+1 evolvable axis files
│   └── track_b_vision/              # L3 S5: M14-M15 frozen runner.py + 4 evolvable axis files
├── eval_readonly/                   # L1 [ABS-RO]: integrity_manifest.sha256, judges/, baselines/, datasets/
├── harnesses/                       # L4 [M3-RW]: shared constitution, output contract & track prompts/skills
├── knowledge/seed_lineages/         # L4 [OFF-RO]: LLM & Vision seed lineage JSON files
├── docs/                            # SPEC_MODULES, MILESTONE_PLAYBOOK, POC_VALIDATION_REPORT, assets/
├── scripts/                         # L4 operational CLIs, PoC checks, diagram generator & stdlib auditors
└── tests/                           # Blind unit (unit/), red-team security (security/) & E2E (integration/)
```

### Global Namespace Conventions

- **`MS0`–`MS11`**: Construction milestones exclusively (12 stages plus `PS` post-release hardening covering 151 tracked files).
- **`M1`–`M18`**: The 18 core functional modules exclusively, never collided with milestone IDs.
- **`R-*`**: Single-source-of-truth architectural, security, privacy, and audit rule IDs (e.g., `R-M1-COST`, `R-M9-AST`, `R-AUDIT-1..7`, `R-PRIV-1..5`).

---

## 8. 5-Minute CPU Quickstart (`--mock`)

All commands below were executed and verified in an offline CPU-only virtual environment (requiring zero GPUs or API keys; local runtime artifacts are isolated under `.gitignore`-excluded `workspace/`):

```bash
# 1. Install locked dependencies (CPU-only CI mode) and activate local Git hooks
uv sync --frozen --no-extra gpu
git config core.hooksPath .githooks

# 2. Pre-flight: redaction, process-tree kill, $0.10 cap & 64-token cap (dry-run)
uv run --frozen python scripts/smoke_live_check.py --dry-run

# 3. Run 3-round Track B vertical-slice PoC (isolated in TemporaryDirectory)
uv run --frozen python scripts/poc_vertical_slice.py --mock

# 4. Run full `rsi` CLI workflow (manifest verify -> ingest -> baseline -> run -> report)
uv run --frozen rsi verify
uv run --frozen rsi ingest --drop-post-cutoff
uv run --frozen rsi baseline --track track_b --benchmark ci_mock_b --mock
uv run --frozen rsi run --track track_b --benchmark ci_mock_b --rounds 2 --mock
uv run --frozen rsi report --track track_b --benchmark ci_mock_b
```

Verified outputs from the commands above (with host paths sanitized to `<REPO_ROOT>` conventions):

```text
{"dry_run": true, "max_output_tokens": 64, "model": "mock-reasoning", "ok": true, "passed": true, "redaction_ok": true, "run_budget_usd": 0.1, "run_spent_usd": 0.000124, "terminate_process_tree_ok": true}
{"anchor_score": 0.6066182438490871, "baseline_score": 0.593118599108851, "benchmark_id": "ci_mock_b", "compile_rate": 1.0, "go_nogo": "GO", "mock": true, "rollback_ok": true, ..., "rounds_completed": 3, "s2_injection_ok": true, "score_sensitivity_ok": true, "track_id": "track_b", "two_phase_ok": true}
Verified integrity_manifest.sha256: 85dc937d33dfe4b731910184a86d2580b42a01a203447a6b5b18a9bb2f0f64d9
Ingested 8 nodes, 6 triplets (quarantined_post_cutoff=4)
{"baseline_id": 1, "benchmark_id": "ci_mock_b", "primary_score": 0.593118599108851, "track_id": "track_b", "valid": true}
{"benchmark_id": "ci_mock_b", "rounds": [{"code_commit_hash": "0cb35532924010aee810ed255fe5f5af5c15e209", "experiment_id": 1, "primary_score": 0.6068948770393644, "round": 1, "valid": true}, {"code_commit_hash": "e8211a9a8b8fce29ff32113dfd69a70edc9b8ada", "experiment_id": 2, "primary_score": 0.6064000845964614, "round": 2, "valid": true}], "track_id": "track_b"}
# Pareto Frontier Dashboard

## track_b / ci_mock_b
| id | frontier | valid | primary_score | effective_fps | peak_vram_mb | commit |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | FRONTIER | True | 0.6069 | 59.61 | 0.0 | 0cb355329240 |
| 2 | FRONTIER | True | 0.6064 | 59.62 | 0.0 | e8211a9a8b8f |
```

You can also independently verify the read-only evaluation manifest or export the Pareto dashboard directly:

```bash
uv run --frozen python scripts/verify_readonly_hash.py --verify
uv run --frozen python scripts/export_pareto_dashboard.py --ledger-db workspace/ledger.sqlite
```

---

## 9. Single-GPU & Live API / Local CLI Production Guide

- **Current Live PoC Status (`PS2b` Verified)**: As recorded in `docs/POC_VALIDATION_REPORT.md`, `uv sync --frozen --extra gpu` (`torch 2.15.0+cu132`, `onnx 1.23.2`, `pynvml 13.0.1`, zero `ultralytics`) on `NVIDIA GeForce RTX 5070 Ti` and live authenticated local CLI `agy` (`1.5.25`, `subscription_local_cli` `$0.00` metered cost) passed end-to-end verification (`smoke_live_check.py --provider local_cli --cli-agent agy` `passed=true`, `poc_vertical_slice.py --live` `go_nogo="GO"`, `compile_rate=1.0`, `run_spent_usd=0.0`, `unoverridden_model_edit_ok=true`). Where no Docker daemon socket is available, `--sandbox-mode subprocess_pgroup` is verified (`DOCKER_LIVE_RUN_DEFERRED`).
- **Install `[gpu]` Optional Extra**: On a CUDA-enabled host, run `uv sync --frozen --extra gpu` (installs `torch>=2.2`, `onnx>=1.16`, and `pynvml>=11.5`, with zero `ultralytics`).
- **Configure Environment Variables & Local CLI**: Copy `.env.example` to an untracked local `.env` file (never commit `.env`); supports `RSI_PROVIDER` (`local_cli|openai|anthropic|mock`), `RSI_LOCAL_CLI_AGENT` (e.g. `agy`), `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `RSI_API_BASE_URL`, `RSI_SANDBOX_MODE`, and `RSI_RUNTIME_PROFILE` with precedence `CLI flags > os.environ > .env > YAML defaults`.
- **Production Guardrails**: Setting `runtime_profile: live_gpu` and `sandbox_mode: docker` in `configs/system.yaml` activates L0 cross-field validation (`min_trials >= 5` and either `len(eval_seeds) >= 2` or `fixed_val_subset: true`), requires local NVML availability for `process_nvml` / `device_fallback` VRAM telemetry in `M16`, and isolates two-phase execution via Docker `--read-only --network=none`.
- **Live Verification Checklist**:

```bash
# 1. Run bounded live local_cli smoke check and 3-round live vertical-slice PoC ($0 metered cost)
uv run --frozen python scripts/smoke_live_check.py --provider local_cli --cli-agent agy
uv run --frozen python scripts/poc_vertical_slice.py --live --provider local_cli --cli-agent agy --max-cli-calls 12 --sandbox-mode subprocess_pgroup

# 2. If using metered cloud APIs, supply credentials and run $0.10 / 64-token smoke + manifest/privacy checks
uv run --frozen python scripts/smoke_live_check.py --provider openai --model gpt-4o-mini
uv run --frozen python scripts/verify_readonly_hash.py --verify
uv run --frozen python scripts/audit_privacy.py --all
```

---

## 10. Open-Source Compliance (`MIT` / `Apache-2.0`) & Verification Status

### Dependency License Policy (Strict `MIT` / `Apache-2.0`)

This repository is licensed under `MIT`, restricts dependencies strictly to `MIT` / `Apache-2.0` packages, and relies on `R-AUDIT-5` to explicitly forbid `ultralytics`, copyleft (GPL / AGPL / LGPL / SSPL / BUSL) packages, and heavy external orchestration frameworks.

### Verification Status (`MS0`–`MS11` & `PS1`–`PS2b`)

Gate verification evidence across `MS0`–`MS11` and `PS1`–`PS2b` is recorded in `PROGRESS.md`:

- **Automated Test Suite & Coverage**: `uv run --frozen pytest -m "not hardware and not live_api and not live_cli" --cov=src --cov=tracks` passes **739** offline tests (**93%** offline coverage across `src` + `tracks`), covering `LocalCliProvider` and `.env` precedence, Docker command/mount/isolation, `HardwareMonitor` tree kill and NVML fallback, the `M1`–`M18` edge matrix, five red-team attack classes, and dual-layer four-loop E2E workflows; additionally, `uv run --frozen pytest -m "hardware or live_cli"` passes all **4** RTX 5070 Ti GPU/ONNX/NVML and live `agy` CLI tests.
- **Static Analysis, CI & Audits**: `ruff check`, `mypy --strict`, `scripts/audit_consistency.py`, `scripts/audit_privacy.py --all`, and `.github/workflows/ci.yml` all pass cleanly; `LICENSE` and `Dockerfile.sandbox` are in place (live daemon execution recorded as `DOCKER_LIVE_RUN_DEFERRED` where no Docker daemon is running).
