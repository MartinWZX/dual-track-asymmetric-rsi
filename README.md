[简体中文](./README.md) | [English](./README.en.md)

# 双轨非对称 L4 递归自我改进系统

> 面向 LLM 推理（Track A）与视觉感知（Track B）的可审计、防污染、预算受控递归自我改进工程系统。

---

## 1. 需求说明

- **低成本外层认知协同**：支持云端原生 REST API 与本地已认证 CLI 智能体协同，在严格的预算与调用次数上限下驱动局部策略迭代，同时防止原始样本或敏感信息外泄。
- **双轨隔离与单轴演化**：将语言推理（Track A）与视觉感知（Track B）解耦为独立演进轨道；每次仅解锁单个优化轴与单个目标文件，避免多维改动混叠归因，且视觉链路禁止引入 `ultralytics` 及任何 copyleft 依赖（全栈仅使用 `MIT` / `Apache-2.0` 许可）。
- **防数据穿越与客观评测**：知识库按严格时间截止日期过滤未来论文与品牌泄露词；评测基于不可变且经过指纹校验的双层基准（时序谱系基准与合成分布外基准）。
- **有界元演化与防作弊护栏**：对提示词与策略模板的修订采用同锚点配对 A/B 验证与回滚冷却机制；通过训练/推理两阶段隔离沙盒、纯标准库独立裁判与 AST 白名单校验防止作弊或越权执行。

---

## 2. 解决方案说明

- **双模外层路由与出站防漏**：`src/outer/` 提供统一认知接口，同时支持 OpenAI / Anthropic 原生 REST 与隔离空目录运行的本地 CLI 智能体（`agy`、`claude`、`pi`、`gemini`、`custom`），每次调用前预检日预算、单次预算与调用次数上限，并拦截原始样本、真值文件及宿主路径外泄。
- **防时间穿越文献检索**：`src/knowledge_engine/` 解析论文演化三元组，按截止日期隔离未来条目并匿名化敏感品牌与基准名称，再通过 SQLite FTS5 安全词元检索为失败切片提供零真值泄漏的改进参考。
- **白盒单轴调度与安全沙盒**：`src/orchestrator/` 与 `src/runtime/` 将全部文件读写收敛至只读 `runner.py`，仅允许修改目标文件 `EVOLVE-BLOCK` 内的纯计算逻辑并经 AST 白名单校验；评测强制拆分为互不可见的训练（`--phase train`）与推理（`--phase infer`）两阶段，由纯标准库裁判按精度、速度与显存硬约束裁决，优胜版本通过独立 Git 棘轮推进。
- **同锚等步配对 A/B 元演化**：提示词与技能修订先在临时候选分支上与当前基线在相同代码锚点下进行等步长配对实验，依据过基准锚点的零截距 OLS 斜率差判定合并、拒绝或回滚冷却，并在 SQLite 状态机中崩溃安全落盘。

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
uv run --frozen python scripts/audit_consistency.py --stage ms11 --base-ref HEAD --allowed-prefixes "" --deviation-log PROGRESS.md
uv run --frozen python scripts/audit_privacy.py --all
uv run --frozen pytest -v -m "not hardware and not live_api and not live_cli"
```
