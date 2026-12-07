[简体中文](./FRONTEND_INTEGRATION.md) | [English](./FRONTEND_INTEGRATION.en.md)

# Frontend Integration Specification (FastAPI Control Plane ↔ React Console)

> This document defines the integration contract between the Dual-Track Asymmetric RSI FastAPI control plane (`M19`–`M22`) and the React Web Console (`M23`–`M25`), strictly aligned with [`docs/API_SPEC.md`](./API_SPEC.md), [`docs/FRONTEND_SPEC.md`](./FRONTEND_SPEC.md), and [`docs/openapi.json`](./openapi.json).

---

## 1. OpenAPI Single Source of Truth (SSOT) & Type Sync

The FastAPI backend deterministically generates its OpenAPI 3.1 schema via `src/api/openapi_export.py` without binding any socket or invoking GPU/network resources.

- **SSOT Path**: `<REPO_ROOT>/docs/openapi.json` (`servers: [{"url": "/"}]`, `sort_keys=True`, LF trailing newline).
- **Backend Drift Verification**:
  ```bash
  uv run --frozen python scripts/export_openapi.py --check docs/openapi.json
  uv run --frozen rsi export-openapi --check --output docs/openapi.json
  ```
- **Frontend Type Generation & Drift Check**:
  ```bash
  cd frontend
  npm run gen:api
  npm run check:api
  ```
- All frontend request and response DTO types MUST be imported directly from `frontend/src/api/generated/schema.d.ts`; hand-written duplicate DTO interfaces are strictly forbidden.

---

## 2. Authentication, CORS & Single-Use Stream Tickets

### 2.1 Bearer Auth & Fail-Closed Guard

- Except for the public liveness endpoint `GET /api/v1/health`, every `/api/v1/*` route enforces `Authorization: Bearer <RSI_API_TOKEN>` verified in constant time via `hmac.compare_digest`.
- When `RSI_API_TOKEN` is empty/unconfigured on the server, all protected routes fail closed with HTTP `401` (`UNAUTHORIZED`), and `GET /api/v1/health` reports `auth_enabled: false`.
- **Query-String Credentials Forbidden**: Any REST or SSE request carrying `?token=`, `?api_key=`, `?apikey=`, or `?access_token=` is rejected immediately with HTTP `401` (even when a valid `Authorization` header is also present).
- The frontend unlock modal MUST validate credentials against the protected `GET /api/v1/config` route rather than the public `/api/v1/health` probe. Tokens reside strictly in memory and optional `sessionStorage` (`rsi_api_token`)—never in `localStorage`, cookies, or Vite build bundles.

### 2.2 Stream Ticket (Job-Bound Single-Use SSE Ticket)

When a client initiates an SSE stream via a short-lived ticket:

1. Call `POST /api/v1/jobs/{job_id}/stream-ticket` with Bearer authentication to obtain `{"ticket": "...", "job_id": "...", "ttl_sec": 30}`.
2. Bounded pool invariants: `TTL = 30s`, strict single-use consumption (burned on first valid consume; replay fails `401`), strict `job_id` binding (cross-job usage fails `401`), and max pool capacity `1024` (oldest entry evicted when full).
3. The primary browser transport uses `fetch` + `ReadableStream` with `Authorization: Bearer <token>`; if `?ticket=<ticket>` mode is used, every reconnect MUST mint a fresh ticket.

### 2.3 Docs Routes & CORS Policy

- `RSI_API_ENABLE_DOCS` defaults to `false`: `/docs`, `/redoc`, and `/openapi.json` HTTP endpoints return `404`.
- `RSI_API_CORS_ORIGINS` defaults to empty; wildcard `*` (alone or combined with `RSI_API_CORS_ALLOW_CREDENTIALS=true`) is rejected by `ApiConfig`. Only explicit origins (such as dynamically injected `http://<host>:<web_port>`) are permitted.

---

## 3. Uniform Response Envelope & Error Semantics

Every JSON response conforms to `ApiResponse[T]` (Pydantic v2 `StrictContractModel` rejecting `NaN`/`Inf`):

