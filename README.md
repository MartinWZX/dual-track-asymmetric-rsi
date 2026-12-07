[简体中文](./README.md) | [English](./README.en.md)

# 双轨非对称 L4 递归自我改进系统

> 基于纯 Python 3.11+、五层单向无环架构、双模外层认知路由（云端原生 API + 本地已认证 CLI 智能体）与四闭环同锚等步配对 A/B 元演化的可审计递归自我改进工程底座。

---

## 1. 需求背景

**双轨非对称 L4 递归自我改进系统（Dual-Track Asymmetric L4 RSI）** 针对大语言模型（LLM）推理链路与轻量视觉感知检测流水线在工程化自演化过程中面临的四项核心痛点而设计：

### 1.1 云端前沿推理与本地单卡可控算力的非对称协同需求

- **痛点**：大参数前沿模型擅长生成高质量架构与配方假设，但无法直接承担本地高频试错训练；而本地单卡 GPU 拥有可控的壁钟预算与本地数据主权，需要一个严格隔离、零数据泄密、成本硬封顶的轻量编排底座来衔接外层认知与内层执行。
- **要求**：外层认知路由必须同时支持**云端原生 HTTP API**（OpenAI / Anthropic 及兼容接口，严格由 `.env` 与环境变量注入凭据，每次重试前执行 UTC 日预算与单次运行预算硬预检）与**本地已认证 CLI 智能体**（`agy`、`claude`、`pi`、`gemini` 或自定义 CLI，通过 `LocalCliProvider` 在空目录隔离、禁用内置工具、硬调用次数熔断下以零 API 边际成本驱动本地演化）。

### 1.2 异构双轨白盒隔离与单文件轴锁需求

- **痛点**：多模态/语言推理（**Track A**）与目标感知/轻量化部署（**Track B**）的优化对象截然不同；若允许智能体在单轮演进中同时修改数据、网络结构、损失函数与推理后端，评测收益将发生严重归因混叠；同时，视觉链路严禁引入高合规风险许可组件（如 `ultralytics` 或任何 copyleft 依赖）。
- **要求**：两条轨道在物理结构上保持非对称隔离，并遵循 **`Scaffold-Owns-IO / Evolve-Block-Is-Pure-Compute`** 契约——全部文件读写、权重持久化与可选 ONNX 导出收敛至冻结的 `runner.py`，演化目标文件仅暴露 `EVOLVE-BLOCK` 内的纯计算结构；通过 `configs/schedule_track_a.yaml` 与 `configs/schedule_track_b.yaml` 执行按基准独立的单轴轮转与单文件锁定，且全栈严格遵守 `MIT` / `Apache-2.0` 单向许可策略（严禁 `ultralytics` 及任何 GPL / AGPL / LGPL / SSPL / BUSL 包）。

### 1.3 防时间穿越论文谱系与对称双层科学基准需求

- **痛点**：若文献知识库缺乏时间截断校验，未来论文或带品牌泄露词的综述会污染演进先验；若仅依赖静态历史样本评测，系统可能通过过拟合记忆伪装泛化提升。
- **要求**：在知识引擎层强制执行失效关闭的 ISO 8601 时间截断、概念匿名化与防注入 SQLite FTS5 词元检索；在评测端建立不可变且受 SHA256 清单锚定的对称双层科学基准——**Layer A（`lineage_bench_*`）** 检验时间截断后的文献谱系迁移与失败切片归因，**Layer B（`ood_bench_*`）** 检验零记忆污染的分布外鲁棒性（否定词追踪、多目标遮挡、小目标及量化受限工况）。

### 1.4 有界 L4 递归自改进与物理安全防作弊需求

- **痛点**：直接让模型修改自身提示词、技能库或评测脚本极易引发奖励黑客、环境逃逸或不可控退化；传统盲目合并也难以区分真实元策略改进与代码锚点漂移带来的伪增益。
- **要求**：引入受显式有限状态机（FSM）与冷却锁约束的 **L4 元演化护栏**——采用按轨按基准隔离的**同代码锚点、等步长配对 A/B 试验**，以过基准前沿 `(0, s_0)` 的零截距最小二乘（OLS）斜率差裁决 Harness 修订；同时以两阶段训练/推理分离沙盒、纯 Python 标准库 L1 裁判（零第三方依赖）与零缩进 AST 白名单补丁引擎物理阻断越权访问与代码逃逸。

---

## 2. 解决方案架构（全模块覆盖）

### 2.1 ADR-001 纯 Python 核心与 L0–L4 五层单向无环架构

遵循 **ADR-001**，系统核心完全基于 **纯 Python 3.11+、Pydantic v2、原生 `httpx` REST 与 SQLite WAL 显式状态机** 构建，严禁引入 `langchain`、`langgraph`、`crewai`、`autogen`、`llama-index` 等重型外部编排框架。全仓通过 `scripts/audit_consistency.py` 执行 AST 级五层单向依赖强制校验（`R-AUDIT-6`）：

