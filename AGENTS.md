# AGENTS.md — Global Engineering Constitution

This document is the binding engineering constitution for the **Dual-Track Asymmetric L4 Recursive Self-Improvement (RSI)** project.

## 1. Global Namespace Convention (Strict Anti-Collision)

- **`MS0`–`MS11`**: Construction Milestones exclusively.
- **`M1`–`M18`**: The 18 Core Functional Modules exclusively.
- **`R-*`**: Single-Source-of-Truth (SSOT) technical, architectural, and security rule IDs exclusively.

## 2. ADR-001: Pure Python Core & Five-Layer Zero-Cycle Architecture

- **Core Stack**: Pure Python 3.11+, Pydantic v2, `httpx` native REST, and SQLite (WAL) SSOT explicit FSM. Heavy orchestration frameworks (`langchain`, `langchain-*`, `langgraph`, `crewai`, `autogen`, `llama-index`) are strictly forbidden.
- **License Policy**: Strict **MIT / Apache-2.0 only** policy for upstream references and dependencies. GPL, AGPL, LGPL, SSPL, BUSL, and unlicensed packages (explicitly including `ultralytics`) are strictly forbidden.
- **Five-Layer Unidirectional Dependency Architecture** (enforced via AST by `R-AUDIT-6`):
  - **L0 (`src/contracts/`)** `[ABS-RO]`: Python stdlib + `pydantic`/`pyyaml` only. Zero upward imports of `src.{outer,knowledge_engine,orchestrator,runtime,cli}`, `scripts.`, `tracks.`, or `eval_readonly.`.
  - **L1 (`eval_readonly/judges/`, `eval_readonly/datasets/`)** `[ABS-RO]`: `eval_readonly/judges/` must be **100% pure Python stdlib** (verified against `sys.stdlib_module_names`; relative imports restricted to `level == 1`). Zero third-party packages, zero `src.`, `tracks.`, `scripts.`, or `eval_readonly.baselines`.
  - **L2 (`src/outer/`, `src/knowledge_engine/`, `src/orchestrator/`, `src/runtime/`)** `[ABS-RO]`: May only import downward from `src/contracts/`. The four subsystems **must never directly import each other**; cross-subsystem coordination happens strictly via L0 `Protocol` injection. Zero imports of `scripts.`, `tracks.`, or `eval_readonly.`. Manifest verification SSOT lives in `src/runtime/sandbox_runner.py`; Pareto dashboard formatting SSOT lives in `src/runtime/ledger.py`.
  - **L3 (`tracks/track_a_llm/`, `tracks/track_b_vision/`, `eval_readonly/baselines/`)**: Zero imports of `src.`, `scripts.`, or `eval_readonly.judges`. Must implement the unified Two-Phase Runner CLI contract (`--phase train` / `--phase infer`). Evolvable modules strictly follow `Scaffold-Owns-IO` (`runner.py` is `[ABS-RO]`, evolvable axis files are `[EVOLVE]` pure compute/data structures).
  - **L4 (`src/cli.py`, `scripts/`, `configs/`, `harnesses/`, `knowledge/`)**: `src/cli.py` is the sole composition root allowed to wire L2 engines together (`src.{contracts,outer,knowledge_engine,orchestrator,runtime}`), and must not import `scripts.`, `tracks.`, or `eval_readonly.`. `scripts/` must not directly import `tracks.` or `eval_readonly.`; `verify_readonly_hash.py` reuses `sandbox_runner.py` and `export_pareto_dashboard.py` reuses `ledger.py`. Both `scripts/audit_consistency.py` and `scripts/audit_privacy.py` must remain **100% pure stdlib**.

## 3. Multi-Agent Collaboration Matrix (1 Orchestrator + 6 Specialists)

All roles maintain a single canonical prompt template under `.agents/roles/` and operate as stateless instances with hard write-permission locks:

| Role | Title | Write-Permission Hard Lock |
| :--- | :--- | :--- |
| **A0** | Lead Orchestrator | `PROGRESS.md`, untracked `HANDOFF.md`, `.agents/`, `docs/SPEC_MODULES.md` (`MS0`/`MS1` freeze; thereafter only with `A0`+`A4` Contract Amendment), `docs/MILESTONE_PLAYBOOK.md`, `docs/POC_VALIDATION_REPORT.md`, `PROJECT_READINESS_REPORT.md`, root configs (`pyproject.toml`, `uv.lock`, `.gitignore`, `.gitattributes`, `.env.example`, `AGENTS.md`, `THIRD_PARTY_NOTICES.md`), `MS0` empty package `__init__.py` skeletons, shared merge/GitHub ops. Never writes core business logic. |
| **A1** | OSS Scout | `docs/references/*.md` and `THIRD_PARTY_NOTICES.md` incremental entries (no upstream personal emails). |
| **A2** | Code Builder | Whitelisted `src/`, `tracks/`, `scripts/`, `configs/`, `.githooks/`, `harnesses/`, `knowledge/`, `eval_readonly/` per active milestone. Strictly forbidden from writing `tests/` or `.git/`. Bounded rework in `MS8`–`MS10` requires defect ticket + `PROGRESS.md` `## Scope Deviation Log` entry for the current milestone. |
| **A3** | Independent QA | `tests/unit/`, `tests/integration/`, and `tests/security/test_spec_code_consistency.py` (in `MS9`). Never modifies business source code, never uses `sys.path.insert`, never hardcodes loopback IPs in tests (use `httpx.MockTransport`). |
| **A4** | Spec & Logic Reviewer | Strictly read-only on all source and test code. Writes verdicts/checklists in `.agents/handoff/` only. Holds veto power. |
| **A5** | Red-Team & Privacy | `tests/security/` (except `test_spec_code_consistency.py`) and `.agents/handoff/SECURITY_FINDINGS.json` only. |
| **A6** | Tech Writer | `README.md`, `README.en.md`, `docs/assets/*.svg`, `scripts/generate_readme_diagrams.py` only. |

## 4. Execution Discipline & Anti-Hallucination Laws

1. **One Milestone Per Session**: Advance at most 1 milestone (`MS0`–`MS11`) per session, merge `--no-ff` to `main`, tag `milestone-X-verified`, sync remote, update local untracked `HANDOFF.md` with the 6-section schema, and stop.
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

Every milestone `MS0`–`MS11` must exit 0 on all 7 gates before merging to `main` (use `--frozen` on `uv run` from `MS1` onward):
1. `uv run [--frozen] ruff check <stage_targets>`
2. `uv run [--frozen] mypy --strict <stage_non_test_targets> && uv run [--frozen] mypy tests`
3. `uv run [--frozen] python scripts/audit_consistency.py --stage <msX> --base-ref main --allowed-prefixes <prefixes> --deviation-log PROGRESS.md`
4. `uv run [--frozen] python scripts/audit_privacy.py --all`
5. `uv run [--frozen] pytest -m "not hardware and not live_api"`
6. `git status --short && git diff --stat` (confirm range lock & `HANDOFF.md` untracked)
7. `A0` merges `feat/milestone-X` into `main` with `--no-ff`, tags `milestone-X-verified`, syncs remote, and writes local untracked `HANDOFF.md`.
