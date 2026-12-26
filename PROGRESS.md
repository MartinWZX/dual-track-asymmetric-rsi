# Project Progress & Empirical Ledger (`PROGRESS.md`)

> Single source of milestone verification evidence. Every claim must cite verified command exit codes, pytest node counts, `file:line` references, or Git SHAs.

## Milestone Status Summary

| Milestone | Status | Branch | Tag | Main HEAD SHA | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `MS0` | `VERIFIED` | `feat/milestone-0` | `milestone-0-verified` | `f17329f` | 29 tracked files (post-cleanup); 23/23 blind unit tests passed; 0 lint/mypy/audit/privacy findings |
| `MS1` | `VERIFIED` | `feat/milestone-1` | `milestone-1-verified` | `4630381` | 52 tracked files (+23); 34/34 unit tests passed; 0 lint/mypy/audit/privacy findings |
| `MS2` | `VERIFIED` | `feat/milestone-2` | `milestone-2-verified` | `8676630` | 69 tracked files (+17); S6 runtime, pure-stdlib judges, 5-table ledger, manifest anchor, 66/66 tests passed |
| `MS3` | `VERIFIED` | `feat/milestone-3` | `milestone-3-verified` | `be10515` | 75 tracked files (+6); S3 scheduler, AST whitelist patch engine, per-benchmark island ratchet, 317/317 tests passed |
| `MS4` | `VERIFIED` | `feat/milestone-4` | `milestone-4-verified` | `ee7e67d` | 89 tracked files (+14); S1 cloud router, harness registry, OLS meta-evolver, planner, harnesses, 340/340 tests passed |
| `MS5` | `VERIFIED` | `feat/milestone-5` | `milestone-5-verified` | `2273187` | 98 tracked files (+9); S2 genealogy parser, fail-closed sanitizer, FTS5 retriever, seed lineages, 469/469 tests passed |
| `MS6` | `VERIFIED` | `feat/milestone-6` | `milestone-6-verified` | `894e290` | 115 tracked files (+17); S5 Track B Vision (`M14`–`M15`), baseline, Layer A/B vision datasets, manifest re-signed, mock PoC `GO` (`LIVE_POC_DEFERRED_AWAITING_GPU_API`), 479/479 tests passed |
| `MS7` | `VERIFIED` | `feat/milestone-7` | `milestone-7-verified` | `89e6350` | 132 tracked files (+17); S4 Track A LLM (`M11`–`M13`), baseline, Layer A/B LLM datasets, `src/cli.py`, `export_pareto_dashboard.py`, manifest re-signed, 491/491 tests passed |
| `MS8` | `VERIFIED` | `feat/milestone-8` | `milestone-8-verified` | `51860a3` | 133 tracked files (+1); `M1`–`M18` edge & config-sensitivity matrix (106 tests) + `DEF-MS8-001` NUL-byte egress fix in `src/outer/planner.py`, 597/597 tests passed |
| `MS9` | `VERIFIED` | `feat/milestone-9` | `milestone-9-verified` | `bfc2e73` | 135 tracked files (+2); A5 5-class red-team suite (104 tests) + A4/A3 spec-code consistency suite (13 tests) + `DEF-MS9-001..003` remediations, 714/714 tests passed |
| `MS10` | `VERIFIED` | `feat/milestone-10` | `milestone-10-verified` | `5c8f39a` | 136 tracked files (+1); Layer A+B dual-track E2E 4-loop integration & L4 scientific verification (5 E2E tests), 719/719 tests passed |
| `MS11` | `VERIFIED` | `feat/milestone-11` | `milestone-11-verified` | `37ecf70` | 143 tracked files (+7); 3 validated SVGs, bilingual `README.md`/`README.en.md` (0 warnings), `PROJECT_READINESS_REPORT.md`, 719/719 tests passed |
| `PS1` | `VERIFIED` | `feat/post-release-ps1` | `v1.0.1` | `121656c` | 147 tracked files (+4); `LICENSE`, `.github/workflows/ci.yml`, `Dockerfile.sandbox`, Docker/coverage suite (`730` passed, `93%` cov, `DOCKER_LIVE_RUN_DEFERRED`) |
| `PS2a` | `VERIFIED` | `feat/post-release-ps2a-local-cli` | `v1.0.2-local-cli-ready` | `2318f24` | 150 tracked files (+3); `LocalCliProvider` (`agy 1.5.25` probed), `.env` precedence wiring, `--live` PoC un-overridden path, `738` passed (`93%` cov) |
| `PS2b` | `VERIFIED` | `feat/post-release-ps2b-live-verified` | `v1.1.0-live-verified` | `a13791f` | 151 tracked files (+1); RTX 5070 Ti `[gpu]` (`torch 2.15.0+cu132`, `onnx 1.23.2`, `pynvml 13.0.1`), live `agy` arg-mode & ONNX `dynamo=False` fix, live PoC `GO` (`compile_rate=1.0`, `round_3=0.620993`), `739` offline + `4` live/GPU tests passed (`93%` cov) |
| `PS3` | `VERIFIED` | `feat/post-release-ps3` | `(none)` | `1961fc4` | 195 registry entries (+1 `start.sh`); 26-endpoint + CLI live audit, full Web UI I/O matrix, `DEF-PS3-001..009` fixes, tree-shaken `echarts/core` bundle (`1451 kB -> 949 kB`, main `131 kB`), `18` Vitest + `10` Playwright blocks (`12` scenarios), live `agy` smoke & non-mock API baseline verified |