```json
{
  "request_id": "req-9f2c...",
  "ok": true,
  "data": {},
  "error": null,
  "timestamp_utc": "2026-12-07T00:00:00+00:00"
}
```

### 3.1 Security Headers & Request Body Cap

- The pure ASGI middleware `ApiGuardMiddleware` (zero `BaseHTTPMiddleware`) attaches these headers to every response:
  - `X-Content-Type-Options: nosniff`
  - `X-Frame-Options: DENY`
  - `Cache-Control: no-store`
  - `X-Request-ID` (propagated when valid, otherwise generated as UUID4 hex)
- `RSI_API_MAX_BODY_BYTES` defaults to `1048576` (1 MiB), enforcing HTTP `413` `ApiResponse` (`error.code = "PAYLOAD_TOO_LARGE"`) on both oversized `Content-Length` headers and chunked streaming bodies.
- All responses, error payloads, and SSE events pass through `sanitize_text_for_api` / `redact_text`: repository paths normalize to `<REPO_ROOT>`, external host absolute paths normalize to `<REDACTED_PATH>`, and API secrets are scrubbed.

### 3.2 Canonical HTTP Status & Error Code Mapping

| HTTP Status | Error Code (`error.code`) | Trigger & Frontend Handling |
| :--- | :--- | :--- |
| `400` | `BAD_REQUEST` / `LIVE_CONFIRMATION_REQUIRED` / `PATCH_VALIDATION_ERROR` / `TEMPORAL_LEAKAGE` / `INVALID_GIT_REF` | Invalid input or unconfirmed `LIVE` execution gate |
| `401` | `UNAUTHORIZED` | Missing/invalid Bearer token, query-param credential, or expired/replayed ticket |
| `402` | `BUDGET_EXCEEDED` | Daily or per-run budget cap exceeded |
| `403` | `READ_ONLY_VIOLATION` / `INTEGRITY_VIOLATION` / `CLOUD_EGRESS_PRIVACY` | Path escape outside `knowledge/`, `eval_readonly` tamper, or privacy block |
| `404` | `NOT_FOUND` | Unknown `track_id`, `benchmark_id`, `experiment_id`, `job_id`, or harness ref |
| `409` | `JOB_CONFLICT` / `META_STATE_TRANSITION` / `META_COOLDOWN_ACTIVE` | Active `(track_id, benchmark_id)` writer lock or meta FSM conflict |
| `413` | `PAYLOAD_TOO_LARGE` | Request body exceeds 1 MiB limit |
| `422` | `VALIDATION_ERROR` | Pydantic request body or query validation failure |
| `500` | `INTERNAL_ERROR` | Unhandled server exception (redacted) |
| `502` | `SANDBOX_EXECUTION_ERROR` | Sandbox subprocess execution failure |

On `409` (`JOB_CONFLICT`), `error.details` provides `active_job_id` and `lock_key` so the UI can jump directly to the active job stream.

---

## 4. Six-Domain Endpoint Reference

All routes are mounted under `/api/v1`:

| Domain | Method & Path | Description |
| :--- | :--- | :--- |
| **System** | `GET /api/v1/health` | Sole public endpoint returning runtime posture & `auth_enabled` |
| **System** | `POST /api/v1/manifest/verify` | Invokes `verify_eval_manifest` against `eval_readonly` anchor |
| **System** | `GET /api/v1/config` | Returns redacted system config, tracks, benchmarks, and model pricing |
| **System** | `GET /api/v1/env/status` | Returns boolean-only credential presence flags without secrets |
| **Knowledge** | `GET /api/v1/knowledge/stats` | Returns FTS5 triplet counts and latest publication date |
| **Knowledge** | `GET /api/v1/knowledge/search` | Safe FTS5 search neutralizing hyphens and boolean operators |
| **Knowledge** | `POST /api/v1/knowledge/ingest` | Enforces `knowledge/` containment and queues async ingest job (`202`) |
| **Tracks** | `GET /api/v1/tracks`, `GET /api/v1/tracks/{track_id}` | Dynamic track specs, alternating axis schedules, benchmarks, and FSM state |
| **Tracks** | `POST /api/v1/tracks/{track_id}/baseline` | Queues frozen baseline evaluation (`202`, writer-locked & live-gated) |
| **Tracks** | `POST /api/v1/tracks/{track_id}/run` | Queues bounded RSI evolution run (`202`, writer-locked & live-gated) |
| **Ledger** | `GET /api/v1/ledger/experiments`, `GET /api/v1/ledger/experiments/{experiment_id}` | Paginated experiments (`limit` 1..200) and detail with 4-tuple & `is_frontier` |
| **Ledger** | `GET /api/v1/ledger/baselines`, `GET /api/v1/ledger/meta-revisions` | Paginated frozen baselines and paired A/B OLS meta-revision history |
| **Ledger** | `GET /api/v1/ledger/pareto`, `GET /api/v1/ledger/costs` | Pareto frontier groups + Markdown dashboard and daily cost ledger |
| **Meta** | `GET /api/v1/meta/state`, `GET /api/v1/meta/harness/{track_id}` | Outer FSM state and ref-pinned read-only harness files |
| **Meta** | `POST /api/v1/meta/propose`, `POST /api/v1/meta/evaluate` | Propose harness revision and run zero-intercept OLS A/B adjudication |
| **Jobs** | `GET /api/v1/jobs`, `GET /api/v1/jobs/{job_id}` | Paginated job listing and single job status/result/error payload |
| **Jobs** | `POST /api/v1/jobs/{job_id}/cancel`, `POST /api/v1/jobs/{job_id}/stream-ticket` | Cooperative cancellation (kills process tree & frees lock) and 30s ticket |
| **Jobs** | `GET /api/v1/jobs/{job_id}/events` | Resumable `text/event-stream` SSE event stream |

---

## 5. Resumable SSE Protocol

`GET /api/v1/jobs/{job_id}/events` streams persisted rows from the SQLite WAL `api_job_events` table:

- **Frame Format** (LF line endings, delimited by `\n\n`):
  ```text
  id: 42
  event: progress
  data: {"created_utc":"...","event_id":42,"event_type":"progress","job_id":"job_...","payload":{"message":"...","progress":0.5}}
  ```
- **Event Types**: `queued`, `started`, `progress`, `log`, `heartbeat`, `succeeded`, `failed`, `cancelled`.
- **Resume Cursor**: Honors the `Last-Event-ID` header or `?after_seq=<int>` / `?last_event_id=<int>` query parameters, replaying strictly events with `event_id > max(after_seq, Last-Event-ID)`.
- **Heartbeat & Close**: Emits periodic `event: heartbeat` frames (without `id`) at `heartbeat_interval_sec` and closes cleanly after flushing terminal `succeeded`, `failed`, or `cancelled` events.
- **Startup Recovery & Cancel**: On API startup, `reconcile_interrupted_jobs()` marks lingering `queued`/`running` jobs as `failed` (`INTERRUPTED_ON_RESTART`) and releases all `(track_id, benchmark_id)` locks; `/cancel` cooperatively halts execution, kills child process trees, and frees the lock.

---

## 6. Fail-Closed `LIVE` Execution Gate

`POST /api/v1/tracks/{track_id}/baseline` and `POST /api/v1/tracks/{track_id}/run` default to `mock: true`:

- When `mock: false`, `validate_live_execution_gate` requires BOTH:
  1. `confirm_live === true`
  2. `run_budget_usd > 0.0`
- Missing either condition fails closed with HTTP `400` (`error.code = "LIVE_CONFIRMATION_REQUIRED"`).
- `mock_delay_ms` (`0..2000`) applies ONLY when `mock: true` and is forced to `0ms` when `mock: false`.
- Subprocess isolation: `scripts.poc_vertical_slice` and `scripts.smoke_live_check` always strip `RSI_API_TOKEN`, and additionally strip all cloud API keys during mock/dry-run execution.

---

## 7. Full-Stack E2E Launcher Contract (`scripts/run_e2e_stack.py`)

`scripts/run_e2e_stack.py` (`R-E2E-1`) is implemented in **100% pure Python stdlib** to orchestrate the real FastAPI backend + built Vite Web Console and execute Playwright E2E tests in complete isolation:

```bash
uv run --frozen python scripts/run_e2e_stack.py
uv run --frozen python scripts/run_e2e_stack.py --skip-playwright
uv run --frozen python scripts/run_e2e_stack.py --backend-only
```

- **Dynamic Port Allocation**: Binds ephemeral TCP port `0` on `localhost` to obtain two distinct ports (`api_port`, `web_port`) with zero hardcoded loopback host+port literals anywhere in source or docs.
- **Isolated Temporary Workspace**: Creates a `tempfile.TemporaryDirectory()` overlay rewriting `workspace_root` and `ledger_db_path` so `<REPO_ROOT>/workspace/` is never polluted.
- **Random Runtime Token & Zero Cloud Keys**: Generates an ephemeral `RSI_API_TOKEN`, strips `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, and `RSI_API_BASE_URL` from subprocess environments, and forces `RSI_PROVIDER=mock`.
- **Proxy & Env Injection**:
  - Backend receives `RSI_API_TOKEN` and `RSI_API_CORS_ORIGINS=http://<host>:<web_port>`.
  - Frontend `npm run preview -- --host localhost --port <web_port> --strictPort` receives `VITE_DEV_PROXY_TARGET=http://<host>:<api_port>` for same-origin `/api` proxying.
  - Playwright receives `E2E_BASE_URL` and `E2E_API_TOKEN`.
- **Readiness Polling & Tree Teardown**: Polls `/api/v1/health` and `/` via `http.client.HTTPConnection` until both return `200`, then in `finally:` terminates both process trees (`SIGTERM` -> `SIGKILL`) cross-platform and removes the temporary directory.

---

## 8. Web Console Integration, Vite Proxy & Frontend Gates (`M23`–`M25`)

The Web Console conforms strictly to [`docs/FRONTEND_SPEC.md`](./FRONTEND_SPEC.md) and [`docs/UI_DESIGN_SPEC.md`](./UI_DESIGN_SPEC.md), built on React 19, TypeScript 5 (`strict`, `noUncheckedIndexedAccess`, `noUnusedLocals`, `noUnusedParameters`), Vite 6, Tailwind CSS v4, TanStack Query v5, `openapi-fetch`, and Apache ECharts (enforcing `renderer: 'svg'`):

- **Same-Origin Proxy & Environment Variables**:
  - `frontend/vite.config.ts` inspects `VITE_DEV_PROXY_TARGET` for both `server.proxy` and `preview.proxy`; when non-empty, `/api` requests are proxied same-origin to the FastAPI backend (`changeOrigin: true`).
  - `frontend/.env.example` declares optional `VITE_API_BASE_URL` (empty by default for same-origin Vite/Nginx proxying).
- **Six Domain Pages & State Isolation**:
  - Core shell and overlays live in `frontend/src/components/AppShell.tsx`, `AuthModal.tsx`, `LiveDangerModal.tsx`, and `SseDrawer.tsx`, serving six domain pages: `OverviewPage.tsx`, `TracksStudioPage.tsx`, `ParetoLedgerPage.tsx`, `MetaHarnessPage.tsx`, `KnowledgePage.tsx`, and `JobsStreamPage.tsx`.
  - Bearer credentials reside solely in memory and optional `sessionStorage` (`rsi_api_token`); `SseDrawer` persists the resume cursor and bounded log history in `sessionStorage` via `frontend/src/state/sseStore.tsx` for `F5` reload recovery, capped at a `5,000`-entry in-memory ring buffer per job.
- **Frontend Quality Gates**:
  ```bash
  cd frontend
  npm run check:api
  npm run typecheck
  npm run lint
  npm run test -- --run
  npm run build
  ```

---

## 9. Playwright Real-Browser Full-Button E2E & Red-Team Suite (`M27`)

