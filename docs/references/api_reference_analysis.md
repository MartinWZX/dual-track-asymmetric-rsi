# API Architecture & Reference Analysis (`docs/references/api_reference_analysis.md`)

> Design rationale comparing existing CLI composition (`src/cli.py`) with the `MS12` FastAPI control plane (`src/api/`).

---

## 1. Architectural Alignment with ADR-001

1. **Zero Core Mutation**:
   - `M1`–`M18` modules under `src/outer/`, `src/knowledge_engine/`, `src/orchestrator/`, and `src/runtime/` remain untouched during API gateway introduction, except for additive pure read-only query methods on `SqliteLedger` implementing `LedgerQueryProtocol` (`R-API-6`).
   - All API request/response schemas reside in L0 (`src/contracts/schemas/api.py`) using only stdlib + `pydantic`, keeping `src/contracts/` isolated from FastAPI/Starlette/Uvicorn.
2. **Symmetric L4 Composition Root**:
   - `src/api/` sits at L4 alongside `src/cli.py`, enforcing the exact same `resolve_runtime_env` -> `apply_runtime_overrides` -> `verify_eval_manifest` -> L2 dependency wiring pipeline.
   - `src/api/` never imports `tracks.`, `eval_readonly.`, `scripts.`, or `src.cli`, preserving unidirectional downward dependencies (`R-AUDIT-6`).

---

## 2. Asynchronous Execution & SSE Streaming Trade-Offs

- **Problem**: `baseline` and `run` cycles invoke subprocess/Docker sandboxes (`M16`) and pure-stdlib judges (`M17`), which exceed typical HTTP request timeouts.
- **Chosen Pattern**: HTTP `202 Accepted` async job enqueue (`POST /api/v1/tracks/{track_id}/baseline`, `POST /api/v1/tracks/{track_id}/run`, `POST /api/v1/knowledge/ingest`) backed by SQLite WAL `api_jobs` + `api_job_events` tables and a bounded worker thread/executor (`ApiJobManager`), paired with `Last-Event-ID` / `after_seq` resumable SSE (`GET /api/v1/jobs/{job_id}/events`).
- **Why SQLite WAL + SSE over WebSockets**:
  - Single-node local-first research workstation architecture requires zero external Redis/Celery brokers.
  - Persisting `api_job_events` in SQLite WAL guarantees crash visibility (`INTERRUPTED_ON_RESTART` on boot) and deterministic event replay across Nginx proxy reconnects (`proxy_buffering off` in `deploy/nginx.conf`).
  - SSE uses standard HTTP semantics (Bearer header, `X-Request-ID`, CORS) without extra ASGI WebSocket dependencies (`uvicorn` without `[standard]`).

---

## 3. Security & Privacy Controls Mapping

| Threat Vector | Mitigation Rule | Implementation Mechanism |
| :--- | :--- | :--- |
| Unconfirmed live cloud/GPU spend | `R-API-2`, `R-M1-COST` | `mock=False` requires `confirm_live=True` and `run_budget_usd > 0.0` before enqueueing; `ApiRouter` still enforces UTC daily + run caps. |
| Secret/host-path leakage in HTTP errors | `R-API-1`, `R-API-3`, `R-PRIV-1` | Global exception handler passes all error text and details through `redact_exception_message` and `redact_mapping`. |
| Oversized JSON payload DoS | `R-API-3` | Middleware rejects requests exceeding `RSI_API_MAX_BODY_BYTES` with HTTP `413` `ApiResponse`. |
| Non-finite JSON serialization crashes | `R-API-1` | `StrictContractModel(allow_inf_nan=False)` + nested finite float check rejects `NaN`/`Inf` at schema boundary. |
| Path traversal on knowledge ingest | `R-API-7` | Seed paths constrained inside `<REPO_ROOT>/knowledge/` with symlink and `..` rejection. |
| OpenAPI drift between backend & TS UI | `R-API-8`, `R-CI-2` | Canonical `docs/openapi.json` exported offline via `scripts/export_openapi.py` and verified in CI. |
