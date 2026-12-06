# S1 Reference Analysis: Outer Brain, Cloud Gateway & Meta-Evolver

- **Target Subsystem**: `S1` (`M1`–`M4`: `src/outer/api_router.py`, `src/outer/harness_registry.py`, `src/outer/meta_evolver.py`, `src/outer/planner.py`) and `harnesses/` templates (`harnesses/shared/constitution.md`, `harnesses/shared/output_contract.md`, `harnesses/track_a_llm/system_prompt.md`, `harnesses/track_b_vision/system_prompt.md`)
- **Upstream Reference**: `GAIR-NLP/ASI-Arch` (`https://github.com/GAIR-NLP/ASI-Arch`)
- **SPDX License**: `Apache-2.0`
- **License Verification Record**:
  - `gh api repos/GAIR-NLP/ASI-Arch/license` returned `spdx_id: "Apache-2.0"` (`license.key: "apache-2.0"`, `license.name: "Apache License 2.0"`).
  - `LICENSE` at repository root contains the full Apache License Version 2.0 text with the standard appendix boilerplate; `README.md` displays the `Apache-2.0` license badge and cites the 2025 paper (`arXiv:2507.18074`).
- **Copyright Holder(s) & Year(s)** (personal email addresses intentionally omitted):
  - `GAIR-NLP/ASI-Arch`: `GAIR-NLP` / `ASI-Arch` authors (`2025`; repository created `2025-07-18`, paper `2025`)
- **Clean-Room Boundary**: This document extracts architectural patterns only. Zero upstream source code is copied into `<REPO_ROOT>`.

---

## 1. Upstream Architectural Summary (`GAIR-NLP/ASI-Arch`)

`GAIR-NLP/ASI-Arch` (`Apache-2.0`) implements an autonomous multi-agent architecture discovery pipeline for linear attention research around three coupled components:

1. **Multi-Stage Evolve–Evaluate–Analyze Loop (`pipeline/`)**:
   - Samples a parent architecture context (`DataElement` with training/eval metrics, source program, motivation, analysis, and paper cognition) and dispatches it to a `Planner` agent (`pipeline/evolve/model/planner.py`) emitting structured Pydantic outputs (`PlannerOutput`), followed by `Deduplication` and `Code Checker` validation with bounded retry loops (`MAX_RETRY_ATTEMPTS`, `MAX_DEBUG_ATTEMPT` in `pipeline/config.py`).
   - Uses `Analyzer` (`pipeline/analyse/model/analyzer.py`, `AnalyzerOutput`) to contrast experimental outcomes against design expectations and prior baselines, feeding structured insights back into the experiment database.
2. **Architecture Database & Candidate Selection (`database/`)**:
   - Persists experimental lineages (`DataElement` in `pipeline/database/element.py`), maintains an elite candidate pool (`CandidateManager` in `database/candidate_manager.py`), and employs an LLM-based `Model Judger` (`database/evaluate_agent/model.py`, `ModelJudgementOutput`) that assigns weighted scores across performance, innovation, and complexity.
3. **Cognition Base (`cognition_base/`)**:
   - Grounds `Planner` and `Analyzer` proposals in distilled research-paper insights retrieved from pre-processed paper cognition JSONs (`cognition_base/cognition/*.json`).

---

## 2. Clean-Room Patterns Mapped to S1 (`M1`–`M4`)

### 2.1 Native REST Gateway, Token Normalization & Dual-Budget Clamping (`M1`: `src/outer/api_router.py`)

