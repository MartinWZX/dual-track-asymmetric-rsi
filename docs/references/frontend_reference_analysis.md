# Frontend Architecture & Reference Analysis (`docs/references/frontend_reference_analysis.md`)

> Architectural trade-offs and security rationale for the `MS13`–`MS14` web console (`frontend/src/`).

---

## 1. OpenAPI Single-Source-of-Truth Pipeline

- **Problem**: Hand-maintained TypeScript interfaces drift silently from FastAPI Pydantic v2 contracts (`src/contracts/schemas/api.py`), producing subtle runtime `undefined` reads or mismatched enum literals.
- **Decision**: `frontend/scripts/sync_api_types.mjs` compiles `docs/openapi.json` offline via `openapi-typescript` into `frontend/src/api/generated/schema.d.ts` with deterministic `\n` LF normalization, paired with `openapi-fetch` for compile-time path, parameter, and response validation.
- **Verification**: `npm run check:api` fails immediately if `docs/openapi.json` diverges from generated types.

---

## 2. Fetch + `ReadableStream` SSE vs. Native `EventSource`

- **Why Native `EventSource` Is Insufficient**:
  1. Browser `EventSource` cannot attach custom `Authorization: Bearer <token>` headers, forcing either query-string token leakage (explicitly forbidden by `R-API-2` / `reject_query_token`) or custom reconnect logic around single-use tickets.
  2. Browser `EventSource` auto-reconnects using the initial URL, which breaks single-use `stream_ticket` consumption (`StreamTicketManager.consume_ticket` burns tickets on first use).
- **Chosen Architecture (`frontend/src/api/sse.ts`)**:
  - Uses `fetch` + `ReadableStream` + `TextDecoder("utf-8", { stream: true })` with an incremental frame parser supporting both `\n\n` and `\r\n\r\n`.
  - Attaches `Authorization: Bearer` and `Last-Event-ID` headers natively, persisting `lastSeq` per `job_id` in `sessionStorage` so `F5` reload or route switches resume without losing log history.
  - Supports an optional `stream_ticket` transport mode that closes any prior reader, mints a fresh single-use ticket via `POST /api/v1/jobs/{job_id}/stream-ticket`, and appends `?ticket=...&after_seq=...` on each reconnect.
  - Bounds memory growth with a strict **5,000-entry ring buffer** per job and aborts cleanly via `AbortController` on component unmount.

---

## 3. Security, Offline & Proxy Hygiene

| Risk Vector | Mitigation | Code Location |
| :--- | :--- | :--- |
| Token persistence across browser sessions | Memory + optional `sessionStorage` only; zero `localStorage`, cookies, URL queries, or `console.log` | `frontend/src/state/auth.tsx` |
| Premature UI unlock on unauthenticated `/health` | Auth modal gates unlock on `GET /api/v1/config` HTTP `200` + `ok === true` | `frontend/src/components/AuthModal.tsx` |
| Unconfirmed real-money LLM / GPU execution | Red Live Danger Modal enforces `run_budget_usd > 0` and verbatim `CONFIRM LIVE` input | `frontend/src/components/LiveDangerModal.tsx` |
| XSS via untrusted error or diff payloads | Zero `dangerouslySetInnerHTML`, `eval`, or `new Function`; React text interpolation everywhere | `frontend/src/` |
| External CDN tracking / offline airgap failure | Zero Google Fonts, unpkg, or jsdelivr references; local system font stack & bundled SVG ECharts | `frontend/index.html`, `frontend/src/styles/tokens.css` |
| Hardcoded loopback URLs in Vite proxy | Proxy mounts `/api` dynamically only when `VITE_DEV_PROXY_TARGET` is non-empty | `frontend/vite.config.ts` |

---

## 4. Faithfulness in Scientific Visualization (Apache ECharts SVG)

- **Renderer Choice**: All ECharts instances initialize with `{ renderer: "svg" }`, eliminating canvas blurriness on high-DPI displays and keeping chart text/geometry inspectable in Playwright & Vitest DOM tests.
- **Zero Fabricated Data**:
  - Pareto scatter threshold lines (`min_fps`) render exclusively when a concrete benchmark with `min_fps` is selected from `/api/v1/config`.
  - Meta-evolution OLS slope chart renders the exact anchored linear fit `(0, anchorS0)` -> `(stepsCount, anchorS0 + k * stepsCount)` (where `stepsCount = max(minTrials, common_prefix_n)`) with `±slope_epsilon` tolerance band directly from `MetaRevisionRecord` without inventing synthetic per-trial scatter points.
