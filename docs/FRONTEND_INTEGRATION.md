[简体中文](./FRONTEND_INTEGRATION.md) | [English](./FRONTEND_INTEGRATION.en.md)

# 前后端集成规范（FastAPI 控制面 ↔ React 控制台）

> 本文档定义 Dual-Track Asymmetric RSI 控制面后端（`M19`–`M22`）与 Web 控制台前端（`M23`–`M25`）之间的集成契约，严格对齐 [`docs/API_SPEC.md`](./API_SPEC.md)、[`docs/FRONTEND_SPEC.md`](./FRONTEND_SPEC.md) 与 [`docs/openapi.json`](./openapi.json)。

---

## 1. OpenAPI 单一真源（SSOT）与类型同步

后端 FastAPI 应用通过 `src/api/openapi_export.py` 确定性生成 OpenAPI 3.1 Schema，严禁启动监听端口或触发 GPU/外网调用。

- **真源路径**：`<REPO_ROOT>/docs/openapi.json`（`servers: [{"url": "/"}]`，`sort_keys=True`，LF 换行结尾）。
- **后端漂移校验**：
  ```bash
  uv run --frozen python scripts/export_openapi.py --check docs/openapi.json
  uv run --frozen rsi export-openapi --check --output docs/openapi.json
  ```
- **前端类型生成与校验**：
  ```bash
  cd frontend
  npm run gen:api
  npm run check:api
  ```
- 前端所有请求与响应 DTO 类型必须直接引用 `frontend/src/api/generated/schema.d.ts`，禁止手写重复接口定义。

---

## 2. 认证、CORS 与单次流票据（Stream Ticket）

### 2.1 Bearer 认证与 Fail-Closed 门禁

- 除公共健康探针 `GET /api/v1/health` 外，所有 `/api/v1/*` 路由均强制校验 `Authorization: Bearer <RSI_API_TOKEN>`（服务端采用常量时间 `hmac.compare_digest` 校验）。
- 服务端未配置 `RSI_API_TOKEN`（空字符串）时，受保护路由统一返回 HTTP `401`（`UNAUTHORIZED`），且 `GET /api/v1/health` 返回 `auth_enabled: false`。
- **严禁 URL 查询参数传密**：任何携带 `?token=`、`?api_key=`、`?apikey=` 或 `?access_token=` 的 REST 与 SSE 请求均直接返回 HTTP `401`（即使同时携带了合法 `Authorization` 请求头）。
- 前端解锁弹窗必须调用受保护接口 `GET /api/v1/config` 验证令牌有效性，严禁仅凭公开的 `/api/v1/health` 解锁。令牌仅保存在内存与可选 `sessionStorage`（`rsi_api_token`），严禁写入 `localStorage`、Cookie 或构建产物。

### 2.2 Stream Ticket（SSE 单次绑定票据）

当客户端需要通过短效票据建立 SSE 流连接时：

1. 使用 Bearer 请求头调用 `POST /api/v1/jobs/{job_id}/stream-ticket`，获得 `{"ticket": "...", "job_id": "...", "ttl_sec": 30}`。
2. 票据池硬限制：`TTL = 30s`、严格单次消费（成功消费后立即销毁，重放返回 `401`）、强绑定目标 `job_id`（跨任务使用返回 `401`）、内存池容量上限 `1024`（超出时淘汰最旧记录）。
3. 浏览器原生推荐方式为 `fetch` + `ReadableStream` 直接携带 `Authorization: Bearer <token>` 请求头；若使用票据模式（`?ticket=<ticket>`），每次断线重连都必须重新申请新票据。

### 2.3 文档路由与 CORS 策略

- `RSI_API_ENABLE_DOCS` 默认为 `false`：`/docs`、`/redoc` 与 `/openapi.json` HTTP 路由默认返回 `404`。
- `RSI_API_CORS_ORIGINS` 默认为空列表；明确禁止将 `*`（含与 `RSI_API_CORS_ALLOW_CREDENTIALS=true` 组合）作为 CORS 来源，仅允许显式列出可信源站（如动态注入的 `http://<host>:<web_port>`）。

---

## 3. 统一响应信封与错误语义

所有 JSON 响应均严格遵循 `ApiResponse[T]` 结构（Pydantic v2 `StrictContractModel`，禁止 `NaN`/`Inf`）：

