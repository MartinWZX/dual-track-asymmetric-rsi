# AGENTS.md — Global Engineering Constitution

This document is the binding engineering constitution for the **Dual-Track Asymmetric L4 Recursive Self-Improvement (RSI)** project.

## 1. Global Namespace Convention (Strict Anti-Collision)

- **`MS0`–`MS16`**: Construction Milestones exclusively (`MS0`–`MS11` core RSI + readiness; `MS12`–`MS16` FastAPI control plane, React web console, E2E/security verification, container deployment & CI).
- **`M1`–`M27`**: Functional Modules exclusively (`M1`–`M18` Core RSI Modules; `M19`–`M22` FastAPI Control Plane; `M23`–`M25` Web Console; `M26` Multi-Service Deployment; `M27` Extended CI Workflows).
- **`R-*`**: Single-Source-of-Truth (SSOT) technical, architectural, and security rule IDs exclusively (`R-M*`, `R-AUDIT-*`, `R-PRIV-*`, `R-API-1`–`R-API-8`, `R-FE-1`–`R-FE-8`, `R-E2E-1`–`R-E2E-4`, `R-DEPLOY-1`–`R-DEPLOY-6`, `R-CI-1`–`R-CI-6`).

## 2. ADR-001: Pure Python Core & Five-Layer Zero-Cycle Architecture

- **Core Stack**: Pure Python 3.11+, Pydantic v2, `httpx` native REST, FastAPI >= 0.115 / Uvicorn >= 0.30 (pure Python, no `[standard]`), and SQLite (WAL) SSOT explicit FSM. Heavy orchestration frameworks (`langchain`, `langchain-*`, `langgraph`, `crewai`, `autogen`, `llama-index`) are strictly forbidden.
- **License Policy**: Strict **MIT / Apache-2.0 / BSD / ISC** policy for project licensing and direct dependencies (`THIRD_PARTY_NOTICES.md`). GPL, AGPL, LGPL, SSPL, BUSL, and unlicensed packages (explicitly including `ultralytics`) are strictly forbidden. Frontend transitive lockfile trees (`frontend/package-lock.json`) additionally permit build-time `MPL-2.0`, `0BSD`, `CC-BY-4.0`, and `Unlicense` while forbidding all copyleft.
- **Five-Layer Unidirectional Dependency Architecture** (enforced via AST by `R-AUDIT-6`):
  - **L0 (`src/contracts/`)** `[ABS-RO]`: Python stdlib + `pydantic`/`pyyaml` only. Zero upward imports of `src.{outer,knowledge_engine,orchestrator,runtime,cli,api}`, `scripts.`, `tracks.`, or `eval_readonly.`.
  - **L1 (`eval_readonly/judges/`, `eval_readonly/datasets/`)** `[ABS-RO]`: `eval_readonly/judges/` must be **100% pure Python stdlib** (verified against `sys.stdlib_module_names`; relative imports restricted to `level == 1`). Zero third-party packages, zero `src.`, `tracks.`, `scripts.`, or `eval_readonly.baselines`.
  - **L2 (`src/outer/`, `src/knowledge_engine/`, `src/orchestrator/`, `src/runtime/`)** `[ABS-RO]`: May only import downward from `src/contracts/`. The four subsystems **must never directly import each other**; cross-subsystem coordination happens strictly via L0 `Protocol` injection. Zero imports of `src.api`, `src.cli`, `scripts.`, `tracks.`, or `eval_readonly.`. Manifest verification SSOT lives in `src/runtime/sandbox_runner.py`; Pareto dashboard formatting SSOT lives in `src/runtime/ledger.py`.
  - **L3 (`tracks/track_a_llm/`, `tracks/track_b_vision/`, `eval_readonly/baselines/`)**: Zero imports of `src.`, `scripts.`, or `eval_readonly.judges`. Must implement the unified Two-Phase Runner CLI contract (`--phase train` / `--phase infer`). Evolvable modules strictly follow `Scaffold-Owns-IO` (`runner.py` is `[ABS-RO]`, evolvable axis files are `[EVOLVE]` pure compute/data structures).
  - **L4 (`src/cli.py`, `src/api/`, `scripts/`, `configs/`, `harnesses/`, `knowledge/`, `deploy/`, `frontend/`)**: `src/cli.py` and `src/api/` are the sole composition roots allowed to wire L2 engines together (`src.{contracts,outer,knowledge_engine,orchestrator,runtime}`); `src/api/` must not import `src.cli`, `scripts.`, `tracks.`, or `eval_readonly.`, and `src/cli.py` must not import `scripts.`, `tracks.`, or `eval_readonly.`. `scripts/` must not directly import `tracks.` or `eval_readonly.`; `verify_readonly_hash.py` reuses `sandbox_runner.py` and `export_pareto_dashboard.py` reuses `ledger.py`. `scripts/audit_consistency.py`, `scripts/audit_privacy.py`, `scripts/run_e2e_stack.py`, and `scripts/smoke_deploy_check.py` must remain **100% pure stdlib**.

