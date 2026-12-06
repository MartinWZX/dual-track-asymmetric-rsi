# Project Progress & Empirical Ledger (`PROGRESS.md`)

> Single source of milestone verification evidence. Every claim must cite verified command exit codes, pytest node counts, `file:line` references, or Git SHAs.

## Milestone Status Summary

| Milestone | Status | Branch | Tag | Main HEAD SHA | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `MS0` | `VERIFIED` | `feat/milestone-0` | `milestone-0-verified` | `f17329f` | 30 tracked files; 23/23 blind unit tests passed; 0 lint/mypy/audit/privacy findings |
| `MS1` | `VERIFIED` | `feat/milestone-1` | `milestone-1-verified` | `4630381` | 53 tracked files (+23); 34/34 unit tests passed; 0 lint/mypy/audit/privacy findings |
| `MS2` | `VERIFIED` | `feat/milestone-2` | `milestone-2-verified` | `8676630` | 71 tracked files (+18); S6 runtime, pure-stdlib judges, 5-table ledger, manifest anchor, 66/66 tests passed |
| `MS3` | `VERIFIED` | `feat/milestone-3` | `milestone-3-verified` | `be10515` | 78 tracked files (+7); S3 scheduler, AST whitelist patch engine, per-benchmark island ratchet, 317/317 tests passed |
| `MS4` | `VERIFIED` | `feat/milestone-4` | `milestone-4-verified` | `ee7e67d` | 93 tracked files (+15); S1 cloud router, harness registry, OLS meta-evolver, planner, harnesses, 340/340 tests passed |
| `MS5` | `VERIFIED` | `feat/milestone-5` | `milestone-5-verified` | `2273187` | 103 tracked files (+10); S2 genealogy parser, fail-closed sanitizer, FTS5 retriever, seed lineages, 469/469 tests passed |
| `MS6` | `VERIFIED` | `feat/milestone-6` | `milestone-6-verified` | `894e290` | 121 tracked files (+18); S5 Track B Vision (`M14`–`M15`), baseline, Layer A/B vision datasets, manifest re-signed, mock PoC `GO` (`LIVE_POC_DEFERRED_AWAITING_GPU_API`), 479/479 tests passed |
| `MS7` | `VERIFIED` | `feat/milestone-7` | `milestone-7-verified` | `89e6350` | 139 tracked files (+18); S4 Track A LLM (`M11`–`M13`), baseline, Layer A/B LLM datasets, `src/cli.py`, `export_pareto_dashboard.py`, manifest re-signed, 491/491 tests passed |
| `MS8` | `VERIFIED` | `feat/milestone-8` | `milestone-8-verified` | `51860a3` | 140 tracked files (+1); `M1`–`M18` edge & config-sensitivity matrix (106 tests) + `DEF-MS8-001` NUL-byte egress fix in `src/outer/planner.py`, 597/597 tests passed |
| `MS9` | `VERIFIED` | `feat/milestone-9` | `milestone-9-verified` | `bfc2e73` | 142 tracked files (+2); A5 5-class red-team suite (104 tests) + A4/A3 spec-code consistency suite (13 tests) + `DEF-MS9-001..003` remediations, 714/714 tests passed |
| `MS10` | `VERIFIED` | `feat/milestone-10` | `milestone-10-verified` | `5c8f39a` | 143 tracked files (+1); Layer A+B dual-track E2E 4-loop integration & L4 scientific verification (5 E2E tests), 719/719 tests passed |
| `MS11` | `VERIFIED` | `feat/milestone-11` | `milestone-11-verified` | *(pending merge)* | 150 tracked files (+7); 3 validated SVGs, bilingual `README.md`/`README.en.md` (0 warnings), `PROJECT_READINESS_REPORT.md`, 719/719 tests passed |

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

## MS0 Empirical Verification Evidence

- **Tracked File Count**: `30` (`git ls-files | wc -l`, matching `MS0=30` in `docs/SPEC_MODULES.md:282` and `FILE_MILESTONE_REGISTRY` in `scripts/audit_consistency.py:38-69`).
- **A4 Review Verdict**: `APPROVE` in `.agents/handoff/REVIEW_VERDICT.json` (0 defects, 0 advisory warnings).
- **Hook Activation**: `git config --get core.hooksPath` -> `.githooks` (`.githooks/pre-commit:1-20` and `.githooks/pre-push:1-20` executable, 3-tier Python resolution).
- **Checks**: `ruff check scripts tests` (exit 0), `mypy --strict scripts && mypy tests` (exit 0), `audit_consistency.py --stage ms0` (exit 0, 0 errors, 0 warnings), `audit_privacy.py --all` (exit 0, 30 scanned, 0 findings), `pytest -m "not hardware and not live_api"` (23 passed).

## MS1 Empirical Verification Evidence

