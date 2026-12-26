# Technical Specification & Module Contracts (`docs/SPEC_MODULES.md`)

> Single Source of Truth (SSOT) for all 27 modules (`M1`–`M27`), all `R-*` rules, frozen signatures, centralized exceptions, mathematical formulas, and the milestone repository registry.
> Status: `M1`–`M18` captured in `MS0`–`MS11`; extended with `M19`–`M27` (`MS12`–`MS16`) control plane, web console, deployment, and CI specifications.

---

## 1. Global Namespace & Five-Layer Architecture

- **`MS0`–`MS16`**: Construction Milestones exclusively (`MS0`–`MS11` core RSI + readiness; `MS12`–`MS16` FastAPI control plane, React web console, E2E/security verification, container deployment & CI).
- **`M1`–`M27`**: Functional Modules exclusively (`M1`–`M18` Core RSI; `M19`–`M22` FastAPI Control Plane; `M23`–`M25` Web Console; `M26` Multi-Service Deployment; `M27` Extended CI Workflows).
- **`R-*`**: SSOT Technical, Architectural, and Security Rules exclusively.

### Five-Layer Unidirectional Dependency Matrix (`R-AUDIT-6`)

| Layer | Directory Scope | Allowed Imports | Runtime Permission |
| :--- | :--- | :--- | :--- |
| **L0** | `src/contracts/` | Python stdlib + `pydantic`/`pyyaml` only. Zero upward imports of `src.{outer,knowledge_engine,orchestrator,runtime,cli,api}`, `scripts.`, `tracks.`, `eval_readonly.`. | `[ABS-RO]` |
| **L1** | `eval_readonly/judges/`, `eval_readonly/datasets/` | `eval_readonly/judges/` is **100% pure stdlib** (top-level names in `sys.stdlib_module_names` or prefix `eval_readonly.judges`; relative imports `level == 1` only). Zero 3rd-party libs, zero `src.`, `tracks.`, `scripts.`, `eval_readonly.baselines`. | `[ABS-RO]` |
| **L2** | `src/outer/` (S1), `src/knowledge_engine/` (S2), `src/orchestrator/` (S3), `src/runtime/` (S6) | Downward `src/contracts/` only. **Zero cross-imports among the four L2 subsystems**. Zero `src.api`, `src.cli`, `scripts.`, `tracks.`, `eval_readonly.` imports. Coordination strictly via L0 `Protocol` injection. | `[ABS-RO]` |
| **L3** | `tracks/track_a_llm/` (S4), `tracks/track_b_vision/` (S5), `eval_readonly/baselines/` | Zero `src.`, `scripts.`, `eval_readonly.judges` imports. Implements Two-Phase Runner CLI contract. Evolvable files obey `Scaffold-Owns-IO`. | `runner.py`/baselines `[ABS-RO]`; axis files `[EVOLVE]` |
| **L4** | `src/cli.py`, `src/api/`, `scripts/`, `configs/`, `harnesses/`, `knowledge/`, `deploy/`, `frontend/` | `src/cli.py` and `src/api/` wire L2 via `src.{contracts,outer,knowledge_engine,orchestrator,runtime}` only (`src/api/` also forbids `src.cli`; both forbid `scripts.`, `tracks.`, `eval_readonly.`). `scripts/` must not import `tracks.` or `eval_readonly.`; `scripts/verify_readonly_hash.py` imports L2 `sandbox_runner.py`; `scripts/export_pareto_dashboard.py` imports L2 `ledger.py`. `scripts/audit_consistency.py`, `scripts/audit_privacy.py`, `scripts/run_e2e_stack.py`, & `scripts/smoke_deploy_check.py` are **100% pure stdlib**. | `cli.py`/`api/`/`configs/`/`deploy/` `[ABS-RO]`; `harnesses/` `[M3-RW]`; `knowledge/` `[OFF-RO]` |

---

## 2. Core 18 Modules (`M1`–`M18`) Mapping Table

| Module | Subsystem | Exact File Path | Core Responsibility | Milestone |
| :--- | :--- | :--- | :--- | :--- |
| `M1` | S1 | `src/outer/api_router.py` | Native REST routing, provider token normalization & clamping, dual-budget pre-flight check on every retry, bounded retries, redaction, mock (`R-M1-COST`) | `MS4` |
| `M2` | S1 | `src/outer/harness_registry.py` | Per-track `harness_repo` (`refs/heads/active` + `cand-r<rev_id>`) mirror management & ref-pinned read-only loading (`R-M2-HARNESS`) | `MS4` |
| `M3` | S1 | `src/outer/meta_evolver.py` | Per-track per-benchmark same-anchor equal-step paired A/B, zero-intercept OLS through anchor, crash-safe 3-step exit & cooldown (`R-M3-OLS`) | `MS4` |
| `M4` | S1 | `src/outer/planner.py` | Minimal cloud-egress filtering & single-file proposal generation on unlocked axis (`R-M4-EGRESS`) | `MS4` |
| `M5` | S2 | `src/knowledge_engine/genealogy_parser.py` | 5-dimensional paper genealogy node & evolution-diff triplet parser | `MS5` |
| `M6` | S2 | `src/knowledge_engine/diff_sanitizer.py` | Strict fail-closed ISO date cutoff, batch quarantine drop & concept anonymization (`R-M6-TIME`) | `MS5` |
| `M7` | S2 | `src/knowledge_engine/retriever.py` | SQLite WAL + FTS5 safe token-quoted failure-slice strategy retrieval (`R-M7-FTS`) | `MS5` |
| `M8` | S3 | `src/orchestrator/scheduler.py` | Explicit FSM per-benchmark alternating axis freeze scheduler, dual-repo crash self-heal & A/B driver (`R-M8-HEAL`) | `MS3` |
| `M9` | S3 | `src/orchestrator/patch_engine.py` | `.py`/`.md` dispatch, path traversal guard, 0-indent comment boundary lines & exact line-range AST whitelist (`R-M9-AST`) | `MS3` |
| `M10` | S3 | `src/orchestrator/island_ratchet.py` | `bootstrap` + `refs/heads/frontier-<benchmark_id>` conflict-free island worktree ratchet (`R-M10-RATCHET`) | `MS3` |
| `M11` | S4 | `tracks/track_a_llm/local_prompt.md`, `tracks/track_a_llm/local_harness.py` | Track A Layer 1 local prompt & interaction harness | `MS7` |
| `M12` | S4 | `tracks/track_a_llm/data_flywheel.py`, `tracks/track_a_llm/train_lora.py`, `tracks/track_a_llm/proxy_arch.py` | Track A Layer 2 data/training (Full FT/PEFT, SFT/RL/unsupervised) & Layer 3 proxy arch | `MS7` |
| `M13` | S4 | `tracks/track_a_llm/loss_and_optim.py` | Track A Layer 3 LLM multi-objective loss weights, optimizer & LR schedule | `MS7` |
| `M14` | S5 | `tracks/track_b_vision/data_augment.py`, `tracks/track_b_vision/model_blocks.py`, `tracks/track_b_vision/loss_and_optim.py`, `tracks/track_b_vision/train_vision.py` | Track B 2-layer pure-training vision modules (no prompt, no export) | `MS6` |
| `M15` | S5 | `src/runtime/external_repo_adapter.py` | External GitHub training repository adapter & generational comparison ratchet | `MS2` |
| `M16` | S6 | `src/runtime/hardware_monitor.py`, `src/runtime/sandbox_runner.py` | Manifest verification SSOT (LF deterministic), cross-platform process-tree kill, UTF-8 minimal env, 3-state `VramScope`, 2-phase isolated sandbox (`R-M16-SANDBOX`, `R-M16-CLI`) | `MS2` |
| `M17` | S6 | `src/runtime/judge_adapter.py`, `eval_readonly/judges/pareto_scorer.py`, `eval_readonly/judges/track_a_judge.py`, `eval_readonly/judges/track_b_judge.py` | 100% pure stdlib 3-objective Pareto module judges & signed report adapter (`R-M17-PARETO`) | `MS2` |
| `M18` | S6 | `src/runtime/ledger.py` | 5-table SQLite WAL, atomic `CostStore`, Pareto report formatter, repro quadruple & traversal-safe cleanup (`R-M18-LEDGER`) | `MS2` |

### Control Plane, Frontend, Deployment & CI Modules (`M19`–`M27`)

