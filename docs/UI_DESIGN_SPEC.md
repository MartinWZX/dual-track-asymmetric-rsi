# Dual-Track Asymmetric RSI — UI Design Specification (`docs/UI_DESIGN_SPEC.md`)

> Design system specification for the **Precision Lab Observatory** web console (`frontend/src/`).

---

## 1. Visual Direction & Theme System (Dark-First + Light Toggle)

The console uses a high-density, low-glare **Precision Lab Observatory** design language tailored for long-running self-improvement experiments, Pareto analysis, and telemetry inspection.

- **Default Theme**: `data-theme="dark"` on `<html>`.
- **Theme Toggle**: Switches `data-theme` between `"dark"` and `"light"` via semantic CSS custom properties in `frontend/src/styles/tokens.css`, persisting only the non-sensitive UI preference key `rsi_ui_theme` in `sessionStorage` (never `localStorage`).
- **Offline Font Stack (Zero External CDNs)**:
  - UI Sans: `system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`
  - Technical Mono: `ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace`
  - Numeric alignment: `font-variant-numeric: tabular-nums` on all KPI counters, budgets, timestamps, scores, FPS, VRAM, and OLS slopes.
- **4px Base Spacing Grid**: `4px`, `8px`, `12px`, `16px`, `24px`, `32px`.

### 1.1 Surface & Border Tokens

| Token | Dark (`data-theme="dark"`) | Light (`data-theme="light"`) | Usage |
| :--- | :--- | :--- | :--- |
| `--bg-canvas` | `#090B10` | `#F4F6FA` | Primary viewport canvas |
| `--bg-surface-1` | `#11151E` | `#FFFFFF` | Sidebar, TopBar, cards, tables |
| `--bg-surface-2` | `#181E2B` | `#EEF2F8` | Nested panels, code blocks, drawer header |
| `--bg-surface-3` | `#242C3D` | `#E2E8F2` | Hover states, active pills, elevated surfaces |
| `--border-subtle` | `#242C3D` | `#D7DFEC` | Card hairlines & table dividers |
| `--border-strong` | `#394661` | `#AEBBD1` | Focused inputs & active controls |
| `--text-primary` | `#F1F5F9` | `#0F172A` | Primary headings & metrics |
| `--text-secondary` | `#94A3B8` | `#475569` | Labels, metadata, table headers |
| `--text-muted` | `#64748B` | `#64748B` | Secondary timestamps & placeholders |

### 1.2 Domain Semantic Colors

| Semantic Role | Hex | Usage |
| :--- | :--- | :--- |
| Track A (`track_a` LLM) | `#38BDF8` | Track A badges, scatter points, schedule highlights |
| Track B (`track_b` Vision) | `#F59E0B` | Track B badges, scatter points, schedule highlights |
| Valid / `ACCEPT_MERGE` / `VERIFIED` | `#10B981` | Valid experiments, Pareto frontier highlights, integrity verified, accepted meta revisions |
| Invalid / `ROLLBACK_REGRESSION` / Live Danger | `#EF4444` | Vetoed experiments, failed jobs, rollback alerts, Live confirmation gate, threshold lines |
| `COOLDOWN` / `REJECT_FLAT` | `#8B5CF6` | Meta-evolution cooldown state, flat rejection badges, queued state accents |

---

## 2. Three-Zone AppShell Layout

1. **Left Collapsible Sidebar (`224px` expanded / `64px` collapsed)**:
   - Brand header (`RSI Observatory`) and collapse toggle button (`data-testid="sidebar-toggle"`).
   - Six primary navigation items (`data-testid="nav-<route>"`):
     - `Overview` (`/`)
     - `Tracks Studio` (`/tracks`)
     - `Pareto & Ledger` (`/pareto`)
     - `Meta & Harness` (`/meta`)
     - `Knowledge` (`/knowledge`)
     - `Jobs & Stream` (`/jobs`) — displays live active (`queued` + `running`) job count badge (`data-testid="nav-jobs-badge"`).
2. **Top Telemetry Bar (`52px` fixed height)**:
   - Active route breadcrumb (`data-testid="topbar-breadcrumb"`).
   - `eval_readonly` Integrity Shield badge (`VERIFIED` / `UNVERIFIED` / `CHECKING` / `IDLE`) with manual **Re-verify** trigger (`data-testid="btn-reverify-manifest"`). Never polled automatically.
   - Dual-track lock pills (`track_a`, `track_b`) showing active writer lock or FSM state (`data-testid="lock-pill-track_a"`, `data-testid="lock-pill-track_b"`).
   - UTC Daily Cost progress bar (`today_cost_usd / daily_budget_usd` from `GET /api/v1/ledger/costs`, `data-testid="topbar-cost-progress"`).
   - Theme toggle (`data-testid="btn-theme-toggle"`).
   - Lock / Clear Credentials button (`data-testid="btn-lock-session"`).
3. **Bottom Collapsible Global SSE Drawer (`36px` collapsed / `280px` expanded)**:
   - Auto-expands upon async job submission (`202 Accepted`) and persists active `job_id` + `lastSeq` across route navigation and `F5` reload via `sessionStorage`.
   - Displays connection status, event count (capped at 5,000-entry ring buffer), latest log lines, `Cancel Job` action, and `Open Jobs View` shortcut.