![五层单向无环系统架构全景图](./docs/assets/architecture_overview.svg)

| 架构层级 | 目录作用域 | 允许的依赖与导入范围 | 运行时权限 |
| :--- | :--- | :--- | :--- |
| **L0 契约层** | `src/contracts/` | 仅限 Python 标准库 + `pydantic` / `pyyaml`；严禁向上导入 L2 / L3 / L4 任何模块。 | `[ABS-RO]` |
| **L1 评估层** | `eval_readonly/judges/`、`eval_readonly/datasets/` | `eval_readonly/judges/` 必须为 **100% 纯 Python 标准库**（相对导入仅限 `level == 1`）；零第三方库及 `src.` / `tracks.` / `scripts.` 导入。 | `[ABS-RO]` |
| **L2 核心引擎层** | `src/outer/`（S1）、`src/knowledge_engine/`（S2）、`src/orchestrator/`（S3）、`src/runtime/`（S6） | 仅允许向下导入 `src/contracts/`；**四个 L2 子系统之间严禁直接互导**，跨子系统协作全部通过 L0 `@runtime_checkable` `Protocol` 注入完成。 | `[ABS-RO]` |
| **L3 执行轨道层** | `tracks/track_a_llm/`（S4）、`tracks/track_b_vision/`（S5）、`eval_readonly/baselines/` | 严禁导入 `src.`、`scripts.` 或 `eval_readonly.judges`；统一实现两阶段 CLI 契约（`--phase train` / `--phase infer`）。 | `runner.py` 与基线 `[ABS-RO]`；演进轴 `[EVOLVE]` |
| **L4 编排入口层** | `src/cli.py`、`scripts/`、`configs/`、`harnesses/`、`knowledge/` | `src/cli.py` 是唯一允许装配 L2 引擎的组合根；`scripts/` 严禁直接导入 `tracks.` 或 `eval_readonly.`，且 `audit_consistency.py` 与 `audit_privacy.py` 必须保持 **100% 纯标准库**。 | `cli.py` / `configs/` `[ABS-RO]`；`harnesses/` `[M3-RW]`；`knowledge/` `[OFF-RO]` |

### 2.2 全量 18 核心模块（`M1`–`M18`）映射与仓库蓝图

系统共包含 **18 个核心功能模块（`M1`–`M18`）** 与 **151 个受控跟踪文件**（均在 `scripts/audit_consistency.py` 的 `FILE_MILESTONE_REGISTRY` 中严格登记）：

