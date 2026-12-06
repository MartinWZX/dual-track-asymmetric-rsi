# S3 Reference Analysis: Orchestrator, Patch Engine & Island Ratchet

- **Target Subsystem**: `S3` (`M8`–`M10`: `src/orchestrator/scheduler.py`, `src/orchestrator/patch_engine.py`, `src/orchestrator/island_ratchet.py`)
- **Upstream References**:
  1. `SakanaAI/ShinkaEvolve` (`https://github.com/SakanaAI/ShinkaEvolve`)
  2. `algorithmicsuperintelligence/openevolve` (`https://github.com/algorithmicsuperintelligence/openevolve`)
  3. `karpathy/autoresearch` (`https://github.com/karpathy/autoresearch`, already verified `MIT` in `docs/references/s6_reference_analysis.md`)
- **SPDX Licenses**: `Apache-2.0` (`ShinkaEvolve`), `Apache-2.0` (`openevolve`), `MIT` (`autoresearch`)
- **License Verification Records**:
  - `gh api repos/SakanaAI/ShinkaEvolve/license` returned `spdx_id: "Apache-2.0"` (`LICENSE` at repo root declares `Copyright 2025 Sakana AI`).
  - `gh api repos/algorithmicsuperintelligence/openevolve/license` returned `spdx_id: "Apache-2.0"` (`LICENSE` at repo root uses the Apache-2.0 appendix template; `pyproject.toml` declares `license = { text = "Apache-2.0" }` and `authors = [{ name = "codelion" }]`; repo created `2025-05-15` under `algorithmicsuperintelligence`).
  - `karpathy/autoresearch` was verified `MIT` in MS2 (`Andrej Karpathy`, `2026`).
- **Copyright Holder(s) & Year(s)** (personal email addresses intentionally omitted):
  - `SakanaAI/ShinkaEvolve`: `Sakana AI` (`2025`)
  - `algorithmicsuperintelligence/openevolve`: `algorithmicsuperintelligence` / `codelion` (`2025`)
  - `karpathy/autoresearch`: `Andrej Karpathy` (`2026`)
- **Clean-Room Boundary**: This document extracts architectural patterns only. Zero upstream source code is copied into `<REPO_ROOT>`.

---

## 1. Upstream Architectural Summary

1. **`SakanaAI/ShinkaEvolve` (`Apache-2.0`)**:
   - Uses explicit `# EVOLVE-BLOCK-START` / `# EVOLVE-BLOCK-END` boundary markers with post-assembly marker validation (`marker_validation.py`) to constrain LLM-generated diffs and rewrites to designated mutable regions.
   - Maintains multi-island evolutionary populations (`database/islands.py`) where initial candidates seed distinct islands and descendant programs inherit parent island affinity before periodic migration.
   - Decouples candidate proposal from asynchronous job scheduling (`launch/scheduler.py`) with bounded timeouts and deterministic result collection.

2. **`algorithmicsuperintelligence/openevolve` (`Apache-2.0`)**:
   - Implements language-agnostic `EVOLVE-BLOCK-START` / `EVOLVE-BLOCK-END` region parsing (`utils/code_utils.py`) that isolates mutable spans from immutable scaffolding.
   - Coordinates controller-level island evolution (`controller.py`), MAP-Elites / island-isolated selection, and deterministic checkpointing so concurrent or sequential iterations remain reproducible and isolated across islands.

3. **`karpathy/autoresearch` (`MIT`)**:
   - Establishes the core Git-backed **keep / discard / crash** branch ratchet over a fixed harness, advancing the frontier only on verified metric improvement and resetting immediately on regression or failure.

---

## 2. Clean-Room Patterns Mapped to S3 (`M8`–`M10`)

### 2.1 Explicit FSM Axis Scheduler & Dual-Repo Crash Self-Heal (`M8`: `src/orchestrator/scheduler.py`)