- **Upstream Pattern**: Structured JSON/Pydantic agent completions with bounded retry attempts (`MAX_RETRY_ATTEMPTS`) for LLM-driven planning and analysis.
- **S1 Adaptation (`R-M1-COST`)**:
  - **Framework-Free Native REST (`ADR-001`)**: Replaces ASI-Arch's `openai-agents` / `AsyncAzureOpenAI` SDK dependency with pure Python + `httpx` native REST routing implementing `ApiRouterProtocol` (`src/contracts/interfaces/s1_outer.py`), supporting OpenAI, Anthropic, and deterministic `mock` providers.
  - **Closed-World Pricing & Canonical Token Normalization**: Normalizes heterogeneous provider usage payloads into `CanonicalTokenUsage(uncached_input_tokens, cache_read_tokens, cache_write_tokens, output_tokens)` (`src/contracts/schemas/common.py`: OpenAI `uncached_input_tokens = max(0, prompt_tokens - cached_tokens)`; Anthropic `input_tokens` already excludes cache) and resolves exact USD rates from `configs/pricing.yaml` (`PricingConfig.get_model_pricing`, failing closed with `PricingNotFoundError` for unregistered models, including non-zero `mock-reasoning` and `mock-coding` rates).
  - **Pre-Flight Dual-Budget Enforcement on Every Retry**: Before *every* HTTP attempt (initial call, 429/5xx HTTP retries bounded by `max_http_retries`, and schema retries bounded by `max_schema_retries` in `configs/system.yaml`), computes a conservative upper bound (`est_input_tokens = max(1, (len(payload_utf8_bytes) + 1) // 2)` plus explicit `max_output_tokens`, defaulting to `default_max_output_tokens = 4096`) at uncached rates and checks both UTC daily budget (`CostStoreProtocol.get_daily_cost(utc_date)`) and optional `run_budget_usd`, raising `BudgetExceededError` before any network dispatch.
  - **Atomic Billable-200 Accounting & Redaction**: Every billable HTTP 200—including empty or malformed JSON responses—is immediately recorded via `CostStoreProtocol.record_api_cost` in SQLite `BEGIN IMMEDIATE` `api_cost_ledger` (falling back to byte-length token estimation with `usage_estimated=True`, never `$0`) *before* deciding on schema retry. API keys are sent strictly in HTTP headers (never URL query strings), and all `httpx.HTTPError` messages are sanitized through `src/contracts/redactor.py`.

### 2.2 Per-Track Harness Git Mirror & Ref-Pinned Read-Only Loading (`M2`: `src/outer/harness_registry.py`)

- **Upstream Pattern**: Separating agent role instructions/prompts from the evolved architecture code while restoring the working source cleanly when a candidate edit fails validation.
- **S1 Adaptation (`R-M2-HARNESS`)**:
  - **Versioned Outer `harness_repo` Mirror**: Instead of hardcoding agent instructions inside Python source (`pipeline/evolve/prompt/*.py`), `S1` stores outer prompts and skill guides as declarative Markdown under `harnesses/shared/**` and `harnesses/<track_dir>/**` and manages an isolated per-track sub-Git repository at `workspace/<track_id>/harness_repo` (`HarnessRegistryProtocol` in `src/contracts/interfaces/s1_outer.py`).
  - **Non-Destructive Candidate Branching**: `refs/heads/active` pins the verified `active_harness_commit`. Candidate harness updates (`HarnessRevisionProposal` in `src/contracts/schemas/meta_review.py`) are committed onto `refs/heads/cand-r<rev_id>` via `commit_candidate_revision` without advancing `refs/heads/active`.
  - **Ref-Pinned Immutable Read & Cleanup**: `load_harness(track_id, ref)` loads harness Markdown deterministically via `git show <ref>:<path>`, guaranteeing identical prompt state across paired A/B evaluations. After meta-adjudication, `sync_active_and_cleanup` aligns `refs/heads/active` (and `reconcile_active_ref` supports `M8` startup self-heal) and deletes `refs/heads/cand-r<rev_id>`.

### 2.3 Paired A/B Meta-Evolver & Zero-Intercept OLS Adjudication (`M3`: `src/outer/meta_evolver.py`)