| 模块编号 | 所属子系统 | 精确源码路径 | 核心职责与对应规则 | 里程碑 |
| :--- | :--- | :--- | :--- | :--- |
| `M1` | S1 外层认知 | `src/outer/api_router.py`、`src/outer/local_cli_provider.py` | 原生 `httpx` REST 路由、Token 规范化、每次重试前双预算预检、敏感信息脱敏与隔离式本地 CLI 智能体提供器（`R-M1-COST`） | `MS4` / `PS2a` |
| `M2` | S1 外层认知 | `src/outer/harness_registry.py` | 每轨独立 `harness_repo`（`refs/heads/active` 与 `cand-r<rev_id>`）子仓库镜像管理与按引用只读加载（`R-M2-HARNESS`） | `MS4` |
| `M3` | S1 外层认知 | `src/outer/meta_evolver.py` | 同锚等步配对 A/B、过 `(0, s_0)` 零截距 OLS 斜率裁决、崩溃安全三步退出写序与冷却态状态机（`R-M3-OLS`） | `MS4` |
| `M4` | S1 外层认知 | `src/outer/planner.py` | 最小化云端出站隐私过滤（`R-M4-EGRESS`）与解锁演进轴单文件编辑提案生成 | `MS4` |
| `M5` | S2 知识引擎 | `src/knowledge_engine/genealogy_parser.py` | 5 维论文谱系节点（`PaperGenealogyNode`）与演化差分三元组（`EvolutionDiffTriplet`）结构化解析器 | `MS5` |
| `M6` | S2 知识引擎 | `src/knowledge_engine/diff_sanitizer.py` | 严格失效关闭 ISO 8601 日期截断、未来批次隔离丢弃与品牌/基准概念匿名化（`R-M6-TIME`） | `MS5` |
| `M7` | S2 知识引擎 | `src/knowledge_engine/retriever.py` | SQLite WAL + FTS5 安全词元双引号 `OR` 检索，按失败切片词元召回抗注入演化策略（`R-M7-FTS`） | `MS5` |
| `M8` | S3 中控调度 | `src/orchestrator/scheduler.py` | 显式 FSM 按基准交替轴冻结调度器、双子仓库崩溃自愈与 A/B 试验驱动器（`R-M8-HEAL`） | `MS3` |
| `M9` | S3 中控调度 | `src/orchestrator/patch_engine.py` | `.py` / `.md` 补丁分发、路径穿越防护、零缩进注释边界与精确行号范围 AST 白名单校验（`R-M9-AST`） | `MS3` |
| `M10` | S3 中控调度 | `src/orchestrator/island_ratchet.py` | `bootstrap` 与每基准 `refs/heads/frontier-<benchmark_id>` 无冲突岛屿工作树棘轮（`R-M10-RATCHET`） | `MS3` |
| `M11` | S4 Track A | `tracks/track_a_llm/local_prompt.md`、`tracks/track_a_llm/local_harness.py` | Track A 本地系统提示词与视觉 Token 剪枝 / 结构化抽取 / 格式畸变重试 Harness | `MS7` |
| `M12` | S4 Track A | `tracks/track_a_llm/data_flywheel.py`、`tracks/track_a_llm/train_lora.py`、`tracks/track_a_llm/proxy_arch.py` | Track A 难例飞轮加权配方、LoRA/GRPO 优化配方与轻量代理架构消融模块 | `MS7` |
| `M13` | S4 Track A | `tracks/track_a_llm/infra_config.py` | Track A 分页 KV 缓存与 INT4 分组量化推理配置配方 | `MS7` |
| `M14` | S5 Track B | `tracks/track_b_vision/data_augment.py`、`tracks/track_b_vision/model_blocks.py`、`tracks/track_b_vision/loss_and_optim.py`、`tracks/track_b_vision/train_vision.py` | Track B 难例数据增强、深度可分离微架构、Focal/Box 损失、优化器与墙钟视觉训练配方 | `MS6` |
| `M15` | S5 Track B | `tracks/track_b_vision/export_and_kernel.py` | Track B ONNX/INT8 导出配方与纯张量边界框解码/NMS 后处理算子（严格零 `ultralytics`） | `MS6` |
| `M16` | S6 运行沙盒 | `src/runtime/hardware_monitor.py`、`src/runtime/sandbox_runner.py` | 只读 Manifest 校验 SSOT、跨平台进程树终止、最小 UTF-8 环境、三态 `VramScope` 与两阶段沙盒（`R-M16-SANDBOX`、`R-M16-CLI`） | `MS2` |
| `M17` | S6 运行沙盒 | `src/runtime/judge_adapter.py`、`eval_readonly/judges/pareto_scorer.py`、`eval_readonly/judges/track_a_judge.py`、`eval_readonly/judges/track_b_judge.py` | 100% 纯标准库三目标 Pareto 裁判与签名报告适配器（`R-M17-PARETO`） | `MS2` |
| `M18` | S6 运行沙盒 | `src/runtime/ledger.py` | 5 表 SQLite WAL 账本、原子 `CostStore`、Pareto 看板格式化、复现四元组与防穿越产物清理（`R-M18-LEDGER`） | `MS2` |

```text
<REPO_ROOT>/
├── AGENTS.md                        # 全局工程宪章与防幻觉/防碰撞法则
├── LICENSE                          # MIT 开源许可证
├── Dockerfile.sandbox               # 最小只读 L3 沙箱运行时容器镜像
├── PROGRESS.md                      # MS0-MS11 及 PS1/PS2a/PS2b 实证账本与范围偏离日志
├── PROJECT_READINESS_REPORT.md      # 终版交付就绪与覆盖率验收报告
├── README.md / README.en.md         # 1:1 纯净化中英双语文档
├── pyproject.toml / uv.lock         # 纯 Python 3.11+ 依赖锁定（可选 [gpu] 组）
├── .env.example                     # 环境变量模板（含云端 API 与本地 CLI 配置项）
├── .github/workflows/ci.yml         # GitHub Actions 离线全门禁流水线
├── .githooks/                       # pre-commit 与 pre-push 本地隐私/一致性钩子
├── .agents/roles/                   # A0-A6 无状态多智能体角色规范模板
├── configs/                         # system / pricing / schedule_track_{a,b} / extrapolation_bench
├── src/
│   ├── contracts/                   # L0: 11 领域异常、脱敏器、进程树工具、Pydantic 契约与 Protocol 接口
│   ├── outer/                       # L2 S1: M1-M4 云路由、本地 CLI 提供器、Harness 注册、OLS 元演化、规划器
│   ├── knowledge_engine/            # L2 S2: M5-M7 谱系解析、时间截断清洗、FTS5 检索
│   ├── orchestrator/                # L2 S3: M8-M10 FSM 调度、AST 补丁引擎、岛屿棘轮
│   ├── runtime/                     # L2 S6: M16-M18 硬件监控、两阶段沙盒、裁判适配、账本
│   └── cli.py                       # L4: 唯一组合根 `rsi`（verify/ingest/baseline/run/report）
├── tracks/
│   ├── track_a_llm/                 # L3 S4: M11-M13 冻结 runner.py + 5+1 演进目标
│   └── track_b_vision/              # L3 S5: M14-M15 冻结 runner.py + 4 维 5 文件演进目标
├── eval_readonly/                   # L1 [ABS-RO]: integrity_manifest.sha256, judges/, baselines/, datasets/
├── harnesses/                       # L4 [M3-RW]: 共享宪章、输出契约与双轨提示词/技能库
├── knowledge/seed_lineages/         # L4 [OFF-RO]: LLM 与 Vision 种子谱系 JSON
├── docs/                            # SPEC_MODULES, MILESTONE_PLAYBOOK, POC_VALIDATION_REPORT, assets/
├── scripts/                         # L4 运维脚本、PoC 验证、图表生成与纯标准库一致性/隐私审计器
└── tests/                           # 盲测单测 (unit/)、红队安全测试 (security/) 与端到端集成 (integration/)
```

