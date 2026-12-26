# FastAPI Control Plane Specification (`docs/API_SPEC.md`)

> Authoritative specification for `M19`–`M22` and rules `R-API-1`–`R-API-8` (`MS12`).

---

## 1. Module Architecture (`M19`–`M22`)

| Module | Files | Responsibility |
| :--- | :--- | :--- |
| `M19` | `src/api/{__init__,config,security,middleware,dependencies,app,openapi_export}.py` | Runtime API settings (`RSI_API_*`), Bearer auth, live-execution safety gate, body limit, security headers, redacting exception handlers, FastAPI app factory, deterministic OpenAPI 3.1 export. |
| `M20` | `src/api/{job_store,job_manager,sse}.py`, `src/api/routers/jobs.py` | SQLite WAL `api_jobs` + `api_job_events` persistence (`workspace/_api_state/api_jobs.sqlite`), startup stale-job recovery, single-writer `(track_id, benchmark_id)` lock, bounded executor, cooperative cancellation, resumable SSE (`Last-Event-ID` / `after_seq`). |
| `M21` | `src/api/routers/{system,knowledge,tracks,ledger}.py` | Read-only & safe query endpoints for system posture, manifest verification, FTS5 knowledge search/stats, track schedules, paginated ledger rows, and Pareto frontiers. |
| `M22` | `src/api/routers/meta.py`, `src/cli.py`, `scripts/export_openapi.py` | Async execution job endpoints (`/api/v1/knowledge/ingest`, `/api/v1/tracks/{track_id}/baseline`, `/api/v1/tracks/{track_id}/run`), outer meta-evolution endpoints, and Web-Only launcher `rsi serve`. |

---

## 2. Normative Rules (`R-API-1`–`R-API-8`)

### `R-API-1`: Uniform Envelope & Error Semantics
- Every JSON HTTP response wraps data or error in `ApiResponse[T]` (`src/contracts/schemas/api.py`):
  - `request_id: str` (propagated from `X-Request-ID` or generated UUID4 hex)
  - `ok: bool` (`True` => `error is None`; `False` => `data is None` and `error is not None`)
  - `data: T | None`
  - `error: ApiErrorDetail | None` (`code`, `message`, `details`)
  - `timestamp_utc: str` (ISO-8601 UTC timestamp)
- `StrictContractModel` enforces `frozen=True`, `extra="forbid"`, `allow_inf_nan=False`, and recursive finite float checks.
- Canonical HTTP status mapping:
  - `400` (`BAD_REQUEST` / domain `ValueError` / `PatchValidationError` / `TemporalLeakageError` / `PricingNotFoundError` / `LIVE_CONFIRMATION_REQUIRED`)
  - `401` (`UNAUTHORIZED` — missing/invalid Bearer token or unconfigured `RSI_API_TOKEN`)
  - `402` (`BUDGET_EXCEEDED` — `BudgetExceededError`)
  - `403` (`FORBIDDEN` — `ReadOnlyViolationError`, `IntegrityViolationError`, `CloudEgressPrivacyError`)
  - `404` (`NOT_FOUND` — unknown track, benchmark, experiment, job, or harness ref)
  - `409` (`CONFLICT` — active `(track_id, benchmark_id)` writer lock, `MetaStateTransitionError`, `MetaCooldownActiveError`)
  - `413` (`PAYLOAD_TOO_LARGE` — request exceeds `RSI_API_MAX_BODY_BYTES`)
  - `422` (`VALIDATION_ERROR` — Pydantic request/query validation failure)
  - `500` (`INTERNAL_ERROR` — unexpected unhandled error, always redacted)
  - `502` (`SANDBOX_EXECUTION_ERROR` — `SandboxExecutionError`)

### `R-API-2`: Authentication, CORS, Docs & Fail-Closed Live Gate
- `RSI_API_TOKEN` (from process env or `.env` via `resolve_runtime_env`):
  - **Fail-closed default**: all `/api/v1/*` routes except `GET /api/v1/health` require `Authorization: Bearer <token>` verified via `hmac.compare_digest` (or a single-use job-bound `stream-ticket` on `GET /api/v1/jobs/{job_id}/events`).
  - When `RSI_API_TOKEN` is empty/unset, `HealthResponse.auth_enabled` is `False` and every protected route fails closed with HTTP `401` (`"API token is not configured"`).
- `RSI_API_ENABLE_DOCS` defaults to `false` (disables `/docs`, `/redoc`, `/openapi.json` HTTP routes when `false`).
- `RSI_API_CORS_ORIGINS`: comma-separated explicit allowlist (default empty => no wildcard `*` CORS origins). `RSI_API_CORS_ALLOW_CREDENTIALS` defaults to `false`.
- **Live Execution Safety Gate**: `TrackBaselineRequest` and `TrackRunRequest` with `mock=False` MUST satisfy `confirm_live=True` AND `run_budget_usd > 0.0` (else HTTP `400` `LIVE_CONFIRMATION_REQUIRED`).

