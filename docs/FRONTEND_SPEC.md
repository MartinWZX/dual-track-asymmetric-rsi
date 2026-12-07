# Frontend Control Console Specification (`docs/FRONTEND_SPEC.md`)

> Authoritative specification for `M23`–`M25` Web Console and rules `R-FE-1`–`R-FE-8` (`MS13`–`MS14`), derived strictly from `docs/openapi.json` and `docs/API_SPEC.md`.

---

## 1. Module Architecture & File Layout

Aligning with `docs/SPEC_MODULES.md` (`M23`–`M25`):

| Module | Scope | Responsibilities |
| :--- | :--- | :--- |
| `M23` | `frontend/scripts/sync_api_types.mjs`, `frontend/src/api/`, `frontend/src/state/auth.tsx` | Deterministic OpenAPI 3.1 TypeScript schema generation (`npm run gen:api` / `check:api`), `openapi-fetch` typed client, `ApiResponse<T>` unwrap into `RsiApiClientError`, Bearer auth session store, and resumable `ReadableStream` SSE client. |
| `M24` | `frontend/src/components/`, `frontend/src/pages/` (Overview, Pareto & Ledger, Knowledge) | AppShell 3-zone observatory layout, ECharts SVG visualizations (`renderer: 'svg'`), manifest verification posture, redacted config/env posture, Pareto frontier & cost explorer, experiment detail drawer with repro 4-tuple copy, and FTS5 knowledge search + post-cutoff ingest tracking. |
| `M25` | `frontend/src/pages/` (Tracks Studio, Meta & Harness, Jobs & Stream), `frontend/src/components/SseDrawer.tsx` | Dynamic track metadata & alternating axis matrix, baseline & evolution launchers, fail-closed `LIVE` confirmation gate, `409` writer lock conflict recovery, persistent SSE terminal drawer, and outer meta-evolution FSM + anchored OLS slope visualization. |

---

## 2. Normative Rules (`R-FE-1`–`R-FE-8`)

### `R-FE-1`: React 19 + Strict TypeScript + Zero Copyleft Toolchain
- Built with React 19, TypeScript 5 (`strict: true`, `noUncheckedIndexedAccess: true`, `noUnusedLocals: true`, `noUnusedParameters: true`), Vite 6, Tailwind CSS v4, TanStack Query v5, `openapi-fetch`, `echarts`, `lucide-react`, and `clsx`.
- `frontend/package-lock.json` MUST remain `< 2 MiB`, resolve exclusively from `https://registry.npmjs.org/`, and contain zero GPL/AGPL/LGPL/SSPL/BUSL packages (`R-AUDIT-5`, `R-PRIV-4`).
- Zero `any`, zero `@ts-ignore`, zero `dangerouslySetInnerHTML`, zero `eval` / `new Function`, zero `window.alert` / `window.confirm` / `window.prompt`.
- Zero external CDN fonts, scripts, or stylesheets in `frontend/index.html` or `frontend/src/`.

### `R-FE-2`: OpenAPI Single Source of Truth (`docs/openapi.json`)
- `frontend/scripts/sync_api_types.mjs` reads `../docs/openapi.json` using `openapi-typescript` and writes `frontend/src/api/generated/schema.d.ts` with `\n` (LF) line endings.
- `npm run check:api` fails with non-zero exit status on any drift between `docs/openapi.json` and `frontend/src/api/generated/schema.d.ts`.
- All API request/response DTO types are imported exclusively from `frontend/src/api/generated/schema.d.ts` (zero hand-written duplicate backend DTO interfaces).

### `R-FE-3`: Uniform Envelope Unwrap, `X-Request-ID` & Ephemeral Auth
- `RsiApiClientError` normalizes HTTP failures and `ApiResponse<T>` error envelopes into `{ status, code, message, details, requestId }`.
- Every protected query sets `enabled: Boolean(token)` and disables retries (`retry: false`) on `401`, `403`, `404`, `409`, and `422`.
- Auth Unlock Modal validates credentials by calling `GET /api/v1/config` and asserting HTTP `200` with `ok === true` (never unlocks via public `GET /api/v1/health`).
- Bearer token is held in memory with optional `sessionStorage` persistence for `F5` reload recovery (`rsi_api_token`); NEVER stored in `localStorage`, URL query parameters, cookies, or `console.log`, and NEVER baked into Vite build bundles.
- `POST /api/v1/manifest/verify` is invoked strictly once on initial unlock and upon explicit user click of the manual Re-verify button (never polled on an interval).

### `R-FE-4`: Telemetry, Pareto Scatter, Cost Budget & Reproducibility
- Top bar renders UTC daily cost progress (`today_cost_usd / daily_budget_usd` from `GET /api/v1/ledger/costs`) and dual-track active writer lock pills.
- Pareto & Ledger renders 3-objective SVG scatter (`effective_fps`, `primary_score`, `peak_vram_mb`) using Apache ECharts (`renderer: 'svg'`). Reference threshold vertical line (`min_fps`) is rendered ONLY when a single benchmark is selected and `benchmarks[benchmark_id]` provides `min_fps`.
- Clicking a scatter point or experiment row opens the Experiment Detail Drawer (`GET /api/v1/ledger/experiments/{experiment_id}`) displaying `veto_reasons`, `error_buckets`, `is_frontier`, and the 4-tuple (`code_commit_hash`, `harness_commit_hash`, `eval_manifest_sha256`, `config_sha256`) with clipboard copy.