---

## 3. Six Domain Pages & Five Required UI States

Every page handles five explicit UI states without fake fallback data:
1. **Locked / Unauthenticated**: Auth Unlock Modal (`data-testid="auth-modal"`).
2. **Loading**: Deterministic skeleton / spinner indicator (`data-testid="loading-state"`).
3. **Empty**: Clear domain empty-state card with next-step action (`data-testid="empty-state"`).
4. **Error**: Structured `RsiApiClientError` banner displaying HTTP status, `error.code`, sanitized `error.message`, and `request_id` (`data-testid="error-banner"`).
5. **Populated**: Full live-bound charts, tables, and controls.

### Page Matrix

| Page | Primary Visuals & Charts (SVG ECharts `renderer: 'svg'`) | Key Interactions |
| :--- | :--- | :--- |
| **Overview** | 4 KPI cards, L1–L4 Four-Loop Matrix, Config & Env Posture, Recent 5 Jobs | Quick navigation, manual manifest verify, jump to recent jobs |
| **Tracks Studio** | Track A/B switch, Dynamic Launcher, Evolvable Axis Matrix, Benchmark Frontier Cards | Baseline/Evolution launch, `MOCK` vs `LIVE` Danger Modal (`CONFIRM LIVE` + `run_budget_usd > 0`), `409 Lock Active` jump banner |
| **Pareto & Ledger** | 3-Objective Pareto Scatter (SVG), UTC Cost Bar Chart (SVG), Experiments & Baselines Tables | Filter by track/benchmark/valid/arm, Experiment Detail Drawer (veto reasons, error buckets, Repro 4-tuple copy), Pareto Markdown view |
| **Meta & Harness** | FSM Status & Cooldown Bar, Anchored OLS Fitted Slope Chart (SVG), Harness Tree + Line-Numbered Viewer | Controlled `Propose` & `Evaluate` actions, ref selector (`active`, `base`, `cand`, custom commit), revision history table |
| **Knowledge** | Knowledge Stats Cards, FTS5 Search Results & Triplet Cards | FTS5 search, failure-slice quick tags, `Ingest Seed Lineages` (`drop_post_cutoff` + `quarantined_post_cutoff_count` job result binding) |
| **Jobs & Stream** | Left Job Queue (status/kind tabs), Right SSE Terminal & Structured Result/Error Tabs | Keyword log filter, auto-scroll toggle, transport mode toggle (Bearer / Stream Ticket), Reconnect & Cancel Job |

---

## 4. Accessibility & `data-testid` Contract

- All interactive buttons, inputs, tabs, modals, drawers, and chart containers MUST carry stable `data-testid` and descriptive `aria-label` attributes.
- Keyboard `Escape` closes active modals and drawers (Auth modal remains open until unlocked).
- Charts render exclusively via Apache ECharts `renderer: 'svg'` so DOM nodes are sharp at any DPI and inspectable in tests.

| Component / Control | `data-testid` |
| :--- | :--- |
| Auth modal / token input / submit | `auth-modal`, `auth-token-input`, `auth-submit-btn` |
| Sidebar / nav links / jobs badge | `sidebar-toggle`, `nav-overview`, `nav-tracks`, `nav-pareto`, `nav-meta`, `nav-knowledge`, `nav-jobs`, `nav-jobs-badge` |
| Topbar controls | `topbar-breadcrumb`, `manifest-shield-badge`, `btn-reverify-manifest`, `lock-pill-track_a`, `lock-pill-track_b`, `topbar-cost-progress`, `btn-theme-toggle`, `btn-lock-session` |
| SSE Drawer | `sse-drawer`, `sse-drawer-toggle`, `sse-drawer-cancel`, `sse-drawer-events` |
| Tracks Studio | `track-switch-track_a`, `track-switch-track_b`, `btn-run-baseline`, `btn-run-evolution`, `mode-switch-mock`, `mode-switch-live`, `live-danger-modal`, `live-budget-input`, `live-confirm-text-input`, `live-confirm-submit`, `conflict-lock-banner`, `btn-jump-active-job` |
| Pareto & Ledger | `pareto-chart`, `cost-chart`, `filter-track`, `filter-benchmark`, `filter-valid-only`, `filter-ab-arm`, `experiment-detail-drawer`, `btn-copy-repro` |
| Meta & Harness | `meta-track-track_a`, `meta-track-track_b`, `meta-fsm-banner`, `btn-open-propose`, `btn-meta-evaluate`, `ols-slope-chart`, `harness-ref-select`, `harness-code-viewer` |
| Knowledge | `knowledge-search-input`, `btn-knowledge-search`, `knowledge-ingest-form`, `checkbox-drop-post-cutoff`, `btn-knowledge-ingest`, `ingest-quarantine-banner` |
| Jobs & Stream | `jobs-queue-list`, `jobs-status-filter`, `job-log-filter-input`, `btn-job-autoscroll`, `btn-job-cancel`, `btn-job-reconnect`, `job-terminal-output`, `job-structured-result` |