- **Tracked File Count**: `53` (`git ls-files | wc -l`, `MS0=30` + `MS1=23`, matching `docs/SPEC_MODULES.md:283` and `FILE_MILESTONE_REGISTRY` in `scripts/audit_consistency.py:70-93`).
- **A4 Review Verdict**: `APPROVE` in `.agents/handoff/REVIEW_VERDICT.json` (0 defects, 0 advisory warnings).
- **Blind TDD Order**: `tests/unit/test_contracts_and_config.py` committed in `c95eb38` prior to `A2` implementation in `2f58005`; L0 frozen signatures synced back to `docs/SPEC_MODULES.md` in `050c657`.
- **Checks**: `uv run --frozen ruff check src scripts tests` (exit 0), `uv run --frozen mypy --strict src scripts` (exit 0, 21 files) + `uv run --frozen mypy tests` (exit 0, 6 files), `audit_consistency.py --stage ms1` (exit 0, 0 errors, 0 warnings), `audit_privacy.py --all` (exit 0, 53 scanned, 0 findings), `pytest -m "not hardware and not live_api"` (34 passed).

## MS2 Empirical Verification Evidence

- **Tracked File Count**: `71` (`git ls-files | wc -l`, `MS1=53` + `MS2=18`, matching `docs/SPEC_MODULES.md:318` and `FILE_MILESTONE_REGISTRY`).
- **A1 Compliance**: `karpathy/autoresearch` (`MIT`) recorded in `docs/references/s6_reference_analysis.md` and `THIRD_PARTY_NOTICES.md`.
- **Blind TDD & Red-Team**: `tests/unit/test_s6_runtime_and_judge.py` committed in `eb66dcf` prior to A2 S6 implementation; `tests/security/test_s6_tamper.py` (9 tamper tests) passed.
- **Manifest Anchor**: `eval_readonly/integrity_manifest.sha256` generated via `verify_readonly_hash.py --generate` (`44f5faa2fc3863f17a59981431f1e0c53446843f89a86ffa7a7b99a68e1154ed`) and synced to `configs/system.yaml`.
- **Checks**: `uv run --frozen ruff check src eval_readonly scripts tests` (exit 0), `uv run --frozen mypy --strict src eval_readonly scripts` (exit 0) + `uv run --frozen mypy tests` (exit 0), `audit_consistency.py --stage ms2` (exit 0), `audit_privacy.py --all` (exit 0, 71 scanned, 0 findings), `pytest -m "not hardware and not live_api"` (66 passed).

## MS3 Empirical Verification Evidence

- **Tracked File Count**: `78` (`git ls-files | wc -l`, `MS2=71` + `MS3=7`, matching `docs/SPEC_MODULES.md:319` and `FILE_MILESTONE_REGISTRY`).
- **A1 Compliance**: `SakanaAI/ShinkaEvolve` (`Apache-2.0`) and `algorithmicsuperintelligence/openevolve` (`Apache-2.0`) verified and recorded in `docs/references/s3_reference_analysis.md` and `THIRD_PARTY_NOTICES.md`.
- **Blind TDD & Red-Team**: `tests/unit/test_s3_orchestrator.py` (78 tests) committed in `d686e7f` prior to `src/orchestrator/` implementation; `tests/security/test_s3_patch_escape.py` (173 adversarial `R-M9-AST` escape tests) passed.
- **Checks**: `uv run --frozen ruff check src eval_readonly scripts tests` (exit 0), `uv run --frozen mypy --strict src eval_readonly scripts` (exit 0) + `uv run --frozen mypy tests` (exit 0), `audit_consistency.py --stage ms3` (exit 0), `audit_privacy.py --all` (exit 0, 78 scanned, 0 findings), `pytest -m "not hardware and not live_api"` (317 passed).

## MS4 Empirical Verification Evidence

- **Tracked File Count**: `93` (`git ls-files | wc -l`, `MS3=78` + `MS4=15`, matching `docs/SPEC_MODULES.md:320` and `FILE_MILESTONE_REGISTRY`).
- **A1 Compliance**: `GAIR-NLP/ASI-Arch` (`Apache-2.0`) verified and recorded in `docs/references/s1_reference_analysis.md` and `THIRD_PARTY_NOTICES.md`.
- **Blind TDD Order**: `tests/unit/test_s1_outer_and_meta.py` (23 tests) committed in `b7cfa6d` prior to `src/outer/` and `harnesses/` implementation.
- **Checks**: `uv run --frozen ruff check src eval_readonly scripts tests` (exit 0), `uv run --frozen mypy --strict src eval_readonly scripts` (exit 0) + `uv run --frozen mypy tests` (exit 0), `audit_consistency.py --stage ms4` (exit 0), `audit_privacy.py --all` (exit 0, 93 scanned, 0 findings), `pytest -m "not hardware and not live_api"` (340 passed).