| Module | Layer | Exact File Scope | Core Responsibility | Milestone |
| :--- | :--- | :--- | :--- | :--- |
| `M19` | L4 API | `src/api/{config,security,middleware,dependencies,app,openapi_export}.py` | FastAPI app factory, Bearer token auth, body limit, security headers, redacting error handler, OpenAPI SSOT (`R-API-1`–`R-API-3`, `R-API-7`, `R-API-8`) | `MS12` |
| `M20` | L4 API | `src/api/{job_store,job_manager,sse}.py`, `src/api/routers/jobs.py` | SQLite WAL job/event store, startup stale-job recovery, single-writer track/benchmark lock, resumable SSE streaming (`R-API-4`, `R-API-5`) | `MS12` |
| `M21` | L4 API | `src/api/routers/{system,knowledge,tracks,ledger}.py` | Health, manifest verify, config/env summary, knowledge FTS5 search/stats, track list/detail, paginated ledger & Pareto frontier queries (`R-API-6`, `R-API-7`) | `MS12` |
| `M22` | L4 API | `src/api/routers/meta.py`, `src/cli.py`, `scripts/export_openapi.py` | Knowledge ingest/baseline/run async dispatch, outer meta propose/evaluate/harness endpoints, CLI `serve` & `export-openapi` (`R-API-2`, `R-API-8`) | `MS12` |
| `M23` | L4 Web | `frontend/scripts/sync_api_types.mjs`, `frontend/src/` | OpenAPI TypeScript schema sync, typed REST + SSE client, auth/request-id handling (`R-FE-1`–`R-FE-3`) | `MS13` |
| `M24` | L4 Web | `frontend/src/` | System health, config/env posture, Pareto frontier dashboard, experiment/baseline/cost explorer, knowledge FTS5 explorer (`R-FE-4`, `R-FE-5`) | `MS13` |
| `M25` | L4 Web | `frontend/src/` | Track execution & baseline launcher, live SSE job monitor, outer meta-evolution FSM & harness A/B control console (`R-FE-6`–`R-FE-8`) | `MS13`–`MS14` |
| `M26` | L4 Ops | `deploy/{Dockerfile.api,Dockerfile.web,nginx.conf}`, `docker-compose.yml`, `docker-compose.gpu.yml`, `scripts/smoke_deploy_check.py` | Non-root CPU/GPU multi-service Docker & Nginx reverse proxy stack with loopback bind & pure-stdlib smoke probe (`R-DEPLOY-1`–`R-DEPLOY-6`) | `MS15` |
| `M27` | L4 CI | `.github/workflows/ci.yml`, `tests/unit/test_ci_workflows.py` | Multi-job CI verifying backend gates, OpenAPI parity, frontend lint/typecheck/build/Vitest/Playwright, compose config & E2E (`R-CI-1`–`R-CI-6`) | `MS16` |

---

## 3. Centralized Domain Exceptions & Common Schemas (`src/contracts/`)

### 11 Domain Exceptions (`src/contracts/exceptions.py`)
1. `RsiBaseError(Exception)` — common base class
2. `PricingNotFoundError(RsiBaseError)` — `M1`
3. `BudgetExceededError(RsiBaseError)` — `M1`
4. `CloudEgressPrivacyError(RsiBaseError)` — `M1` / `M4`
5. `ReadOnlyViolationError(RsiBaseError)` — `M16` / `M18`
6. `IntegrityViolationError(RsiBaseError)` — `M16` / `M17`
7. `TemporalLeakageError(RsiBaseError)` — `M6`
8. `MetaStateTransitionError(RsiBaseError)` — `M3`
9. `MetaCooldownActiveError(RsiBaseError)` — `M3`
10. `PatchValidationError(RsiBaseError)` — `M9`
11. `SandboxExecutionError(RsiBaseError)` — `M16` / `M17`

### Common Types & `EffectiveRunConfig` (`src/contracts/schemas/`)
- `TrackId(StrEnum)`: `TRACK_A = "track_a"`, `TRACK_B = "track_b"`.
- `VramScope = Literal["process_nvml", "device_fallback", "cpu_mock_zero"]`.
- `benchmark_id`: validated against `^[a-z0-9_]+$`.
- `TrackSpec` declarative registry mapping track directory, harness dir, judge module, baseline runner module, and schedule YAML path.
- `RunStatus`: `"IDLE"`, `"PENDING_AB_EVAL"`, `"COOLDOWN"`.
- `AbArm`: `"none"`, `"base"`, `"cand"`.
- `ReproQuadruple`: `code_commit_hash`, `harness_commit_hash`, `eval_manifest_sha256`, `config_sha256`.
- `EffectiveRunConfig`: canonical JSON SHA256 over `system` + active track's `track_schedule` + `extrapolation_bench` (explicitly excluding `pricing.yaml`).
- All numeric Pydantic models use `ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)` and enforce strictly positive durations/budgets/poll intervals (`> 0`).
- `SystemConfig.eval_manifest_anchor_sha256: str | None = None` (when non-None, validated as 64-char lowercase hex).
- `runtime_profile: Literal["ci_mock", "live_gpu"] = "ci_mock"`; global `min_trials >= 2`, `max_consecutive_rollbacks >= 1`, `cooldown_cycles >= 1`, `slope_epsilon > 0`, `0.0 < min_valid_rate_floor <= 1.0`; `live_gpu` cross-field check requires `min_trials >= 5` AND (`len(eval_seeds) >= 2` or `fixed_val_subset is True`).

### `MS1` Frozen L0 Contracts (`src/contracts/`)

- **`src/contracts/process_utils.py`** *(PS2a Contract Amendment)*:
  - `terminate_process_tree(proc: subprocess.Popen[bytes] | subprocess.Popen[str]) -> None` (pure stdlib process-tree termination shared by S1 `LocalCliProvider` and S6 `HardwareMonitor`)
- **`src/contracts/redactor.py`**:
  - `REDACTED_PLACEHOLDER: str = "[REDACTED]"`
  - `redact_url(url: str) -> str`
  - `redact_text(text: str) -> str`
  - `redact_mapping(mapping: Mapping[str, object]) -> dict[str, object]`
  - `redact_exception_message(exc: BaseException) -> str`
  - `contains_sensitive_data(text: str) -> list[str]`
- **`src/contracts/schemas/common.py`**:
  - `TrackId(StrEnum)` (`TRACK_A`, `TRACK_B`), `VramScope`, `RuntimeProfile`, `SandboxMode`, `RunStatus`, `AbArm`
  - `BENCHMARK_ID_PATTERN`, `SHA256_HEX_PATTERN`, `BenchmarkId`, `Sha256Hex`, `StrictContractModel`
  - `ReproQuadruple`, `CanonicalTokenUsage`, `ApiCostRecord`
- **`src/contracts/schemas/config.py`**:
  - `TrackSpec`, `LocalCliAgentSpec` *(PS2a)*, `SystemConfig` (extended with `max_cli_calls_per_run`, `local_cli_agents`), `ModelPricing` (extended with `billing_mode: Literal["metered_api", "subscription_local_cli"]`), `PricingConfig` (`get_model_pricing(model: str) -> ModelPricing`), `AxisSpec`, `TrackScheduleConfig`, `BenchmarkSpec`, `ExtrapolationBenchConfig`, `EffectiveRunConfig` (`compute_config_sha256() -> str`)
  - Loaders & `.env` wiring *(PS2a)*: `parse_dotenv_file`, `resolve_runtime_env`, `apply_runtime_overrides`, `load_system_config`, `load_pricing_config`, `load_track_schedule_config`, `load_extrapolation_bench_config`, `load_effective_run_config`
- **`src/contracts/schemas/evolution_diff.py`**:
  - `PaperGenealogyNode`, `EvolutionDiffTriplet`, `SanitizedKnowledgeBatch`
- **`src/contracts/schemas/hypothesis.py`**:
  - `FailureSliceSummary`, `FileEditProposal`, `EvolutionHypothesis`, `PatchApplyResult`
- **`src/contracts/schemas/eval_report.py`**:
  - `HardwareTelemetry`, `JudgeOutput`, `EvalReport`, `ExperimentRecord`
  - `frontier_rank_key(report: EvalReport, experiment_id: int) -> tuple[float, float, float, int]`
  - `is_better_frontier_candidate(cand_report: EvalReport, cand_experiment_id: int, inc_report: EvalReport, inc_experiment_id: int) -> bool`
- **`src/contracts/schemas/meta_review.py`**:
  - `MetaDecisionKind`, `HarnessRevisionProposal`, `FsmStateRecord`, `MetaRevisionDecision`
- **`src/contracts/schemas/api.py`** *(MS12)*:
  - `ApiErrorDetail`, `ApiResponse[T]`, `PaginationParams`, `PaginatedResponse[T]`
  - 6-domain REST/SSE request & response schemas (`system`, `knowledge`, `tracks`, `ledger`, `meta`, `jobs`) using `StrictContractModel` (`frozen=True`, `extra="forbid"`, `allow_inf_nan=False`, recursive nested float finiteness check)
- **`src/contracts/interfaces/`** (`@runtime_checkable Protocol` classes):
  - `s1_outer.py`: `ProviderProtocol` *(PS2a)*, `ApiRouterProtocol`, `HarnessRegistryProtocol`, `PlannerProtocol`, `MetaEvolverProtocol`
  - `s2_knowledge.py`: `GenealogyParserProtocol`, `DiffSanitizerProtocol`, `KnowledgeRetrieverProtocol`
  - `s3_orchestrator.py`: `PatchEngineProtocol`, `IslandRatchetProtocol`, `SchedulerProtocol`
  - `s4_track_a.py`: `TrackARunnerProtocol`
  - `s5_track_b.py`: `TrackBRunnerProtocol`
  - `s6_runtime.py`: `CostStoreProtocol`, `HardwareMonitorProtocol`, `SandboxRunnerProtocol`, `JudgeAdapterProtocol`, `LedgerProtocol`, `LedgerQueryProtocol` *(MS12 standalone pure read-only paginated query protocol)*

