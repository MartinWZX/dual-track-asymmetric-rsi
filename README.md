[简体中文](./README.md) | [English](./README.en.md)

# 双轨非对称 L4 递归自我改进系统

> 面向 LLM 推理（Track A）与视觉感知（Track B）的可审计、防污染、预算受控递归自我改进工程系统。

---

## 1. 需求说明

- **低成本外层认知协同**：支持云端原生 REST API 与本地已认证 CLI 智能体协同，在严格的预算与调用次数上限下驱动局部策略迭代，同时防止原始样本或敏感信息外泄。
- **双轨隔离与单轴演化**：将语言推理（Track A）与视觉感知（Track B）解耦为独立演进轨道；每次仅解锁单个优化轴与单个目标文件，避免多维改动混叠归因。
- **防数据穿越与客观评测**：知识库按严格时间截止日期过滤未来论文与品牌泄露词；评测基于不可变且经过指纹校验的双层基准（时序谱系基准与合成分布外基准）。
- **有界元演化与防作弊护栏**：对提示词与策略模板的修订采用同锚点配对 A/B 验证与回滚冷却机制；通过训练/推理两阶段隔离沙盒、纯标准库独立裁判与 AST 白名单校验防止作弊或越权执行。

---

## 2. 解决方案说明

- **双模外层路由与出站防漏**：`src/outer/` 提供统一认知接口，同时支持 OpenAI / Anthropic 原生 REST 与隔离空目录运行的本地 CLI 智能体（`agy`、`claude`、`pi`、`gemini`、`custom`），每次调用前预检日预算、单次预算与调用次数上限，并拦截原始样本、真值文件及宿主路径外泄。
- **防时间穿越文献检索**：`src/knowledge_engine/` 解析论文演化三元组，按截止日期隔离未来条目并匿名化敏感品牌与基准名称，再通过 SQLite FTS5 安全词元检索为失败切片提供零真值泄漏的改进参考。
- **白盒单轴调度与安全沙盒**：`src/orchestrator/` 与 `src/runtime/` 将全部文件读写收敛至只读 `runner.py`，仅允许修改目标文件 `EVOLVE-BLOCK` 内的纯计算逻辑并经 AST 白名单校验；评测强制拆分为互不可见的训练（`--phase train`）与推理（`--phase infer`）两阶段，由纯标准库裁判按精度、速度与显存硬约束裁决，优胜版本通过独立 Git 棘轮推进。
- **同锚等步配对 A/B 元演化**：提示词与技能修订先在临时候选分支上与当前基线在相同代码锚点下进行等步长配对实验，依据过基准锚点的零截距 OLS 斜率差判定合并、拒绝或回滚冷却，并在 SQLite 状态机中崩溃安全落盘。
- **FastAPI 控制面（`M19`–`M22`）**：`src/api/` 以纯 ASGI 中间件与单 worker SQLite WAL 持久化任务队列暴露六大业务域（System、Knowledge、Tracks、Ledger、Meta、Jobs），提供默认 fail-closed Bearer 认证、单次绑定 `stream-ticket`、可断点续传 SSE 事件流、`LIVE` 双重门禁与由 `docs/openapi.json` 冻结的 OpenAPI 3.1 单一真源。
- **Precision Lab Observatory Web 控制台（`M23`–`M25`）**：`frontend/` 基于 React 19、TypeScript 5、Vite 6、Tailwind CSS v4、TanStack Query v5 与 Apache ECharts（强制 `renderer: 'svg'`）构建，100% 由 `docs/openapi.json` 自动生成类型，提供六大域页面、暗/亮双主题、可断点续传 `SseDrawer` 及外层 FSM / OLS 拟合可视化。
- **容器同源部署与全栈 CI 门禁（`M26`–`M27`）**：提供 `docker-compose.yml` + `deploy/nginx.conf` 只读非特权同源部署及 `docker-compose.gpu.yml` 可选 GPU 覆盖层，`scripts/run_e2e_stack.py` 编排的 10 场景真实浏览器 Playwright E2E（`frontend/e2e/console.spec.ts`）、`scripts/smoke_deploy_check.py` 部署冒烟与 `.github/workflows/ci.yml` 五任务 CI 流水线。

### 架构图览

- ![系统架构总览](./docs/assets/architecture_overview.svg)
- ![四闭环演化工作流](./docs/assets/four_loops_workflow.svg)
- ![权限边界与五层依赖约束](./docs/assets/permission_boundaries.svg)

---

## 3. 如何使用

### 环境安装

```bash
# 安装纯 CPU 离线依赖（或追加 --extra gpu 安装单卡 CUDA 依赖）
uv sync --frozen --no-extra gpu
git config core.hooksPath .githooks
```

### 配置环境变量

复制 `.env.example` 为本地未跟踪 `.env`（严禁提交 `.env`），按优先级 `CLI 参数 > 环境变量 > .env > configs/system.yaml` 生效：
- `RSI_PROVIDER`：认知后端（`mock`、`local_cli`、`openai`、`anthropic`）
- `RSI_LOCAL_CLI_AGENT`：本地 CLI 预设（`agy`、`claude`、`pi`、`gemini`、`custom`）
- `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `RSI_API_BASE_URL`：云端 API 凭据与兼容端点
- `RSI_SANDBOX_MODE` / `RSI_RUNTIME_PROFILE`：沙盒模式（`subprocess_pgroup` / `docker`）与运行模式（`ci_mock` / `live_gpu`）
- `RSI_API_TOKEN` / `RSI_API_HOST` / `RSI_API_PORT` / `RSI_API_ENABLE_DOCS` / `RSI_API_CORS_ORIGINS`：FastAPI 控制面 Bearer 认证、监听地址、文档开关与显式 CORS 源站
- `RSI_WEB_BIND_IP` / `RSI_WEB_PORT`：Docker/Nginx Web 控制台绑定接口与端口（默认仅绑定本地回环接口）

### 基本命令

```bash
# 1. 校验只读评估集完整性指纹并导入时间截断文献知识
uv run --frozen rsi verify
uv run --frozen rsi ingest --drop-post-cutoff