### 2.3 双模外层认知路由：云端 HTTP API 与本地已认证 CLI 智能体

`M1`（`src/outer/api_router.py`）与 `LocalCliProvider`（`src/outer/local_cli_provider.py`）共同实现 L0 `ProviderProtocol`，使系统可在零代码改动下在四种认知模式间切换：

- **本地已认证 CLI 模式（`provider="local_cli"`）**：支持 `configs/system.yaml` 中预设的 `agy`（默认已在本机完成实盘探测）、`claude`、`pi`、`gemini` 与 `custom` 模板。每次调用均在临时空目录（`TemporaryDirectory`）中启动子进程（永不暴露仓库根目录、`workspace/` 或 `eval_readonly/`），自动附加禁用内置工具参数（如 `--disable-slash-commands`、`--tools ""`、`--no-tools`），剥离 `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` 环境变量，遵循 `max_cli_calls_per_run` 调用次数熔断，通过 L0 `terminate_process_tree`（`src/contracts/process_utils.py`）防止超时僵尸进程，并在 `configs/pricing.yaml` 中使用 `billing_mode: subscription_local_cli` 合法零元计费登记到 `api_cost_ledger`。
- **云端计量 HTTP API 模式（`provider="openai"` / `"anthropic"`）**：通过原生 `httpx` 直连 REST 端点，API Key 仅允许经请求头发送（`R-M1-COST` 严禁出现在 URL 查询参数或认证用户信息中）。每次 HTTP 重试或 Schema 重试前均按 `(len(payload_utf8) + 1) // 2 + max_output_tokens` 的未缓存最高费率预检 UTC 日预算（`daily_budget_usd`）与单次运行预算（`run_budget_usd`），且任何计费 HTTP 200 响应在校验解析前先以 `BEGIN IMMEDIATE` 原子写入 SQLite `api_cost_ledger`。
- **确定性离线 Mock 模式（`provider="mock"` / `--mock`）**：基于请求内容哈希产出确定性结构化响应，同时保持完整的 `M4` 出站隐私过滤与 `api_cost_ledger` 记账流程，用于 CI 与 5 分钟离线验证。

### 2.4 双轨白盒单文件轴锁与 `Scaffold-Owns-IO`

两条轨道均严格执行 **`Scaffold-Owns-IO`** 契约：全部 JSONL 读取、产物落盘、模型权重检查点保存及可选 ONNX 导出均由冻结的 `[ABS-RO]` `runner.py` 独占，可演进模块仅保留纯计算与配方逻辑。`M8` 调度器按基准维度维护独立游标 `benchmark_axis_cursors_json`，每轮仅解锁 1 个轴（`max_cycles_per_axis: 1`）并限定 `M4` / `M9` 单次提案只修改该轴内的 1 个目标文件：

- **Track A（LLM 推理与训练，S4，`M11`–`M13`，5+1 演进目标）**：
  - `harness_prompt` 轴（`M11`）：`tracks/track_a_llm/local_prompt.md`（HTML 注释块级锁）与 `tracks/track_a_llm/local_harness.py`（视觉 Token 剪枝、结构化答案抽取与畸变重试）。
  - `data_train_arch` 轴（`M12`）：`tracks/track_a_llm/data_flywheel.py`、`tracks/track_a_llm/train_lora.py`、`tracks/track_a_llm/proxy_arch.py`。
  - `infra` 轴（`M13`）：`tracks/track_a_llm/infra_config.py`（分页 KV 缓存与 INT4 分组量化配方）。
  - *代理架构迁移局限性显式声明*：`tracks/track_a_llm/proxy_arch.py` 仅作为 `M12` 内部的快速方向性消融过滤器——小型代理模型无法直接等价复现目标大模型的多步涌现能力、激活异常值分布与非线性超参缩放，最终晋级必须通过完整目标运行器的 Pareto 评测。