## Scope Deviation Log

| milestone | file_path | defect_id | reason |
| :--- | :--- | :--- | :--- |
| `ms1` | `tests/unit/test_audit_and_privacy.py` | `DEF-MS1-001` | Add missing blank line between third-party `pytest` and first-party `scripts` import (`ruff` `I001`) so Gate 1 `ruff check src scripts tests` exits 0. |
| `ms2` | `tests/unit/test_contracts_and_config.py` | `DEF-MS2-001` | Allow MS2-signed 64-hex `eval_manifest_anchor_sha256` (or `None`) in `test_real_configs_load_and_validate_successfully` after `eval_readonly` manifest generation. |
| `ms4` | `tests/unit/test_s3_orchestrator.py` | `DEF-MS4-001` | Fix `ruff` `I001` import sorting between third-party `pytest` and first-party `src.orchestrator.*` in `tests/unit/test_s3_orchestrator.py:8-56`. |
| `ms8` | `src/outer/planner.py` | `DEF-MS8-001` | Validate raw NUL bytes (`\x00`) across unescaped string fields of `FailureSliceSummary` and `EvolutionDiffTriplet` before `json.dumps` escaping in `planner.py:_validate_egress_inputs`. |
| `ms9` | `src/runtime/sandbox_runner.py` | `DEF-MS9-001` | Stage only the inputs file into `<run_dir>/phase2_inputs/` before mounting `:/inputs:ro` in Docker Phase 2 infer so sibling `*_truth.jsonl` files are never exposed (`FINDING-MS9-DOCKER-MOUNT-1`). |
| `ms9` | `src/outer/api_router.py` | `DEF-MS9-002` | Validate `base_url` in `ApiRouter._build_request` via `urlsplit()` to fail closed with `CloudEgressPrivacyError` on query, fragment, or userinfo credentials (`FINDING-MS9-API-URL-QUERY-1`). |
| `ms9` | `src/contracts/redactor.py` | `DEF-MS9-003` | Detect `_URL_QUERY_SECRET_RE` in `contains_sensitive_data()` so URL query secrets fail closed in planner/patch egress checks (`FINDING-MS9-REDACTOR-QUERY-1`). |
| `ms11` | `tests/security/test_spec_code_consistency.py` | `DEF-MS11-001` | Replace hardcoded `len(code_files) == 69` in `test_r_audit_1_independent_ast_no_stubs_or_banned_markers` with stage-aware count derived from `FILE_MILESTONE_REGISTRY` (`69` for `ms7`–`ms10`, `70` for `ms11` after adding `scripts/generate_readme_diagrams.py`). |
| `ms16` | `src/api/routers/meta.py` | `DEF-PS3-001` | Reject NUL bytes (`\x00`) in `POST /api/v1/meta/propose` `rationale` and `file_updates` keys/values with `ValueError` (HTTP `400 BAD_REQUEST`). |
| `ms16` | `frontend/src/pages/TracksStudioPage.tsx` | `DEF-PS3-002` | Add inline `^[a-zA-Z0-9_-]+$` validation (`track-island-error`) and disable `btn-run-evolution` on malformed `island_id`. |
| `ms16` | `frontend/src/pages/KnowledgePage.tsx` | `DEF-PS3-003` | Add inline `YYYY-MM-DD` cutoff-date and path-traversal `seed_dir` validation (`ingest-validation-error`) disabling `btn-knowledge-ingest` on invalid inputs. |
| `ms16` | `frontend/src/pages/ParetoLedgerPage.tsx` | `DEF-PS3-004` | Scope `filter-benchmark` options to the active `filter-track` and clear incompatible `benchmarkFilter` on track switch. |
| `ms16` | `frontend/src/pages/JobsStreamPage.tsx` | `DEF-PS3-005` | Render `cancelMutation.error` in an accessible alert banner (`job-cancel-error`) on job cancellation failure. |
| `ms16` | `frontend/vite.config.ts` | `DEF-PS3-006` | Split `vendor-charts` and `vendor-ui` via `manualChunks` and switch `UiPrimitives.tsx` to tree-shaken `echarts/core` (`1451 kB -> 949 kB` total, main entry `131 kB`). |
| `ms16` | `frontend/src/pages/KnowledgePage.tsx` | `DEF-PS3-007` | Guard initial `cutoffDate` hydration with a one-shot `cutoffInitializedRef` so clearing or editing the field is never overwritten. |
| `ms16` | `frontend/src/pages/ParetoLedgerPage.tsx` | `DEF-PS3-008` | Chain `.catch(() => {})` on `navigator.clipboard?.writeText(...)` in `ParetoLedgerPage.tsx`, `SseDrawer.tsx`, and `UiPrimitives.tsx` to prevent uncaught `pageerror` when clipboard permission is denied. |
| `ms16` | `frontend/src/components/LiveDangerModal.tsx` | `DEF-PS3-009` | Stabilize `LiveDangerModal` `Escape` listener via `onCancelRef` (`[isOpen]` dep only) and make `SseDrawer` ignore `Escape` while any `[aria-modal="true"]` dialog is open. |

## MS0 Empirical Verification Evidence