```json
{
  "request_id": "req-9f2c...",
  "ok": true,
  "data": {},
  "error": null,
  "timestamp_utc": "2026-12-07T00:00:00+00:00"
}
```

### 3.1 安全响应头与请求体上限

- 纯 ASGI 中间件 `ApiGuardMiddleware`（零 `BaseHTTPMiddleware`）为全部响应注入：
  - `X-Content-Type-Options: nosniff`
  - `X-Frame-Options: DENY`
  - `Cache-Control: no-store`
  - `X-Request-ID`（合法传入则原样透传，否则生成 UUID4 hex）
- 请求体上限默认 `RSI_API_MAX_BODY_BYTES=1048576`（1 MiB），同时拦截 `Content-Length` 超限与 Chunked 流式超限请求，统一返回 HTTP `413` `ApiResponse`（`error.code = "PAYLOAD_TOO_LARGE"`）。
- 所有响应、错误消息与 SSE 事件均经由 `sanitize_text_for_api` / `redact_text` 脱敏：仓库路径归一为 `<REPO_ROOT>`，外部宿主机绝对路径归一为 `<REDACTED_PATH>`，API 密钥与凭证彻底抹除。

### 3.2 标准 HTTP 状态码与错误码映射

| HTTP 状态码 | 错误码 (`error.code`) | 触发条件与前端处理建议 |
| :--- | :--- | :--- |
| `400` | `BAD_REQUEST` / `LIVE_CONFIRMATION_REQUIRED` / `PATCH_VALIDATION_ERROR` / `TEMPORAL_LEAKAGE` / `INVALID_GIT_REF` | 参数非法或未通过 `LIVE` 二次确认门禁 |
| `401` | `UNAUTHORIZED` | 缺失/无效 Bearer 令牌、查询参数传密或票据过期/重放 |
| `402` | `BUDGET_EXCEEDED` | 超出每日或单次预算上限 |
| `403` | `READ_ONLY_VIOLATION` / `INTEGRITY_VIOLATION` / `CLOUD_EGRESS_PRIVACY` | 越权访问 `knowledge/` 之外路径、`eval_readonly` 篡改或外发隐私拦截 |
| `404` | `NOT_FOUND` | 未知 `track_id`、`benchmark_id`、`experiment_id`、`job_id` 或 harness Git ref |
| `409` | `JOB_CONFLICT` / `META_STATE_TRANSITION` / `META_COOLDOWN_ACTIVE` | `(track_id, benchmark_id)` 写入锁冲突或元进化状态机冲突 |
| `413` | `PAYLOAD_TOO_LARGE` | 请求体超过 1 MiB |
| `422` | `VALIDATION_ERROR` | Pydantic 请求体或查询参数校验失败 |
| `500` | `INTERNAL_ERROR` | 未捕获服务端异常（已脱敏） |
| `502` | `SANDBOX_EXECUTION_ERROR` | 沙箱子进程执行失败 |

收到 `409`（`JOB_CONFLICT`）时，`error.details` 包含 `active_job_id` 与 `lock_key`，前端可直接引导用户跳转至正在运行的任务流。

---

## 4. 六大业务域端点总览

所有接口均挂载于 `/api/v1` 前缀下：