- **Track B（视觉感知与部署，S5，`M14`–`M15`，4 维能力演进目标，分布于 3 个调度轴共 5 个 `.py` 文件）**：
  - `data_augment` 轴（`M14`）：`tracks/track_b_vision/data_augment.py`（难例几何/光度数据增强配方）。
  - `model_and_loss` 轴（`M14`）：`tracks/track_b_vision/model_blocks.py`、`tracks/track_b_vision/loss_and_optim.py`（微架构模块与 Focal/Box 损失优化器），以及 `tracks/track_b_vision/train_vision.py`（墙钟预算视觉训练配方）。
  - `export_and_kernel` 轴（`M15`）：`tracks/track_b_vision/export_and_kernel.py`（ONNX/INT8 导出配方与纯张量边界框解码/NMS 算子，零 `ultralytics` 依赖）。

### 2.5 四大闭环工作流、两阶段沙盒隔离与零截距 OLS 护栏

![四大闭环工作流与双仓库棘轮状态机](./docs/assets/four_loops_workflow.svg)

1. **Loop 1（L1，完整性锚点与冻结基线校准）**：`M16` 以 LF 确定性规则校验 `eval_readonly/integrity_manifest.sha256` 与 `configs/system.yaml` 中的 `eval_manifest_anchor_sha256`，随后对 `eval_readonly/baselines/` 运行两阶段沙盒与 `M17` 纯标准库裁判，将基准得分写入 `M18` SQLite `baselines` 表作为锚点参考分。
2. **Loop 2（L2，轴锁代码演化与岛屿棘轮）**：`M8` 启动时以 `M18` 为 SSOT 执行 `reconcile_on_startup` 自愈双子仓库，按当前解锁轴调用 `M4` 生成提案；`M9` 执行零缩进边界与 AST 白名单校验；`M16` 在两阶段隔离沙盒完成训练与推理；`M17` 以总序键 `(primary_score, effective_fps, -peak_vram_mb, -experiment_id)` 裁决优劣并由 `M10` 推进 `refs/heads/frontier-<benchmark_id>`。
3. **Loop 3（L3，防时空泄漏文献知识检索反馈）**：`M5` 解析 5 维论文谱系与演化三元组；`M6` 依据 `knowledge_cutoff_date` 执行失效关闭日期截断（`--drop-post-cutoff` 仅隔离晚于截止日期的节点）；`M7` 将 `FailureSliceSummary` 错误桶分词为安全双引号 `OR` 查询，生成零真值泄漏的策略上下文注入 `M4`。
4. **Loop 4（L4，同锚等步配对 A/B 与过锚点无截距 OLS）**：`M3` 在 `IDLE` 态接收 `HarnessRevisionProposal`，锁定 `anchor_code_commit` 与基准前沿 `s_0`（优先取 `experiments` 最高有效分，其次 `baselines` 最新有效分，否则 `0.0`），由 `M2` 在 `refs/heads/cand-r<rev_id>` 提交候选 Harness；`M8` 在相同代码锚点上交替运行 `base` 与 `cand` 试验臂；当双臂均满足 `>= min_trials` 后取公共前缀长度 `n = min(len(W_base), len(W_cand))`，沿单调运行前沿 `s_j = max(s_{j-1}, score_j)` 计算过 `(0, s_0)` 的零截距 OLS 斜率：

```python
k = 6 * sum(j * (s_j - s_0) for j in range(1, n + 1)) / (n * (n + 1) * (2 * n + 1))
delta_k = k_cand - k_base
r_valid = n_valid_in_prefix / n
```

- **判决分支与崩溃安全三步退出写序**：`delta_k > slope_epsilon` 且 `r_valid >= min_valid_rate_floor` 触发 `ACCEPT_MERGE`；`|delta_k| <= slope_epsilon` 且有效率达标触发 `REJECT_FLAT`（不累加回滚计数）；否则触发 `ROLLBACK_REGRESSION` 并在达到 `max_consecutive_rollbacks` 时进入 `COOLDOWN` 冷却倒计时。退出时严格按 `(1) M10 推进代码前沿 -> (2) M18 单事务提交 meta_revisions 与 fsm_state -> (3) M2/M10 清理 cand-r<rev_id> 与临时 A/B 工作树` 顺序落盘，确保任意节点崩溃均可从 SQLite SSOT 恢复。

![安全、隐私与四级权限隔离边界图](./docs/assets/permission_boundaries.svg)

