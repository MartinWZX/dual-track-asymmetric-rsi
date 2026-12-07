[简体中文](./README.md) | [English](./README.en.md)

# 双轨非对称 L4 递归自我改进系统

> 基于纯 Python 3.11+、五层单向无环架构、双模外层认知路由与四闭环同锚等步配对 A/B 元演化的可审计递归自我改进系统。

---

## 1. 项目需求

| 核心维度 | 关键需求与约束 |
| :--- | :--- |
| **双模外层认知路由** | 同时支持云端原生 REST API（OpenAI / Anthropic，`.env` 注入凭据与双预算预检）与本地已认证 CLI 智能体（`agy`/`claude`/`pi`/`gemini`/`custom`，空目录隔离、禁用内置工具与调用次数上限）。 |
| **异构双轨与单文件轴锁** | Track A（LLM 推理，5+1 演进目标）与 Track B（视觉感知，4 维 5 文件演进目标）物理隔离；`runner.py` 独占 I/O（`Scaffold-Owns-IO`），按基准轮转解锁单轴单文件；全栈严格遵循 `MIT` / `Apache-2.0` 许可（严禁 `ultralytics` 及 copyleft 依赖）。 |
| **防穿越知识与双层基准** | 知识库强制失效关闭 ISO 8601 时间截断、概念匿名化与防注入 FTS5 检索；评测基于 SHA256 清单锚定的 Layer A（时序谱系 `lineage_bench_*`）与 Layer B（分布外泛化 `ood_bench_*`）不可变基准。 |
| **有界 L4 自改进与防作弊** | 显式 FSM 与冷却锁约束下的同锚等步配对 A/B + 过 `(0, s_0)` 零截距 OLS 裁决；两阶段 train/infer 沙盒隔离、100% 纯标准库 L1 裁判与零缩进 AST 白名单补丁护栏。 |

---

## 2. 架构设计

### 2.1 五层单向无环架构（ADR-001 & `R-AUDIT-6`）

核心引擎仅依赖纯 Python 3.11+、Pydantic v2、原生 `httpx` 与 SQLite WAL，严禁重型外部编排框架。

![五层单向无环系统架构图](./docs/assets/architecture_overview.svg)

| 层级 | 目录作用域 | 导入与依赖边界 | 运行时权限 |
| :--- | :--- | :--- | :--- |
| **L0** | `src/contracts/` | 仅限 stdlib + `pydantic` / `pyyaml`；严禁向上导入 L2/L3/L4。 | `[ABS-RO]` |
| **L1** | `eval_readonly/judges/`、`eval_readonly/datasets/` | 裁判代码 100% 纯 Python stdlib；零第三方包与 `src.`/`tracks.`/`scripts.` 导入。 | `[ABS-RO]` |
| **L2** | `src/outer/`（S1）、`src/knowledge_engine/`（S2）、`src/orchestrator/`（S3）、`src/runtime/`（S6） | 仅向下导入 `src/contracts/`；**四个子系统间零直接互导**，经 L0 `Protocol` 注入协同。 | `[ABS-RO]` |
| **L3** | `tracks/track_a_llm/`（S4）、`tracks/track_b_vision/`（S5）、`eval_readonly/baselines/` | 零 `src.`/`scripts.`/`eval_readonly.judges` 导入；统一实现 `--phase train` / `--phase infer` 两阶段契约。 | `runner.py` 与基线 `[ABS-RO]`；轴文件 `[EVOLVE]` |
| **L4** | `src/cli.py`、`scripts/`、`configs/`、`harnesses/`、`knowledge/` | `src/cli.py` 为唯一装配 L2 的组合根；`audit_consistency.py` 与 `audit_privacy.py` 为 100% 纯 stdlib。 | `cli.py` / `configs/` `[ABS-RO]`；`harnesses/` `[M3-RW]`；`knowledge/` `[OFF-RO]` |

### 2.2 核心 18 模块（`M1`–`M18`）与仓库结构（151 个受控文件）