- **Playwright Configuration (`frontend/playwright.config.ts`)**:
  - Reads `E2E_BASE_URL` and `E2E_API_TOKEN` exclusively from environment variables (zero hardcoded loopback URLs or tokens); supports `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` and offline cached `~/.cache/ms-playwright/chromium-*` discovery.
  - Runs serially in a single worker (`fullyParallel: false`, `workers: 1`, `retries: 0`), retaining traces and failure screenshots under `frontend/test-results/` and `frontend/playwright-report/`.
- **10-Scenario Real-Browser Matrix (`frontend/e2e/console.spec.ts`)**:
  - **Zero Route Mocking**: Zero `page.route` interception; all traffic hits the real FastAPI + Vite preview stack while asserting zero uncaught `pageerror` events and zero unexpected HTTP `5xx` responses:
    1. Auth lockscreen, `401` rejection, and zero retry storm verification;
    2. Global theme toggle (`dark`/`light`), sidebar collapse, 6-route navigation, and manual `eval_readonly` manifest verification;
    3. Overview four-loop matrix, KPI cards, and redacted config posture;
    4. Knowledge `post-cutoff` quarantine counts and hyphenated FTS5 safe search;
    5. Tracks Studio track switching, baseline execution, `409` writer lock jump, and diagnostics panel;
    6. Live SSE streaming, `F5` reload resume, and cooperative `/cancel` lock release;
    7. `LIVE` double-confirmation guard (`run_budget_usd > 0` + `CONFIRM LIVE`) and redacted error banner;
    8. Pareto 3-objective SVG scatter, conditional `min_fps` threshold line, UTC cost chart, detail drawer 4-tuple copy, and pagination;
    9. Meta & Harness outer FSM button gating, Anchored OLS SVG chart, and ref-pinned read-only harness viewer;
    10. Jobs & Stream queue filters, terminal log filters, auto-scroll, and credential locking.
- **Single-Command Execution**:
  ```bash
  uv run --frozen python scripts/run_e2e_stack.py --build-frontend
  ```
- **Frontend Red-Team & Integration Suites**: `frontend/tests/security/security_redteam.test.ts` and `frontend/tests/integration/console_e2e.test.tsx` run alongside unit tests under `npm run test -- --run` (covering XSS/prototype-pollution defenses, zero token leakage, SSE reconnect/resume, and UI integration flows).

---

## 10. Docker Compose & Nginx Same-Origin Deployment (`M26`)

Containerized deployment artifacts live in `docker-compose.yml`, `docker-compose.gpu.yml`, `deploy/Dockerfile.api`, `deploy/Dockerfile.web`, and `deploy/nginx.conf`:

- **Network & Port Isolation**:
  - The `api` service attaches exclusively to the internal bridge network `rsi_internal` (zero host `ports`), running with `read_only: true`, `no-new-privileges:true`, and a non-root user, mounting `configs/`, `eval_readonly/`, `harnesses/`, and `knowledge/` read-only while persisting runtime state in the `rsi_workspace` volume.
  - The `web` service binds solely to `${RSI_WEB_BIND_IP:-127.0.0.1}:${RSI_WEB_PORT:-8080}:8080`, defaulting to the local loopback interface.
- **Nginx Hardening & Unbuffered SSE (`deploy/nginx.conf`)**:
  - Enforces `server_tokens off`, `client_max_body_size 1m`, strict offline CSP (`default-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'`), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy: no-referrer`.
  - Serves `200 ok` on `/nginx-health` and returns `404` on `/docs`, `/redoc`, and `/openapi.json`.
  - Dedicated SSE location `location ~ ^/api/v1/jobs/[^/]+/(?:events|stream)$` disables `proxy_buffering`, `proxy_cache`, `proxy_request_buffering`, and `gzip`, sets `proxy_read_timeout 3600s`, injects `X-Accel-Buffering: no` and `Cache-Control: no-store`, and forwards `Authorization` and `Last-Event-ID`.
- **Optional GPU Overlay & Deployment Smoke Checks**:
  ```bash
  docker compose -f docker-compose.yml config --quiet
  docker compose -f docker-compose.yml -f docker-compose.gpu.yml config --quiet
  uv run --frozen python scripts/smoke_deploy_check.py --static-only
  uv run --frozen python scripts/smoke_deploy_check.py --auto
  ```