| 安全与隐私规则族 | 核心强制机制 | 失效行为 |
| :--- | :--- | :--- |
| **`R-M1-COST` & `R-M4-EGRESS`** | API Key 仅走请求头；每次重试前校验 UTC 日预算与单次预算上限；`LocalCliProvider` 限制 `max_cli_calls_per_run` 并剥离 API Key；出站仅允许聚合指标、`FailureSliceSummary`、脱敏三元组与 `tracks/` 源码片段，严禁任何原始样本、真值、`*_truth.jsonl`、NUL 字节或宿主路径。 | 抛出 `BudgetExceededError`、`PricingNotFoundError` 或 `CloudEgressPrivacyError` |
| **`R-M16-SANDBOX` & `R-M16-CLI`** | `subprocess_pgroup` 清空环境变量并隔离 `HOME`/`TMPDIR`，支持跨平台进程树强杀；`docker` 模式强制 `--read-only --network=none`，Phase 1 仅挂载只读 `/workspace` 与可写 `/outputs`，Phase 2 仅挂载单个输入文件 `/inputs/<filename>`（绝不挂载同级 `*_truth.jsonl`）；`--train-data` 禁止指向 `eval_readonly/`。 | 抛出 `ReadOnlyViolationError`、`SandboxExecutionError` 或 `IntegrityViolationError` |
| **`R-M17-PARETO`** | 校验 `predictions.jsonl` 为常规非符号链接文件且 `<= 20MB`；子进程调用 100% 纯标准库 `eval_readonly/judges/track_{a,b}_judge.py`，验证 100% `sample_id` 对齐与 `applied_constraints_sha256`；VRAM/FPS/超时/OOM 硬约束一票否决 `valid = False`。 | 抛出 `IntegrityViolationError` 或 `SandboxExecutionError` |
| **`R-M9-AST`** | `.py` 补丁要求 `# EVOLVE-BLOCK-START` / `# EVOLVE-BLOCK-END` 独占零缩进纯注释行且块外字节逐字不变；AST 白名单拦截 `os`/`sys`/`io`/`BANNED_IO_METHODS`、帧内省、`getattr`/`type` 关键字或 `*args` 解包、`global`/`nonlocal`/`del`/`async`；`.md` 校验 HTML 块外不变性与零敏感信息。 | 抛出 `PatchValidationError` 并原子回滚工作树文件 |
| **`R-M6-TIME` & `R-M7-FTS` & `R-PRIV-1..5`** | 缺失、格式错误或晚于 `cutoff_date` 的节点触发 `TemporalLeakageError`（`--drop-post-cutoff` 仅隔离晚于截止日期条目）；`M7` 仅使用双引号词元 `OR` 检索免疫 FTS5 注入；`audit_privacy.py` 扫描密钥、PEM、宿主路径、私网 IP、PII、符号链接、`>2MB` 文件、禁用二进制扩展名及 Git 匿名邮箱白名单。 | 退出非零状态并阻断提交、合并或推送 |

#### 对称双层防污染科学基准（`configs/extrapolation_bench.yaml`）

| 基准层级 | 基准 ID | 所属轨道 | 硬约束（VRAM / FPS） | 科学验证目标 |
| :--- | :--- | :--- | :--- | :--- |
| `ci_mock` | `ci_mock_a` / `ci_mock_b` | Track A / Track B | `4096 MB` / `5.0 FPS` | 离线 CI 确定性验证与四闭环快速回归（6 条共享格式样本） |
| `layer_a_lineage` | `lineage_bench_llm` / `lineage_bench_vision` | Track A / Track B | `8192 MB` / `10.0` & `20.0 FPS` | **Layer A 时序谱系基准**（12 条样本）：配合 `knowledge_cutoff_date: "2026-01-01"` 与 `--drop-post-cutoff`，验证跨时间界线的防泄漏文献检索与失败切片归因 |
| `layer_b_ood` | `ood_bench_llm` / `ood_bench_vision` | Track A / Track B | `8192 MB` / `10.0` & `20.0 FPS` | **Layer B 合成分布外基准**（12 条样本）：检验演化配方在长尾否定、多目标遮挡、小目标及量化受限工况下的跨分布迁移能力 |

> **诚实声明**：仓库内置 `ci_mock_*`、`lineage_bench_*` 与 `ood_bench_*` JSONL 夹具及 `--mock` 运行器均为轻量级确定性科学验证夹具，旨在零外部算力成本下严格检验五层隔离、两阶段防漏、Pareto 敏感性与四闭环状态机正确性，不作为商业大模型或公开榜单上的绝对精度结论。单卡 RTX 5070 Ti `[gpu]` 依赖与本地 `agy` CLI 实盘垂直切片已通过定量 `GO` 验收（见第 3.3 节）。

---

## 3. 如何使用（含具体可运行示例）

以下全部命令、子命令与参数均与 `src/cli.py` 及 `scripts/` 当前代码完全一致。运行态临时目录均隔离在 `.gitignore` 忽略的 `workspace/` 或 `TemporaryDirectory` 中，不会污染 Git 工作区。

### 3.1 环境安装与配置方式

```bash
# 模式 A：纯 CPU 离线安装（适合本地验证、开发测试与 CI 门禁）
uv sync --frozen --no-extra gpu
git config core.hooksPath .githooks

# 模式 B：单卡 CUDA GPU 安装（新增 torch>=2.2、onnx>=1.16、pynvml>=11.5，零 ultralytics）
uv sync --frozen --extra gpu
git config core.hooksPath .githooks
```

