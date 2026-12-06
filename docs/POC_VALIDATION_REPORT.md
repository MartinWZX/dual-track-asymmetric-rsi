# PoC Validation Report (`docs/POC_VALIDATION_REPORT.md`)

> Milestone `MS6` Early Vertical Slice & Quantitative Go/No-Go Decision Report (`A0` Lead Orchestrator).

---

## 1. Environment & Execution Status

- **Hardware Probe**: `nvidia-smi -L` detected `NVIDIA GeForce RTX 5070 Ti`; `[gpu]` optional dependencies (`torch`, `onnx`, `pynvml`) are not installed in the CPU-only CI virtual environment (`uv sync --frozen --no-extra gpu`).
- **Cloud API Credentials**: `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` are unset in the offline CI environment.
- **Live PoC Status**: `LIVE_POC_DEFERRED_AWAITING_GPU_API` (live GPU + live cloud API vertical slice deferred until GPU extra packages and live API credentials are provisioned).
- **Deterministic Mock & Dry-Run Status**: **GO** (`100%` of offline Go/No-Go criteria passed).

---

## 2. Smoke Check (`scripts/smoke_live_check.py --dry-run`)

| Metric / Probe | Observed Value | Threshold / Requirement | Status |
| :--- | :--- | :--- | :--- |
| `dry_run` | `true` | Deterministic mock router | PASS |
| `run_budget_usd` | `$0.10` | `<= $0.10` hard cap | PASS |
| `run_spent_usd` | `$0.000124` | `<= run_budget_usd` | PASS |
| `max_output_tokens` | `64` | `== 64` | PASS |
| `redaction_ok` | `true` | Secrets redacted in errors/logs | PASS |
| `terminate_process_tree_ok` | `true` | Cross-platform process-tree kill | PASS |

---

## 3. Track B Vertical Slice PoC (`scripts/poc_vertical_slice.py --mock`)

Executed 3 end-to-end rounds on `track_b` (`ci_mock_b`) inside an isolated `TemporaryDirectory` using `OrchestratorScheduler`, `PatchEngine`, `IslandRatchet`, `SandboxRunner`, `JudgeAdapter`, `SqliteLedger`, `HarnessRegistry`, `CloudPlanner`, `ApiRouter` (`mock-coding`), and `KnowledgeRetriever` (`S2`):

| Quantitative Gate | Observed Value | Criterion | Status |
| :--- | :--- | :--- | :--- |
| `rounds_completed` | `3` | `>= 3` rounds | PASS |
| `compile_rate` | `1.0` (`100%`) | `>= 0.70` (`--mock` requires `1.0`) | PASS |
| `rollback_ok` | `true` | Invalid AST patch blocked & rolled back | PASS |
| `two_phase_ok` | `true` | Phase 1 train -> artifact dir -> Phase 2 infer | PASS |
| `s2_injection_ok` | `true` | Sanitized S2 triplets injected into planner | PASS |
| `score_sensitivity_ok` | `true` | Valid axis mutation alters `primary_score` | PASS |
| `baseline_score` | `0.593119` | Reference `vision_baseline_runner.py` score | RECORDED |
| `anchor_score` | `0.606618` | Initial Track B score before round edits | RECORDED |
| `round_1_score` / `valid` | `0.606895` / `true` | Strictly valid (`~59.66` effective FPS) | PASS |
| `round_2_score` / `valid` | `0.606400` / `true` | Strictly valid (`~59.45` effective FPS) | PASS |
| `round_3_score` / `valid` | `0.580839` / `true` | Strictly valid (`~59.63` effective FPS) | PASS |
| `go_nogo` | **`GO`** | All criteria satisfied | **GO** |

---

## 4. Go/No-Go Decision

- **Offline / CI Architecture Gate**: **GO** — All 4 loops (`L1` baseline calibration, `L2` two-phase isolated sandbox + AST patch + git island ratchet, `L3` S2 failure-slice retrieval injection, `L4` harness registry + budget-capped router) operate end-to-end with zero `R-AUDIT-6` violations and zero `eval_readonly/` tampering (`02c27e8ee59e5a81db33629505699a915b70c0d0b84aab6c95ea991ed0ef7fcb`).
- **Live GPU / Live API Gate**: `LIVE_POC_DEFERRED_AWAITING_GPU_API` — Re-run `uv run --frozen python scripts/smoke_live_check.py` and `uv run --frozen python scripts/poc_vertical_slice.py --live --max-cost-usd 1.0` once `[gpu]` dependencies and live API credentials are enabled.