### `R-API-3`: Request Body Limit, Security Headers & Redaction
- `RSI_API_MAX_BODY_BYTES` defaults to `1048576` (1 MiB). Requests exceeding `Content-Length` or streamed body cap return HTTP `413` inside `ApiResponse`.
- Every response sets: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Cache-Control: no-store`, and `X-Request-ID`.
- Every exception message and `details` mapping passes through `redact_exception_message` / `redact_mapping` (`src/contracts/redactor.py`).

### `R-API-4`: Persistent SQLite WAL Job Store & Concurrency Control
- `src/api/job_store.py` creates `api_jobs` and `api_job_events` tables in `workspace/_api_state/api_jobs.sqlite` (`PRAGMA journal_mode=WAL;`).
- On API startup, any lingering `queued` or `running` jobs from a crashed process are marked `failed` with error code `INTERRUPTED_ON_RESTART`.
- Single-writer conflict guard: at most one active (`queued` or `running`) `track_baseline` or `track_run` job per `(track_id, benchmark_id)` key; concurrent submissions fail with HTTP `409` (`JOB_CONFLICT`).
- `mock_delay_ms` (`0..2000`, default `0`) on `KnowledgeIngestRequest`, `TrackBaselineRequest`, `TrackRunRequest` enables deterministic progress & SSE/cancel testing without sleeping outside bounded mock tests.

### `R-API-5`: Resumable Server-Sent Events (SSE)
- `GET /api/v1/jobs/{job_id}/events` streams `text/event-stream` frames:
  - `id: <event_id>`, `event: <event_type>`, `data: <canonical JSON JobEventRecord>`
  - Honors `Last-Event-ID` header (or `after_seq` query param) to replay missed persisted events from `api_job_events`.
  - Emits periodic `heartbeat` events during long runs and closes cleanly after terminal `succeeded`, `failed`, or `cancelled` events.

### `R-API-6`: Read-Only Ledger Query Protocol
- `LedgerQueryProtocol` in `src/contracts/interfaces/s6_runtime.py` defines pure read-only paginated queries (`limit` `1..200`, `offset >= 0`) over M18's 5 tables without modifying `LedgerProtocol` or the 5-table DDL.

### `R-API-7`: L4 Composition Boundary & Path Safety
- `src/api/` is an L4 composition root (`R-AUDIT-6`): allowed to import `src.{contracts,outer,knowledge_engine,orchestrator,runtime,api}`; forbidden from importing `tracks.`, `eval_readonly.`, `scripts.`, or `src.cli`.
- `KnowledgeIngestRequest.seed_files` and `seed_dir` MUST resolve inside `<REPO_ROOT>/knowledge/` (rejecting `..`, symlinks, or `eval_readonly/` paths with `403` `ReadOnlyViolationError`).

### `R-API-8`: Deterministic OpenAPI 3.1 SSOT
- `src/api/openapi_export.py` generates the OpenAPI 3.1 schema with `sort_keys=True` canonical JSON formatting (LF trailing newline) without binding a socket or invoking GPU/network resources.
- Exposed via `scripts/export_openapi.py --output docs/openapi.json`.

---

## 3. Endpoint Reference (6 Domains)

All routes are mounted under `/api/v1`.

### 3.1 System (`/api/v1`)
| Method | Path | Response `data` | Auth | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/health` | `HealthResponse` | Public | Liveness & posture summary |
| `POST` | `/api/v1/manifest/verify` | `ManifestVerifyResponse` | Bearer Token | Optional `ManifestVerifyRequest(check_only=True)`; calls `verify_eval_manifest` SSOT |
| `GET` | `/api/v1/config` | `SystemConfigSummaryResponse` | Bearer Token | Redacted YAML/env effective config |
| `GET` | `/api/v1/env/status` | `RuntimeEnvStatusResponse` | Bearer Token | Booleans only; never returns secrets |

