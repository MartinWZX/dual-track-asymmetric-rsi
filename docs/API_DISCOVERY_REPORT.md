# API Discovery Report (`docs/API_DISCOVERY_REPORT.md`)

> Discovery baseline for `MS12`–`MS16` on branch `feat/milestone-12`, derived directly from `<REPO_ROOT>` source inspection.

---

## 1. Repository Inventory, Git Tag Verification & Registry Math

### 1.1 Tracked Files & Git Tag Verification

- **Tracked file count (`git ls-files`)**: `151` files prior to `MS12-1A` additions (`ms0`–`ms11` + `PS1`/`PS2a`/`PS2b`).
- **Git tag requirement audit**: Searched `tests/`, `.githooks/`, `scripts/`, and `.github/workflows/ci.yml` for `tag` and `milestone-`.
  - **Finding**: Zero tests, git hooks (`.githooks/pre-commit`, `.githooks/pre-push`), or CI workflow steps hardcode a requirement for `milestone-*-verified` git tags.
  - `scripts/audit_privacy.py` (`pre_push_stdin` mode) supports dereferencing annotated git tags (`_dereference_tag_or_commit`) if pushed, and `tests/unit/test_audit_and_privacy.py` tests tagger email validation inside an ephemeral `tmp_path` repo only.
  - Therefore, advancing `MS12`–`MS16` without creating git tags is 100% compatible with all automated gates and hooks.

### 1.2 Registry Math (`FILE_MILESTONE_REGISTRY` & `FRONTEND_PREFIX_MILESTONE_REGISTRY`)

| Milestone | Count | Notes |
| :--- | :--- | :--- |
| `ms0`–`ms11` | `151` | Exact preserved baseline (`ms0`: 29, `ms1`: 23, `ms2`: 17, `ms3`: 6, `ms4`: 14, `ms5`: 9, `ms6`: 17, `ms7`: 17, `ms8`: 1, `ms9`: 2, `ms10`: 1, `ms11`: 15). Note `.github/workflows/ci.yml` is already registered in `ms11`. |
| `ms12` | `26` | 25 listed API/docs/tests files (`docs/{API_DISCOVERY_REPORT.md,API_SPEC.md,openapi.json,references/api_reference_analysis.md}`, `src/contracts/schemas/api.py`, `src/api/{__init__,config,security,middleware,job_store,job_manager,sse,dependencies,app,openapi_export}.py`, `src/api/routers/{__init__,system,knowledge,tracks,ledger,meta,jobs}.py`, `scripts/export_openapi.py`, `tests/unit/{test_api_infra_and_jobs.py,test_api_routers.py}`) + `THIRD_PARTY_NOTICES.md`. |
| `ms13` | `8` | `scripts/run_e2e_stack.py`, `tests/security/test_api_security.py`, `tests/integration/test_api_e2e.py`, `docs/{FRONTEND_INTEGRATION.md,FRONTEND_INTEGRATION.en.md,FRONTEND_SPEC.md,UI_DESIGN_SPEC.md,references/frontend_reference_analysis.md}`. |
| `ms15` | `8` | `.dockerignore`, `docker-compose.yml`, `docker-compose.gpu.yml`, `deploy/{Dockerfile.api,Dockerfile.web,nginx.conf}`, `scripts/smoke_deploy_check.py`, `tests/unit/test_deploy_configs.py`. |
| `ms16` | `1` | `tests/unit/test_ci_workflows.py` (`.github/workflows/ci.yml` remains registered in `ms11` with no duplicate dict key). |
| **Total (`FILE_MILESTONE_REGISTRY`)** | **`194`** | `151 + 26 + 8 + 8 + 1 = 194`. |

Frontend assets are tracked via `FRONTEND_PREFIX_MILESTONE_REGISTRY` (`ms13`: 10 files/prefixes; `ms14`: 4 files/prefixes).

---

## 2. Five-Layer Architecture & Composition Mapping

Inspection of `src/`, `eval_readonly/`, `tracks/`, `scripts/`, `configs/`, and `harnesses/` confirms the following dependency topology:

1. **L0 (`src/contracts/`)**:
   - `exceptions.py`: 11 centralized domain exceptions inheriting `RsiBaseError` (`PricingNotFoundError`, `BudgetExceededError`, `CloudEgressPrivacyError`, `ReadOnlyViolationError`, `IntegrityViolationError`, `TemporalLeakageError`, `MetaStateTransitionError`, `MetaCooldownActiveError`, `PatchValidationError`, `SandboxExecutionError`).
   - `redactor.py`: Pure-stdlib `redact_url`, `redact_text`, `redact_mapping`, `redact_exception_message`, `contains_sensitive_data`.
   - `schemas/`: `StrictContractModel` (`frozen=True, extra="forbid", allow_inf_nan=False`), `common.py`, `config.py`, `evolution_diff.py`, `hypothesis.py`, `eval_report.py`, `meta_review.py`, plus `api.py` (`MS12`).
   - `interfaces/`: `@runtime_checkable Protocol` definitions across S1–S6 (`s1_outer.py`–`s6_runtime.py`), extended with standalone read-only `LedgerQueryProtocol` (`s6_runtime.py`).
2. **L1 (`eval_readonly/judges/`, `eval_readonly/datasets/`)**:
   - Pure stdlib judges (`pareto_scorer.py`, `track_a_judge.py`, `track_b_judge.py`) and SHA256-anchored `eval_readonly/integrity_manifest.sha256`.
