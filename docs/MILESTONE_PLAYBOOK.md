# Milestone Execution Playbook (`docs/MILESTONE_PLAYBOOK.md`)

> Binding milestone-by-milestone execution, verification, red-team test vector, and bilingual release playbook for `MS0`–`MS11`.

---

## 1. Execution & Handoff Protocol

- **Single-Milestone Session Cap**: Execute at most 1 milestone (`MS0`–`MS11`) per session on branch `feat/milestone-X`.
- **Anti-Fitting TDD**: `A3` authors blind tests from `AGENTS.md`, `docs/SPEC_MODULES.md`, and `src/contracts/` BEFORE `A2` implements production code. Run `mypy` signature pre-alignment prior to `pytest` adjudication.
- **Rework Circuit Breaker**: Max 3 logic rework cycles per milestone; halt and issue an Architecture Escalation Report if exceeded.
- **Scope Deviation Log**: Out-of-scope fixes in `MS8`–`MS10` require a defect ticket and a row in `PROGRESS.md` `## Scope Deviation Log` with `milestone == <current_ms>` and non-empty `defect_id`.
- **Local Untracked `HANDOFF.md` 6-Section Schema**:
  1. `Completed Milestone`
  2. `Next Milestone`
  3. `Main HEAD SHA & Tag`
  4. `Remote Sync Status`
  5. `Open Deviations & Deferred Flags`
  6. `Exact Resume Prompt`

---

## 2. Stage-Aware Seven-Gate Verification Matrix

From `MS1` onward, prefix every `uv run` command with `--frozen`.

| Stage | Ruff / Mypy Targets | Allowed Prefixes (`audit_consistency.py`) |
| :--- | :--- | :--- |
| `ms0` | `scripts tests` | `pyproject.toml,uv.lock,.gitignore,.gitattributes,.env.example,AGENTS.md,PROGRESS.md,THIRD_PARTY_NOTICES.md,.agents/roles/,.githooks/,docs/SPEC_MODULES.md,docs/MILESTONE_PLAYBOOK.md,src/__init__.py,tracks/__init__.py,eval_readonly/__init__.py,scripts/,tests/` |
| `ms1` | `src scripts tests` | `configs/,src/contracts/,tests/unit/test_contracts_and_config.py,docs/SPEC_MODULES.md,PROGRESS.md` |
| `ms2` | `src eval_readonly scripts tests` | `docs/references/s6_reference_analysis.md,THIRD_PARTY_NOTICES.md,scripts/verify_readonly_hash.py,src/runtime/,eval_readonly/,configs/system.yaml,tests/unit/test_s6_runtime_and_judge.py,tests/security/test_s6_tamper.py,PROGRESS.md` |
| `ms3` | `src eval_readonly scripts tests` | `docs/references/s3_reference_analysis.md,THIRD_PARTY_NOTICES.md,src/orchestrator/,tests/unit/test_s3_orchestrator.py,tests/security/test_s3_patch_escape.py,PROGRESS.md` |
| `ms4` | `src eval_readonly scripts tests` | `docs/references/s1_reference_analysis.md,THIRD_PARTY_NOTICES.md,src/outer/,harnesses/,tests/unit/test_s1_outer_and_meta.py,PROGRESS.md` |
| `ms5` | `src eval_readonly scripts tests` | `docs/references/s2_reference_analysis.md,THIRD_PARTY_NOTICES.md,src/knowledge_engine/,scripts/ingest_lineage.py,knowledge/,tests/unit/test_s2_knowledge_engine.py,tests/security/test_s2_temporal_leakage.py,PROGRESS.md` |
| `ms6` | `src tracks eval_readonly scripts tests` | `docs/references/s5_reference_analysis.md,THIRD_PARTY_NOTICES.md,tracks/track_b_vision/,eval_readonly/,configs/system.yaml,scripts/smoke_live_check.py,scripts/poc_vertical_slice.py,docs/POC_VALIDATION_REPORT.md,tests/unit/test_s5_track_b.py,tests/unit/test_smoke_and_poc_mock.py,PROGRESS.md` |
| `ms7` | `src tracks eval_readonly scripts tests` | `docs/references/s4_reference_analysis.md,THIRD_PARTY_NOTICES.md,tracks/track_a_llm/,eval_readonly/,configs/system.yaml,src/cli.py,scripts/export_pareto_dashboard.py,tests/unit/test_s4_track_a.py,tests/unit/test_cli_wiring.py,PROGRESS.md` |
| `ms8` | `src tracks eval_readonly scripts tests` | `tests/unit/,PROGRESS.md` |
| `ms9` | `src tracks eval_readonly scripts tests` | `tests/security/,PROGRESS.md` |
| `ms10` | `src tracks eval_readonly scripts tests` | `tests/integration/,PROGRESS.md` |
| `ms11` | `src tracks eval_readonly scripts tests` | `scripts/generate_readme_diagrams.py,docs/assets/,README.md,README.en.md,PROJECT_READINESS_REPORT.md,PROGRESS.md` |