| 业务域 | 方法与路径 | 说明 |
| :--- | :--- | :--- |
| **System** | `GET /api/v1/health` | 唯一公开端点，返回运行配置摘要与 `auth_enabled` |
| **System** | `POST /api/v1/manifest/verify` | 调用 `verify_eval_manifest` 校验 `eval_readonly` 完整性锚点 |
| **System** | `GET /api/v1/config` | 返回脱敏后的系统配置、赛道、基准测试与可用模型定价 |
| **System** | `GET /api/v1/env/status` | 仅返回凭证配置布尔状态，绝不返回明文密钥 |
| **Knowledge** | `GET /api/v1/knowledge/stats` | 返回 FTS5 知识库统计与最新文献日期 |
| **Knowledge** | `GET /api/v1/knowledge/search` | 转义 FTS5 连字符与布尔操作符的安全检索 |
| **Knowledge** | `POST /api/v1/knowledge/ingest` | 校验 `knowledge/` 路径安全后异步入库（`202`） |
| **Tracks** | `GET /api/v1/tracks`, `GET /api/v1/tracks/{track_id}` | 动态返回 Track 规范、交替轴调度表、基准测试与 FSM 状态 |
| **Tracks** | `POST /api/v1/tracks/{track_id}/baseline` | 提交冻结基线评测异步任务（`202`，含写入锁与 LIVE 门禁） |
| **Tracks** | `POST /api/v1/tracks/{track_id}/run` | 提交有界 RSI 演化异步任务（`202`，含写入锁与 LIVE 门禁） |
| **Ledger** | `GET /api/v1/ledger/experiments`, `GET /api/v1/ledger/experiments/{experiment_id}` | 只读分页实验列表（`limit` 1..200）及含 4 元组与 `is_frontier` 的详情 |
| **Ledger** | `GET /api/v1/ledger/baselines`, `GET /api/v1/ledger/meta-revisions` | 分页基线记录与成对 A/B OLS 元修订历史 |
| **Ledger** | `GET /api/v1/ledger/pareto`, `GET /api/v1/ledger/costs` | Pareto 非支配前沿数据 + Markdown 仪表盘及每日成本账本 |
| **Meta** | `GET /api/v1/meta/state`, `GET /api/v1/meta/harness/{track_id}` | 查询外层 FSM 状态与 ref 固定只读 Harness 文件 |
| **Meta** | `POST /api/v1/meta/propose`, `POST /api/v1/meta/evaluate` | 发起 Harness 修订提案并执行零截距 OLS A/B 裁决 |
| **Jobs** | `GET /api/v1/jobs`, `GET /api/v1/jobs/{job_id}` | 任务队列分页查询与单任务结果/错误详情 |
| **Jobs** | `POST /api/v1/jobs/{job_id}/cancel`, `POST /api/v1/jobs/{job_id}/stream-ticket` | 协同取消（终止进程树并释放写入锁）与签发 30s SSE 票据 |
| **Jobs** | `GET /api/v1/jobs/{job_id}/events` | 可断点续传的 `text/event-stream` SSE 事件流 |

---

## 5. 可断点续传 SSE 协议

`GET /api/v1/jobs/{job_id}/events` 基于 SQLite WAL 表 `api_job_events` 提供持久化事件流：

- **帧格式**（LF 换行，空行 `\n\n` 分隔）：
  ```text
  id: 42
  event: progress
  data: {"created_utc":"...","event_id":42,"event_type":"progress","job_id":"job_...","payload":{"message":"...","progress":0.5}}
  ```
- **事件类型**：`queued`、`started`、`progress`、`log`、`heartbeat`、`succeeded`、`failed`、`cancelled`。
- **断点续传游标**：支持 `Last-Event-ID` 请求头或 `?after_seq=<int>` / `?last_event_id=<int>` 查询参数，服务端严格只推送 `event_id > max(after_seq, Last-Event-ID)` 的增量事件。
- **心跳与关闭**：长耗时任务按 `heartbeat_interval_sec` 周期发送 `event: heartbeat`（无 `id`）；任务到达终态（`succeeded` / `failed` / `cancelled`）并刷出尾事件后，流自动正常关闭。
- **启动对账与取消**：API 重启时 `reconcile_interrupted_jobs()` 自动将遗留 `queued`/`running` 任务标记为 `failed`（`INTERRUPTED_ON_RESTART`）并释放全部 `(track_id, benchmark_id)` 写入锁；调用 `/cancel` 会协同中止执行器与子进程树并立即释放锁。

---

## 6. Fail-Closed `LIVE` 执行门禁

`POST /api/v1/tracks/{track_id}/baseline` 与 `POST /api/v1/tracks/{track_id}/run` 默认处于 `mock: true` 模式：

- 当 `mock: false` 时，后端 `validate_live_execution_gate` 强制要求同时满足：
  1. `confirm_live === true`
  2. `run_budget_usd > 0.0`
- 任一条件不满足时立即拒绝并返回 HTTP `400`（`error.code = "LIVE_CONFIRMATION_REQUIRED"`）。
- `mock_delay_ms`（`0..2000`）仅在 `mock: true` 时生效，`mock: false` 时强制为 `0ms`。
- 异步子进程隔离：`scripts.poc_vertical_slice` 与 `scripts.smoke_live_check` 始终剥离 `RSI_API_TOKEN`；在 Mock/Dry-Run 模式下额外剥离全部云端密钥。

---

## 7. 全栈 E2E 启动器契约（`scripts/run_e2e_stack.py`）