- **Tracked File Count**: `29` (`ms0` post-cleanup matching `FILE_MILESTONE_REGISTRY`).
- **A4 Review Verdict**: `APPROVE` in `.agents/handoff/REVIEW_VERDICT.json` (0 defects, 0 advisory warnings).
- **Hook Activation**: `git config --get core.hooksPath` -> `.githooks` (`.githooks/pre-commit:1-20` and `.githooks/pre-push:1-20` executable, 3-tier Python resolution).
- **Checks**: `ruff check scripts tests` (exit 0), `mypy --strict scripts && mypy tests` (exit 0), `audit_consistency.py --stage ms0` (exit 0, 0 errors, 0 warnings), `audit_privacy.py --all` (exit 0, 30 scanned, 0 findings), `pytest -m "not hardware and not live_api"` (23 passed).

## MS1 Empirical Verification Evidence

- **Tracked File Count**: `52` (`MS0=29` + `MS1=23`, matching `FILE_MILESTONE_REGISTRY`).
- **A4 Review Verdict**: `APPROVE` in `.agents/handoff/REVIEW_VERDICT.json` (0 defects, 0 advisory warnings).
- **Blind TDD Order**: `tests/unit/test_contracts_and_config.py` committed in `c95eb38` prior to `A2` implementation in `2f58005`; L0 frozen signatures synced back to `docs/SPEC_MODULES.md` in `050c657`.
- **Checks**: `uv run --frozen ruff check src scripts tests` (exit 0), `uv run --frozen mypy --strict src scripts` (exit 0, 21 files) + `uv run --frozen mypy tests` (exit 0, 6 files), `audit_consistency.py --stage ms1` (exit 0, 0 errors, 0 warnings), `audit_privacy.py --all` (exit 0, 53 scanned, 0 findings), `pytest -m "not hardware and not live_api"` (34 passed).

## MS2 Empirical Verification Evidence

- **Tracked File Count**: `69` (`MS1=52` + `MS2=17`, matching `FILE_MILESTONE_REGISTRY`).
- **A1 Compliance**: Verified `MIT` dependency policy (`R-AUDIT-5`, zero copyleft/`ultralytics`).
- **Blind TDD & Red-Team**: `tests/unit/test_s6_runtime_and_judge.py` committed in `eb66dcf` prior to A2 S6 implementation; `tests/security/test_s6_tamper.py` (9 tamper tests) passed.
- **Manifest Anchor**: `eval_readonly/integrity_manifest.sha256` generated via `verify_readonly_hash.py --generate` (`44f5faa2fc3863f17a59981431f1e0c53446843f89a86ffa7a7b99a68e1154ed`) and synced to `configs/system.yaml`.
- **Checks**: `uv run --frozen ruff check src eval_readonly scripts tests` (exit 0), `uv run --frozen mypy --strict src eval_readonly scripts` (exit 0) + `uv run --frozen mypy tests` (exit 0), `audit_consistency.py --stage ms2` (exit 0), `audit_privacy.py --all` (exit 0, 71 scanned, 0 findings), `pytest -m "not hardware and not live_api"` (66 passed).

## MS3 Empirical Verification Evidence

- **Tracked File Count**: `75` (`MS2=69` + `MS3=6`, matching `FILE_MILESTONE_REGISTRY`).
- **A1 Compliance**: Verified `MIT` / `Apache-2.0` dependency policy (`R-AUDIT-5`).
- **Blind TDD & Red-Team**: `tests/unit/test_s3_orchestrator.py` (78 tests) committed in `d686e7f` prior to `src/orchestrator/` implementation; `tests/security/test_s3_patch_escape.py` (173 adversarial `R-M9-AST` escape tests) passed.
- **Checks**: `uv run --frozen ruff check src eval_readonly scripts tests` (exit 0), `uv run --frozen mypy --strict src eval_readonly scripts` (exit 0) + `uv run --frozen mypy tests` (exit 0), `audit_consistency.py --stage ms3` (exit 0), `audit_privacy.py --all` (exit 0, 78 scanned, 0 findings), `pytest -m "not hardware and not live_api"` (317 passed).

## MS4 Empirical Verification Evidence

- **Tracked File Count**: `89` (`MS3=75` + `MS4=14`, matching `FILE_MILESTONE_REGISTRY`).
- **A1 Compliance**: Verified `MIT` / `Apache-2.0` dependency policy (`R-AUDIT-5`).
- **Blind TDD Order**: `tests/unit/test_s1_outer_and_meta.py` (23 tests) committed in `b7cfa6d` prior to `src/outer/` and `harnesses/` implementation.
- **Checks**: `uv run --frozen ruff check src eval_readonly scripts tests` (exit 0), `uv run --frozen mypy --strict src eval_readonly scripts` (exit 0) + `uv run --frozen mypy tests` (exit 0), `audit_consistency.py --stage ms4` (exit 0), `audit_privacy.py --all` (exit 0, 93 scanned, 0 findings), `pytest -m "not hardware and not live_api"` (340 passed).

## MS5 Empirical Verification Evidence

- **Tracked File Count**: `98` (`MS4=89` + `MS5=9`, matching `FILE_MILESTONE_REGISTRY`).
- **A1 Compliance**: Verified `MIT` / `Apache-2.0` dependency policy (`R-AUDIT-5`).
- **Blind TDD & Red-Team**: `tests/unit/test_s2_knowledge_engine.py` (35 tests) committed in `c2dfcfb` prior to `src/knowledge_engine/` implementation; `tests/security/test_s2_temporal_leakage.py` (94 adversarial temporal/concept/FTS5 tests) passed after `FINDING-MS5-SANITIZER-1` remediation in `src/knowledge_engine/diff_sanitizer.py`.
- **Checks**: `uv run --frozen ruff check src eval_readonly scripts tests` (exit 0), `uv run --frozen mypy --strict src eval_readonly scripts` (exit 0) + `uv run --frozen mypy tests` (exit 0), `audit_consistency.py --stage ms5` (exit 0), `audit_privacy.py --all` (exit 0, 103 scanned, 0 findings), `pytest -m "not hardware and not live_api"` (469 passed).

