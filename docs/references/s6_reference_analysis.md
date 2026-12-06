# S6 Reference Analysis: Runtime, Sandbox, External Telemetry & Pure-Stdlib Evaluation

- **Target Subsystem**: `S6` (`M16`–`M18`: `src/runtime/hardware_monitor.py`, `src/runtime/sandbox_runner.py`, `src/runtime/judge_adapter.py`, `src/runtime/ledger.py`, `eval_readonly/judges/pareto_scorer.py`, `eval_readonly/judges/track_a_judge.py`, `eval_readonly/judges/track_b_judge.py`, `scripts/verify_readonly_hash.py`)
- **Upstream Reference**: `karpathy/autoresearch` (`https://github.com/karpathy/autoresearch`)
- **SPDX License**: `MIT`
- **License Verification Record**:
  - `gh api repos/karpathy/autoresearch/license` returned HTTP 404 (`license: null` in repository metadata) because the upstream repository does not include a standalone `LICENSE` file in its root tree.
  - Upstream `README.md` (`## License`) explicitly declares `MIT`. No conflicting or copyleft license text exists in the repository.
- **Copyright Holder(s) & Year**: Andrej Karpathy (`karpathy`), `2026` (from repository ownership and `2026-03-06` repository creation metadata; personal email addresses intentionally omitted).
- **Clean-Room Boundary**: This document extracts architectural patterns only. Zero upstream source code is copied into `<REPO_ROOT>`.

---

## 1. Upstream Architectural Summary (`karpathy/autoresearch`)

`karpathy/autoresearch` demonstrates an autonomous single-GPU experimentation loop built around three strict role-separated files:

1. **Immutable Harness (`prepare.py`)**: Fixes global experiment constants (`MAX_SEQ_LEN`, `TIME_BUDGET`, `EVAL_TOKENS`), deterministic validation shard pinning, and the ground-truth evaluation function (`evaluate_bpb`). The autonomous agent is prohibited from editing this file.
2. **Single Mutable Experiment Target (`train.py`)**: Contains the model, optimizer, and training loop. Runs for a fixed wall-clock training budget (`TIME_BUDGET = 300` seconds, excluding startup/compilation warmup steps), includes a fast-fail NaN/divergence abort (`train_loss > 100`), and emits structured terminal telemetry (`val_bpb`, `training_seconds`, `total_seconds`, `peak_vram_mb`).
3. **Agent Control Protocol (`program.md`) & Append-Only Log (`results.tsv`)**: Instructs the agent to commit each hypothesis, run `uv run train.py` with bounded external timeout, extract `val_bpb` and `peak_vram_mb`, classify each run (`keep`, `discard`, `crash`), and advance or reset the Git branch accordingly.

---

## 2. Clean-Room Patterns Mapped to S6 (`M16`–`M18`)

### 2.1 Fixed Wall-Clock Training Budget & External Timing (`M16`)

- **Upstream Pattern**: Fixing wall-clock training time (`TIME_BUDGET`) normalizes comparisons across diverse model depths, batch sizes, and optimizer changes, while external process timeouts guard against hangs.
- **S6 Adaptation**:
  - Instead of relying solely on in-script timers inside mutable candidate code, `src/runtime/hardware_monitor.py` and `src/runtime/sandbox_runner.py` enforce external wall-clock caps (`sandbox_train_timeout_sec` and `sandbox_infer_timeout_sec` in `configs/system.yaml`) via `time.perf_counter()` (`max(elapsed_sec, 1e-3)`).
  - Timeout violations trigger deterministic cross-platform process-tree termination (`terminate_process_tree`) and record `timed_out=True` in `HardwareTelemetry` (`src/contracts/schemas/eval_report.py`), preventing runaway or stalled candidate processes from consuming host resources.

### 2.2 Process Isolation & Minimal Execution Surface (`M16`)

- **Upstream Pattern**: Restricting agent edits to a single file (`train.py`) while forbidding dependency additions (`pyproject.toml`) or harness modifications (`prepare.py`).
- **S6 Adaptation**:
  - `src/runtime/sandbox_runner.py` strengthens file-convention discipline into process and filesystem isolation using two-phase execution (`--phase train` followed by `--phase infer`), matching `SandboxRunnerProtocol` in `src/contracts/interfaces/s6_runtime.py`.
  - Under `subprocess_pgroup`, `os.environ` is stripped to a minimal allowlist with `PYTHONDONTWRITEBYTECODE="1"`, `PYTHONUTF8="1"`, `PYTHONIOENCODING="utf-8"`, isolated temporary directories (`<run_dir>/tmp`), and explicit `--train-data` validation prohibiting paths inside `eval_readonly/` (`ReadOnlyViolationError`).
  - Under `docker` mode (`--read-only --network=none`), ground-truth datasets, `eval_readonly/judges/`, `src/`, `configs/`, and `harnesses/` are never mounted into the candidate container.
  - Resource accounting uses a 3-state `VramScope` (`process_tree_nvml`, `device_fallback_nvml`, `mock`) polled at `hardware_poll_interval_sec`.

### 2.3 Single-Scalar Metric Generalized to Constrained Pareto Evaluation (`M17`)

- **Upstream Pattern**: Evaluating runs primarily on one vocab-independent scalar (`val_bpb`) while informally observing `peak_vram_mb` and qualitative complexity.
- **S6 Adaptation**:
  - `eval_readonly/judges/pareto_scorer.py`, `eval_readonly/judges/track_a_judge.py`, and `eval_readonly/judges/track_b_judge.py` are implemented in **100% pure Python stdlib** (L1 layer) to prevent third-party dependency coupling or tampering.
  - `src/runtime/judge_adapter.py` combines host-measured `HardwareTelemetry` with pure-stdlib `JudgeOutput` into `EvalReport` (`src/contracts/schemas/eval_report.py`), enforcing hard constraint vetoes (`peak_vram_mb <= max_vram_mb`, `effective_fps >= min_fps`, `exit_code == 0`, `not timed_out`, `not oom`, 100% `sample_id` alignment, `applied_constraints_sha256` match) and deterministic total-order ranking via `frontier_rank_key(report, experiment_id)`.

### 2.4 Immutable Evaluation Harness & SQLite WAL Ledger (`M16`, `M18`)

- **Upstream Pattern**: Read-only evaluation logic (`prepare.py`) paired with Git commit SHA + flat `results.tsv` experiment history.
- **S6 Adaptation**:
  - `src/runtime/sandbox_runner.py` (`verify_eval_manifest`) and `scripts/verify_readonly_hash.py` enforce cryptographic SHA-256 integrity over `eval_readonly/` via `eval_readonly/integrity_manifest.sha256` (LF-normalized deterministic hashing) against the anchor hash in `configs/system.yaml`.
  - `src/runtime/ledger.py` replaces flat TSV logs with a 5-table SQLite WAL SSOT ledger (`experiments`, `baselines`, `meta_revisions`, `fsm_state`, `api_cost_ledger`) implementing `LedgerProtocol`, recording the full reproducibility quadruple (`code_commit_hash`, `harness_commit_hash`, `eval_manifest_sha256`, `config_sha256`), atomic `CostStore` transactions, and traversal-safe artifact pruning.