- **Upstream Pattern**: Quantitative post-hoc assessment of candidate architectures against historical baselines (`ModelJudgementOutput` + `AnalyzerOutput`) to prevent unnecessary complexity without empirical gain.
- **S1 Adaptation (`R-M3-OLS`)**:
  - **Deterministic Non-LLM Meta-Gate**: Replaces subjective LLM scoring of outer strategy quality with an explicit SQLite-backed finite state machine (`FsmStateRecord`: `IDLE`, `PENDING_AB_EVAL`, `COOLDOWN`) implementing `MetaEvolverProtocol` (`src/contracts/interfaces/s1_outer.py`).
  - **Same-Anchor Paired A/B Window**: `propose_revision(track_id, benchmark_id, proposal)` is valid only in `IDLE` (`PENDING_AB_EVAL` raises `MetaStateTransitionError`; `COOLDOWN` decrements `cooldown_remaining`, returns to `IDLE` with `consecutive_rollbacks = 0` once 0, persists, and raises `MetaCooldownActiveError`). It pins `ab_benchmark_id`, `anchor_code_commit` (`refs/heads/frontier-<benchmark_id>` from `IslandRatchetProtocol`), and `anchor_frontier` (`s_0` fallback chain: max valid `primary_score` in `experiments` -> latest valid `primary_score` in `baselines` -> `0.0`).
  - **Equal-Step Zero-Intercept OLS Through Anchor**: `evaluate_pending_revision(track_id, benchmark_id)` reads both arms ordered by `experiment_id ASC`, returns `INSUFFICIENT_TRIALS` until both reach `min_trials`, truncates to common prefix `n = min(len(W_base), len(W_cand))`, updates running monotonic frontier `s_j = max(s_{j-1}, score_j)` on `valid == True` from `s_0`, and computes the zero-intercept OLS improvement slope through `(0, s_0)`:
    `k = 6 * sum(j * (s_j - s_0) for j in 1..n) / (n * (n + 1) * (2 * n + 1))`.
  - **3-Outcome Classification & Crash-Safe 3-Step Exit Write Order**: Using `delta_k = k_cand - k_base` and candidate validity rate `r_valid = n_valid_in_prefix / n`:
    - `delta_k > slope_epsilon` and `r_valid >= min_valid_rate_floor` -> `ACCEPT_MERGE` (promotes `cand_harness_commit`, resets `consecutive_rollbacks = 0`, returns to `IDLE`).
    - `abs(delta_k) <= slope_epsilon` and `r_valid >= min_valid_rate_floor` -> `REJECT_FLAT` (retains `base_harness_commit`, leaves `consecutive_rollbacks` unchanged, returns to `IDLE`).
    - `delta_k < -slope_epsilon` or `r_valid < min_valid_rate_floor` -> `ROLLBACK_REGRESSION` (retains `base_harness_commit`, increments `consecutive_rollbacks`, entering `COOLDOWN` for `cooldown_cycles` upon reaching `max_consecutive_rollbacks`).
    On decision exit, `M3` executes strictly in L0-Protocol order: (1) `IslandRatchetProtocol.advance_frontier` if a strictly better valid candidate exists per `is_better_frontier_candidate`; (2) `LedgerProtocol.commit_meta_decision` single SQLite transaction updating `meta_revisions` + `fsm_state`; (3) `HarnessRegistryProtocol.sync_active_and_cleanup` + `IslandRatchetProtocol.cleanup_ab_worktrees`.

### 2.4 Minimal Cloud-Egress Single-File Planner (`M4`: `src/outer/planner.py`)

- **Upstream Pattern**: Grounding architectural proposals (`Planner`) in parent source code, experimental metric summaries (`DataElement`), and retrieved paper cognition snippets (`cognition_base/`), emitting structured edits.
- **S1 Adaptation (`R-M4-EGRESS`)**:
  - **Strict Cloud-Egress Privacy Boundary**: `PlannerProtocol.propose_edit` (`src/contracts/interfaces/s1_outer.py`) restricts outbound cloud payloads strictly to aggregated metrics (`FailureSliceSummary` error buckets and averages), sanitized knowledge triplets (`EvolutionDiffTriplet`), `harness_files`, and unlocked-axis `tracks/` `allowed_files` source contents.
  - **Fail-Closed Sensitive Data Gate**: Before calling `ApiRouterProtocol.complete_json`, `M4` scans all outbound strings using `src/contracts/redactor.py` (`contains_sensitive_data`) and rejects any raw sample text, image binaries, host absolute paths, validation ground truth, credentials, or PII with `CloudEgressPrivacyError`.
  - **Axis-Locked Single-File `EVOLVE-BLOCK` Output**: Rather than allowing arbitrary file overwrites, `M4` constrains the LLM response to a structured `EvolutionHypothesis` (`src/contracts/schemas/hypothesis.py`) whose `FileEditProposal.target_file` must belong to the active axis's `allowed_files` whitelist and whose `evolve_block_content` targets only the mutable `# EVOLVE-BLOCK-START` / `# EVOLVE-BLOCK-END` (or HTML comment for `.md`) region enforced downstream by `M9` (`PatchEngineProtocol`).