---

## 4. `MS0` Frozen Auditor Signatures & CLI Specifications

### 4.1 `scripts/audit_consistency.py` (`R-AUDIT-1` through `R-AUDIT-7`)

```python
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Sequence

AuditSeverity = Literal["error", "warning"]

@dataclass(frozen=True, slots=True)
class AuditFinding:
    rule_id: str
    severity: AuditSeverity
    file_path: str
    line: int | None
    message: str

@dataclass(frozen=True, slots=True)
class AuditResult:
    passed: bool
    stage: str
    findings: tuple[AuditFinding, ...]
    error_count: int
    warning_count: int

FILE_MILESTONE_REGISTRY: dict[str, str]  # Registered files -> "ms0".."ms16"
FRONTEND_PREFIX_MILESTONE_REGISTRY: dict[str, str]  # Frontend paths/prefixes -> "ms13".."ms14"
CLI_SUBCOMMAND_MILESTONE_REGISTRY: dict[str, str]  # CLI subcommands -> "ms7" | "ms12"
RUNTIME_AND_IGNORED_WHITELIST: frozenset[str]  # Runtime/untracked paths

def run_consistency_audit(
    repo_root: Path,
    stage: str,
    *,
    base_ref: str | None = "main",
    allowed_prefixes: Sequence[str] = (),
    deviation_log: Path | None = None,
    full: bool = False,
) -> AuditResult: ...

def main(argv: Sequence[str] | None = None) -> int: ...
```

**CLI Arguments (`scripts/audit_consistency.py`)**:
- `--repo-root <Path>`: Repository root directory (default: `Path.cwd()`).
- `--stage <str>`: Required milestone stage (`ms0`..`ms16`). `--stage >= ms11` automatically enables bilingual `README` checks; `--stage >= ms13` enables bilingual `docs/FRONTEND_INTEGRATION.md` checks.
- `--base-ref <str>`: Git base ref for range diff check (default: `"main"`).
- `--allowed-prefixes <str>`: Comma-separated allowed path prefixes for `R-AUDIT-7` (default: `""`).
- `--deviation-log <Path>`: Path to `PROGRESS.md` containing `## Scope Deviation Log` (default: `None`).
- `--full`: Enable bilingual README completeness & layout parity checks.
- `--json`: Print machine-readable JSON output in addition to/instead of text summary.

**Rules (`R-AUDIT-1`..`R-AUDIT-7`)**:
- `R-AUDIT-1` [Hard Blocker]: Scan existing `.py` under `src/`, `tracks/`, `eval_readonly/`, `scripts/`. AST-reject `pass`, `...`, `raise NotImplementedError` inside non-exempt functions (exempt: `BaseException` subclasses, `@typing.overload`, `typing.Protocol`, `@abstractmethod`, empty `__init__.py`). Scan ONLY `tokenize.COMMENT` tokens and module/class/function docstrings for case-sensitive uppercase banned markers (`TODO`, `FIXME`, `TBD`, `PLACEHOLDER` in uppercase; do not scan ordinary string literals).
- `R-AUDIT-2` [Hard Blocker]: Reject unread function parameters and dummy consumptions (`_ = arg` standalone assign or bare expression `arg`). Exempt: `self`, `cls`, `_`-prefixed parameters, standard protocol callbacks (`__exit__`, signal handlers), and parameters annotated with `# audit: ignore[unused-arg] reason=<reason>` on the parameter/signature line.
- `R-AUDIT-3` [Hard Blocker]: Reject test functions (`test_*`) in `tests/` lacking `assert` or `pytest.raises`, and reject tautological assertions (`assert True`, `assert 1 == 1`, `assert False` only when not testing failure? Specifically `assert True` and `assert 1 == 1` literal constant tautologies).
- `R-AUDIT-4` [Hard Blocker + Advisory Warning]:
  - Lexical path extraction from Markdown docs and `configs/*.yaml`: extract only paths starting with known repo top-level dirs (`src/`, `tracks/`, `eval_readonly/`, `scripts/`, `configs/`, `docs/`, `harnesses/`, `knowledge/`, `tests/`, `frontend/`, `deploy/`, `.agents/`, `.githooks/`, `.github/`), Markdown relative links `[text](path)` (excluding `http://`, `https://`, `mailto:`, `#`, and HTTP API routes starting with `/`), or exact root filenames (`AGENTS.md`, `LICENSE`, `THIRD_PARTY_NOTICES.md`, `Dockerfile.sandbox`, `.dockerignore`, `docker-compose.yml`, `docker-compose.gpu.yml`, `pyproject.toml`, `uv.lock`, `PROGRESS.md`, `README.md`, `README.en.md`, `PROJECT_READINESS_REPORT.md`, `HANDOFF.md`, `.gitignore`, `.gitattributes`, `.env.example`).
  - Strictly terminate tokens at whitespace, backticks, quotes, ASCII delimiters, and full-width Chinese punctuation (`、，。；：（）【】《》“”‘’`).
  - Strip leading `./`, trailing `:line` / `:start-end` / `#anchor`, and Docker volume mount suffixes `:/...` (e.g., `:/workspace/...:ro`).
  - Recursively expand `{a,b}` brace shorthands into concrete subpaths and validate EVERY expanded subpath against `FILE_MILESTONE_REGISTRY`, `FRONTEND_PREFIX_MILESTONE_REGISTRY`, and derived directory prefix set (stripping trailing `/` during directory prefix comparison).
  - Ignore external `owner/repo` identifiers (unless matching known repo top-level dirs), Git refs (`refs/...`, `feat/...`), and HTTP API routes starting with `/`. Allow derived directory prefixes, wildcard patterns (`*`), template paths containing `<...>`, and `RUNTIME_AND_IGNORED_WHITELIST`.
  - Registered paths with `milestone <= stage` MUST exist on disk; `milestone > stage` are permitted; unregistered/hallucinated paths fail as Hard Blocker.
  - When `--stage >= ms7`: parse `src/cli.py` via AST for subcommands/options against `CLI_SUBCOMMAND_MILESTONE_REGISTRY` (`serve` -> `ms12`, Web-only mode with zero operational CLI subcommands); split slash-combined doc shorthands by `/` into individual subcommands before verification.
  - Stage-aware `EVOLVE-BLOCK` pairing check: for mutable targets in `configs/schedule_*.yaml`, require existence & paired closure ONLY when target milestone `<= stage`; for any existing repo file containing either `# EVOLVE-BLOCK-START`/`# EVOLVE-BLOCK-END` (`.py`) or `<!-- EVOLVE-BLOCK-START -->`/`<!-- EVOLVE-BLOCK-END -->` (`.md`), always enforce paired closure.
  - Bilingual gates: `README.md` & `README.en.md` (`--full` or `--stage >= ms11`) verify top cross-links, 3 SVGs referenced & exist, `M1`–`M18` all covered, zero uppercase `TODO`/`TBD`/`FIXME`; `docs/FRONTEND_INTEGRATION.md` & `docs/FRONTEND_INTEGRATION.en.md` (`--stage >= ms13`) verify top cross-links and zero banned markers. Emit `[WARN]` Advisory Warning (exit 0) if heading count or code-block count differs.
- `R-AUDIT-5` [Hard Blocker]: Scan `pyproject.toml` (including `gpu` group), `frontend/package.json`, `frontend/package-lock.json`, and all AST `import` statements to require `MIT` or `Apache-2.0` project licensing, enforce direct dependency license allowlist `{"MIT", "Apache-2.0", "BSD-3-Clause", "BSD-2-Clause", "ISC"}`, forbid copyleft (`GPL`/`AGPL`/`LGPL`/`SSPL`/`BUSL`) and `ultralytics` across both Python and JS transitive trees, and allow build-time `MPL-2.0`, `0BSD`, `CC-BY-4.0`, and `Unlicense` in `frontend/package-lock.json` transitive nodes.
- `R-AUDIT-6` [Hard Blocker]: Block `langchain`, `langchain-*`, `langgraph`, `crewai`, `autogen`, `llama-index`. Enforce five-layer unidirectional dependencies via AST (`src/api/` is L4 composition root alongside `src/cli.py`, forbidden from `L0`–`L3` and forbidden from importing `tracks.`, `eval_readonly.`, `scripts.`, `src.cli`), plus 100% pure-stdlib verification (`sys.stdlib_module_names`) for `eval_readonly/judges/`, `scripts/audit_consistency.py`, `scripts/audit_privacy.py`, `scripts/run_e2e_stack.py`, and `scripts/smoke_deploy_check.py`.
- `R-AUDIT-7` [Hard Blocker]: Merge `git diff --name-only <base_ref>...HEAD`, staged diff, unstaged tracked diff, AND `git ls-files --others --exclude-standard` (untracked non-ignored files). Any changed/untracked path outside `--allowed-prefixes` fails unless logged in `PROGRESS.md` `## Scope Deviation Log` with `milestone == stage` and non-empty `defect_id`.

### 4.2 `scripts/audit_privacy.py` (`R-PRIV-1` through `R-PRIV-5`)