## MS5 Empirical Verification Evidence

- **Tracked File Count**: `103` (`git ls-files | wc -l`, `MS4=93` + `MS5=10`, matching `docs/SPEC_MODULES.md:321` and `FILE_MILESTONE_REGISTRY`).
- **A1 Compliance**: `GAIR-NLP/ASI-Arch` (`Apache-2.0`) Cognition Base analysis recorded in `docs/references/s2_reference_analysis.md` and `THIRD_PARTY_NOTICES.md`.
- **Blind TDD & Red-Team**: `tests/unit/test_s2_knowledge_engine.py` (35 tests) committed in `c2dfcfb` prior to `src/knowledge_engine/` implementation; `tests/security/test_s2_temporal_leakage.py` (94 adversarial temporal/concept/FTS5 tests) passed after `FINDING-MS5-SANITIZER-1` remediation in `src/knowledge_engine/diff_sanitizer.py`.
- **Checks**: `uv run --frozen ruff check src eval_readonly scripts tests` (exit 0), `uv run --frozen mypy --strict src eval_readonly scripts` (exit 0) + `uv run --frozen mypy tests` (exit 0), `audit_consistency.py --stage ms5` (exit 0), `audit_privacy.py --all` (exit 0, 103 scanned, 0 findings), `pytest -m "not hardware and not live_api"` (469 passed).

## MS6 Empirical Verification Evidence

- **Tracked File Count**: `121` (`git ls-files | wc -l`, `MS5=103` + `MS6=18`, matching `docs/SPEC_MODULES.md:322` and `FILE_MILESTONE_REGISTRY`).
- **A1 Compliance**: `lyuwenyu/RT-DETR` (`Apache-2.0`) and `facebookresearch/sam2` (`Apache-2.0`) verified and recorded in `docs/references/s5_reference_analysis.md` and `THIRD_PARTY_NOTICES.md` (zero `ultralytics`).
- **Blind TDD & PoC**: `tests/unit/test_s5_track_b.py` (7 tests) and `tests/unit/test_smoke_and_poc_mock.py` (3 tests) committed in `4a74975` prior to Track B & PoC implementation. `smoke_live_check.py --dry-run` (`passed=true`, `$0.10` cap, `64` tokens) and `poc_vertical_slice.py --mock` (`go_nogo="GO"`, `compile_rate=1.0`, `rounds_completed=3`) documented in `docs/POC_VALIDATION_REPORT.md` (`LIVE_POC_DEFERRED_AWAITING_GPU_API`).
- **Manifest Anchor**: Re-signed `eval_readonly/integrity_manifest.sha256` (`02c27e8ee59e5a81db33629505699a915b70c0d0b84aab6c95ea991ed0ef7fcb`) synced to `configs/system.yaml`.
- **Checks**: `uv run --frozen ruff check src tracks eval_readonly scripts tests` (exit 0), `uv run --frozen mypy --strict src tracks eval_readonly scripts` (exit 0) + `uv run --frozen mypy tests` (exit 0), `audit_consistency.py --stage ms6` (exit 0), `audit_privacy.py --all` (exit 0, 121 scanned, 0 findings), `pytest -m "not hardware and not live_api"` (479 passed).

## MS7 Empirical Verification Evidence

- **Tracked File Count**: `139` (`git ls-files | wc -l`, `MS6=121` + `MS7=18`, matching `docs/SPEC_MODULES.md:323` and `FILE_MILESTONE_REGISTRY`).
- **A1 Compliance**: `ggml-org/llama.cpp` (`MIT`) verified and recorded in `docs/references/s4_reference_analysis.md` and `THIRD_PARTY_NOTICES.md`.
- **Blind TDD & CLI Wiring**: `tests/unit/test_s4_track_a.py` (7 tests) and `tests/unit/test_cli_wiring.py` (5 tests) committed in `3ad0304` prior to Track A & CLI implementation (line 234 updated to `evolution_triplets`).
- **Manifest Anchor**: Re-signed `eval_readonly/integrity_manifest.sha256` (`85dc937d33dfe4b731910184a86d2580b42a01a203447a6b5b18a9bb2f0f64d9`) synced to `configs/system.yaml`.
- **Checks**: `uv run --frozen ruff check src tracks eval_readonly scripts tests` (exit 0), `uv run --frozen mypy --strict src tracks eval_readonly scripts` (exit 0, 69 files) + `uv run --frozen mypy tests` (exit 0, 17 files), `audit_consistency.py --stage ms7` (exit 0), `audit_privacy.py --all` (exit 0, 139 scanned, 0 findings), `pytest -m "not hardware and not live_api"` (491 passed).

## MS8 Empirical Verification Evidence