## MS6 Empirical Verification Evidence

- **Tracked File Count**: `115` (`MS5=98` + `MS6=17`, matching `FILE_MILESTONE_REGISTRY`).
- **A1 Compliance**: Verified zero `ultralytics` and strict `MIT` / `Apache-2.0` dependency policy (`R-AUDIT-5`).
- **Blind TDD & PoC**: `tests/unit/test_s5_track_b.py` (7 tests) and `tests/unit/test_smoke_and_poc_mock.py` (3 tests) committed in `4a74975` prior to Track B & PoC implementation. `smoke_live_check.py --dry-run` (`passed=true`, `$0.10` cap, `64` tokens) and `poc_vertical_slice.py --mock` (`go_nogo="GO"`, `compile_rate=1.0`, `rounds_completed=3`) documented in `docs/POC_VALIDATION_REPORT.md` (`LIVE_POC_DEFERRED_AWAITING_GPU_API`).
- **Manifest Anchor**: Re-signed `eval_readonly/integrity_manifest.sha256` (`02c27e8ee59e5a81db33629505699a915b70c0d0b84aab6c95ea991ed0ef7fcb`) synced to `configs/system.yaml`.
- **Checks**: `uv run --frozen ruff check src tracks eval_readonly scripts tests` (exit 0), `uv run --frozen mypy --strict src tracks eval_readonly scripts` (exit 0) + `uv run --frozen mypy tests` (exit 0), `audit_consistency.py --stage ms6` (exit 0), `audit_privacy.py --all` (exit 0, 121 scanned, 0 findings), `pytest -m "not hardware and not live_api"` (479 passed).

## MS7 Empirical Verification Evidence

- **Tracked File Count**: `132` (`MS6=115` + `MS7=17`, matching `FILE_MILESTONE_REGISTRY`).
- **A1 Compliance**: Verified `MIT` / `Apache-2.0` dependency policy (`R-AUDIT-5`).
- **Blind TDD & CLI Wiring**: `tests/unit/test_s4_track_a.py` (7 tests) and `tests/unit/test_cli_wiring.py` (5 tests) committed in `3ad0304` prior to Track A & CLI implementation (line 234 updated to `evolution_triplets`).
- **Manifest Anchor**: Re-signed `eval_readonly/integrity_manifest.sha256` (`85dc937d33dfe4b731910184a86d2580b42a01a203447a6b5b18a9bb2f0f64d9`) synced to `configs/system.yaml`.
- **Checks**: `uv run --frozen ruff check src tracks eval_readonly scripts tests` (exit 0), `uv run --frozen mypy --strict src tracks eval_readonly scripts` (exit 0, 69 files) + `uv run --frozen mypy tests` (exit 0, 17 files), `audit_consistency.py --stage ms7` (exit 0), `audit_privacy.py --all` (exit 0, 139 scanned, 0 findings), `pytest -m "not hardware and not live_api"` (491 passed).

## MS8 Empirical Verification Evidence

- **Tracked File Count**: `133` (`MS7=132` + `MS8=1`, matching `FILE_MILESTONE_REGISTRY`).
- **Edge Matrix & Bounded Rework**: `tests/unit/test_m1_m18_edge_matrix.py` (106 tests across `M1`–`M18` edge & config-sensitivity matrix) uncovered `DEF-MS8-001` (escaped NUL bytes in `src/outer/planner.py`), logged under `ms8` in `## Scope Deviation Log` and fixed in 1 rework cycle.
- **Checks**: `uv run --frozen ruff check src tracks eval_readonly scripts tests` (exit 0), `uv run --frozen mypy --strict src tracks eval_readonly scripts` (exit 0, 69 files) + `uv run --frozen mypy tests` (exit 0, 18 files), `audit_consistency.py --stage ms8` (exit 0), `audit_privacy.py --all` (exit 0, 140 scanned, 0 findings), `pytest -m "not hardware and not live_api"` (597 passed).

## MS9 Empirical Verification Evidence

- **Tracked File Count**: `135` (`MS8=133` + `MS9=2`, matching `FILE_MILESTONE_REGISTRY`).
- **Red-Team & Consistency Suites**: `tests/security/test_redteam_guardrails.py` (104 tests across 5 threat classes + full Git history privacy + MIT/Apache-2.0 verification) and `tests/security/test_spec_code_consistency.py` (13 tests automating `.agents/handoff/CONSISTENCY_AUDIT_CHECKLIST.md`).
- **Bounded Rework (`DEF-MS9-001..003`)**: Remediated `sandbox_runner.py` Phase 2 Docker `/inputs` staging, `api_router.py` `base_url` validation, and `redactor.py` URL query secret detection in 1 rework cycle.
- **Checks**: `uv run --frozen ruff check src tracks eval_readonly scripts tests` (exit 0), `uv run --frozen mypy --strict src tracks eval_readonly scripts` (exit 0, 69 files) + `uv run --frozen mypy tests` (exit 0, 20 files), `audit_consistency.py --stage ms9` (exit 0), `audit_privacy.py --all` (exit 0, 142 scanned, 0 findings), `pytest -m "not hardware and not live_api"` (714 passed).