- **Upstream Pattern**: Separating orchestration state, candidate generation, and isolated island evaluation while recovering cleanly from worker crashes or interrupted evaluations.
- **S3 Adaptation (`R-M8-HEAL`)**:
  - `SchedulerProtocol` (`src/contracts/interfaces/s3_orchestrator.py`) coordinates L2 subsystems strictly through injected L0 `Protocol` dependencies (`LedgerProtocol`, `SandboxRunnerProtocol`, `JudgeAdapterProtocol`, `PlannerProtocol`, `HarnessRegistryProtocol`, `IslandRatchetProtocol`, `PatchEngineProtocol`), enforcing zero cross-imports among `src/outer/`, `src/knowledge_engine/`, `src/orchestrator/`, and `src/runtime/`.
  - **Alternating Axis-Freeze Cursor**: Maintains per-benchmark axis cursors (`FsmStateRecord.benchmark_axis_cursors`) over `TrackScheduleConfig.axes` (`configs/schedule_track_a.yaml`, `configs/schedule_track_b.yaml`), exposing only the active axis's `mutable_files` whitelist to `PlannerProtocol` and `PatchEngineProtocol` per cycle while freezing all other axes.
  - **Paired A/B Arm Execution**: `run_cycle(..., ab_arm="none" | "base" | "cand", meta_revision_id=...)` binds the corresponding `harness_repo` ref (`refs/heads/active` or `refs/heads/cand-r<rev_id>`) and island worktree (`island-<benchmark_id>-<id>` or `ab-base-r<rev_id>` / `ab-cand-r<rev_id>`), executing two-phase sandbox evaluation (`M16`), pure-stdlib judging (`M17`), and ledger recording (`M18`) with deterministic rollback/retry accounting on crash.
  - **Startup Crash Self-Heal (`reconcile_on_startup`)**: Treats `M18` SQLite WAL (`fsm_state`, `experiments`) as the single source of truth:
    - Resets each active island worktree via `git reset --hard <target_sha>` + `git clean -fd` to the latest recorded `experiments.code_commit_hash` for `(track_id, benchmark_id, island_id)` (0-record fallback: A/B islands `ab-base-r<rev_id>` / `ab-cand-r<rev_id>` reset to `anchor_code_commit`; regular islands `island-<benchmark_id>-<id>` reset to `refs/heads/frontier-<benchmark_id>`).
    - Re-aligns `harness_repo` `refs/heads/active` to `active_harness_commit` and deletes orphaned `refs/heads/cand-r*` branches when no matching `PENDING_AB_EVAL` revision is active.
    - Runs `git worktree prune` and removes orphaned A/B worktrees and branches.

### 2.2 Bounded `EVOLVE-BLOCK` Dispatch & Exact Line-Range AST Whitelist (`M9`: `src/orchestrator/patch_engine.py`)