`scripts/run_e2e_stack.py`（`R-E2E-1`）严格使用 **100% 纯 Python 标准库** 实现，用于在隔离临时环境中编排真实 FastAPI 后端与已构建前端控制台并运行 Playwright E2E 测试：

```bash
uv run --frozen python scripts/run_e2e_stack.py
uv run --frozen python scripts/run_e2e_stack.py --skip-playwright
uv run --frozen python scripts/run_e2e_stack.py --backend-only
```

- **动态端口分配**：通过绑定 `localhost` 临时端口 `0` 获取两个互不冲突的 TCP 端口（`api_port` 与 `web_port`），代码库中绝不出现硬编码回环地址+端口字面量。
- **临时工作区隔离**：创建 `tempfile.TemporaryDirectory()` 覆盖 `configs/system.yaml` 中的 `workspace_root` 与 `ledger_db_path`，确保仓库根目录 `<REPO_ROOT>/workspace/` 零污染。
- **运行时随机令牌与零云端密钥**：每次启动生成随机 `RSI_API_TOKEN`，从子进程环境中移除 `OPENAI_API_KEY`、`ANTHROPIC_API_KEY`、`RSI_API_BASE_URL`，并强制 `RSI_PROVIDER=mock`。
- **代理与环境注入**：
  - 后端注入 `RSI_API_TOKEN`、`RSI_API_CORS_ORIGINS=http://<host>:<web_port>`。
  - 前端 `npm run preview -- --host localhost --port <web_port> --strictPort` 注入 `VITE_DEV_PROXY_TARGET=http://<host>:<api_port>`，使 `/api` 请求同源代理至后端。
  - Playwright 注入 `E2E_BASE_URL` 与 `E2E_API_TOKEN`。
- **健康轮询与跨平台清理**：使用标准库 `http.client.HTTPConnection` 轮询 `/api/v1/health` 与 `/` 返回 `200`，并在 `finally:` 中跨平台终止完整子进程树（`SIGTERM` -> `SIGKILL`）及清理临时目录。

---

## 8. Web 控制台集成、Vite 代理与前端门禁（`M23`–`M25`）

Web 控制台严格遵循 [`docs/FRONTEND_SPEC.md`](./FRONTEND_SPEC.md) 与 [`docs/UI_DESIGN_SPEC.md`](./UI_DESIGN_SPEC.md)，基于 React 19、TypeScript 5（`strict`、`noUncheckedIndexedAccess`、`noUnusedLocals`、`noUnusedParameters`）、Vite 6、Tailwind CSS v4、TanStack Query v5、`openapi-fetch` 与 Apache ECharts（强制 `renderer: 'svg'`）构建：

- **同源代理与环境变量**：
  - `frontend/vite.config.ts` 在 `server.proxy` 与 `preview.proxy` 中均监听 `VITE_DEV_PROXY_TARGET`；当其非空时，自动将 `/api` 同源转发至 FastAPI 后端（`changeOrigin: true`）。
  - `frontend/.env.example` 定义可选 `VITE_API_BASE_URL`（默认留空，用于同源 Vite/Nginx 代理模式）。
- **六大域页面与状态隔离**：
  - 核心壳层与组件位于 `frontend/src/components/AppShell.tsx`、`AuthModal.tsx`、`LiveDangerModal.tsx` 与 `SseDrawer.tsx`，覆盖六大业务页面：`OverviewPage.tsx`、`TracksStudioPage.tsx`、`ParetoLedgerPage.tsx`、`MetaHarnessPage.tsx`、`KnowledgePage.tsx` 与 `JobsStreamPage.tsx`。
  - 认证令牌仅驻留内存与可选 `sessionStorage`（`rsi_api_token`）；`SseDrawer` 通过 `frontend/src/state/sseStore.tsx` 在 `sessionStorage` 中保存游标与有界日志历史以支持 `F5` 刷新断点续传，单任务内存环形缓冲区上限 `5,000` 条。
- **前端全量质量门禁**：
  ```bash
  cd frontend
  npm run check:api
  npm run typecheck
  npm run lint
  npm run test -- --run
  npm run build
  ```

---

## 9. Playwright 真浏览器全按钮 E2E 与红队测试（`M27`）