## MS10 Empirical Verification Evidence

- **Tracked File Count**: `136` (`MS9=135` + `MS10=1`, matching `FILE_MILESTONE_REGISTRY`).
- **Four-Loop Dual-Layer E2E**: `tests/integration/test_e2e_four_loops.py` (5 comprehensive integration tests) verified L1 (Web control-plane ingest with `drop_post_cutoff` + Layer A/B baselines), L2 (6+ ratchet rounds + 2-phase prediction isolation + per-benchmark refs/cursors + dual-repo crash self-heal), L3 (hyphenated slice FTS5 -> `M12`/`M14` zero-leak feedback), L4 (consecutive `ACCEPT_MERGE` -> `ROLLBACK_REGRESSION` + `COOLDOWN` countdown), and Pareto report / scripts / `ReproQuadruple` consistency.
- **Checks**: `uv run --frozen ruff check src tracks eval_readonly scripts tests` (exit 0), `uv run --frozen mypy --strict src tracks eval_readonly scripts` (exit 0, 69 files) + `uv run --frozen mypy tests` (exit 0, 21 files), `audit_consistency.py --stage ms10` (exit 0), `audit_privacy.py --all` (exit 0, 143 scanned, 0 findings), `pytest -m "not hardware and not live_api"` (719 passed).

## MS11 Empirical Verification Evidence

- **Tracked File Count**: `143` (`git ls-files | wc -l`, `MS10=136` + `MS11=7`, matching `docs/SPEC_MODULES.md:312-327` and `FILE_MILESTONE_REGISTRY`).
- **Bilingual Documentation & SVGs**: `scripts/generate_readme_diagrams.py` generated 3 XML/geometry-validated SVGs (`docs/assets/*.svg`); `README.md` & `README.en.md` verified with 1:1 10-section parity (0 Advisory Warnings); `PROJECT_READINESS_REPORT.md` finalized.
- **Release Checks**: `ruff check src tracks eval_readonly scripts tests` (exit 0), `mypy --strict src tracks eval_readonly scripts && mypy tests` (exit 0), `audit_consistency.py --stage ms11` (exit 0, 0 errors, 0 warnings), `audit_privacy.py --all` (exit 0, 143 scanned, 0 findings), `verify_readonly_hash.py --verify` (exit 0), `smoke_live_check.py --dry-run` (exit 0), `poc_vertical_slice.py --mock` (exit 0), `pytest -m "not hardware and not live_api" --cov=src --cov=tracks` (719 passed).

## PS1 Empirical Verification Evidence

- **Tracked File Count**: `147` (`143` + `4`: `LICENSE`, `.github/workflows/ci.yml`, `Dockerfile.sandbox`, `tests/unit/test_ps1_docker_and_coverage.py`).
- **Docker Probe**: `/usr/bin/docker` installed, daemon socket unavailable (`DOCKER_LIVE_RUN_DEFERRED`); deterministic Docker command construction, split-mount baseline RO isolation, `run_two_phase(sandbox_mode="docker")`, `HardwareMonitor` tree kill/NVML fallback, and in-process Track A/B runner contracts covered in `tests/unit/test_ps1_docker_and_coverage.py`.
- **Coverage & Gates**: `pytest -m "not hardware and not live_api" --cov=src --cov=tracks --cov-report=term-missing` (`730 passed`, `93%` total coverage across `3908` statements), `ruff` (exit 0), `mypy --strict` (exit 0), `audit_consistency.py --stage ms11` (exit 0, 0 errors, 0 warnings), `audit_privacy.py --all` (exit 0, 147 scanned, 0 findings), `verify_readonly_hash.py --verify` (exit 0), `smoke_live_check.py --dry-run` (exit 0), `poc_vertical_slice.py --mock` (exit 0).

## PS2a Local CLI Probe & Empirical Verification Evidence

- **Local CLI Probe (`command -v` & `--help`, sanitized)**:
  - `agy`: detected (`1.5.25`); verified non-interactive print/JSON/tool-restriction flags from `--help`: `-p`/`--print`, `--output-format` (`text|json|stream-json`), `--input-format` (`text|stream-json`), `--json-schema`, `--disable-slash-commands`, `--mode` (`accept-edits|auto|plan`), `--sandbox`, `--print-timeout`.
  - `claude`, `pi`, `gemini`, `codex`: not found on `PATH` on this host (`FOUND: no`); configured in `configs/system.yaml` strictly as unverified configurable templates (marked as unverified on this host).