```python
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Sequence

PrivacyMode = Literal["staged", "pre_push_stdin", "commit_range", "all"]

@dataclass(frozen=True, slots=True)
class PrivacyFinding:
    rule_id: str
    source: str
    line: int | None
    message: str

@dataclass(frozen=True, slots=True)
class PrivacyAuditResult:
    passed: bool
    mode: PrivacyMode
    findings: tuple[PrivacyFinding, ...]
    scanned_count: int

def is_allowed_email(email: str) -> bool: ...

def run_privacy_audit(
    repo_root: Path,
    mode: PrivacyMode,
    *,
    commit_range: str | None = None,
    stdin_lines: Sequence[str] | None = None,
) -> PrivacyAuditResult: ...

def main(argv: Sequence[str] | None = None) -> int: ...
```

**CLI Arguments (`scripts/audit_privacy.py`)**:
- `--repo-root <Path>`: Repository root directory (default: `Path.cwd()`). All `git` subprocess calls MUST pass `cwd=repo_root`.
- Mode flags: `--staged` | `--pre-push-stdin` | `--commit-range <range>` | `--all` (default `--all`).
- `--json`: Optional JSON output.

**Rules (`R-PRIV-1`..`R-PRIV-5`)**:
- **Modes**:
  1. `staged`: Scan staged diff (`+` added lines excluding `+++ b/`), staged file sizes/extensions, and symlink mode `120000` (`git diff --cached`).
  2. `pre_push_stdin` / `commit_range`: Handle 3 boundary cases for pre-push stdin `<local_ref> <local_sha> <remote_ref> <remote_sha>`:
     - `local_sha == "0" * 40` (delete remote ref): pass immediately.
     - If `git cat-file -t <local_sha> == "tag"`: parse `git cat-file -p <local_sha>`, validate `tagger` email via `is_allowed_email`, and dereference underlying commit SHA.
     - If `remote_sha == "0" * 40`: enumerate `git rev-list <commit_sha> --not --remotes`; else `git rev-list <remote_sha>..<commit_sha>`.
     - For each commit: inspect `git show --format=fuller -m --first-parent -p <sha>` (author/committer email, commit message body including `Co-Authored-By` trailers, all `+` lines excluding `+++ b/`) and `git ls-tree -r -l <sha>` (file size, banned extensions, mode `120000`).
  3. `all`: Strictly scan `git ls-files` + `git ls-files --others --exclude-standard` + repo-level `git config user.email` (`cwd=repo_root`), plus symlink check (`120000` or `is_symlink()`). Never traverse `.git/`, `.venv/`, `workspace/`, `HANDOFF.md`, `.agents/handoff/`, or `.env`.
- `R-PRIV-1` Secrets & Credentials: Global line scan for cloud/platform API key prefixes and PEM private key headers; high-entropy token detection scoped to credential assignment/auth context (`key`, `token`, `secret`, `password`, `auth`, `credential`, `bearer`), exempting pure 40-hex SHA1, 64-hex SHA256, and `integrity_manifest.sha256`. Block `.env` and `.env.*` except `.env.example`.
- `R-PRIV-2` Host Absolute Paths, Private IPs/Proxies & PII:
  - Windows drive pattern with negative lookbehind excluding URL schemes: `(?<![A-Za-z0-9_+.-])[A-Za-z]:(?:\\|/(?!/))` and UNC paths; macOS `/Users/<name>/`, `/Volumes/<name>/`; Linux/WSL `/home/<name>/`, `/root/<...>`, `/mnt/<drive>/` (exclude `<...>` placeholders; explicitly allow standard shebangs and container mount points `/workspace`, `/train_data`, `/slices`, `/inputs`, `/outputs`, `/artifact`).
  - Block RFC 1918 private IPv4 addresses; block loopback proxy URLs having explicit scheme + port (do not false-positive on bare loopback IPs in prose); block mainland China mobile numbers and 18-digit ID numbers (with non-alphanumeric boundaries, valid birth date, and ISO 7064 Mod 11-2 checksum); context-gated WeChat ID check (only `wxid_` followed by >= 4 `[A-Za-z0-9_-]` chars, OR same-line WeChat keyword + assignment/colon separator + 6–20 char letter-initial account value); block non-whitelisted emails (content & Git metadata share whitelist `*@users.noreply.github.com`, `*@*.invalid`, `*@example.com`).
  - `uv.lock` dedicated check: exempt wheel SHA256 hashes from high-entropy trigger; enforce every `url`/`registry` points only to `pypi.org` or `files.pythonhosted.org`; still enforce key prefixes, embedded URL credentials, and host absolute paths.
  - `frontend/package-lock.json` structured `json.loads()` check: skip only each package's `integrity` SRI field, enforce every non-empty `resolved` URL starts with `https://registry.npmjs.org/`, require file size strictly `< 2MB` (`R-PRIV-4`), and scan all remaining keys/values for secrets, credentials, and host paths.
- `R-PRIV-3` Git Metadata Whitelist: Repo-level `git config user.email` (`cwd=repo_root`) and all commit/tag/trailer emails must satisfy `is_allowed_email`.
- `R-PRIV-4` High-Risk Extensions, Symlinks & File Size Caps: Block symlinks (`120000`), block banned extensions (`.sqlite`, `.sqlite3`, `.db`, `.pt`, `.pth`, `.ckpt`, `.onnx`, `.engine`, `.gguf`, `.safetensors`, `.bin`, `.pem`, `.key`, `.pdf`, `.png`, `.jpg`, `.jpeg`, `.mp4`; explicitly allow `docs/assets/*.svg` and `eval_readonly/datasets/*.jsonl`), block any tracked/staged file `> 2MB`, and block `eval_readonly/datasets/*.jsonl` `> 512KB`.
- `R-PRIV-5` Regex Exemption & Hygiene: `# privacy-audit: regex-def` is permitted ONLY on regex definition lines (`re.compile(` or raw regex pattern declaration, never secret literals) inside `scripts/audit_privacy.py` and `src/contracts/redactor.py`. Zero exemption everywhere else.

---

## 5. Runtime, Orchestration, Outer Brain & Knowledge Specifications (`R-*`)

### `R-M1-COST` (`src/outer/api_router.py`)
- Never put API keys in URL query strings (use HTTP headers).
- Normalize provider usage into `CanonicalTokenUsage(uncached_input_tokens, cache_read_tokens, cache_write_tokens, output_tokens)` (`>= 0`; OpenAI `uncached_input_tokens = max(0, prompt_tokens - cached_tokens)`, Anthropic `input_tokens` already excludes cache).
- `configs/pricing.yaml` defines `input_usd_per_1m_tokens`, `cache_read_usd_per_1m_tokens`, `cache_write_usd_per_1m_tokens`, `output_usd_per_1m_tokens` for all models (including non-zero `mock-reasoning`/`mock-coding`). Unregistered model raises `PricingNotFoundError`.
- `configs/system.yaml` freezes `api_timeout_sec` (default `60.0`), `max_http_retries` (default `3`), `max_schema_retries` (default `2`). All `httpx.HTTPError` redacted via `src/contracts/redactor.py` before logging/re-raising.
- Before EVERY HTTP attempt (including every 429/5xx or schema retry), compute conservative upper bound: `est_input_tokens = max(1, (len(payload_utf8_bytes) + 1) // 2)` + explicit `max_output_tokens` (default `4096`, overridable per call, `$0.10` smoke script locks `64`) at uncached rates, checking BOTH UTC daily budget (`CostStore.get_daily_cost(utc_date) + upper_est <= daily_budget_usd`) and optional run budget (`run_spent_usd + upper_est <= run_budget_usd`); overflow raises `BudgetExceededError`.
- Any billable HTTP 200 (even empty or malformed JSON) is atomically recorded FIRST in SQLite `BEGIN IMMEDIATE` `api_cost_ledger` and added to `run_spent_usd` (missing/invalid usage falls back to `(len(req_bytes)+1)//2` and `(len(resp_bytes)+1)//2` with `usage_estimated=True`, never `$0`) BEFORE deciding on schema retry.

### `R-M2-HARNESS` & `R-M10-RATCHET` (Per-Track Dual Sub-Git Mirrors under `workspace/<track_id>/`)
1. `harness_repo` (`M2`): Mirrors `harnesses/shared/**` + `harnesses/<track_dir>/**`. Primary ref `refs/heads/active` points to `active_harness_commit`. Candidate revision `rev_id` is committed on `refs/heads/cand-r<rev_id>` without moving `refs/heads/active`. `load_harness(track_id, ref)` loads via `git show <ref>:<path>`. After A/B exit, `sync_active_and_cleanup(track_id, active_commit, rev_id)` aligns `refs/heads/active` and deletes `refs/heads/cand-r<rev_id>`.
2. `track_repo` (`M10`): Mirrors `tracks/__init__.py` + `tracks/<track_dir>/**`, permanently checked out on `bootstrap`. Per-benchmark frontiers live on detached refs `refs/heads/frontier-<benchmark_id>` (initialized to `bootstrap`, atomically advanced via `git update-ref`).
3. Sibling `islands/` directory: regular islands `island-<benchmark_id>-<id>`; temporary A/B islands `ab-base-r<rev_id>` / `ab-cand-r<rev_id>` (cleaned via `worktree remove --force && branch -D && worktree prune`).

