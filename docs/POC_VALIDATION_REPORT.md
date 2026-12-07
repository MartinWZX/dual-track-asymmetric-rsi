# PoC Validation Report (`docs/POC_VALIDATION_REPORT.md`)

> Milestone `MS6` Offline PoC & `PS2b` Live RTX 5070 Ti + Local CLI (`agy`) Quantitative Go/No-Go Decision Report (`A0` Lead Orchestrator).

---

## 1. Environment & Execution Status

- **Hardware Probe**: `nvidia-smi -L` detected `NVIDIA GeForce RTX 5070 Ti` (`GPU-5eea71b4-c4da-71f7-0ec0-9856b95a851b`); `PS2b` installed `[gpu]` extras via `uv sync --frozen --extra gpu` (`torch 2.15.0+cu132`, `onnx 1.23.2`, `pynvml 13.0.1` / `nvidia-ml-py 13.615.71`, zero `ultralytics`).
- **Live Provider (`PS2b`)**: Authenticated local CLI `agy` (`1.5.25`, `subscription_local_cli`, `$0.00` metered API cost) verified end-to-end (`OPENAI_API_KEY` / `ANTHROPIC_API_KEY` remain unset; live cloud API remains optional).
- **Live PoC Status (`PS2b`)**: **GO (`LIVE_VERIFIED`)** — Track B live vertical slice (`--live --provider local_cli --cli-agent agy --max-cli-calls 12 --sandbox-mode subprocess_pgroup`) and `@pytest.mark.hardware` CUDA/NVML/ONNX checks passed; `DOCKER_LIVE_RUN_DEFERRED` remains noted where Docker daemon socket is unavailable.
- **Deterministic Mock & Dry-Run Status (`MS6`)**: **GO** (`100%` of offline Go/No-Go criteria passed).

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

## 4. `PS2b` Live GPU & Local CLI (`agy`) Verification

### 4.1 Live Smoke Check (`scripts/smoke_live_check.py --provider local_cli --cli-agent agy`)

| Metric / Probe | Observed Value | Threshold / Requirement | Status |
| :--- | :--- | :--- | :--- |
| `dry_run` | `false` | Live `local_cli` (`agy`) + live NVML | PASS |
| `provider` / `cli_agent` | `local_cli` / `agy` | Authenticated local CLI (`1.5.25`) | PASS |
| `cli_calls_used` | `1` | `<= 2` (`max_cli_calls_per_run`) | PASS |
| `run_spent_usd` | `$0.0` | `<= $0.10` (`subscription_local_cli`) | PASS |
| `nvml_available` / `vram_scope` | `true` / `device_fallback` | Non-mock NVML telemetry active | PASS |
| `peak_vram_mb` | `1865.65625` | RTX 5070 Ti NVML read (`> 0`) | PASS |
| `redaction_ok` / `terminate_process_tree_ok` | `true` / `true` | Secrets redacted & tree kill verified | PASS |

### 4.2 Live Track B Vertical Slice PoC (`scripts/poc_vertical_slice.py --live --provider local_cli --cli-agent agy --max-cli-calls 12 --sandbox-mode subprocess_pgroup`)

Executed 3 live end-to-end rounds on `track_b` (`ci_mock_b`) inside an isolated `TemporaryDirectory` using real un-overridden proposals from `agy` (`local-cli/agy`):

| Quantitative Gate | Observed Value | Criterion | Status |
| :--- | :--- | :--- | :--- |
| `rounds_completed` | `3` | `>= 3` rounds | PASS |
| `compile_rate` | `1.0` (`100%`) | `>= 0.70` (`3/3` valid `M9` AST edits) | PASS |
| `cli_calls_used` | `3` | `<= 12` (`0` schema retries needed) | PASS |
| `run_spent_usd` | `$0.0` | `<= $1.00` cap | PASS |
| `unoverridden_model_edit_ok` | `true` | Real model edits applied unmodified | PASS |
| `rollback_ok` | `true` | Invalid AST patch & A/B regression rolled back | PASS |
| `two_phase_ok` | `true` | Phase 1 train -> artifact dir -> Phase 2 infer | PASS |
| `s2_injection_ok` | `true` | Sanitized S2 triplets injected into planner | PASS |
| `score_sensitivity_ok` | `true` | Real model edits shift `primary_score` | PASS |
| `baseline_score` | `0.596810` | Reference `vision_baseline_runner.py` score | RECORDED |
| `anchor_score` | `0.606618` | Initial Track B score before round edits | RECORDED |
| `round_1_score` / `valid` | `0.607559` / `true` | `~59.52` effective FPS | PASS |
| `round_2_score` / `valid` | `0.606805` / `true` | `~59.44` effective FPS | PASS |
| `round_3_score` / `valid` | `0.620993` / `true` | `~59.59` effective FPS (`+0.014375` vs anchor) | PASS |
| `go_nogo` | **`GO`** | All live quantitative criteria satisfied | **GO** |

---

## 5. Final Go/No-Go Decision

- **Offline / CI Architecture Gate (`MS6`–`PS1`)**: **GO** — All 4 loops (`L1`–`L4`) verified end-to-end with zero `R-AUDIT-6` violations and intact `eval_readonly/integrity_manifest.sha256` (`85dc937d33dfe4b731910184a86d2580b42a01a203447a6b5b18a9bb2f0f64d9`).
- **Live RTX 5070 Ti GPU + Local CLI (`agy`) Gate (`PS2b`)**: **GO (`v1.1.0-live-verified`)** — `[gpu]` dependencies (`torch 2.15.0+cu132`, `onnx 1.23.2`, `pynvml 13.0.1`), non-mock Track B ONNX export, `live_gpu` NVML telemetry, live `agy` smoke check, and 3-round live vertical slice (`compile_rate=1.0`, `go_nogo="GO"`) all passed. Live Docker daemon runs remain noted as `DOCKER_LIVE_RUN_DEFERRED` where `docker.sock` is unavailable.