### `R-FE-5`: Knowledge FTS5 Explorer & Temporal Quarantine Visibility
- Knowledge page queries `GET /api/v1/knowledge/stats` and `GET /api/v1/knowledge/search` with failure-slice quick tags.
- `POST /api/v1/knowledge/ingest` supports `seed_dir`, `cutoff_date`, `drop_post_cutoff`, and `mock_delay_ms`, displaying `quarantined_post_cutoff_count`, `ingested_nodes`, and `ingested_triplets` directly from the completed `JobRecord.result_payload`.

### `R-FE-6`: Track Launcher, Conflict Guard & Live Danger Confirmation
- Tracks Studio dynamically populates schedules (`axes`, `mutable_files`) and benchmarks from `GET /api/v1/tracks/{track_id}`.
- Switching execution mode from `MOCK` to `LIVE` (`mock: false`) requires opening the Live Danger Confirmation Modal, entering `run_budget_usd > 0`, and typing `CONFIRM LIVE` verbatim before submitting `confirm_live: true`.
- Receiving HTTP `409` (`JOB_CONFLICT`) surfaces `error.details.active_job_id` and `error.details.lock_key` with a single-click jump to the running job stream.

### `R-FE-7`: Resumable `fetch` + `ReadableStream` SSE Monitor
- Streams `GET /api/v1/jobs/{job_id}/events` via `fetch` + `ReadableStream` + `TextDecoder("utf-8", { stream: true })`, parsing incremental frames delimited by both `\r\n\r\n` and `\n\n`.
- Sends `Authorization: Bearer <token>` and `Last-Event-ID: <lastSeq>` headers; supports optional single-use `stream_ticket` mode (`POST /api/v1/jobs/{job_id}/stream-ticket` followed by `?ticket=...&after_seq=...`), closing stale readers and minting a fresh ticket on every reconnect (never uses native `EventSource` with stale tickets).
- Persists `lastSeq` per `job_id` in `sessionStorage`, aborts active requests on unmount via `AbortController`, caps in-memory log buffers at a hard **5,000-entry ring buffer** per job, and invalidates affected TanStack Query caches on terminal SSE events (`succeeded`, `failed`, `cancelled`).

### `R-FE-8`: Outer Meta-Evolution FSM & Anchored OLS Visualization
- Displays live `FsmStateRecord` (`IDLE`, `PENDING_AB_EVAL`, `COOLDOWN`), rollback counter, and cooldown progress (`cooldown_remaining / cooldown_cycles`).
- Enforces state-machine button gating: `Propose` disabled unless `status === "IDLE"` and `cooldown_remaining === 0`; `Evaluate` disabled unless `status === "PENDING_AB_EVAL"`.
- Renders an SVG ECharts Anchored OLS Fitted Slope chart (`Anchored OLS Fitted Slope`) using `k_base`, `k_cand`, `common_prefix_n`, and `slope_epsilon` directly from `MetaRevisionRecord` and `SystemConfigSummaryResponse` without fabricating synthetic trial scatter points.
- Loads read-only `harnesses/` files via `GET /api/v1/meta/harness/{track_id}?ref=...` with line-numbered code display.

---

## 3. OpenAPI Endpoint-to-UI Mapping

| Backend Route (`docs/openapi.json`) | Consumer Module / Page |
| :--- | :--- |
| `GET /api/v1/health` | Gateway status indicator |
| `GET /api/v1/config` | Auth unlock verification, Overview, Pareto thresholds, Meta `slope_epsilon` / `cooldown_cycles` |
| `GET /api/v1/env/status` | Overview runtime posture card |
| `POST /api/v1/manifest/verify` | TopBar `eval_readonly` shield badge (initial unlock + manual re-verify) |
| `GET /api/v1/tracks`, `GET /api/v1/tracks/{track_id}` | Overview matrix, Tracks Studio dynamic launcher & axis table |
| `POST /api/v1/tracks/{track_id}/baseline`, `POST /api/v1/tracks/{track_id}/run` | Tracks Studio execution actions |
| `GET /api/v1/ledger/experiments`, `GET /api/v1/ledger/experiments/{experiment_id}` | Overview KPI, Pareto & Ledger scatter + table + Detail Drawer |
| `GET /api/v1/ledger/baselines`, `GET /api/v1/ledger/pareto`, `GET /api/v1/ledger/costs` | TopBar cost bar, Overview, Tracks frontier cards, Pareto & Ledger |
| `GET /api/v1/ledger/meta-revisions` | Meta & Harness OLS slope chart & revision history |
| `GET /api/v1/meta/state`, `GET /api/v1/meta/harness/{track_id}` | Overview FSM status, TopBar lock pills, Meta & Harness page |
| `POST /api/v1/meta/propose`, `POST /api/v1/meta/evaluate` | Meta & Harness controlled transitions |
| `GET /api/v1/knowledge/stats`, `GET /api/v1/knowledge/search`, `POST /api/v1/knowledge/ingest` | Overview KPI, Knowledge page |
| `GET /api/v1/jobs`, `GET /api/v1/jobs/{job_id}`, `POST /api/v1/jobs/{job_id}/cancel`, `POST /api/v1/jobs/{job_id}/stream-ticket`, `GET /api/v1/jobs/{job_id}/events` | Sidebar badge, TopBar lock pills, Bottom SSE Drawer, Jobs & Stream page |