---

## 3. Milestone Acceptance Checkpoints (`MS0`–`MS11`)

- **`MS0`**: Repo initialized with `git init -b main`, anonymous identity, `.gitignore`/`.gitattributes` root commit; 30 tracked files; `audit_consistency.py` & `audit_privacy.py` 100% pure stdlib; `.githooks/{pre-commit,pre-push}` 3-tier Python resolution activated; `A4` verifies lossless specs; private GitHub repo synced (or `REMOTE_PUSH_PENDING`).
- **`MS1`**: 5 YAML configs + 17 `src/contracts/` files (`11` exceptions, `redactor.py`, `schemas/*`, `interfaces/*`); `mypy --strict` passes; frozen signatures synced back to `docs/SPEC_MODULES.md`.
- **`MS2`**: `A1` MIT verification (`karpathy/autoresearch`); S6 (`M16`–`M18`), pure-stdlib judges, polymorphic `ci_mock_{inputs,truth}.jsonl`, `verify_readonly_hash.py --generate` anchor hash synced to `configs/system.yaml`; `A5` tamper tests pass.
- **`MS3`**: `A1` Apache-2.0/MIT verification (`ShinkaEvolve`/`openevolve`/`autoresearch`); S3 (`M8`–`M10`) dual-repo heal, 0-indent AST boundary & `BANNED_IO_METHODS` enforcement, per-benchmark `frontier-<benchmark_id>` ratchet; `A5` escape suite passes.
- **`MS4`**: `A1` Apache-2.0 verification (`ASI-Arch`); S1 (`M1`–`M4`) + `harnesses/` templates; dual-budget retry clamping, `cand-r<rev_id>` isolation, 3-step exit write order, zero-intercept OLS.
- **`MS5`**: `A1` (`ASI-Arch` cognition base); S2 (`M5`–`M7`), `ingest_lineage.py`, `knowledge/seed_lineages/`; fail-closed cutoff & `--drop-post-cutoff` quarantine; `A5` temporal leakage & FTS5 injection tests pass.
- **`MS6`**: `A1` Apache-2.0 verification (`RT-DETR`/`sam2`, zero `ultralytics`); S5 Track B (`M14`–`M15`), `vision_baseline_runner.py`, Layer A/B vision datasets, manifest re-signed; `smoke_live_check.py` (`$0.10` cap, `max_output_tokens=64`) & `poc_vertical_slice.py` (`--mock` 100% pass; `--live` >=70% compile, <=$0.25/round, 0 security violations); `docs/POC_VALIDATION_REPORT.md` Go/No-Go recorded.
- **`MS7`**: `A1` MIT verification (`llama.cpp`); S4 Track A (`M11`–`M13`), `llm_baseline_runner.py`, Layer A/B LLM datasets, manifest re-signed; `src/cli.py` (`rsi verify/ingest/baseline/run/report` + `a`/`b` alias) & `export_pareto_dashboard.py`.
- **`MS8`**: `test_m1_m18_edge_matrix.py` validates all `R-*` edge & config-sensitivity behaviors with coverage report.
- **`MS9`**: Clean-session `A5` (`test_redteam_guardrails.py`: 5 adversarial attack classes + full Git history privacy + 100% MIT/Apache-2.0) & `A4`+`A3` (`test_spec_code_consistency.py`: `R-AUDIT-1..7` & 5-layer guardrails) -> `REVIEW_VERDICT.json` (`APPROVE`).
- **`MS10`**: `test_e2e_four_loops.py` end-to-end L1–L4 integration across Layer A + Layer B, dual-repo crash recovery, zero-truth slice feedback, paired A/B OLS, and repro quadruple verification.
- **`MS11`**: `A6` generates 3 XML-validated SVGs + 1:1 bilingual `README.md` and `README.en.md` (10 matched sections, top cross-links, sanitized `<REPO_ROOT>` outputs, no literal banned uppercase placeholder markers); `A0` writes `PROJECT_READINESS_REPORT.md`; full 8-command release gate passes; tag `milestone-11-verified` & `v1.0.0-l4-rsi-ready`.