- **Contract Amendment (`PS2a`)**: Jointly authorized by `A0` + `A4` in `docs/SPEC_MODULES.md` (`150` tracked files in `FILE_MILESTONE_REGISTRY`; added `src/contracts/process_utils.py`, `src/outer/local_cli_provider.py`, `tests/unit/test_ps2a_local_cli_and_env.py`).
- **Implementation & Fixes**: Added `ProviderProtocol`, `LocalCliAgentSpec`, `ModelPricing.billing_mode` (`subscription_local_cli` `$0` vs `metered_api` `> 0`), `max_cli_calls_per_run` circuit breaker, `.env` precedence loader (`CLI > os.environ > .env > YAML`), `RSI_API_BASE_URL`/`RSI_SANDBOX_MODE`/`RSI_RUNTIME_PROFILE`/`RSI_PROVIDER`/`RSI_LOCAL_CLI_AGENT`/`RSI_LOCAL_CLI_BIN` wiring, `LocalCliProvider` (empty `cwd` + `stdin` prompt + `terminate_process_tree` + `M4` egress + `redactor` + `api_cost_ledger`), `smoke_live_check.py --provider/--cli-agent`, `poc_vertical_slice.py --live/--max-cost-usd/--max-cli-calls/--provider/--cli-agent/--sandbox-mode` (removing `_mutate_first_unit_float_body` override in `--live`), Web API `TrackRunRequest.provider`/`cli_agent`, and `live_cli` pytest marker.
- **Eight-Gate Offline Verification**: `ruff check` (exit 0), `mypy --strict` (`72` source files + `23` test files, exit 0), `audit_consistency.py --stage ms11` (exit 0, 0 errors, 0 warnings), `audit_privacy.py --all` (exit 0, `150` scanned, 0 findings), `verify_readonly_hash.py --verify` (exit 0), `smoke_live_check.py --dry-run` (exit 0), `poc_vertical_slice.py --mock` (exit 0, `go_nogo="GO"`), `pytest -v -m "not hardware and not live_api and not live_cli" --cov=src --cov=tracks` (`738 passed`, `93%` coverage across `4236` statements).

## PS2b Live GPU & Local CLI Verification Evidence

- **RTX 5070 Ti `[gpu]` Provisioning & A1 License Audit**: Installed `[gpu]` extras via `uv sync --frozen --extra gpu` (`torch==2.15.0+cu132`, `onnx==1.23.2`, `pynvml==13.0.1`, `nvidia-ml-py==13.615.71`, `triton==3.9.0`, `cuda-toolkit==13.2.2`). `A1` metadata inspection verified permissive licenses (`Apache-2.0`, `MIT`, `BSD-3-Clause`, etc.), zero copyleft, and zero `ultralytics`. `torch.cuda.is_available() == True` (`NVIDIA GeForce RTX 5070 Ti`, `16303.0` MiB NVML).
- **Contract Amendment (`PS2b`) & Live Compatibility Fixes**: Live probing revealed `agy 1.5.25` requires `--print <prompt>` (`prompt_mode: arg` in `configs/system.yaml`) and emits `usage.cache_read_tokens` (`src/outer/local_cli_provider.py`), while PyTorch `2.15.0` `torch.onnx.export` defaults `dynamo=True` requiring `onnxscript` (`tracks/track_b_vision/runner.py` now passes `dynamo=False` when supported by signature).
- **Live Smoke Check (`scripts/smoke_live_check.py --provider local_cli --cli-agent agy`)**: Exited `0` (`passed=true`, `provider="local_cli"`, `cli_agent="agy"`, `cli_calls_used=1`, `run_spent_usd=0.0`, `nvml_available=true`, `vram_scope="device_fallback"`, `peak_vram_mb=1865.65625`, `redaction_ok=true`, `terminate_process_tree_ok=true`).
- **Live Track B Vertical Slice PoC (`scripts/poc_vertical_slice.py --live --provider local_cli --cli-agent agy --max-cli-calls 12 --sandbox-mode subprocess_pgroup`)**: Exited `0` with `go_nogo="GO"`, `rounds_completed=3`, `compile_rate=1.0`, `cli_calls_used=3`, `run_spent_usd=0.0`, `unoverridden_model_edit_ok=true`, `rollback_ok=true`, `two_phase_ok=true`, `s2_injection_ok=true`, `score_sensitivity_ok=true`, `baseline_score=0.596810`, `anchor_score=0.606618`, `round_1=0.607559`, `round_2=0.606805`, `round_3=0.620993`.
- **Full Gate Verification**: `ruff check` (exit 0), `mypy --strict` (exit 0), `audit_consistency.py --stage ms11` (exit 0, 0 errors, 0 warnings), `audit_privacy.py --all` (exit 0, `151` scanned, 0 findings), `verify_readonly_hash.py --verify` (exit 0), `smoke_live_check.py --dry-run` (exit 0), `poc_vertical_slice.py --mock` (exit 0), `pytest -m "not hardware and not live_api and not live_cli" --cov=src --cov=tracks` (`739 passed`, `93%` coverage across `4243` statements), and `pytest -v -m "hardware or live_cli"` (`4 passed`: 3 RTX GPU/ONNX/NVML + 1 live `agy` CLI).


## MS12 Empirical Verification Evidence

- **Main Commit SHA**: `1a1e0d2` (single `main` branch, zero tags, local `feat/milestone-12` deleted)
- **Tracked File Count**: `177` (`151` + `26`: `M19`–`M22` FastAPI control plane, `docs/API_DISCOVERY_REPORT.md`, `docs/API_SPEC.md`, `docs/openapi.json`, `scripts/export_openapi.py`, `src/contracts/schemas/api.py`, `THIRD_PARTY_NOTICES.md`, unit tests, and one-time `audit_consistency.py`/`audit_privacy.py` upgrades)
- **Seven-Gate Offline Verification**: `ruff check` (exit 0), `mypy --strict` (`91` source files + `26` test files, exit 0), `audit_consistency.py --stage ms12` (exit 0, 0 errors, 0 warnings), `audit_privacy.py --all` (exit 0, `177` scanned, 0 findings), `verify_readonly_hash.py --verify` (exit 0), `export_openapi.py --check --output docs/openapi.json` (exit 0), `pytest -m "not hardware and not live_api and not live_cli"` (`753 passed, 4 deselected`).

