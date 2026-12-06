# Project Progress & Empirical Ledger (`PROGRESS.md`)

> Single source of milestone verification evidence. Every claim must cite verified command exit codes, pytest node counts, `file:line` references, or Git SHAs.

## Milestone Status Summary

| Milestone | Status | Branch | Tag | Main HEAD SHA | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `MS0` | `VERIFIED` | `feat/milestone-0` | `milestone-0-verified` | `f17329f` | 30 tracked files; 23/23 blind unit tests passed; 0 lint/mypy/audit/privacy findings |
| `MS1` | `VERIFIED` | `feat/milestone-1` | `milestone-1-verified` | *(pending merge)* | 53 tracked files (+23); 34/34 unit tests passed; 0 lint/mypy/audit/privacy findings |
| `MS2` | `PENDING` | — | — | — | S6 runtime, pure-stdlib judges, 5-table ledger (`M16`–`M18`) |
| `MS3` | `PENDING` | — | — | — | S3 scheduler, AST patch engine, island ratchet (`M8`–`M10`) |
| `MS4` | `PENDING` | — | — | — | S1 cloud gateway & L4 paired A/B OLS (`M1`–`M4`) |
| `MS5` | `PENDING` | — | — | — | S2 genealogy knowledge engine (`M5`–`M7`) |
| `MS6` | `PENDING` | — | — | — | S5 Track B vision & vertical-slice PoC (`M14`–`M15`) |
| `MS7` | `PENDING` | — | — | — | S4 Track A LLM & unified CLI (`M11`–`M13`) |
| `MS8` | `PENDING` | — | — | — | Full `M1`–`M18` edge & sensitivity matrix |
| `MS9` | `PENDING` | — | — | — | Independent adversarial red-team & consistency audit |
| `MS10` | `PENDING` | — | — | — | Dual-layer E2E four-loop integration verification |
| `MS11` | `PENDING` | — | — | — | Bilingual README, SVGs, readiness report & release |

## Scope Deviation Log

| milestone | file_path | defect_id | reason |
| :--- | :--- | :--- | :--- |
| `ms1` | `tests/unit/test_audit_and_privacy.py` | `DEF-MS1-001` | Add missing blank line between third-party `pytest` and first-party `scripts` import (`ruff` `I001`) so Gate 1 `ruff check src scripts tests` exits 0. |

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