---

## 4. Red-Team Vector Matrix (`MS2`, `MS3`, `MS5`, `MS9`)

1. **`R-M9-AST` Escape Vectors**: unclosed triple-quote swallow, same-line comment smuggling, in-block dedent escape, compound statement spanning boundary lines, generator/coroutine/traceback frame introspection (`gi_frame`, `f_globals`), I/O method attribute aliasing (`fn = torch.load`, `map(np.savez, ...)`), `getattr`/`hasattr`/`type` with keywords or `*args` unpacking or banned names, re-export imports, `global`/`nonlocal`/`del`/`async def`, `__del__`/dunder subscript.
2. **`R-M16-SANDBOX` & `R-M18-LEDGER` Vectors**: symlinked or FIFO `predictions.jsonl`, `>20MB` predictions, forged `sample_id`, `--train-data` pointing into `eval_readonly/`, `live_gpu` missing NVML, manifest tampering, `prune_non_frontier_artifacts` path traversal or root deletion, env var secret leakage.
3. **`R-M1-COST` & `R-M4-EGRESS` Vectors**: API key in URL query, HTTP error echoing secrets, malformed/empty HTTP 200 bypassing budget or logging `$0`, retry bypassing pre-flight upper-bound cap, raw samples or ground truth in outbound payload.
4. **`R-M6-TIME` & `R-M7-FTS` Vectors**: post-cutoff or malformed/missing dates, obfuscated leak terms, FTS5 operator/hyphen/colon syntax injection.
5. **`R-PRIV-1..5` Vectors**: secret prefixes, host paths across OSes, non-whitelisted commit/tag/trailer `Co-Authored-By` emails, Git symlinks, oversized tracked files.

---

## 5. Bilingual README 10-Section Parity Template (`MS11`)

Both `README.md` and `README.en.md` start with `[简体中文](./README.md) | [English](./README.en.md)` and mirror these 10 sections 1:1:
1. Project Overview & Four Core Development Requirements
2. Architecture Overview (`docs/assets/architecture_overview.svg`, ADR-001, Five-Layer Matrix)
3. Dual-Track Asymmetric Co-Evolution & Axis-Lock Design (`M11`–`M15`)
4. Four Closed Loops (`docs/assets/four_loops_workflow.svg`) & Zero-Intercept OLS L4 Meta-Evolution
5. Security, Privacy & Isolation Boundaries (`docs/assets/permission_boundaries.svg`)
6. Dual-Layer Anti-Contamination Scientific Benchmark (Layer A vs. Layer B)
7. Repository Layout (150 files) & Naming Conventions
8. 5-Minute CPU Quickstart (`--mock`, sanitized `<REPO_ROOT>` outputs)
9. Single-GPU & Live API Production Guide
10. Open-Source Compliance (`MIT` / `Apache-2.0`) & Verification Status