配置优先级严格遵循 **`显式 CLI 参数 > 进程环境变量 os.environ > 本地未跟踪 .env > configs/system.yaml 默认值`**：

```bash
# 复制模板生成本地未跟踪 .env（严禁提交任何 .env 文件）
cp .env.example .env
```

`.env` 支持以下核心变量（同时支持在 `configs/system.yaml` 中配置 `local_cli_agents` 预设 `agy` / `claude` / `pi` / `gemini` / `custom`）：
- `RSI_PROVIDER`：`mock`、`local_cli`、`openai` 或 `anthropic`
- `RSI_LOCAL_CLI_AGENT`：`agy`、`claude`、`pi`、`gemini` 或 `custom`（可选 `RSI_LOCAL_CLI_BIN` 指定可执行文件路径）
- `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `RSI_API_BASE_URL`：云端 REST API 密钥与兼容端点
- `RSI_SANDBOX_MODE`（`subprocess_pgroup` 或 `docker`）与 `RSI_RUNTIME_PROFILE`（`ci_mock` 或 `live_gpu`）

### 3.2 示例一：5 分钟纯 CPU 离线全链路快速体验（`--mock`）

无需 GPU 与外部 API Key，直接运行完整端到端四闭环体验（含烟雾预检、3 轮 Track B 垂直切片 PoC 与 `rsi` 主 CLI 闭环）：

```bash
# 1. 预检：脱敏拦截、进程树强杀、$0.10 预算上限与 64 token 硬封顶（dry-run）
uv run --frozen python scripts/smoke_live_check.py --dry-run

# 2. 运行 Track B 三轮垂直切片 PoC（在 TemporaryDirectory 内完成 L1-L4 闭环及回滚校验）
uv run --frozen python scripts/poc_vertical_slice.py --mock

# 3. 完整 `rsi` CLI 四闭环演练（Manifest 校验 -> 时间截断知识入库 -> 基线 -> 演化 -> 看板）
uv run --frozen rsi verify
uv run --frozen rsi ingest --drop-post-cutoff
uv run --frozen rsi baseline --track track_b --benchmark ci_mock_b --mock
uv run --frozen rsi run --track track_b --benchmark ci_mock_b --rounds 2 --mock
uv run --frozen rsi report --track track_b --benchmark ci_mock_b
```

以上命令实测参考输出（宿主机路径已脱敏为 `<REPO_ROOT>` 规范）：

```text
{"cli_agent": null, "cli_calls_used": 0, "dry_run": true, "max_cli_calls_per_run": 2, "max_output_tokens": 64, "model": "mock-reasoning", "nvml_available": true, "ok": true, "passed": true, "peak_vram_mb": 0.0, "provider": "mock", "redaction_ok": true, "run_budget_usd": 0.1, "run_spent_usd": 0.000124, "terminate_process_tree_ok": true, "vram_scope": "cpu_mock_zero"}
{"anchor_score": 0.6066182438490871, "baseline_score": 0.593118599108851, "benchmark_id": "ci_mock_b", "compile_rate": 1.0, "go_nogo": "GO", "mock": true, "rollback_ok": true, "rounds_completed": 3, "s2_injection_ok": true, "score_sensitivity_ok": true, "track_id": "track_b", "two_phase_ok": true}
Verified integrity_manifest.sha256: 85dc937d33dfe4b731910184a86d2580b42a01a203447a6b5b18a9bb2f0f64d9
Ingested 8 nodes, 6 triplets (quarantined_post_cutoff=4)
{"baseline_id": 1, "benchmark_id": "ci_mock_b", "primary_score": 0.593118599108851, "track_id": "track_b", "valid": true}
{"benchmark_id": "ci_mock_b", "rounds": [{"code_commit_hash": "55e6928dd0e947a31e3fb7122098d24f5d32997b", "experiment_id": 1, "primary_score": 0.6068948770393644, "round": 1, "valid": true}, {"code_commit_hash": "bca2f4caaf317700941cb1b01fcab22f141f8156", "experiment_id": 2, "primary_score": 0.6064000845964614, "round": 2, "valid": true}], "track_id": "track_b"}
# Pareto Frontier Dashboard

## track_b / ci_mock_b
| id | frontier | valid | primary_score | effective_fps | peak_vram_mb | commit |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | FRONTIER | True | 0.6069 | 59.59 | 0.0 | 55e6928dd0e9 |
| 2 | FRONTIER | True | 0.6064 | 59.59 | 0.0 | bca2f4caaf31 |
```

### 3.3 示例二：使用本地已认证 CLI 智能体与单卡 GPU 运行实盘 PoC

在已安装 `[gpu]` 依赖且本机已登录认证 CLI（如 `agy`、`claude`、`pi` 或 `gemini`）的环境下，以 `subscription_local_cli` 零 API 计费模式运行真机 NVML 显存遥测、ONNX 导出与无人工覆写的模型实盘演进：

```bash
# 1. 本地认证 CLI 烟雾探测（硬限制 max_cli_calls_per_run=2、64 token、空目录隔离与 NVML 读取）
uv run --frozen python scripts/smoke_live_check.py --provider local_cli --cli-agent agy