### `R-M3-OLS` (`src/outer/meta_evolver.py`)
- Valid transitions: `propose_revision()` allowed only in `IDLE` (`PENDING_AB_EVAL` -> `MetaStateTransitionError`; `COOLDOWN` -> decrement `cooldown_remaining -= 1`, reset `consecutive_rollbacks = 0` and return to `IDLE` if 0, persist, then raise `MetaCooldownActiveError`). `evaluate_pending_revision()` allowed only in `PENDING_AB_EVAL` (`IDLE`/`COOLDOWN` or switching `benchmark_id` -> `MetaStateTransitionError`).
- `propose_revision(track_id, benchmark_id, ...)` locks `ab_benchmark_id`, `anchor_code_commit` (`refs/heads/frontier-<benchmark_id>`), and `anchor_frontier` (`s_0` fallback chain: max valid `primary_score` in `experiments` for `(track_id, benchmark_id)` -> latest valid `primary_score` in `baselines` -> `0.0`).
- Every A/B arm trial (valid or invalid) writes to `experiments(meta_revision_id, ab_arm, valid=False/True)`.
- `evaluate_pending_revision()` reads arms ordered by `experiment_id ASC`, checks both >= `min_trials` (else `INSUFFICIENT_TRIALS`), takes common prefix `n = min(len(W_base), len(W_cand))`, updates running frontier `s_j = max(s_{j-1}, score_j)` on `valid == True` from `s_0`, and computes zero-intercept OLS slope through `(0, s_0)`:
  `k = 6 * sum(j * (s_j - s_0) for j in 1..n) / (n * (n + 1) * (2 * n + 1))`
- Let `delta_k = k_cand - k_base`, and `r_valid = n_valid_in_prefix / n` over `W_cand[0:n]`:
  - `delta_k > slope_epsilon` and `r_valid >= min_valid_rate_floor` -> `ACCEPT_MERGE` (update `active_harness_commit = cand_harness_commit`, reset `consecutive_rollbacks = 0`, -> `IDLE`)
  - `abs(delta_k) <= slope_epsilon` and `r_valid >= min_valid_rate_floor` -> `REJECT_FLAT` (rollback `base_harness_commit`, do NOT increment `consecutive_rollbacks`, -> `IDLE`)
  - `delta_k < -slope_epsilon` or `r_valid < min_valid_rate_floor` -> `ROLLBACK_REGRESSION` (rollback `base_harness_commit`, `consecutive_rollbacks += 1`; if threshold reached enter `COOLDOWN` with `cooldown_remaining = cooldown_cycles`, else `IDLE`)
- Crash-safe 3-step exit write order via L0 Protocols: (1) `IslandRatchetProtocol.advance_frontier(track_id, ab_benchmark_id, best_sha)` if strictly better valid candidate exists per `is_better_frontier_candidate`; (2) `LedgerProtocol.commit_meta_decision(...)` single transaction updating `meta_revisions` + `fsm_state`; (3) `HarnessRegistryProtocol.sync_active_and_cleanup(...)` + `IslandRatchetProtocol.cleanup_ab_worktrees(...)`.

### `R-M4-EGRESS` (`src/outer/planner.py`)
- Outbound payloads contain only aggregated metrics, `FailureSliceSummary` error-bucket summaries, sanitized paper evolution diffs, and `tracks/` source snippets. Block raw sample text, image binaries, host paths, validation ground-truth, and PII (`CloudEgressPrivacyError`).

### `R-M6-TIME` & `R-M7-FTS` (`src/knowledge_engine/`)
- `M6.sanitize_node(node, cutoff_date)`: fail-closed `TemporalLeakageError` if ISO 8601 date missing, malformed, or `> cutoff_date`. `M6.ingest_batch(..., drop_post_cutoff=False)` aborts by default; `scripts/ingest_lineage.py --drop-post-cutoff` catches post-cutoff `TemporalLeakageError` to quarantine without SQLite/FTS5 insertion while recording `quarantined_post_cutoff_count` (missing/malformed dates still fail hard).
- `M7` FTS5 retrieval tokenizes query text into alphanumeric/underscore tokens, wraps each token in double quotes, and joins with `OR` (empty token set returns `[]`).

### `R-M8-HEAL` (`src/orchestrator/scheduler.py`)
- `reconcile_on_startup(track_id, benchmark_id)` treats `M18` SQLite as SSOT: resets each active island via `git reset --hard <target_sha>` + `git clean -fd` to latest `experiments.code_commit_hash` for `(track_id, benchmark_id, island_id)` (0-record fallback: A/B islands `ab-base-r<rev_id>`/`ab-cand-r<rev_id>` -> `anchor_code_commit`; regular islands `island-<benchmark_id>-<id>` -> `refs/heads/frontier-<benchmark_id>`); aligns `harness_repo` `refs/heads/active` to `active_harness_commit` and deletes orphan `refs/heads/cand-r*`; runs `git worktree prune` and removes orphan A/B worktrees/branches.

### `R-M9-AST` (`src/orchestrator/patch_engine.py`)
- Structural invariant `Scaffold-Owns-IO / Evolve-Block-Is-Pure-Compute`: all file I/O, weight persistence, `onnx` import, and `torch.onnx.export` reside solely in frozen `runner.py`.
- `.py` verification (`PatchValidationError` + atomic rollback on any failure):
  1. Target in current axis whitelist (`configs/schedule_*.yaml`), `Path.resolve()` inside `island_root`, non-symlink.
  2. `tokenize.generate_tokens` confirms `# EVOLVE-BLOCK-START` and `# EVOLVE-BLOCK-END` each occupy a unique **0-indent pure comment line**; prefix before/including `start_line` and suffix including/after `end_line` are byte-for-byte unchanged.
  3. `ast.parse(new_source)` asserts zero executable nodes on `start_line` or `end_line`, NO top-level statement in `ast.Module.body` spanning `start_line` or `end_line` (`stmt.lineno < line < stmt.end_lineno`), all evolved top-level statements live directly in `ast.Module.body` with `end_lineno < end_line`, and all nodes inside `start_line < node.lineno < end_line` pass the whitelist:
     - Allowed imports (no `*`, `level == 0`): pure-compute stdlib (`math`, `random`, `statistics`, `functools`, `itertools`, `collections`, `dataclasses`, `typing`, `enum`, `json`, `copy`, `re`, `bisect`, `heapq`) and ML submodules (`torch`, `torch.nn`, `torch.nn.functional`, `torch.nn.init`, `torch.optim`, `torch.optim.lr_scheduler`, `torch.amp`, `torch.linalg`, `numpy`, `numpy.linalg`, `numpy.random`). Every `alias.name` and non-empty `alias.asname` must not start with `_` or hit `BANNED_ATTR_NAMES | BANNED_IO_METHODS`.
     - Forbidden attribute/name/inspection/reflection/I/O nodes: block `_`-prefixed attributes (except zero-arg `super().__init__(...)`); allow `ast.arg.arg` `_`-prefix for unused-arg compatibility; block `ast.Attribute.attr`, `ast.Name.id` (except single `_`), and `ast.MatchClass.kwd_attrs` matching `_`-prefix or `BANNED_ATTR_NAMES`:
       `{"os", "sys", "subprocess", "shutil", "pathlib", "io", "builtins", "importlib", "ctypes", "socket", "urllib", "http", "pickle", "hub", "utils", "model_zoo", "ops", "fx", "compiler", "cpp_extension", "serialization", "distributed", "ctypeslib", "f2py", "testing", "package", "jit", "codecs", "inspect", "gc", "linecache", "runpy", "pdb", "signal", "threading", "multiprocessing", "asyncio", "tempfile", "glob", "fnmatch", "posix", "nt", "modules", "onnx", "export", "profiler", "storage", "DataSource", "lib", "npyio", "UntypedStorage", "library", "dynamo", "inductor", "gi_frame", "gi_code", "gi_yieldfrom", "cr_frame", "cr_code", "ag_frame", "ag_code", "f_globals", "f_locals", "f_builtins", "f_back", "f_code", "tb_frame", "tb_next", "co_consts", "co_names", "format", "format_map", "mro", "subclasses"}`
     - Block ALL `ast.Attribute` nodes where `node.attr in BANNED_IO_METHODS`:
       `{"load", "save", "dump", "savez", "savez_compressed", "load_inline", "load_state_dict_from_url", "load_url", "compile", "fromfile", "from_file", "fromregex", "recfromtxt", "recfromcsv", "tofile", "loadtxt", "savetxt", "genfromtxt", "memmap", "system", "popen", "export_chrome_trace"}`
     - Block `ast.Global`, `ast.Nonlocal`, `ast.Delete`, `ast.AsyncFunctionDef`, `ast.Await`. Allow magic methods only in `{"__init__", "__call__", "__len__", "__getitem__", "__repr__"}`.
     - Block ALL `ast.Name` nodes in `{"__import__", "eval", "exec", "compile", "open", "breakpoint", "input", "globals", "locals", "vars", "dir", "setattr", "delattr"}`.
     - Allow `type`/`getattr`/`hasattr` `ast.Name` ONLY as direct `ast.Call.func` with zero keyword args and zero `ast.Starred` args (`type`: 1 arg; `getattr`: 2–3 args / `hasattr`: 2 args with 2nd arg a string literal not starting with `_` and not in `BANNED_ATTR_NAMES | BANNED_IO_METHODS`). Block `__`-prefixed constant subscript keys.
  4. Full-file `compile()` dry-run and atomic rollback on error.