| 模块 | 子系统 | 源码路径 | 核心职责 |
| :--- | :--- | :--- | :--- |
| `M1` | S1 | `src/outer/api_router.py`、`src/outer/local_cli_provider.py` | 原生 REST 路由、双预算预检、脱敏与隔离式本地 CLI 智能体提供器 |
| `M2` | S1 | `src/outer/harness_registry.py` | 每轨独立 `harness_repo`（`active` + `cand-r<rev_id>`）子仓库管理 |
| `M3` | S1 | `src/outer/meta_evolver.py` | 同锚等步配对 A/B、零截距 OLS 裁决、三步安全退出与冷却态 |
| `M4` | S1 | `src/outer/planner.py` | 最小化云端出站隐私过滤与单轴单文件提案生成 |
| `M5` | S2 | `src/knowledge_engine/genealogy_parser.py` | 5 维论文谱系节点与演化差分三元组解析 |
| `M6` | S2 | `src/knowledge_engine/diff_sanitizer.py` | 失效关闭日期截断、`--drop-post-cutoff` 隔离与概念匿名化 |
| `M7` | S2 | `src/knowledge_engine/retriever.py` | SQLite WAL + FTS5 安全双引号 `OR` 词元检索 |
| `M8` | S3 | `src/orchestrator/scheduler.py` | 显式 FSM 按基准轴冻结调度、双仓库崩溃自愈与 A/B 驱动 |
| `M9` | S3 | `src/orchestrator/patch_engine.py` | `.py`/`.md` 补丁分发、零缩进块锁与 AST 白名单校验 |
| `M10` | S3 | `src/orchestrator/island_ratchet.py` | `bootstrap` 与 per-benchmark `frontier-<benchmark_id>` 工作树棘轮 |
| `M11` | S4 | `tracks/track_a_llm/local_prompt.md`、`tracks/track_a_llm/local_harness.py` | Track A 本地提示词与视觉 Token 剪枝 / 重试 Harness |
| `M12` | S4 | `tracks/track_a_llm/data_flywheel.py`、`tracks/track_a_llm/train_lora.py`、`tracks/track_a_llm/proxy_arch.py` | Track A 难例飞轮、LoRA/GRPO 与轻量代理架构消融（受目标运行器 Pareto 门禁约束） |
| `M13` | S4 | `tracks/track_a_llm/infra_config.py` | Track A 分页 KV 缓存与 INT4 分组量化配置 |
| `M14` | S5 | `tracks/track_b_vision/data_augment.py`、`tracks/track_b_vision/model_blocks.py`、`tracks/track_b_vision/loss_and_optim.py`、`tracks/track_b_vision/train_vision.py` | Track B 难例增强、微架构模块、Focal/Box 损失与墙钟训练配方 |
| `M15` | S5 | `tracks/track_b_vision/export_and_kernel.py` | Track B ONNX/INT8 导出与纯张量解码/NMS 算子（零 `ultralytics`） |
| `M16` | S6 | `src/runtime/hardware_monitor.py`、`src/runtime/sandbox_runner.py` | Manifest 校验 SSOT、跨平台进程树强杀、NVML 监控与两阶段沙盒 |
| `M17` | S6 | `src/runtime/judge_adapter.py`、`eval_readonly/judges/` | 100% 纯 stdlib 三目标 Pareto 裁判与硬约束一票否决 |
| `M18` | S6 | `src/runtime/ledger.py` | 5 表 SQLite WAL SSOT、原子 `CostStore`、看板格式化与安全清理 |

```text
<REPO_ROOT>/
├── AGENTS.md / LICENSE / Dockerfile.sandbox / pyproject.toml / uv.lock / .env.example
├── PROGRESS.md / PROJECT_READINESS_REPORT.md / README.md / README.en.md
├── .github/workflows/ci.yml   # 离线 CI 全门禁流水线
├── .githooks/                 # pre-commit 与 pre-push 隐私钩子
├── .agents/roles/             # A0-A6 无状态角色模板
├── configs/                   # system / pricing / schedule_track_{a,b} / extrapolation_bench
├── src/
│   ├── contracts/             # L0: 异常、脱敏、进程树工具、Pydantic 契约与 Protocol
│   ├── outer/                 # L2 S1: M1-M4
│   ├── knowledge_engine/      # L2 S2: M5-M7
│   ├── orchestrator/          # L2 S3: M8-M10
│   ├── runtime/               # L2 S6: M16-M18
│   └── cli.py                 # L4: 唯一组合根 `rsi`
├── tracks/                    # L3: track_a_llm (M11-M13) 与 track_b_vision (M14-M15)
├── eval_readonly/             # L1 [ABS-RO]: integrity_manifest.sha256, judges/, baselines/, datasets/
├── harnesses/                 # L4 [M3-RW]: 共享宪章、输出契约与双轨提示词/技能
├── knowledge/seed_lineages/   # L4 [OFF-RO]: 种子论文谱系 JSON
├── docs/                      # SPEC_MODULES, MILESTONE_PLAYBOOK, POC_VALIDATION_REPORT, assets/
├── scripts/                   # L4 运维、PoC、图表生成与纯 stdlib 审计脚本
└── tests/                     # unit/、security/ 与 integration/
```

### 2.3 四大闭环与零截距 OLS 元演化

![四大闭环工作流图](./docs/assets/four_loops_workflow.svg)