## MS13 Empirical Verification Evidence

- **Main Commit SHA**: `21f1def` (single `main` branch, zero tags, local `feat/milestone-13` deleted)
- **Parallel Deliverables**:
  - Backend: pure-stdlib `scripts/run_e2e_stack.py`, `tests/security/test_api_security.py` (11 red-team tests), `tests/integration/test_api_e2e.py` (4 ASGI+SSE E2E tests), `tests/security/test_spec_code_consistency.py` (`docs/openapi.json` byte-for-byte drift lock + L4 `src/api/` isolation), `docs/FRONTEND_INTEGRATION.md` & `docs/FRONTEND_INTEGRATION.en.md`.
  - Frontend: `docs/FRONTEND_SPEC.md`, `docs/UI_DESIGN_SPEC.md`, `docs/references/frontend_reference_analysis.md`, `frontend/` (`M23`–`M26` React 19 + TS 5 + Vite 6 + Tailwind v4 + ECharts SVG Precision Lab Observatory, `package-lock.json` `205,053` bytes, `https://registry.npmjs.org/` only, zero copyleft), `THIRD_PARTY_NOTICES.md` merged.
- **Dual-Stack Verification**: `ruff check` (exit 0), `mypy --strict` & `mypy tests` (exit 0), `audit_consistency.py --stage ms13` (exit 0, 0 errors, 0 warnings), `audit_privacy.py --all` (exit 0, `219` scanned, 0 findings), `verify_readonly_hash.py --verify` (exit 0), `export_openapi.py --check docs/openapi.json` (exit 0), `pytest` (`769 passed, 4 deselected`), `frontend` `check:api`/`typecheck`/`lint`/`vitest` (`10 passed`)/`build` (all exit 0).

## MS14 Empirical Verification Evidence

- **Main Commit SHA**: `3f5f10a` (single `main` branch, zero tags, local `feat/milestone-14` deleted)
- **Playwright E2E & Frontend Red-Team (`M27`)**:
  - `frontend/tests/security/security_redteam.test.ts`: XSS escaping, zero CDNs/sinks/`localStorage`/query-token/hardcoded loopback URLs/`*_truth.jsonl`, `confirm_live` guard, 5,000-entry SSE ring-buffer cap.
  - `frontend/tests/integration/console_e2e.test.tsx`: multi-page React Testing Library end-to-end tests.
  - `frontend/playwright.config.ts` & `frontend/e2e/console.spec.ts`: `8 passed (12.5s)` covering all 10 real-button browser scenarios via `scripts/run_e2e_stack.py` against ephemeral FastAPI + Vite preview (`zero page.route mocks`, zero `pageerror`, zero `5xx`).
- **Dual-Stack Verification**: `ruff check` (exit 0), `mypy --strict` & `mypy tests` (exit 0), `audit_consistency.py --stage ms14` (exit 0, 0 errors, 0 warnings), `audit_privacy.py --all` (exit 0, `223` scanned, 0 findings), `verify_readonly_hash.py --verify` (exit 0), `export_openapi.py --check docs/openapi.json` (exit 0), `pytest` (`769 passed, 4 deselected`), `vitest` (`5 files, 16 passed`), `vite build` (exit 0), `run_e2e_stack.py` (`8 passed`).

## MS15 Empirical Verification Evidence

- **Main Commit SHA**: `7c6f4ef` (single `main` branch, zero tags, local `feat/milestone-15` deleted)
- **Container & Nginx Deployment**:
  - `.dockerignore`, `deploy/Dockerfile.api` (non-root `rsi` UID `10001`, `INSTALL_GPU` build arg), `deploy/Dockerfile.web` (`node:20-alpine` -> `nginxinc/nginx-unprivileged:1.27-alpine`), `deploy/nginx.conf` (`server_tokens off`, `1m` body limit, offline CSP, `404` on `/docs|/redoc|/openapi.json`, `/nginx-health`, unbuffered SSE proxy), `docker-compose.yml` (`read_only: true`, `no-new-privileges:true`, `:ro` mounts, internal `rsi_internal`, named `rsi_workspace`, zero `docker.sock`), `docker-compose.gpu.yml`, pure-stdlib `scripts/smoke_deploy_check.py`, `tests/unit/test_deploy_configs.py` (11 tests).
- **Dual-Stack Verification**: `ruff check` (exit 0), `mypy --strict` & `mypy tests` (exit 0), `audit_consistency.py --stage ms15` (exit 0, 0 errors, 0 warnings), `audit_privacy.py --all` (exit 0, `231` scanned, 0 findings), `verify_readonly_hash.py --verify` (exit 0), `export_openapi.py --check docs/openapi.json` (exit 0), `smoke_deploy_check.py --auto` (exit 0, `CONTAINER_SMOKE_DEFERRED_NO_DOCKER_DAEMON`), `pytest` (`780 passed, 4 deselected`), `vitest` (`5 files, 16 passed`), `vite build` (exit 0).

## MS16 Empirical Verification Evidence