- **Tracked File Count**: `140` (`git ls-files | wc -l`, `MS7=139` + `MS8=1`, matching `docs/SPEC_MODULES.md:324` and `FILE_MILESTONE_REGISTRY`).
- **Edge Matrix & Bounded Rework**: `tests/unit/test_m1_m18_edge_matrix.py` (106 tests across `M1`–`M18` edge & config-sensitivity matrix) uncovered `DEF-MS8-001` (escaped NUL bytes in `src/outer/planner.py`), logged under `ms8` in `## Scope Deviation Log` and fixed in 1 rework cycle.
- **Checks**: `uv run --frozen ruff check src tracks eval_readonly scripts tests` (exit 0), `uv run --frozen mypy --strict src tracks eval_readonly scripts` (exit 0, 69 files) + `uv run --frozen mypy tests` (exit 0, 18 files), `audit_consistency.py --stage ms8` (exit 0), `audit_privacy.py --all` (exit 0, 140 scanned, 0 findings), `pytest -m "not hardware and not live_api"` (597 passed).

## MS9 Empirical Verification Evidence

- **Tracked File Count**: `142` (`git ls-files | wc -l`, `MS8=140` + `MS9=2`, matching `docs/SPEC_MODULES.md:325` and `FILE_MILESTONE_REGISTRY`).
- **Red-Team & Consistency Suites**: `tests/security/test_redteam_guardrails.py` (104 tests across 5 threat classes + full Git history privacy + MIT/Apache-2.0 verification) and `tests/security/test_spec_code_consistency.py` (13 tests automating `.agents/handoff/CONSISTENCY_AUDIT_CHECKLIST.md`).
- **Bounded Rework (`DEF-MS9-001..003`)**: Remediated `sandbox_runner.py` Phase 2 Docker `/inputs` staging, `api_router.py` `base_url` validation, and `redactor.py` URL query secret detection in 1 rework cycle.
- **Checks**: `uv run --frozen ruff check src tracks eval_readonly scripts tests` (exit 0), `uv run --frozen mypy --strict src tracks eval_readonly scripts` (exit 0, 69 files) + `uv run --frozen mypy tests` (exit 0, 20 files), `audit_consistency.py --stage ms9` (exit 0), `audit_privacy.py --all` (exit 0, 142 scanned, 0 findings), `pytest -m "not hardware and not live_api"` (714 passed).

## MS10 Empirical Verification Evidence

- **Tracked File Count**: `143` (`git ls-files | wc -l`, `MS9=142` + `MS10=1`, matching `docs/SPEC_MODULES.md:326` and `FILE_MILESTONE_REGISTRY`).
- **Four-Loop Dual-Layer E2E**: `tests/integration/test_e2e_four_loops.py` (5 comprehensive integration tests) verified L1 (`rsi ingest --drop-post-cutoff` + Layer A/B baselines), L2 (6+ ratchet rounds + 2-phase prediction isolation + per-benchmark refs/cursors + dual-repo crash self-heal), L3 (hyphenated slice FTS5 -> `M12`/`M14` zero-leak feedback), L4 (consecutive `ACCEPT_MERGE` -> `ROLLBACK_REGRESSION` + `COOLDOWN` countdown), and `rsi report` / scripts / `ReproQuadruple` consistency.
- **Checks**: `uv run --frozen ruff check src tracks eval_readonly scripts tests` (exit 0), `uv run --frozen mypy --strict src tracks eval_readonly scripts` (exit 0, 69 files) + `uv run --frozen mypy tests` (exit 0, 21 files), `audit_consistency.py --stage ms10` (exit 0), `audit_privacy.py --all` (exit 0, 143 scanned, 0 findings), `pytest -m "not hardware and not live_api"` (719 passed).

## MS11 Empirical Verification Evidence

- **Tracked File Count**: `150` (`git ls-files | wc -l`, `MS10=143` + `MS11=7`, matching `docs/SPEC_MODULES.md:327` and `FILE_MILESTONE_REGISTRY`).
- **Bilingual Documentation & SVGs**: `scripts/generate_readme_diagrams.py` generated 3 XML/geometry-validated SVGs (`docs/assets/*.svg`); `README.md` & `README.en.md` verified with 1:1 10-section parity (19 headings, 6 code blocks, 0 Advisory Warnings); `PROJECT_READINESS_REPORT.md` finalized.
- **Release Checks**: `ruff check src tracks eval_readonly scripts tests` (exit 0), `mypy --strict src tracks eval_readonly scripts && mypy tests` (exit 0), `audit_consistency.py --stage ms11` (exit 0, 0 errors, 0 warnings), `audit_privacy.py --all` (exit 0, 150 scanned, 0 findings), `verify_readonly_hash.py --verify` (exit 0), `smoke_live_check.py --dry-run` (exit 0), `poc_vertical_slice.py --mock` (exit 0), `pytest -m "not hardware and not live_api" --cov=src --cov=tracks` (719 passed).