- **Upstream Pattern**: Constraining mutations inside `EVOLVE-BLOCK-START` / `EVOLVE-BLOCK-END` delimiters so surrounding scaffolding stays untouched, while validating marker integrity before applying edits.
- **S3 Adaptation (`R-M9-AST`)**:
  - Enforces the structural invariant **`Scaffold-Owns-IO / Evolve-Block-Is-Pure-Compute`**: all file I/O, checkpoint/weight persistence, `onnx` imports, and `torch.onnx.export` remain exclusively in frozen `runner.py` files (`[ABS-RO]`).
  - **Path Isolation & Whitelist**: Verifies `edit.target_file` is in the active axis `allowed_files` whitelist, is non-symlink, and `Path.resolve()` remains strictly inside `island_root.resolve()` (raising `PatchValidationError` otherwise).
  - **0-Indent Pure-Comment Boundary & Exterior Immutability (`.py`)**:
    - Uses `tokenize.generate_tokens` (preventing unclosed triple-quote swallows or same-line comment smuggling) to verify `# EVOLVE-BLOCK-START` and `# EVOLVE-BLOCK-END` each occupy a unique **0-indent pure comment line**.
    - Asserts the prefix up to and including `start_line` and the suffix starting at `end_line` are byte-for-byte identical to the pre-patch file.
  - **Exact Line-Range AST Whitelist (`.py`)**:
    - Parses the patched source with `ast.parse` and verifies zero executable AST nodes on `start_line` or `end_line`, no top-level statement in `ast.Module.body` spans `start_line` or `end_line`, and all evolved top-level statements reside directly in `ast.Module.body` with `end_lineno < end_line`.
    - Restricts imports (`level == 0`, no `*`) to pure-compute stdlib (`math`, `random`, `statistics`, `functools`, `itertools`, `collections`, `dataclasses`, `typing`, `enum`, `json`, `copy`, `re`, `bisect`, `heapq`) and approved ML submodules (`torch`, `torch.nn`, `torch.nn.functional`, `torch.nn.init`, `torch.optim`, `torch.optim.lr_scheduler`, `torch.amp`, `torch.linalg`, `numpy`, `numpy.linalg`, `numpy.random`), rejecting aliases starting with `_` or hitting `BANNED_ATTR_NAMES | BANNED_IO_METHODS`.
    - Blocks reflection, frame/code introspection (`gi_frame`, `f_globals`, `co_consts`, `mro`, `subclasses`, etc.), I/O attribute aliases (`BANNED_IO_METHODS` such as `load`, `save`, `dump`, `savez`, `compile`, `system`, `popen`, `export_chrome_trace`), dynamic execution names (`eval`, `exec`, `open`, `__import__`, `globals`, `locals`, `vars`, `dir`, `setattr`, `delattr`), `global`/`nonlocal`/`del`/`async def`/`await`, `_`-prefixed attributes (except zero-arg `super().__init__(...)`), non-whitelisted magic methods, `__`-prefixed constant subscript keys, and unsafe `type`/`getattr`/`hasattr` calls (permitted only as direct `ast.Call.func` without keywords or `*args`, and with literal safe attribute names).
    - Performs a full-file `compile()` dry-run and atomically rolls back on any `PatchValidationError`.
  - **Markdown Dispatch (`.md`, e.g., `local_prompt.md`)**: Enforces whitelist, path isolation, `<!-- EVOLVE-BLOCK-START -->` / `<!-- EVOLVE-BLOCK-END -->` byte-for-byte exterior immutability, valid UTF-8, bounded length, zero secrets, and zero host absolute paths, with atomic rollback on error.

### 2.3 Conflict-Free Per-Benchmark Island Worktree Ratchet (`M10`: `src/orchestrator/island_ratchet.py`)

- **Upstream Pattern**: Combining `autoresearch`'s monotonic Git keep/discard ratchet with `ShinkaEvolve`/`openevolve`'s isolated multi-island populations so concurrent benchmark frontiers and A/B arms never collide on a shared working tree.
- **S3 Adaptation (`R-M10-RATCHET`)**:
  - **`track_repo` Mirror Architecture**: Under `workspace/<track_id>/track_repo`, mirrors `tracks/__init__.py` + `tracks/<track_dir>/**` and keeps `track_repo` permanently checked out on `bootstrap` (seeded at initialization).
  - **Detached Per-Benchmark Frontier Refs**: Stores each benchmark's monotonically ratcheted best code commit on a detached ref `refs/heads/frontier-<benchmark_id>` (initialized to `bootstrap` and atomically advanced via `git update-ref` only when `is_better_frontier_candidate` holds under `frontier_rank_key`).
  - **Sibling `islands/` Worktrees**: Materializes isolated Git worktrees under `workspace/<track_id>/islands/` for regular search islands (`island-<benchmark_id>-<id>`) and temporary A/B evaluation arms (`ab-base-r<rev_id>` / `ab-cand-r<rev_id>` anchored to `anchor_code_commit`), preventing cross-benchmark or cross-arm checkout conflicts.
  - **Deterministic Cleanup & Reconcile**: Cleans temporary A/B worktrees and branches via `git worktree remove --force`, `git branch -D`, and `git worktree prune`, and exposes `reconcile_islands` for `M8` startup self-healing.