## 3. Multi-Agent Collaboration Matrix (1 Orchestrator + 6 Specialists)

All roles maintain a single canonical prompt template under `.agents/roles/` and operate as stateless instances with hard write-permission locks:

| Role | Title | Write-Permission Hard Lock |
| :--- | :--- | :--- |
| **A0** | Lead Orchestrator | `PROGRESS.md`, untracked `HANDOFF.md`, `.agents/`, `docs/SPEC_MODULES.md` (`MS0`/`MS1` freeze; thereafter only with `A0`+`A4` Contract Amendment), `docs/MILESTONE_PLAYBOOK.md`, `docs/POC_VALIDATION_REPORT.md`, `PROJECT_READINESS_REPORT.md`, root configs (`pyproject.toml`, `uv.lock`, `.gitignore`, `.gitattributes`, `.env.example`, `AGENTS.md`), `MS0` empty package `__init__.py` skeletons, shared merge/GitHub ops. Never writes core business logic. |
| **A1** | OSS Scout | License & dependency compliance audits (strictly MIT / Apache-2.0; zero copyleft/`ultralytics`, no personal emails). |
| **A2** | Code Builder | Whitelisted `src/`, `tracks/`, `scripts/`, `configs/`, `.githooks/`, `harnesses/`, `knowledge/`, `eval_readonly/` per active milestone. Strictly forbidden from writing `tests/` or `.git/`. Bounded rework in `MS8`–`MS10` requires defect ticket + `PROGRESS.md` `## Scope Deviation Log` entry for the current milestone. |
| **A3** | Independent QA | `tests/unit/`, `tests/integration/`, and `tests/security/test_spec_code_consistency.py` (in `MS9`). Never modifies business source code, never uses `sys.path.insert`, never hardcodes loopback IPs in tests (use `httpx.MockTransport`). |
| **A4** | Spec & Logic Reviewer | Strictly read-only on all source and test code. Writes verdicts/checklists in `.agents/handoff/` only. Holds veto power. |
| **A5** | Red-Team & Privacy | `tests/security/` (except `test_spec_code_consistency.py`) and `.agents/handoff/SECURITY_FINDINGS.json` only. |
| **A6** | Tech Writer | `README.md`, `README.en.md`, `docs/assets/*.svg`, `scripts/generate_readme_diagrams.py` only. |

## 4. Execution Discipline & Anti-Hallucination Laws

1. **One Milestone Per Session**: Advance at most 1 milestone (`MS0`–`MS16`) per session, merge `--no-ff` to `main`, sync remote (and tag `milestone-X-verified` only when explicitly authorized for `MS0`–`MS11`), update local untracked `HANDOFF.md` with the 6-section schema, and stop.
2. **Physical Anti-Fitting TDD**: Always author `A3` blind tests from specs/contracts BEFORE `A2` writes implementation (or concurrently in isolated contexts). Run `mypy` pre-alignment before `pytest` adjudication. Max 3 logic rework cycles per milestone before halting for architectural escalation.
3. **Commit & Metadata Hygiene**:
   - Repository `user.email` and all Commit/Tag/trailer emails must match the strict whitelist: `*@users.noreply.github.com`, `*@*.invalid`, or `*@example.com`.
   - **Strictly forbidden**: injecting any non-whitelisted `Co-Authored-By` trailer (or any personal/tool email) in commit messages.
   - All text files use LF (`eol=lf`). `.githooks/pre-commit` and `.githooks/pre-push` are activated via `git config core.hooksPath .githooks`.
4. **Zero-Hallucination Rules**:
   - No stubs, `pass`, `...`, `raise NotImplementedError`, or comment/docstring `TODO`/`FIXME`/`TBD`/`PLACEHOLDER` in concrete functions.
   - No unused dummy parameters (`# audit: ignore[unused-arg] reason=<reason>` requires `A4` approval).
   - No empty or tautological assertions in `tests/`.
   - All terminal paths pasted into docs must be sanitized to `<REPO_ROOT>` without username or hostname.

## 5. Stage-Aware Seven-Gate Closeout Checklist

Every milestone `MS0`–`MS16` must exit 0 on all 7 gates before merging to `main` (use `--frozen` on `uv run` from `MS1` onward):
1. `uv run [--frozen] ruff check <stage_targets>`
2. `uv run [--frozen] mypy --strict <stage_non_test_targets> && uv run [--frozen] mypy tests`
3. `uv run [--frozen] python scripts/audit_consistency.py --stage <msX> --base-ref main --allowed-prefixes <prefixes> --deviation-log PROGRESS.md`
4. `uv run [--frozen] python scripts/audit_privacy.py --all`
5. `uv run [--frozen] pytest -m "not hardware and not live_api"`
6. `git status --short && git diff --stat` (confirm range lock & `HANDOFF.md` untracked)
7. `A0` merges `feat/milestone-X` into `main` with `--no-ff`, tags `milestone-X-verified`, syncs remote, and writes local untracked `HANDOFF.md`.