- **Playwright 配置（`frontend/playwright.config.ts`）**：
  - 强制从环境变量读取 `E2E_BASE_URL` 与 `E2E_API_TOKEN`（严禁硬编码回环地址或令牌）；支持 `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` 及离线缓存 `~/.cache/ms-playwright/chromium-*` 自动探测。
  - 固定单工作进程串行执行（`fullyParallel: false`、`workers: 1`、`retries: 0`），失败时自动保留 trace 与截图至 `frontend/test-results/` 与 `frontend/playwright-report/`。
- **10 场景全按钮真实端到端矩阵（`frontend/e2e/console.spec.ts`）**：
  - **禁止 Mock 路由**：零 `page.route` 拦截，全部请求直达真实 FastAPI + Vite 预览栈，并断言零未捕获 `pageerror` 与零意外 HTTP `5xx`：
    1. 认证锁屏、`401` 拒绝与零重试风暴验证；
    2. 全局主题切换（`dark`/`light`）、侧栏折叠、6 路由导航与手动 `eval_readonly` 清单校验；
    3. Overview 四闭环矩阵、KPI 卡片与脱敏配置态；
    4. Knowledge `post-cutoff` 隔离计数与含连字符 FTS5 安全检索；
    5. Tracks Studio 赛道切换、基线任务、`409` 写入锁冲突跳转与诊断面板；
    6. SSE 实时流、`F5` 刷新断点续传与协同 `/cancel` 释放锁；
    7. `LIVE` 双重确认门禁（`run_budget_usd > 0` + `CONFIRM LIVE`）与脱敏错误横幅；
    8. Pareto 3 目标 SVG 散点图、条件 `min_fps` 阈值线、UTC 成本图、实验详情抽屉 4 元组复制与分页；
    9. Meta & Harness 外层 FSM 按钮门控、Anchored OLS SVG 曲线与 ref 固定只读 Harness 视图；
    10. Jobs & Stream 队列筛选、终端日志筛选、自动滚动与锁定凭据。
- **一键执行命令**：
  ```bash
  uv run --frozen python scripts/run_e2e_stack.py --build-frontend
  ```
- **前端红队与集成测试套件**：`frontend/tests/security/security_redteam.test.ts` 与 `frontend/tests/integration/console_e2e.test.tsx` 随 `npm run test -- --run` 一并执行（覆盖 XSS/原型污染防护、token 零泄漏、SSE 流断线续传与 UI 端到端交互）。

---

## 10. Docker Compose 与 Nginx 同源部署（`M26`）

容器化部署清单位于 `docker-compose.yml`、`docker-compose.gpu.yml`、`deploy/Dockerfile.api`、`deploy/Dockerfile.web` 与 `deploy/nginx.conf`：

- **网络与端口隔离**：
  - `api` 服务仅挂载内部桥接网络 `rsi_internal`（不向宿主机暴露端口），以只读根文件系统（`read_only: true`）、`no-new-privileges:true` 及非特权用户运行，只读挂载 `configs/`、`eval_readonly/`、`harnesses/`、`knowledge/`，并将持久化状态写入命名卷 `rsi_workspace`。
  - `web` 服务仅绑定 `${RSI_WEB_BIND_IP:-127.0.0.1}:${RSI_WEB_PORT:-8080}:8080`，默认仅监听本地回环接口。
- **Nginx 同源安全与 SSE 零缓冲（`deploy/nginx.conf`）**：
  - 启用 `server_tokens off`、`client_max_body_size 1m`、严格离线 CSP（`default-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'`）、`X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY` 与 `Referrer-Policy: no-referrer`。
  - `/nginx-health` 返回 `200 ok`；`/docs`、`/redoc` 与 `/openapi.json` 强制返回 `404`。
  - 专用 SSE 匹配 `location ~ ^/api/v1/jobs/[^/]+/(?:events|stream)$` 关闭 `proxy_buffering`、`proxy_cache`、`proxy_request_buffering` 与 `gzip`，设置 `proxy_read_timeout 3600s`、注入 `X-Accel-Buffering: no` 与 `Cache-Control: no-store`，并原样透传 `Authorization` 与 `Last-Event-ID`。
- **可选 GPU 覆盖与部署冒烟校验**：
  ```bash
  docker compose -f docker-compose.yml config --quiet
  docker compose -f docker-compose.yml -f docker-compose.gpu.yml config --quiet
  uv run --frozen python scripts/smoke_deploy_check.py --static-only
  uv run --frozen python scripts/smoke_deploy_check.py --auto
  ```