3. **L2 (`src/outer/`, `src/knowledge_engine/`, `src/orchestrator/`, `src/runtime/`)**:
   - **S1 Outer**: `ApiRouter`, `LocalCliProvider`, `HarnessRegistry`, `CloudPlanner`, `MetaEvolver`.
   - **S2 Knowledge**: `GenealogyParser`, `DiffSanitizer`, `KnowledgeRetriever` (SQLite WAL + FTS5 in `workspace/knowledge.sqlite`).
   - **S3 Orchestrator**: `PatchEngine`, `IslandRatchet`, `OrchestratorScheduler`.
   - **S6 Runtime**: `HardwareMonitor`, `SandboxRunner` (`verify_eval_manifest` SSOT), `JudgeAdapter`, `SqliteLedger` (`workspace/ledger.sqlite` 5-table WAL SSOT + `format_pareto_dashboard`).
4. **L3 (`tracks/track_a_llm/`, `tracks/track_b_vision/`, `eval_readonly/baselines/`)**:
   - Two-phase CLI runners (`--phase train` / `--phase infer`) with EVOLVE-BLOCK targets declared in `configs/schedule_track_a.yaml` and `configs/schedule_track_b.yaml`.
5. **L4 (`src/cli.py`, `src/api/`, `scripts/`)**:
   - `src/cli.py` currently exposes `verify`, `ingest`, `baseline`, `run`, `report` (`ms7`) and will expose `serve` and `export-openapi` (`ms12`).
   - `src/api/` mirrors `src/cli.py` as an L4 composition root wiring L0–L2 without importing `tracks.`, `eval_readonly.`, `scripts.`, or `src.cli`.

---

## 3. SQLite Storage & Domain-to-Endpoint Discovery

### 3.1 Existing M18 5-Table Ledger (`workspace/ledger.sqlite`)

1. `experiments`: `experiment_id`, `track_id`, `benchmark_id`, `island_id`, `axis_id`, `code_commit_hash`, `harness_commit_hash`, `eval_manifest_sha256`, `config_sha256`, `primary_score`, `effective_fps`, `peak_vram_mb`, `vram_scope`, `valid`, `veto_reasons_json`, `error_buckets_json`, `applied_constraints_sha256`, `ab_arm`, `meta_revision_id`, `created_utc`.
2. `baselines`: `baseline_id`, `track_id`, `benchmark_id`, `baseline_name`, `code_commit_hash`, `harness_commit_hash`, `eval_manifest_sha256`, `config_sha256`, `primary_score`, `effective_fps`, `peak_vram_mb`, `vram_scope`, `valid`, `veto_reasons_json`, `error_buckets_json`, `applied_constraints_sha256`, `created_utc`.
3. `meta_revisions`: `revision_id`, `track_id`, `benchmark_id`, `decision`, `k_base`, `k_cand`, `delta_k`, `r_valid`, `common_prefix_n`, `new_status`, `new_active_harness_commit`, `best_frontier_commit`, `consecutive_rollbacks`, `cooldown_remaining`, `created_utc`.
4. `fsm_state`: `track_id`, `status`, `active_harness_commit`, `pending_revision_id`, `ab_benchmark_id`, `base_harness_commit`, `cand_harness_commit`, `anchor_code_commit`, `anchor_frontier`, `consecutive_rollbacks`, `cooldown_remaining`, `benchmark_axis_cursors_json`.
5. `api_cost_ledger`: `id`, `model`, `provider`, `utc_date`, `uncached_input_tokens`, `cache_read_tokens`, `cache_write_tokens`, `output_tokens`, `cost_usd`, `usage_estimated`, `call_kind`, `created_utc`.

**Design Decision (`R-API-6`)**: M18 5-table DDL and `LedgerProtocol` remain strictly unchanged. `LedgerQueryProtocol` provides additive pure read-only paginated queries, while persistent background job tracking (`api_jobs`, `api_job_events`) uses a dedicated SQLite WAL database (`workspace/_api_state/api_jobs.sqlite`) managed by `src/api/job_store.py`.

### 3.2 Existing S2 Knowledge Store (`workspace/knowledge.sqlite`)

- `evolution_triplets` + `evolution_triplets_fts` (FTS5 virtual table).
- `KnowledgeRetriever.retrieve_for_slice(query_text, track_id=..., limit=...)` tokenizes queries into `[A-Za-z0-9_]+`, double-quotes tokens, and joins with `OR` (`R-M7-FTS`).

### 3.3 Domain-to-Endpoint Surface Mapping

| API Domain | Underlying L2/L0 Components | Operations Exposed |
| :--- | :--- | :--- |
| `system` | `load_system_config`, `load_pricing_config`, `load_extrapolation_bench_config`, `resolve_runtime_env`, `verify_eval_manifest` | Health probe, manifest verification, redacted config summary, boolean-only env status |
| `knowledge` | `GenealogyParser`, `DiffSanitizer`, `KnowledgeRetriever` | FTS5 search, knowledge base stats, async lineage ingest job dispatch |
| `tracks` | `TrackSpec`, `TrackScheduleConfig`, `BenchmarkSpec`, `SqliteLedger`, `IslandRatchet`, `OrchestratorScheduler` | Track/schedule/FSM listing & detail, async baseline evaluation job, async RSI evolution run job |
| `ledger` | `SqliteLedger` (`LedgerQueryProtocol`, `format_pareto_dashboard`) | Paginated experiments, experiment detail, baselines, meta revisions, cost ledger & daily budget summary, Pareto frontier groups + Markdown |
| `meta` | `MetaEvolver`, `HarnessRegistry`, `SqliteLedger` | Track FSM states, propose harness revision, evaluate pending A/B revision, read ref-pinned harness files |
| `jobs` | `JobStore`, `JobManager`, SSE streamer | List/get jobs, cooperative cancel, resumable `Last-Event-ID` SSE stream |