- **L1 基线校准**：`M16` 校验 `eval_readonly/integrity_manifest.sha256` 并执行基线两阶段评测，结果存入 `M18` 作为锚点 `s_0`。
- **L2 轴锁代码演化**：`M8` 崩溃自愈后按 `configs/schedule_track_{a,b}.yaml` 解锁单轴单文件，`M4` 提案、`M9` AST 校验、`M16`/`M17` 隔离评测，`M10` 推进 `frontier-<benchmark_id>`。
- **L3 文献知识反馈**：`M5`/`M6` 执行时间截断清洗，`M7` 基于失败切片桶执行 FTS5 安全检索并向 `M4` 注入零真值上下文。
- **L4 配对 A/B OLS**：`M3` 锁定同一 `anchor_code_commit`，驱动等步长 `base`/`cand` 试验臂并计算过 `(0, s_0)` 的零截距 OLS 斜率差 `delta_k = k_cand - k_base`，按 `ACCEPT_MERGE` / `REJECT_FLAT` / `ROLLBACK_REGRESSION`（触发 `COOLDOWN`）执行崩溃安全三步退出。

### 2.4 安全、隐私边界与双层基准

![安全、隐私与隔离边界图](./docs/assets/permission_boundaries.svg)

- **出站与预算防火墙（`R-M1-COST` / `R-M4-EGRESS`）**：API Key 仅走请求头，禁止入 URL 查询串；每次重试 pre-flight 校验 UTC 日预算与单次预算；`LocalCliProvider` 隔离空目录、禁用工具并限制 `max_cli_calls_per_run`；严禁外传原始样本与 `*_truth.jsonl`。
- **两阶段沙盒与 AST 护栏（`R-M16-SANDBOX` / `R-M9-AST`）**：`docker` 模式 `--read-only --network=none`，Phase 2 仅挂载单文件 `/inputs/<filename>`；`M9` 强制零缩进 `EVOLVE-BLOCK` 与纯计算 AST 白名单。
- **双层不可变基准（`configs/extrapolation_bench.yaml`）**：`ci_mock_{a,b}`（离线回归）、Layer A `lineage_bench_{llm,vision}`（时序谱系迁移）与 Layer B `ood_bench_{llm,vision}`（分布外鲁棒性）。

---

## 3. 基本使用指南

### 3.1 环境安装与配置

```bash
# 安装纯 CPU 离线依赖，或追加 --extra gpu 安装单卡 CUDA 依赖（不含 ultralytics）
uv sync --frozen --no-extra gpu
uv sync --frozen --extra gpu
git config core.hooksPath .githooks
```

配置优先级为 **`CLI 显式参数 > 进程环境变量 > 本地未跟踪 .env > configs/system.yaml`**。可复制 `.env.example` 为 `.env`（严禁提交 `.env`）并按需配置：

| 变量 / 配置键 | 作用说明 |
| :--- | :--- |
| `RSI_PROVIDER` | 认知后端模式：`mock`、`local_cli`、`openai` 或 `anthropic` |
| `RSI_LOCAL_CLI_AGENT` / `RSI_LOCAL_CLI_BIN` | 本地 CLI 预设（`agy`、`claude`、`pi`、`gemini`、`custom`）及可选可执行路径 |
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `RSI_API_BASE_URL` | 云端原生 REST 密钥与兼容端点 URL |
| `RSI_SANDBOX_MODE` / `RSI_RUNTIME_PROFILE` | 沙盒模式（`subprocess_pgroup` / `docker`）与运行配置（`ci_mock` / `live_gpu`） |

### 3.2 核心 CLI 与门禁命令参考

```bash
# 主工作流 CLI（src/cli.py）
uv run --frozen rsi verify
uv run --frozen rsi ingest --drop-post-cutoff
uv run --frozen rsi baseline --track <track_a|track_b> --benchmark <benchmark_id> [--mock]
uv run --frozen rsi run --track <track_a|track_b> --benchmark <benchmark_id> --rounds <N> [--provider mock|local_cli|openai|anthropic] [--cli-agent <name>] [--model <name>] [--mock]
uv run --frozen rsi report [--track <track_a|track_b>] [--benchmark <benchmark_id>]

# 运维脚本与全量门禁检查
uv run --frozen python scripts/verify_readonly_hash.py --verify
uv run --frozen python scripts/export_pareto_dashboard.py --ledger-db workspace/ledger.sqlite
uv run --frozen python scripts/smoke_live_check.py --dry-run
uv run --frozen python scripts/poc_vertical_slice.py --mock
uv run --frozen ruff check src tracks eval_readonly scripts tests
uv run --frozen mypy --strict src tracks eval_readonly scripts && uv run --frozen mypy tests
uv run --frozen python scripts/audit_consistency.py --stage ms11 --base-ref HEAD --allowed-prefixes "" --deviation-log PROGRESS.md
uv run --frozen python scripts/audit_privacy.py --all
uv run --frozen pytest -v -m "not hardware and not live_api and not live_cli"
```