- `.md` files (`local_prompt.md`): whitelist + path isolation + `<!-- EVOLVE-BLOCK-START -->` / `<!-- EVOLVE-BLOCK-END -->` byte-for-byte exterior immutability + UTF-8/length/zero-secret/zero-host-path validation + atomic rollback.

### `R-M16-SANDBOX`, `R-M16-CLI`, `R-M17-PARETO`, `R-M18-LEDGER`
- `R-M16-SANDBOX`: `subprocess_pgroup` strips `os.environ`, passes minimal whitelist (`PATH`, `VIRTUAL_ENV`, `LD_LIBRARY_PATH`, `CUDA_VISIBLE_DEVICES`, `OMP_NUM_THREADS`, plus Windows `SYSTEMROOT`, `COMSPEC`, `PATHEXT`), forces `PYTHONDONTWRITEBYTECODE="1"`, `PYTHONUTF8="1"`, `PYTHONIOENCODING="utf-8"`, `PYTHONPATH=<expected_root>`, isolated `HOME`/`TMPDIR`/`TEMP`/`TMP` -> `<run_dir>/tmp`. Cross-platform `terminate_process_tree(proc)`. Invokes `python -B -m tracks.<track_dir>.runner` or `python -B -m eval_readonly.baselines.<baseline_runner>`; `runner.py` asserts resolved module `__file__` is under `expected_root.resolve()`.
- Docker `sandbox_mode="docker"` (`--read-only`, `--network=none`), directory-typed `artifact`:
  - Phase 1 (`--phase train`): mounts island worktree ro at `/workspace` (baselines split-mount `eval_readonly/__init__.py` ro at `/workspace/eval_readonly/__init__.py` and `eval_readonly/baselines` ro at `/workspace/eval_readonly/baselines`), optional `/train_data` (ro), optional `/slices` (ro), `<run_dir>/phase1_out` rw at `/outputs`; passes `--expected-root /workspace --artifact-out /outputs/artifact`.
  - Phase 2 (`--phase infer`): mounts `/workspace` ro, `<run_dir>/phase1_out/artifact` ro at `/artifact`, input dir ro at `/inputs`, `<run_dir>/phase2_out` rw at `/outputs`; passes `--expected-root /workspace --artifact-in /artifact --inputs /inputs/<filename> --output /outputs/predictions.jsonl`.
  - Host writes `<run_dir>/m16_telemetry.json`; neither phase mounts `src/`, `configs/`, `harnesses/`, `eval_readonly/judges/`, or `*_truth.jsonl`.
- `R-M16-CLI`: `--train-data` resolved path must NOT lie under `eval_readonly/` (`ReadOnlyViolationError`). `live_gpu` non-`--mock` without NVML raises `SandboxExecutionError`. External `time.perf_counter()` (`max(elapsed_sec, 1e-3)`) measures wall clock & `effective_fps`. Manifest verification SSOT in `src/runtime/sandbox_runner.py` walks `eval_readonly/` sorted by `PurePosixPath` (excluding top-level `integrity_manifest.sha256` and any `__pycache__`) with explicit `encoding="utf-8", newline="\n"`; mismatch or `None` anchor raises `IntegrityViolationError`.
- `R-M17-PARETO`: Verify `predictions.jsonl` is regular non-symlink `<= 20MB`. Invoke `python -B -m eval_readonly.judges.track_{a,b}_judge --constraints-json ...` (`judge_timeout_sec` default `30s`), check 100% `sample_id` alignment and `applied_constraints_sha256`. Hard constraints (`peak_vram_mb <= max_vram_mb`, `effective_fps >= min_fps`, `exit_code == 0`, `not timed_out`, `not oom`, `sample_id` match) veto `valid = False`. Total order key: `frontier_rank_key(report, experiment_id) = (primary_score, effective_fps, -peak_vram_mb, -experiment_id)`.
- `R-M18-LEDGER`: 5 SQLite WAL tables (`experiments`, `baselines`, `meta_revisions`, `fsm_state`, `api_cost_ledger`). `fsm_state` columns: `track_id`, `status`, `active_harness_commit`, `pending_revision_id`, `ab_benchmark_id`, `base_harness_commit`, `cand_harness_commit`, `anchor_code_commit`, `anchor_frontier`, `consecutive_rollbacks`, `cooldown_remaining`, `benchmark_axis_cursors_json`. `prune_non_frontier_artifacts` preserves all per-benchmark Pareto non-dominated sets, active island heads, `anchor_code_commit`, and in-flight A/B windows, and checks `resolved.is_relative_to(workspace_root.resolve()) and resolved != workspace_root.resolve()` (else `ReadOnlyViolationError`).

---

### Contract Amendment (`PS2a`: Local CLI Provider, `.env` Wiring & Live PoC Fix)
*Jointly authorized by `A0` + `A4` under `AGENTS.md` Section 3.*
- **`LocalCliAgentSpec` & `SystemConfig` (`src/contracts/schemas/config.py`)**:
  - `LocalCliAgentSpec(name, executable, args=(), prompt_mode="stdin", output_format="json", json_content_field=None, disable_tools_args=(), timeout_sec=60.0)`.
  - `SystemConfig` adds `max_cli_calls_per_run: int | None = 60` (`ge=1`) and `local_cli_agents: dict[str, LocalCliAgentSpec]`.
  - `ModelPricing` adds `billing_mode: Literal["metered_api", "subscription_local_cli"] = "metered_api"`. Only `provider="local_cli"` with `billing_mode="subscription_local_cli"` may specify `0.0` token rates; `metered_api` / cloud / mock models strictly enforce `input_usd_per_1m_tokens > 0.0` and `output_usd_per_1m_tokens > 0.0`. Unknown models continue to fail closed with `PricingNotFoundError`.