# 2. 运行基线评测、指定轨道演化与查看帕累托看板
uv run --frozen rsi baseline --track <track_a|track_b> --benchmark <benchmark_id> [--mock]
uv run --frozen rsi run --track <track_a|track_b> --benchmark <benchmark_id> --rounds <N> [--provider mock|local_cli|openai|anthropic] [--cli-agent <name>] [--model <name>] [--mock]
uv run --frozen rsi report [--track <track_a|track_b>] [--benchmark <benchmark_id>]

# 3. 运行静态检查、隐私一致性审计与离线测试套件
uv run --frozen ruff check src tracks eval_readonly scripts tests
uv run --frozen mypy --strict src tracks eval_readonly scripts && uv run --frozen mypy tests
uv run --frozen python scripts/audit_consistency.py --stage ms16 --base-ref HEAD --allowed-prefixes "" --deviation-log PROGRESS.md
uv run --frozen python scripts/audit_privacy.py --all
uv run --frozen pytest -v -m "not hardware and not live_api and not live_cli"
```

### FastAPI 控制面与 Web 控制台

- **控制面与 OpenAPI 单一真源**：由 [`docs/API_SPEC.md`](./docs/API_SPEC.md) 与冻结的 [`docs/openapi.json`](./docs/openapi.json) 约束，通过 `rsi serve` 启动单 worker 服务，通过 `rsi export-openapi` 校验或导出 Schema。
- **Web 控制台（`frontend/`）**：遵循 [`docs/FRONTEND_SPEC.md`](./docs/FRONTEND_SPEC.md)、[`docs/UI_DESIGN_SPEC.md`](./docs/UI_DESIGN_SPEC.md) 与 [`docs/FRONTEND_INTEGRATION.md`](./docs/FRONTEND_INTEGRATION.md)，提供 Overview、Tracks Studio、Pareto & Ledger、Meta & Harness、Knowledge 与 Jobs & Stream 六大域页面及可断点续传 SSE 抽屉。

```bash
# 校验 OpenAPI 3.1 单一真源并启动控制面
uv run --frozen rsi export-openapi --check --output docs/openapi.json
RSI_API_TOKEN="<your_token>" uv run --frozen rsi serve --host localhost --port 8000

# 前端依赖安装、OpenAPI 类型一致性校验、静态门禁、Vitest 与构建
cd frontend && npm ci
npm run check:api && npm run typecheck && npm run lint && npm run test -- --run && npm run build
```

### Playwright E2E 与 Docker 同源部署

- **10 场景真实浏览器 E2E（`frontend/e2e/console.spec.ts`）**：由纯标准库脚本 `scripts/run_e2e_stack.py` 动态分配双空闲端口与隔离临时工作区，拉起真实 FastAPI + Vite 预览服务后执行无拦截全按钮测试与红队校验。
- **Docker Compose + Nginx 同源部署**：`docker-compose.yml` 通过 `deploy/nginx.conf` 仅暴露 `web` 同源网关（私有 `api` 零宿主机端口暴露，SSE 专用零缓冲路由，强制离线 CSP 与 `404 /docs`），可选叠加 `docker-compose.gpu.yml` 启用单卡 NVIDIA GPU 运行时。

```bash
# 运行隔离全栈 Playwright 10 场景端到端测试
uv run --frozen python scripts/run_e2e_stack.py --build-frontend

# 静态与容器化部署冒烟校验（含可选 GPU 覆盖配置校验）
docker compose -f docker-compose.yml config --quiet
docker compose -f docker-compose.yml -f docker-compose.gpu.yml config --quiet
uv run --frozen python scripts/smoke_deploy_check.py --auto
```

### 五任务 GitHub Actions CI（`.github/workflows/ci.yml`）

| 任务节点 | 依赖前置 | 核心门禁内容 |
| :--- | :--- | :--- |
| `backend-gates` | — | `ruff`、`mypy --strict`、`audit_consistency.py`、`audit_privacy.py`、`verify_readonly_hash.py`、`export_openapi.py --check`、`smoke_deploy_check.py --static-only`、`pytest` 离线套件 |
| `frontend-gates` | — | `npm ci`、`npm run check:api`、`typecheck`、`lint`、`test -- --run`、`build` |
| `playwright-e2e` | `backend-gates`, `frontend-gates` | 安装 Chromium 并执行 `scripts/run_e2e_stack.py`，失败时保留 Playwright 报告 |
| `deploy-smoke` | `backend-gates`, `frontend-gates` | `docker compose`（含 GPU 覆盖）配置校验与 `scripts/smoke_deploy_check.py --live`（含 `nginx -t`） |
| `ci-gate-summary` | 上述全部 4 个任务 | `if: always()` 汇总裁决，全部上游通过方返回零退出码 |