- **Main Commit SHA**: `a449121` (single `main` branch, zero tags, local `feat/milestone-16` deleted)
- **CI Pipeline & Bilingual Documentation**:
  - `.github/workflows/ci.yml` (5-job DAG: `backend-gates`, `frontend-gates`, `playwright-e2e`, `deploy-smoke`, `ci-gate-summary`; pinned official `actions/*` and `astral-sh/*`; `permissions: { contents: read }`; concurrency cancellation) & `tests/unit/test_ci_workflows.py` (7 tests).
  - 1:1 bilingual updates across `docs/FRONTEND_INTEGRATION.md`, `docs/FRONTEND_INTEGRATION.en.md`, `README.md`, `README.en.md`, and `PROJECT_READINESS_REPORT.md`.
- **Final 10-Step Full-Stack Verification**: `ruff check` (exit 0), `mypy --strict` & `mypy tests` (exit 0), `audit_consistency.py --stage ms16` (exit 0, 0 errors, 0 warnings), `audit_privacy.py --all` (exit 0, `232` scanned, 0 findings), `verify_readonly_hash.py --verify` (exit 0), `export_openapi.py --check docs/openapi.json` (exit 0), `smoke_deploy_check.py --auto` (exit 0, `CONTAINER_SMOKE_DEFERRED_NO_DOCKER_DAEMON`), `pytest -v -m "not hardware and not live_api and not live_cli" --cov=src --cov=tracks` (`787 passed, 4 deselected`, `92%` coverage across `6371` statements), `frontend` `check:api`/`typecheck`/`lint`/`vitest` (`5` files, `16` passed)/`build` (exit 0), `scripts/run_e2e_stack.py` (`8 passed (13.2s)` covering all 10 real-button Playwright scenarios).

## PS3 Empirical Verification Evidence

- **Branch & Commit Sequence (`feat/post-release-ps3`, no tag, no push)**:
  - `9f2f324`: Triaged 32 pending console/ledger/SSE refinements (deterministic SQLite `closing()`/`_session()`, job shutdown guard, cross-track meta validation, `RSI_API_TOKEN` child-env stripping, DB-floor revision allocation, `SseDrawer` Escape/cancel handling, docs and SVG parity), registered `start.sh` in `FILE_MILESTONE_REGISTRY` (`195` total) and `docs/SPEC_MODULES.md`, and fixed environment-dependent `_api_state` snapshot check in `tests/integration/test_api_e2e.py`.
  - `eac4f91`: Blind-TDD tests for `DEF-PS3-001` (`tests/security/test_api_security.py`), `DEF-PS3-002`–`DEF-PS3-005` (`frontend/tests/unit/pages_and_security.test.tsx`), and full Web UI I/O matrix Scenarios 11 & 12 (`frontend/e2e/console.spec.ts`), verified failing in red phase before fixes.
  - `83dd8e4`: Implemented all 9 fixes (`DEF-PS3-001`–`DEF-PS3-009`), including tree-shaken `echarts/core` + Vite `manualChunks` reducing production JS from `1,451.03 kB` (`460.60 kB` gzip) to `949.06 kB` (`296.63 kB` gzip; main entry `131.41 kB` / `31.09 kB` gzip).
- **Isolated Backend & CLI Audit**:
  - Live isolated probe against all `26/26` FastAPI endpoints (valid, boundary, auth, content-type, single-use stream-ticket replay, security headers, envelope redaction) exited `0` with `0` remaining findings.
  - Isolated CLI run (`rsi --help`, `verify`, `ingest --drop-post-cutoff`, `baseline`, `run`, `report`, `scripts/export_pareto_dashboard.py`, `scripts/verify_readonly_hash.py --verify`, `scripts/export_openapi.py --check docs/openapi.json`) all exited `0`.
- **Live Verification (`agy` CLI & Non-Mock API Baseline)**:
  - `scripts/smoke_live_check.py --provider local_cli --cli-agent agy`: exit `0` (`passed=true`, `cli_calls_used=1`, `redaction_ok=true`, `terminate_process_tree_ok=true`, `run_spent_usd=0.0`).
  - Isolated live non-mock `POST /api/v1/tracks/track_b/baseline` (`mock=false`, `confirm_live=true`, `run_budget_usd=0.5`): `202` -> `succeeded` (`primary_score=0.7226`, `effective_fps=119.42`, `valid=true`).
  - Optional `[gpu]` extras (`torch`/`onnx`/`pynvml`) are not synced into `.venv` (`LIVE_GPU_EXTRAS_DEFERRED_NO_GPU_VENV`); Docker daemon not running (`CONTAINER_SMOKE_DEFERRED_NO_DOCKER_DAEMON` via `scripts/smoke_deploy_check.py --auto`, exit `0`).
- **Seven-Gate Closeout**:
  - `ruff check src tracks eval_readonly scripts tests` (exit `0`), `mypy --strict src tracks eval_readonly scripts && mypy tests` (exit `0`), `audit_consistency.py --stage ms16` (exit `0`, `0` errors, `0` warnings), `audit_privacy.py --all` (exit `0`, `232` scanned, `0` findings), `verify_readonly_hash.py --verify` (exit `0`), `export_openapi.py --check docs/openapi.json` (exit `0`), `pytest -q -m "not hardware and not live_api and not live_cli" --cov=src --cov=tracks` (`788 passed, 4 deselected`, `92%` coverage across `6400` statements), `frontend` `check:api`/`typecheck`/`lint`/`vitest` (`5` files, `18` passed)/`build` (exit `0`), `scripts/run_e2e_stack.py --build` (`10 passed (16.7s)` covering all `12` real-button browser scenarios with zero `pageerror` and zero unexpected `5xx`).