- **`.env` & Environment Precedence (`src/contracts/schemas/config.py`)**:
  - Precedence strictly ordered: `explicit CLI flags > process os.environ > untracked local .env > YAML defaults`.
  - Wires `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `RSI_API_BASE_URL` (validated via `urlsplit`), `RSI_SANDBOX_MODE`, `RSI_RUNTIME_PROFILE`, `RSI_PROVIDER`, `RSI_LOCAL_CLI_AGENT`, and `RSI_LOCAL_CLI_BIN`.
- **`LocalCliProvider` (`src/outer/local_cli_provider.py`, implementing `ProviderProtocol`)**:
  - Executes authenticated local agent CLIs inside an isolated empty `TemporaryDirectory` `cwd` (never `repo_root`, `workspace/`, or `eval_readonly/`).
  - Applies `disable_tools_args`, delivers long prompts via `stdin` when `prompt_mode == "stdin"` (never on `argv`), retains external CLI auth environment (`HOME`, `PATH`, `XDG_*`, etc.) while stripping `OPENAI_API_KEY`/`ANTHROPIC_API_KEY`, enforces `M4` outbound privacy filtering (`CloudEgressPrivacyError`), kills timed-out subprocess trees via L0 `terminate_process_tree` (`src/contracts/process_utils.py`, zero S1/S6 cross-import), redacts `stdout`/`stderr`/exceptions via `src/contracts/redactor.py`, enforces `max_cli_calls_per_run` pre-flight (`BudgetExceededError`), and records every attempt atomically in `api_cost_ledger`.
- **Live PoC & Smoke CLI Fixes (`scripts/smoke_live_check.py`, `scripts/poc_vertical_slice.py`, `src/cli.py`)**:
  - `smoke_live_check.py` supports `--provider` (`mock|local_cli|openai|anthropic`) and `--cli-agent` with `max_cli_calls_per_run=2`.
  - `poc_vertical_slice.py` supports `--live`, `--max-cost-usd`, `--max-cli-calls` (default `12` in live mode), `--provider`, `--cli-agent`, and `--sandbox-mode`; when `--live` (`mock=False`), real model proposals flow unmodified to `M9` AST validation and `M16`/`M17` evaluation (removing `_mutate_first_unit_float_body` override).
  - `pyproject.toml` registers `live_cli` pytest marker alongside `hardware` and `live_api`.

### Contract Amendment (`PS2b`: Live GPU/ONNX Compatibility & Live `agy` CLI Arg Mode)
*Jointly authorized by `A0` + `A4` under `AGENTS.md` Section 3.*
- **`configs/system.yaml` (`agy` preset)**:
  - Live probing of host `agy 1.5.25` confirmed `--print` requires the prompt as a flag argument rather than `stdin` (`--input-format text` fails with exit code 2). Updates `local_cli_agents.agy` to `prompt_mode: arg` with `args: ["--output-format", "json", "--sandbox", "--print"]` and `disable_tools_args: ["--disable-slash-commands"]`.
- **`src/outer/local_cli_provider.py` (`_extract_cli_usage`)**:
  - Supports `agy`'s `usage.cache_read_tokens` field in addition to `cache_read_input_tokens`.
- **`tracks/track_b_vision/runner.py` (`_try_optional_onnx_export`)**:
  - Passes `dynamo=False` when `torch.onnx.export` exposes a `dynamo` parameter (PyTorch >= 2.9 defaults `dynamo=True` requiring external `onnxscript`, whereas frozen `[gpu]` extra pins `torch>=2.2`, `onnx>=1.16`, `pynvml>=11.5`).

### Contract Amendment (`PS3`: Full-Stack Audit-Driven Optimization, One-Click Launcher & Web UI I/O Verification)
*Jointly authorized by `A0` + `A4` under `AGENTS.md` Section 3.*
- **One-Click Launcher (`start.sh`)**:
  - Registers `start.sh` in `FILE_MILESTONE_REGISTRY` (`ms16`) for local dev (`uv run rsi serve` + Vite) and Docker Compose (`--docker` / `--docker-gpu`) startup without altering any L0–L3 architectural boundaries.
- **Audit-Driven Refinements**:
  - Deterministic SQLite connection closing in `src/runtime/ledger.py` and `src/api/job_store.py`, shutdown guard in `src/api/job_manager.py`, track/benchmark ownership validation in `src/api/routers/meta.py`, DB-floor revision allocation in `src/outer/meta_evolver.py`, `RSI_API_TOKEN` stripping in `src/outer/local_cli_provider.py`, SSE stream-ticket error handling and console UX refinements, plus full-control Web UI I/O verification.

---

### Control Plane, Frontend, E2E, Deployment & CI Specifications (`R-API-*`, `R-FE-*`, `R-E2E-*`, `R-DEPLOY-*`, `R-CI-*`)

- **API Control Plane (`R-API-1`–`R-API-8`, full spec in `docs/API_SPEC.md`)**:
  - `R-API-1`: Uniform immutable `ApiResponse[T]` envelope (`request_id`, `ok`, `data`, `error`, `timestamp_utc`; `allow_inf_nan=False`), `ApiErrorDetail`, deterministic HTTP status mapping (`400`/`401`/`403`/`404`/`409`/`413`/`422`/`429`/`500`), zero unredacted tracebacks/secrets.
  - `R-API-2`: Constant-time `RSI_API_TOKEN` bearer auth on mutating/execution endpoints (and all `/api/v1/*` except `/api/v1/health` when configured), fail-closed live execution gate requiring `confirm_live=True` and `run_budget_usd > 0`, strict CORS origin allowlist, `RSI_API_ENABLE_DOCS=false` default.
  - `R-API-3`: Request body cap (`RSI_API_MAX_BODY_BYTES`, default `1048576` -> `413`), security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Cache-Control: no-store`), `X-Request-ID` propagation.
  - `R-API-4`: SQLite WAL `jobs` & `job_events` store, startup reconciliation marking stale `queued`/`running` jobs `failed`, single-writer per `(track_id, benchmark_id)` lock (`409`), cooperative cancellation, `mock_delay_ms` (`0..2000`).
  - `R-API-5`: Resumable SSE (`GET /api/v1/jobs/{job_id}/events`) supporting `Last-Event-ID` replay, terminal close events, and periodic heartbeat.
  - `R-API-6`: Standalone `LedgerQueryProtocol` & pure read-only paginated queries (`limit` `1..200`, `offset >= 0`) preserving M18 5-table DDL and `LedgerProtocol` unchanged.
  - `R-API-7`: L4 composition boundary (`src/api/`), read-only manifest verification via `sandbox_runner.verify_eval_manifest`, path traversal guards, redaction via `src/contracts/redactor.py`.
  - `R-API-8`: Deterministic OpenAPI 3.1 SSOT export (`src/api/openapi_export.py`, `scripts/export_openapi.py` -> `docs/openapi.json`).
- **Frontend Console (`R-FE-1`–`R-FE-8`)**:
  - `R-FE-1`: React 19 + TypeScript strict mode (`noUnusedLocals`, `noUnusedParameters`) + Vite; zero runtime copyleft dependencies.
  - `R-FE-2`: OpenAPI-driven TypeScript contract sync (`frontend/scripts/sync_api_types.mjs` consuming `docs/openapi.json`).
  - `R-FE-3`: Uniform `ApiResponse<T>` unwrap, `X-Request-ID` surface, optional bearer token memory/session store (never baked into build bundle).
  - `R-FE-4`: Telemetry, budget/cost ledger, and Pareto frontier charts with explicit valid/veto/frontier badges.
  - `R-FE-5`: Knowledge genealogy FTS5 search & post-cutoff quarantine status view.
  - `R-FE-6`: Track runner & baseline launcher with explicit live confirmation modal (`confirm_live` + `run_budget_usd`) when `mock=false`.
  - `R-FE-7`: Resumable `EventSource` / fetch-stream SSE job monitor with `Last-Event-ID` reconnect & cooperative cancel.
  - `R-FE-8`: Outer meta-evolution FSM viewer (`IDLE` / `PENDING_AB_EVAL` / `COOLDOWN`), harness revision proposal & OLS A/B adjudication controls.
- **Full-Stack E2E (`R-E2E-1`–`R-E2E-4`)**:
  - `R-E2E-1`: Pure-stdlib `scripts/run_e2e_stack.py` orchestrating ephemeral API + Vite/static frontend in isolated temp workspace with dynamic port allocation (zero hardcoded loopback URLs).
  - `R-E2E-2`: Real mock-mode end-to-end flow (`verify` -> `ingest` -> `baseline` -> `run` -> `ledger` -> `meta` -> `SSE`).
  - `R-E2E-3`: Security regression verification (`tests/security/test_api_security.py`) covering auth, CORS, body limit, traversal, live confirmation, and error redaction.
  - `R-E2E-4`: Playwright browser E2E (`frontend/e2e/`) covering critical user journeys with zero console errors or uncaught page errors.
- **Deployment (`R-DEPLOY-1`–`R-DEPLOY-6`)**:
  - `R-DEPLOY-1`: Multi-stage non-root `deploy/Dockerfile.api` & `deploy/Dockerfile.web` (Nginx unprivileged/non-root), explicit `.dockerignore`.
  - `R-DEPLOY-2`: `deploy/nginx.conf` reverse-proxying `/api/` and SSE (`proxy_buffering off`) with security headers and SPA fallback.
  - `R-DEPLOY-3`: `docker-compose.yml` binding web strictly to `${RSI_WEB_BIND_IP:-127.0.0.1}:${RSI_WEB_PORT:-8080}` (zero `0.0.0.0` exposure by default).
  - `R-DEPLOY-4`: `docker-compose.gpu.yml` overlay enabling NVIDIA GPU runtime & `live_gpu` profile cleanly.
  - `R-DEPLOY-5`: Healthchecks on both `api` and `web` services; persistent named volume for `workspace/`.
  - `R-DEPLOY-6`: Pure-stdlib `scripts/smoke_deploy_check.py` & `tests/unit/test_deploy_configs.py` validating compose/Docker/Nginx configs without requiring daemon push.
- **Extended CI (`R-CI-1`–`R-CI-6`)**:
  - `R-CI-1`: Existing offline Python gates (`ruff`, `mypy --strict`, `audit_consistency.py`, `audit_privacy.py`, `verify_readonly_hash.py`, `pytest`) remain green.
  - `R-CI-2`: OpenAPI drift gate ensuring `docs/openapi.json` matches `scripts/export_openapi.py` output byte-for-byte.
  - `R-CI-3`: Frontend CI job running `npm ci`, TypeScript `tsc --noEmit`, Vite production build, and Vitest unit/security/integration suites.
  - `R-CI-4`: Playwright headless E2E CI job against live mock stack (`scripts/run_e2e_stack.py`).
  - `R-CI-5`: Compose/Docker static validation (`docker compose config`) and `scripts/smoke_deploy_check.py`.
  - `R-CI-6`: Automated workflow validation in `tests/unit/test_ci_workflows.py` verifying zero unpinned/forbidden steps and complete gate coverage.

---

## 6. Milestone File Registry (`FILE_MILESTONE_REGISTRY` & `FRONTEND_PREFIX_MILESTONE_REGISTRY`)

> Preserves the 153-file `ms0`–`ms11` baseline plus 46 registered `ms12`–`ms16` files (199 total in `FILE_MILESTONE_REGISTRY`), alongside frontend prefix registrations (`ms13`–`ms14`).

| Path | Milestone |
| :--- | :--- |
| `.env.example`, `.gitattributes`, `.gitignore`, `AGENTS.md`, `PROGRESS.md`, `pyproject.toml`, `uv.lock`, `.githooks/pre-commit`, `.githooks/pre-push`, `.agents/roles/a0_orchestrator.md`, `.agents/roles/a1_oss_scout.md`, `.agents/roles/a2_code_builder.md`, `.agents/roles/a3_independent_qa.md`, `.agents/roles/a4_spec_reviewer.md`, `.agents/roles/a5_redteam_privacy.md`, `.agents/roles/a6_tech_writer.md`, `docs/SPEC_MODULES.md`, `docs/MILESTONE_PLAYBOOK.md`, `src/__init__.py`, `tracks/__init__.py`, `eval_readonly/__init__.py`, `scripts/__init__.py`, `scripts/audit_consistency.py`, `scripts/audit_privacy.py`, `tests/__init__.py`, `tests/unit/__init__.py`, `tests/unit/test_audit_and_privacy.py`, `tests/security/__init__.py`, `tests/integration/__init__.py` | `ms0` (29) |
| `configs/system.yaml`, `configs/pricing.yaml`, `configs/schedule_track_a.yaml`, `configs/schedule_track_b.yaml`, `configs/extrapolation_bench.yaml`, `configs/external_repos.yaml`, `src/contracts/__init__.py`, `src/contracts/exceptions.py`, `src/contracts/redactor.py`, `src/contracts/schemas/__init__.py`, `src/contracts/schemas/common.py`, `src/contracts/schemas/config.py`, `src/contracts/schemas/evolution_diff.py`, `src/contracts/schemas/external_repo.py`, `src/contracts/schemas/hypothesis.py`, `src/contracts/schemas/eval_report.py`, `src/contracts/schemas/meta_review.py`, `src/contracts/interfaces/__init__.py`, `src/contracts/interfaces/s1_outer.py`, `src/contracts/interfaces/s2_knowledge.py`, `src/contracts/interfaces/s3_orchestrator.py`, `src/contracts/interfaces/s4_track_a.py`, `src/contracts/interfaces/s5_track_b.py`, `src/contracts/interfaces/s6_runtime.py`, `tests/unit/test_contracts_and_config.py` | `ms1` (25) |
| `src/runtime/__init__.py`, `src/runtime/hardware_monitor.py`, `src/runtime/sandbox_runner.py`, `src/runtime/judge_adapter.py`, `src/runtime/ledger.py`, `src/runtime/external_repo_adapter.py`, `eval_readonly/integrity_manifest.sha256`, `eval_readonly/judges/__init__.py`, `eval_readonly/judges/pareto_scorer.py`, `eval_readonly/judges/track_a_judge.py`, `eval_readonly/judges/track_b_judge.py`, `eval_readonly/baselines/__init__.py`, `eval_readonly/baselines/base_baseline.py`, `eval_readonly/datasets/ci_mock_inputs.jsonl`, `eval_readonly/datasets/ci_mock_truth.jsonl`, `scripts/verify_readonly_hash.py`, `tests/unit/test_s6_runtime_and_judge.py`, `tests/security/test_s6_tamper.py` | `ms2` (18) |
| `src/orchestrator/__init__.py`, `src/orchestrator/scheduler.py`, `src/orchestrator/patch_engine.py`, `src/orchestrator/island_ratchet.py`, `tests/unit/test_s3_orchestrator.py`, `tests/security/test_s3_patch_escape.py` | `ms3` (6) |
| `harnesses/shared/constitution.md`, `harnesses/shared/output_contract.md`, `harnesses/track_a_llm/system_prompt.md`, `harnesses/track_a_llm/skills/prompt_harness_tuning.md`, `harnesses/track_a_llm/skills/data_training_arch_tuning.md`, `harnesses/track_b_vision/system_prompt.md`, `harnesses/track_b_vision/skills/arch_loss_tuning.md`, `harnesses/track_b_vision/skills/data_training_tuning.md`, `src/outer/__init__.py`, `src/outer/api_router.py`, `src/outer/harness_registry.py`, `src/outer/meta_evolver.py`, `src/outer/planner.py`, `tests/unit/test_s1_outer_and_meta.py` | `ms4` (14) |
| `knowledge/seed_lineages/llm_lineage_seed.json`, `knowledge/seed_lineages/vision_lineage_seed.json`, `src/knowledge_engine/__init__.py`, `src/knowledge_engine/genealogy_parser.py`, `src/knowledge_engine/diff_sanitizer.py`, `src/knowledge_engine/retriever.py`, `scripts/ingest_lineage.py`, `tests/unit/test_s2_knowledge_engine.py`, `tests/security/test_s2_temporal_leakage.py` | `ms5` (9) |
| `docs/POC_VALIDATION_REPORT.md`, `tracks/track_b_vision/__init__.py`, `tracks/track_b_vision/runner.py`, `tracks/track_b_vision/data_augment.py`, `tracks/track_b_vision/model_blocks.py`, `tracks/track_b_vision/loss_and_optim.py`, `tracks/track_b_vision/train_vision.py`, `eval_readonly/baselines/vision_baseline_runner.py`, `eval_readonly/datasets/ood_bench_vision_inputs.jsonl`, `eval_readonly/datasets/ood_bench_vision_truth.jsonl`, `eval_readonly/datasets/lineage_bench_vision_inputs.jsonl`, `eval_readonly/datasets/lineage_bench_vision_truth.jsonl`, `scripts/smoke_live_check.py`, `scripts/poc_vertical_slice.py`, `tests/unit/test_s5_track_b.py`, `tests/unit/test_smoke_and_poc_mock.py` | `ms6` (16) |
| `src/cli.py`, `tracks/track_a_llm/__init__.py`, `tracks/track_a_llm/runner.py`, `tracks/track_a_llm/local_prompt.md`, `tracks/track_a_llm/local_harness.py`, `tracks/track_a_llm/data_flywheel.py`, `tracks/track_a_llm/train_lora.py`, `tracks/track_a_llm/proxy_arch.py`, `tracks/track_a_llm/loss_and_optim.py`, `eval_readonly/baselines/llm_baseline_runner.py`, `eval_readonly/datasets/ood_bench_llm_inputs.jsonl`, `eval_readonly/datasets/ood_bench_llm_truth.jsonl`, `eval_readonly/datasets/lineage_bench_llm_inputs.jsonl`, `eval_readonly/datasets/lineage_bench_llm_truth.jsonl`, `scripts/export_pareto_dashboard.py`, `tests/unit/test_s4_track_a.py`, `tests/unit/test_cli_wiring.py` | `ms7` (17) |
| `tests/unit/test_m1_m18_edge_matrix.py` | `ms8` (1) |
| `tests/security/test_redteam_guardrails.py`, `tests/security/test_spec_code_consistency.py` | `ms9` (2) |
| `tests/integration/test_e2e_four_loops.py` | `ms10` (1) |
| `LICENSE`, `.github/workflows/ci.yml`, `Dockerfile.sandbox`, `README.md`, `README.en.md`, `PROJECT_READINESS_REPORT.md`, `docs/assets/architecture_overview.svg`, `docs/assets/four_loops_workflow.svg`, `docs/assets/permission_boundaries.svg`, `scripts/generate_readme_diagrams.py`, `tests/unit/test_ps1_docker_and_coverage.py`, `src/contracts/process_utils.py`, `src/outer/local_cli_provider.py`, `tests/unit/test_ps2a_local_cli_and_env.py`, `tests/unit/test_ps2b_gpu_hardware.py` | `ms11` (15) |
| `THIRD_PARTY_NOTICES.md`, `docs/API_DISCOVERY_REPORT.md`, `docs/API_SPEC.md`, `docs/openapi.json`, `docs/references/api_reference_analysis.md`, `src/contracts/schemas/api.py`, `src/api/__init__.py`, `src/api/config.py`, `src/api/security.py`, `src/api/middleware.py`, `src/api/job_store.py`, `src/api/job_manager.py`, `src/api/sse.py`, `src/api/dependencies.py`, `src/api/app.py`, `src/api/openapi_export.py`, `src/api/routers/__init__.py`, `src/api/routers/system.py`, `src/api/routers/knowledge.py`, `src/api/routers/tracks.py`, `src/api/routers/ledger.py`, `src/api/routers/meta.py`, `src/api/routers/jobs.py`, `src/api/routers/external_repos.py`, `scripts/export_openapi.py`, `tests/unit/test_api_infra_and_jobs.py`, `tests/unit/test_api_routers.py` | `ms12` (27) |
| `scripts/run_e2e_stack.py`, `tests/security/test_api_security.py`, `tests/integration/test_api_e2e.py`, `docs/FRONTEND_INTEGRATION.md`, `docs/FRONTEND_INTEGRATION.en.md`, `docs/FRONTEND_SPEC.md`, `docs/UI_DESIGN_SPEC.md`, `docs/references/frontend_reference_analysis.md` | `ms13` (8) |
| `.dockerignore`, `docker-compose.yml`, `docker-compose.gpu.yml`, `deploy/Dockerfile.api`, `deploy/Dockerfile.web`, `deploy/nginx.conf`, `scripts/smoke_deploy_check.py`, `tests/unit/test_deploy_configs.py` | `ms15` (8) |
| `tests/unit/test_ci_workflows.py`, `tests/unit/test_external_repo_adapter.py`, `start.sh` | `ms16` (3) |

### Frontend Prefix Registry (`FRONTEND_PREFIX_MILESTONE_REGISTRY`)

- `ms13`: `frontend/package.json`, `frontend/package-lock.json`, `frontend/tsconfig.json`, `frontend/vite.config.ts`, `frontend/index.html`, `frontend/.env.example`, `frontend/scripts/sync_api_types.mjs`, `frontend/src/`, `frontend/tests/setup.ts`, `frontend/tests/unit/`.
- `ms14`: `frontend/playwright.config.ts`, `frontend/e2e/`, `frontend/tests/security/`, `frontend/tests/integration/`.