### 3.2 Knowledge (`/api/v1/knowledge`)
| Method | Path | Request / Params | Response `data` | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/knowledge/stats` | — | `KnowledgeStatsResponse` | FTS5 triplet counts & latest date |
| `GET` | `/api/v1/knowledge/search` | `q`, `track_id?`, `limit=50`, `offset=0` | `KnowledgeSearchResponse` | Safe FTS5 token-quoted search |
| `POST` | `/api/v1/knowledge/ingest` | `KnowledgeIngestRequest` | `JobCreateResponse` (HTTP `202`) | Async `knowledge_ingest` job |

### 3.3 Tracks (`/api/v1/tracks`)
| Method | Path | Request / Params | Response `data` | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/tracks` | — | `TrackListResponse` | All tracks, schedules, benchmarks, FSM |
| `GET` | `/api/v1/tracks/{track_id}` | `track_id` | `TrackDetailResponse` | Single track detail |
| `POST` | `/api/v1/tracks/{track_id}/baseline` | `TrackBaselineRequest` | `JobCreateResponse` (HTTP `202`) | Async `track_baseline` job; live gate |
| `POST` | `/api/v1/tracks/{track_id}/run` | `TrackRunRequest` | `JobCreateResponse` (HTTP `202`) | Async `track_run` job; live gate |

### 3.4 Ledger (`/api/v1/ledger`)
| Method | Path | Query Params | Response `data` | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/ledger/experiments` | `track_id?`, `benchmark_id?`, `valid_only=false`, `limit=50`, `offset=0` | `PaginatedResponse[ExperimentRecord]` | Ordered `experiment_id DESC` |
| `GET` | `/api/v1/ledger/experiments/{experiment_id}` | — | `ExperimentDetailRecord` | Includes `veto_reasons`, `error_buckets`, `is_frontier` |
| `GET` | `/api/v1/ledger/baselines` | `track_id?`, `benchmark_id?`, `limit=50`, `offset=0` | `PaginatedResponse[BaselineRecord]` | Frozen baseline runs |
| `GET` | `/api/v1/ledger/meta-revisions` | `track_id?`, `benchmark_id?`, `limit=50`, `offset=0` | `PaginatedResponse[MetaRevisionRecord]` | Paired A/B OLS decisions |
| `GET` | `/api/v1/ledger/pareto` | `track_id?`, `benchmark_id?` | `ParetoDashboardResponse` | Non-dominated frontier + M18 Markdown |
| `GET` | `/api/v1/ledger/costs` | `utc_date?`, `provider?`, `limit=50`, `offset=0` | `CostSummaryResponse` | Daily & total spend + paginated entries |

### 3.5 Meta-Evolution (`/api/v1/meta`)
| Method | Path | Request / Params | Response `data` | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/meta/state` | — | `MetaStateResponse` | Current FSM states by track |
| `GET` | `/api/v1/meta/harness/{track_id}` | `ref=active` | `MetaHarnessResponse` | Ref-pinned `HarnessRegistry.load_harness` |
| `POST` | `/api/v1/meta/propose` | `MetaProposeRequest` | `MetaProposeResponse` | Enters `PENDING_AB_EVAL` or cooldown error |
| `POST` | `/api/v1/meta/evaluate` | `MetaEvaluateRequest` | `MetaRevisionDecision` | Executes M3 OLS A/B adjudication |

### 3.6 Jobs & SSE (`/api/v1/jobs`)
| Method | Path | Request / Params | Response | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/jobs` | `status?`, `kind?`, `limit=50`, `offset=0` | `ApiResponse[PaginatedResponse[JobRecord]]` | Ordered `created_utc DESC` |
| `GET` | `/api/v1/jobs/{job_id}` | — | `ApiResponse[JobRecord]` | Single job status & result |
| `POST` | `/api/v1/jobs/{job_id}/cancel` | — | `ApiResponse[JobRecord]` | Cooperative cancel request |
| `POST` | `/api/v1/jobs/{job_id}/stream-ticket` | — | `ApiResponse[dict[str, object]]` | Issues 30s single-use job-bound SSE ticket |
| `GET` | `/api/v1/jobs/{job_id}/events` | `Last-Event-ID` header / `after_seq?` / `ticket?` | `text/event-stream` | Resumable SSE stream (Bearer or `?ticket=`) |

---

## 4. Environment Configuration & CLI Subcommands

- Environment variables (`resolve_runtime_env` precedence: CLI > `os.environ` > `.env` > defaults):
  - `RSI_API_HOST` (default `localhost`)
  - `RSI_API_PORT` (default `8000`, `1..65535`)
  - `RSI_API_TOKEN` (default empty)
  - `RSI_API_ENABLE_DOCS` (default `false`)
  - `RSI_API_CORS_ORIGINS` (default empty)
  - `RSI_API_CORS_ALLOW_CREDENTIALS` (default `false`)
  - `RSI_API_MAX_BODY_BYTES` (default `1048576`)
- CLI subcommands (`src/cli.py`):
  - `rsi serve [--host <host>] [--port <port>] [--serve-ui] [--ui-dir <path>] [--auto-token] [--open-browser] [--repo-root <path>]`
  - All operational tasks run exclusively in the WebUI; OpenAPI export uses `scripts/export_openapi.py`.