# 2. Track B 三轮真机垂直切片 PoC（模型提案直通 M9 AST 校验与 M16/M17 非 mock 评测）
uv run --frozen python scripts/poc_vertical_slice.py --live --provider local_cli --cli-agent agy --max-cli-calls 12 --sandbox-mode subprocess_pgroup

# 3. 通过 `rsi` 主 CLI 在 Layer A / Layer B 基准上使用本地 CLI 驱动双轨演进
uv run --frozen rsi ingest --drop-post-cutoff
uv run --frozen rsi baseline --track track_a --benchmark lineage_bench_llm
uv run --frozen rsi run --track track_a --benchmark lineage_bench_llm --rounds 2 --provider local_cli --cli-agent agy
uv run --frozen rsi report --track track_a --benchmark lineage_bench_llm
```

> **本机实盘验收记录（`PS2b`）**：在 `NVIDIA GeForce RTX 5070 Ti` + `agy 1.5.25` 实盘验证中，`smoke_live_check.py --provider local_cli --cli-agent agy` 通过（`passed=true`、`cli_calls_used=1`、`run_spent_usd=0.0`、`peak_vram_mb=1865.65625`）；`poc_vertical_slice.py --live` 达成 **`go_nogo="GO"`**（`compile_rate=1.0`、`cli_calls_used=3`、`run_spent_usd=0.0`、`unoverridden_model_edit_ok=true`、`round_3=0.620993`）。若宿主机存在可用 Docker Daemon，可将 `--sandbox-mode` 切换为 `docker`（无 Docker 守护进程环境标注 `DOCKER_LIVE_RUN_DEFERRED`）。

### 3.4 示例三：使用云端 HTTP API（OpenAI / Anthropic）与预算熔断控制

当配置云端模型 API Key 后，可通过 `smoke_live_check.py` 与 `rsi` 启动带双预算硬上限的真实远程推理演化：

```bash
# 1. 在 .env 或当前会话中提供密钥与可选兼容端点（严禁提交到仓库）
export OPENAI_API_KEY="sk-your-key-here"
# 可选：export RSI_API_BASE_URL="https://api.openai.com/v1"

# 2. 执行 $0.10 / 64 token 硬封顶云端烟雾测试
uv run --frozen python scripts/smoke_live_check.py --provider openai --model gpt-4o-mini

# 3. 执行 Track A（`a`）或 Track B（`b`）Layer B OOD 基准真实演进（受 system.yaml 预算上限约束）
uv run --frozen rsi baseline --track b --benchmark ood_bench_vision
uv run --frozen rsi run --track b --benchmark ood_bench_vision --rounds 2 --provider openai --model gpt-4o-mini
uv run --frozen rsi report --track b --benchmark ood_bench_vision
```

### 3.5 示例四：导出帕累托前沿战报与运行全量审计/安全门禁

```bash
# 1. 使用 M18 SSOT 导出当前 SQLite 账本的 Markdown 帕累托前沿战报
uv run --frozen python scripts/export_pareto_dashboard.py --ledger-db workspace/ledger.sqlite

# 2. 独立脚本方式导入时间截断谱系知识并输出 JSON 摘要
uv run --frozen python scripts/ingest_lineage.py --seed-dir knowledge/seed_lineages --drop-post-cutoff --json

# 3. 运行全量静态检查、五层架构一致性、隐私扫描、只读清单与离线测试套件（含覆盖率）
uv run --frozen ruff check src tracks eval_readonly scripts tests
uv run --frozen mypy --strict src tracks eval_readonly scripts
uv run --frozen mypy tests
uv run --frozen python scripts/audit_consistency.py --stage ms11 --base-ref HEAD --allowed-prefixes "" --deviation-log PROGRESS.md
uv run --frozen python scripts/audit_privacy.py --all
uv run --frozen python scripts/verify_readonly_hash.py --verify
uv run --frozen pytest -v -m "not hardware and not live_api and not live_cli" --cov=src --cov=tracks --cov-report=term-missing
```

- **开源合规与验收结论**：本项目遵循 `MIT` 开源许可，全部直接与可选依赖严格限定于 `MIT` / `Apache-2.0` 等宽松许可（严禁 `ultralytics` 及 copyleft 组件）。完整里程碑账本、盲测单测（739 项离线测试 + 4 项真机 GPU / 本地 CLI 测试）、红队安全测试及 93% 离线覆盖率实证均记录于 `PROGRESS.md`、`docs/POC_VALIDATION_REPORT.md` 与 `PROJECT_READINESS_REPORT.md`。
