[简体中文](./README.md) | [English](./README.en.md)

# Dual-Track Asymmetric L4 RSI

> 基于纯 Python 3.11+、五层单向无环架构与四闭环同锚等步配对 A/B 元演化的双轨非对称 L4 递归自我改进（RSI）系统。

---

## 1. 项目概览与四大核心研发要求

**Dual-Track Asymmetric L4 RSI** 面向大语言模型推理链路（**Track A**）与视觉感知检测流水线（**Track B**）构建了一套可审计、防污染、预算受控的递归自我改进工程底座。系统严格遵循以下四大核心研发要求：

1. **纯 Python 3.11+ 核心与零重型编排框架（ADR-001）**：核心引擎仅依赖 Python 3.11+ 标准库、Pydantic v2、`httpx` 原生 REST 与 SQLite WAL 显式有限状态机（FSM），严禁引入 `langchain`、`langgraph`、`crewai`、`autogen`、`llama-index` 等重型框架。
2. **双轨非对称协同演化与单文件轴锁**：Track A（`M11`–`M13`，5+1 维演进目标）与 Track B（`M14`–`M15`，4 维演进目标）各自沿独立演进轴受控突变；通过 `configs/schedule_track_a.yaml` 与 `configs/schedule_track_b.yaml` 执行单轴解锁与交替冻结，`runner.py` 独占全部 I/O（`Scaffold-Owns-IO`）。
3. **四闭环驱动与零截距 OLS L4 元演化**：串联基准校准（L1）、轴锁代码演化与岛屿棘轮（L2）、防时空泄漏文献知识注入（L3）以及同锚等步配对 A/B 元演化（L4），以过基准锚点 `(0, s_0)` 的零截距最小二乘斜率差判定提示词/技能库修订的合并或回滚。
4. **纵深安全隔离、防污染与开源合规门禁**：覆盖云端出站脱敏与双预算熔断（`R-M1-COST`、`R-M4-EGRESS`）、两阶段隔离沙盒与纯标准库裁判（`R-M16-SANDBOX`、`R-M17-PARETO`）、零缩进 AST 白名单补丁护栏（`R-M9-AST`）、严格时间截断（`R-M6-TIME`）、隐私与 Git 元数据审计（`R-PRIV-1..5`），以及严格的 `MIT` / `Apache-2.0` 单向许可策略（严禁 `ultralytics` 及 copyleft 依赖）。

---

## 2. 架构总览

![Architecture Overview](./docs/assets/architecture_overview.svg)

### 五层单向依赖矩阵（`R-AUDIT-6`）

系统通过 `scripts/audit_consistency.py` 对全仓源码执行 AST 级五层单向依赖门禁，杜绝循环依赖与 L2 子系统横向耦合：

| 层级 | 目录作用域 | 允许的导入范围 | 运行时权限 |
| :--- | :--- | :--- | :--- |
| **L0** | `src/contracts/` | 仅限 Python 标准库 + `pydantic` / `pyyaml`；严禁向上导入 L2/L3/L4。 | `[ABS-RO]` |
| **L1** | `eval_readonly/judges/`、`eval_readonly/datasets/` | `eval_readonly/judges/` 必须为 **100% 纯 Python 标准库**（相对导入仅限 `level == 1`）；零第三方包及 `src.` / `tracks.` / `scripts.` 导入。 | `[ABS-RO]` |
| **L2** | `src/outer/`（S1）、`src/knowledge_engine/`（S2）、`src/orchestrator/`（S3）、`src/runtime/`（S6） | 仅允许向下导入 `src/contracts/`；**四个 L2 子系统之间严禁直接互导**，跨子系统协作全部通过 L0 `@runtime_checkable` `Protocol` 注入完成。 | `[ABS-RO]` |
| **L3** | `tracks/track_a_llm/`（S4）、`tracks/track_b_vision/`（S5）、`eval_readonly/baselines/` | 严禁导入 `src.`、`scripts.` 或 `eval_readonly.judges`；统一实现两阶段 CLI 契约（`--phase train` / `--phase infer`）。 | `runner.py` / 基线 `[ABS-RO]`；演进轴 `[EVOLVE]` |
| **L4** | `src/cli.py`、`scripts/`、`configs/`、`harnesses/`、`knowledge/` | `src/cli.py` 是唯一允许装配 L2 引擎的组合根；`scripts/` 严禁直接导入 `tracks.` 或 `eval_readonly.`，且 `audit_consistency.py` 与 `audit_privacy.py` 必须保持 **100% 纯标准库**。 | `cli.py` / `configs/` `[ABS-RO]`；`harnesses/` `[M3-RW]`；`knowledge/` `[OFF-RO]` |

### 核心 18 模块（`M1`–`M18`）全覆盖映射表

| 模块 | 子系统 | 精确文件路径 | 核心职责 | 里程碑 |
| :--- | :--- | :--- | :--- | :--- |
| `M1` | S1 | `src/outer/api_router.py` | 原生 `httpx` REST 路由、Token 规范化、每次重试前双预算预检与敏感信息脱敏（`R-M1-COST`） | `MS4` |
| `M2` | S1 | `src/outer/harness_registry.py` | 每轨独立 `harness_repo`（`refs/heads/active` 与 `cand-r<rev_id>`）镜像管理与按 ref 只读加载（`R-M2-HARNESS`） | `MS4` |
| `M3` | S1 | `src/outer/meta_evolver.py` | 同锚等步配对 A/B、过 `(0, s_0)` 零截距 OLS、崩溃安全三步退出写序与冷却态（`R-M3-OLS`） | `MS4` |
| `M4` | S1 | `src/outer/planner.py` | 最小化云端出站过滤（`R-M4-EGRESS`）与解锁轴单文件编辑提案生成 | `MS4` |
| `M5` | S2 | `src/knowledge_engine/genealogy_parser.py` | 5 维论文谱系节点（`PaperGenealogyNode`）与演化差分三元组（`EvolutionDiffTriplet`）解析器 | `MS5` |
| `M6` | S2 | `src/knowledge_engine/diff_sanitizer.py` | 严格失效关闭 ISO 日期截断、批次隔离丢弃与概念匿名化（`R-M6-TIME`） | `MS5` |
| `M7` | S2 | `src/knowledge_engine/retriever.py` | SQLite WAL + FTS5 安全词元引号拼接失败切片策略检索（`R-M7-FTS`） | `MS5` |
| `M8` | S3 | `src/orchestrator/scheduler.py` | 显式 FSM 交替冻结调度器、双仓库崩溃自愈与 A/B 驱动器（`R-M8-HEAL`） | `MS3` |
| `M9` | S3 | `src/orchestrator/patch_engine.py` | `.py` / `.md` 分发、路径穿越防护、零缩进注释边界与精确行号范围 AST 白名单（`R-M9-AST`） | `MS3` |
| `M10` | S3 | `src/orchestrator/island_ratchet.py` | `bootstrap` 与每基准 `refs/heads/frontier-<benchmark_id>` 无冲突岛屿工作树棘轮（`R-M10-RATCHET`） | `MS3` |
| `M11` | S4 | `tracks/track_a_llm/local_prompt.md`、`tracks/track_a_llm/local_harness.py` | Track A 本地系统提示词与视觉 Token 剪枝 / 工具重试 Harness | `MS7` |
| `M12` | S4 | `tracks/track_a_llm/data_flywheel.py`、`tracks/track_a_llm/train_lora.py`、`tracks/track_a_llm/proxy_arch.py` | Track A 难例飞轮配方、LoRA/GRPO 训练配方与代理架构消融模块 | `MS7` |
| `M13` | S4 | `tracks/track_a_llm/infra_config.py` | Track A 量化与 KV 缓存推理配置配方 | `MS7` |
| `M14` | S5 | `tracks/track_b_vision/data_augment.py`、`tracks/track_b_vision/model_blocks.py`、`tracks/track_b_vision/loss_and_optim.py`、`tracks/track_b_vision/train_vision.py` | Track B 难例数据增强、微架构模块、损失/优化器与墙钟视觉训练配方 | `MS6` |
| `M15` | S5 | `tracks/track_b_vision/export_and_kernel.py` | Track B ONNX/INT8 导出配方与纯张量后处理算子 | `MS6` |
| `M16` | S6 | `src/runtime/hardware_monitor.py`、`src/runtime/sandbox_runner.py` | Manifest 校验 SSOT、跨平台进程树终止、最小 UTF-8 环境、三态 `VramScope` 与两阶段沙盒（`R-M16-SANDBOX`、`R-M16-CLI`） | `MS2` |
| `M17` | S6 | `src/runtime/judge_adapter.py`、`eval_readonly/judges/pareto_scorer.py`、`eval_readonly/judges/track_a_judge.py`、`eval_readonly/judges/track_b_judge.py` | 100% 纯标准库三目标 Pareto 裁判与签名报告适配器（`R-M17-PARETO`） | `MS2` |
| `M18` | S6 | `src/runtime/ledger.py` | 5 表 SQLite WAL、原子 `CostStore`、Pareto 看板格式化、复现四元组与防穿越清理（`R-M18-LEDGER`） | `MS2` |

---

## 3. 双轨非对称协同演化与单文件轴锁设计（`M11`–`M15`）

两条演化轨道在设计上刻意保持非对称结构，并通过 `Scaffold-Owns-IO / Evolve-Block-Is-Pure-Compute` 契约将全部文件 I/O、权重持久化与可选 ONNX 导出收敛至冻结的 `[ABS-RO]` `runner.py`；可演进文件中仅 `EVOLVE-BLOCK` 边界内部的纯计算逻辑与配方参数允许变更。

### Track A（LLM 推理与训练，S4，`M11`–`M13`，5+1 演进目标）

- **`harness_prompt` 轴（`M11`）**：`tracks/track_a_llm/local_prompt.md`（HTML 注释块级锁）与 `tracks/track_a_llm/local_harness.py`（视觉 Token 剪枝、结构化答案抽取与格式畸变重试逻辑）。
- **`data_train_arch` 轴（`M12`）**：`tracks/track_a_llm/data_flywheel.py`（依据 `FailureSliceSummary` 对难例桶加权）、`tracks/track_a_llm/train_lora.py`（LoRA/GRPO 优化配方）与 `tracks/track_a_llm/proxy_arch.py`（轻量 GQA/SwiGLU 代理架构消融）。
- **`infra` 轴（`M13`）**：`tracks/track_a_llm/infra_config.py`（Paged KV 缓存与 INT4 分组量化配方）。

> **代理架构迁移局限性显式声明（`tracks/track_a_llm/proxy_arch.py`）**：
> 1. **规模与涌现鸿沟**：小型代理网络（更窄隐藏宽度、更少层数与更短窗口）无法可靠复现目标大语言模型在多步工具调用、否定词追踪或长上下文检索中的涌现跃迁。
> 2. **KV 缓存与量化敏感度偏移**：激活异常值分布与 Attention Sink 随模型宽度和深度漂移，代理块上调优的 GQA 比例或 INT4 分组尺寸可能无法外推并在目标模型上诱发量化掉点。
> 3. **非线性超参数缩放**：学习率、LoRA `rank/alpha` 与 KL 惩罚项需经宽度感知重缩放与目标模型实测，不能线性迁移。
> 4. **晋级门禁策略**：`proxy_arch.py` 仅作为 `M12` 内部的快速方向性消融过滤器，候选版本最终晋级严格受制于完整目标运行器上的 Pareto 评测。

### Track B（视觉感知与部署，S5，`M14`–`M15`，4 演进轴文件组合）

- **`data_augment` 轴（`M14`）**：`tracks/track_b_vision/data_augment.py`（难例几何/光度增强配方）。
- **`model_and_loss` 轴（`M14`）**：`tracks/track_b_vision/model_blocks.py`、`tracks/track_b_vision/loss_and_optim.py`、`tracks/track_b_vision/train_vision.py`（深度可分离混合微模块、Focal/Box 损失、优化器与墙钟预算训练）。
- **`export_and_kernel` 轴（`M15`）**：`tracks/track_b_vision/export_and_kernel.py`（ONNX/INT8 导出配方与纯张量边界框解码/NMS 后处理算子，零 `ultralytics` 依赖）。

### 单文件轴锁配置（`configs/schedule_track_{a,b}.yaml`）

`M8` 调度器按基准维度维护独立游标 `benchmark_axis_cursors_json`，每轮仅解锁当前轴列出的目标文件（`max_cycles_per_axis: 1`），且 `M4` / `M9` 强制单次演化只允许修改解锁轴内的一个目标文件，防止多轴同时耦合修改导致归因失真。

---

## 4. 四大闭环工作流与零截距 OLS L4 元演化

![Four Loops Workflow](./docs/assets/four_loops_workflow.svg)

1. **Loop 1（L1，完整性锚点与冻结基线校准）**：`M16` 以 LF 确定性规则校验 `eval_readonly/integrity_manifest.sha256` 与 `configs/system.yaml` 中的 `eval_manifest_anchor_sha256`，随后对 `eval_readonly/baselines/` 运行两阶段沙盒与 `M17` 纯标准库裁判，将基线分写入 `M18` SQLite `baselines` 表作为锚点基准。
2. **Loop 2（L2，轴锁代码演化与岛屿棘轮）**：`M8` 启动时先以 `M18` 为 SSOT 执行 `reconcile_on_startup` 自愈双子仓库，再按轴轮转调用 `M4` 生成受白名单约束的提案；`M9` 执行零缩进边界与 AST 校验；`M16` 在隔离沙盒完成训练与推理；`M17` 以总序键 `(primary_score, effective_fps, -peak_vram_mb, -experiment_id)` 判定优劣并由 `M10` 推进 `refs/heads/frontier-<benchmark_id>`。
3. **Loop 3（L3，防时空泄漏文献知识检索反馈）**：`M5` 解析 5 维论文谱系与演化三元组；`M6` 按 `knowledge_cutoff_date` 执行失效关闭日期截断与 `--drop-post-cutoff` 隔离；`M7` 对 `FailureSliceSummary` 错误桶词元做字母数字/下划线分词与双引号 `OR` 检索，生成零真值泄漏的上下文注入 `M4` 规划器。
4. **Loop 4（L4，同锚等步配对 A/B 与零截距 OLS 元演化）**：`M3` 在 `IDLE` 态接收 `HarnessRevisionProposal`，锁定当前 `anchor_code_commit` 与基准前沿 `s_0`（优先级：`experiments` 最高有效分 -> `baselines` 最新有效分 -> `0.0`），并由 `M2` 在 `refs/heads/cand-r<rev_id>` 提交候选 Harness；`M8` 交替驱动相同代码锚点下的 `base` 与 `cand` 试验臂；当双臂均满足 `>= min_trials` 后取公共前缀长度 `n = min(len(W_base), len(W_cand))`，沿单调运行前沿 `s_j = max(s_{j-1}, score_j)`（仅在 `valid=True` 时更新）计算过 `(0, s_0)` 的零截距 OLS 斜率：

```python
k = 6 * sum(j * (s_j - s_0) for j in range(1, n + 1)) / (n * (n + 1) * (2 * n + 1))
delta_k = k_cand - k_base
r_valid = n_valid_in_prefix / n
```

- **判决分支**：`delta_k > slope_epsilon` 且 `r_valid >= min_valid_rate_floor` -> `ACCEPT_MERGE`（推进 `active_harness_commit` 并清零 `consecutive_rollbacks`）；`|delta_k| <= slope_epsilon` 且有效率达标 -> `REJECT_FLAT`（回滚但不累加回滚计数）；`delta_k < -slope_epsilon` 或有效率不足 -> `ROLLBACK_REGRESSION`（回滚并累加 `consecutive_rollbacks`，达到 `max_consecutive_rollbacks` 后转入 `COOLDOWN` 冷却倒计时）。
- **崩溃安全三步退出写序**：`(1)` 若 A/B 窗口产出更优有效代码候选则由 `M10` 推进 `frontier-<benchmark_id>`；`(2)` 由 `M18` 单事务提交 `meta_revisions` 与 `fsm_state`；`(3)` 由 `M2` 与 `M10` 对齐 `refs/heads/active` 并清理 `cand-r<rev_id>` 与临时 A/B 工作树。

---

## 5. 安全、隐私与隔离边界

![Permission Boundaries](./docs/assets/permission_boundaries.svg)

| 规则族 | 核心强制机制 | 失效行为 |
| :--- | :--- | :--- |
| **`R-M1-COST` & `R-M4-EGRESS`** | API Key 仅走请求头，禁止出现在 URL 查询串；每次 HTTP/Schema 重试前按 `(len(payload_utf8)+1)//2 + max_output_tokens` 预检 UTC 日预算与单次预算；任何计费 HTTP 200 先通过 `BEGIN IMMEDIATE` 写入 `api_cost_ledger`；出站仅允许聚合指标、`FailureSliceSummary`、脱敏三元组与 `tracks/` 代码片段。 | 超预算抛出 `BudgetExceededError`；未注册模型抛出 `PricingNotFoundError`；泄漏路径/真值/密钥/NUL 字节抛出 `CloudEgressPrivacyError`。 |
| **`R-M16-SANDBOX` & `R-M16-CLI`** | `subprocess_pgroup` 清空环境变量仅保留最小白名单并隔离 `HOME`/`TMPDIR`，跨平台终止进程树；`docker` 模式强制 `--read-only --network=none`，Phase 1 仅挂载只读 `/workspace` 与可写 `/outputs`，Phase 2 仅挂载单文件 `/inputs/<file>`（严禁同级 `*_truth.jsonl`）；`--train-data` 禁止指向 `eval_readonly/`；`live_gpu` 缺少 NVML 立即失败。 | 越权读取评估集抛出 `ReadOnlyViolationError`；环境/Manifest 异常抛出 `SandboxExecutionError` / `IntegrityViolationError`。 |
| **`R-M17-PARETO`** | 校验 `predictions.jsonl` 为常规非符号链接文件且 `<= 20MB`；子进程调用纯标准库 `eval_readonly/judges/track_{a,b}_judge.py`，校验 100% `sample_id` 对齐与 `applied_constraints_sha256`；VRAM/FPS/超时/OOM 硬约束一票否决 `valid = False`。 | 伪造样本或约束哈希失配抛出 `IntegrityViolationError` / `SandboxExecutionError`。 |
| **`R-M9-AST`** | `.py` 要求 `# EVOLVE-BLOCK-START` / `# EVOLVE-BLOCK-END` 独占零缩进纯注释行且边界外字节逐字不变；AST 拦截 `os`/`sys`/`io`/`BANNED_IO_METHODS`、帧内省属性、`getattr`/`type` 关键字或 `*args` 解包、`global`/`nonlocal`/`del`/`async` 与非常规魔术方法；`.md` 校验 HTML 注释块外不变性、UTF-8 与零敏感信息。 | 任一校验失败抛出 `PatchValidationError` 并原子回滚工作树文件。 |
| **`R-M6-TIME` & `R-M7-FTS`** | 缺失、格式错误或晚于 `cutoff_date` 的节点触发 `TemporalLeakageError`（`--drop-post-cutoff` 仅隔离晚于截止日期条目）；`M7` 仅提取字母数字下划线词元并双引号包裹后以 `OR` 连接，免疫 FTS5 语法注入。 | 阻塞时间污染入库与 FTS5 查询错误。 |
| **`R-M18-LEDGER` & `R-PRIV-1..5` & `R-AUDIT-1..7`** | `prune_non_frontier_artifacts` 校验路径严格位于 `workspace_root` 内；`audit_privacy.py` 扫描密钥前缀、PEM、宿主路径、RFC1918 私网 IP、代理 URL、敏感 PII、符号链接、`>2MB` 文件、禁用二进制扩展名与 Git 提交/标签/Trailer 白名单邮箱；`audit_consistency.py` 阻断函数存根、未读参数、未完成占位标记、未登记路径与依赖越层。 | 任一门禁不通过即退出非零状态并阻断合并或推送。 |

---

## 6. 双层防污染科学基准（Layer A vs. Layer B）

系统在 `configs/extrapolation_bench.yaml` 中注册了 3 个层级、共 6 项不可变基准（所有输入与真值集均受 `eval_readonly/integrity_manifest.sha256` 锚定）：

| 层级 | 基准 ID | 轨道 | 硬约束（VRAM / FPS） | 科学验证目标 |
| :--- | :--- | :--- | :--- | :--- |
| `ci_mock` | `ci_mock_a` / `ci_mock_b` | Track A / Track B | `4096 MB` / `5.0 FPS` | 离线 CI 确定性验证与四闭环快速回归（6 条共享格式样本） |
| `layer_a_lineage` | `lineage_bench_llm` / `lineage_bench_vision` | Track A / Track B | `8192 MB` / `10.0` & `20.0 FPS` | **Layer A 时序谱系基准**（12 条样本）：配合 `knowledge_cutoff_date: "2026-01-01"` 与 `--drop-post-cutoff`，验证跨时间界线的防泄漏文献检索与失败切片归因闭环 |
| `layer_b_ood` | `ood_bench_llm` / `ood_bench_vision` | Track A / Track B | `8192 MB` / `10.0` & `20.0 FPS` | **Layer B 分布外泛化基准**（12 条样本）：检验演化配方在长尾否定、多目标遮挡、小目标及量化受限工况下的跨分布迁移能力 |

> **参数先验与评测范围诚实声明**：当前仓库内置的 `ci_mock_*`、`ood_bench_*` 与 `lineage_bench_*` JSONL 基准及 `--mock` 运行器均为轻量级确定性科学验证夹具，旨在零外部算力成本下严格验证五层隔离、两阶段数据防漏、Pareto 总序敏感性与四闭环状态机正确性；它们不代表在大型真实基准或商业大模型权重上的最终绝对精度提升。单卡 RTX 5070 Ti `[gpu]` 依赖与本地 `agy` CLI 实盘垂直切片已在 `PS2b` 完成定量 `GO` 验收（详见第 9 节）。

---

## 7. 仓库结构（151 个受控文件）与命名规范

仓库通过 `FILE_MILESTONE_REGISTRY` 在 `scripts/audit_consistency.py` 中对 `MS0`–`MS11`（含 `PS1`/`PS2a`/`PS2b` 加固交付）共 **151 个** 跟踪文件实施逐阶段清点：

```text
<REPO_ROOT>/
├── AGENTS.md                        # 全局工程宪章与防幻觉/防碰撞法则
├── LICENSE                          # MIT 开源许可证
├── Dockerfile.sandbox               # 最小只读 L3 沙箱运行时镜像
├── PROGRESS.md                      # MS0-MS11 及 PS 实证账本与范围偏离日志
├── PROJECT_READINESS_REPORT.md      # 交付就绪与覆盖率验收报告
├── README.md / README.en.md         # 1:1 双语文档
├── pyproject.toml / uv.lock         # 纯 Python 3.11+ 依赖锁定（可选 [gpu] 组）
├── .github/workflows/ci.yml         # GitHub Actions 离线门禁流水线
├── .githooks/                       # pre-commit 与 pre-push 本地审计钩子
├── .agents/roles/                   # A0-A6 无状态多智能体角色模板
├── configs/                         # system / pricing / schedule_track_{a,b} / extrapolation_bench
├── src/
│   ├── contracts/                   # L0: 11 异常、脱敏器、Pydantic 契约与 Protocol 接口
│   ├── outer/                       # L2 S1: M1-M4 云路由、Harness 注册、OLS 元演化、规划器
│   ├── knowledge_engine/            # L2 S2: M5-M7 谱系解析、时间截断清洗、FTS5 检索
│   ├── orchestrator/                # L2 S3: M8-M10 FSM 调度、AST 补丁引擎、岛屿棘轮
│   ├── runtime/                     # L2 S6: M16-M18 硬件监控、两阶段沙盒、裁判适配、账本
│   └── cli.py                       # L4: 唯一组合根 `rsi`（verify/ingest/baseline/run/report）
├── tracks/
│   ├── track_a_llm/                 # L3 S4: M11-M13 冻结 runner.py + 5+1 演进轴文件
│   └── track_b_vision/              # L3 S5: M14-M15 冻结 runner.py + 4 演进轴文件
├── eval_readonly/                   # L1 [ABS-RO]: integrity_manifest.sha256, judges/, baselines/, datasets/
├── harnesses/                       # L4 [M3-RW]: 共享宪章、输出契约与双轨提示词/技能库
├── knowledge/seed_lineages/         # L4 [OFF-RO]: LLM 与 Vision 种子谱系 JSON
├── docs/                            # SPEC_MODULES, MILESTONE_PLAYBOOK, POC_VALIDATION_REPORT, assets/
├── scripts/                         # L4 运维脚本、PoC 验证、图表生成与零依赖一致性/隐私审计器
└── tests/                           # 盲测单测 (unit/)、红队安全测试 (security/) 与端到端集成 (integration/)
```

### 全局命名规范

- **`MS0`–`MS11`**：仅用于构造里程碑阶段编号（总计 12 个里程碑与发版后 `PS` 加固，当前覆盖 151 个跟踪文件）。
- **`M1`–`M18`**：仅用于 18 个核心功能模块编号，不得与里程碑编号混用。
- **`R-*`**：仅用于架构、安全、隐私与审计单一事实来源规则编号（如 `R-M1-COST`、`R-M9-AST`、`R-AUDIT-1..7`、`R-PRIV-1..5`）。

---

## 8. 5 分钟 CPU 快速上手（`--mock`）

以下全部命令均在离线 CPU 虚拟环境中实际运行验证通过（无需 GPU 与云端 API Key；测试产生的本地运行态目录均位于 `.gitignore` 忽略的 `workspace/` 下）：

```bash
# 1. 安装锁定依赖（CPU-only CI 模式）与激活本地 Git 钩子
uv sync --frozen --no-extra gpu
git config core.hooksPath .githooks

# 2. 预检：脱敏、进程树强杀、$0.10 预算上限与 64 token 限制（dry-run）
uv run --frozen python scripts/smoke_live_check.py --dry-run

# 3. 运行 Track B 三轮垂直切片 PoC（临时目录隔离，不污染仓库）
uv run --frozen python scripts/poc_vertical_slice.py --mock

# 4. 完整 `rsi` CLI 四闭环演练（Manifest 校验 -> 知识入库 -> 基线 -> 演化 -> 看板）
uv run --frozen rsi verify
uv run --frozen rsi ingest --drop-post-cutoff
uv run --frozen rsi baseline --track track_b --benchmark ci_mock_b --mock
uv run --frozen rsi run --track track_b --benchmark ci_mock_b --rounds 2 --mock
uv run --frozen rsi report --track track_b --benchmark ci_mock_b
```

实际验证输出摘要（已将主机路径脱敏为 `<REPO_ROOT>` 规范）：

```text
{"dry_run": true, "max_output_tokens": 64, "model": "mock-reasoning", "ok": true, "passed": true, "redaction_ok": true, "run_budget_usd": 0.1, "run_spent_usd": 0.000124, "terminate_process_tree_ok": true}
{"anchor_score": 0.6066182438490871, "baseline_score": 0.593118599108851, "benchmark_id": "ci_mock_b", "compile_rate": 1.0, "go_nogo": "GO", "mock": true, "rollback_ok": true, ..., "rounds_completed": 3, "s2_injection_ok": true, "score_sensitivity_ok": true, "track_id": "track_b", "two_phase_ok": true}
Verified integrity_manifest.sha256: 85dc937d33dfe4b731910184a86d2580b42a01a203447a6b5b18a9bb2f0f64d9
Ingested 8 nodes, 6 triplets (quarantined_post_cutoff=4)
{"baseline_id": 1, "benchmark_id": "ci_mock_b", "primary_score": 0.593118599108851, "track_id": "track_b", "valid": true}
{"benchmark_id": "ci_mock_b", "rounds": [{"code_commit_hash": "0cb35532924010aee810ed255fe5f5af5c15e209", "experiment_id": 1, "primary_score": 0.6068948770393644, "round": 1, "valid": true}, {"code_commit_hash": "e8211a9a8b8fce29ff32113dfd69a70edc9b8ada", "experiment_id": 2, "primary_score": 0.6064000845964614, "round": 2, "valid": true}], "track_id": "track_b"}
# Pareto Frontier Dashboard

## track_b / ci_mock_b
| id | frontier | valid | primary_score | effective_fps | peak_vram_mb | commit |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | FRONTIER | True | 0.6069 | 59.61 | 0.0 | 0cb355329240 |
| 2 | FRONTIER | True | 0.6064 | 59.62 | 0.0 | e8211a9a8b8f |
```

如需独立核验只读评估集指纹或导出当前账本看板，还可直接运行：

```bash
uv run --frozen python scripts/verify_readonly_hash.py --verify
uv run --frozen python scripts/export_pareto_dashboard.py --ledger-db workspace/ledger.sqlite
```

---

## 9. 单卡 GPU 与真实 API / 本地 CLI 生产指南

- **当前实盘验证状态（`PS2b` 已通过）**：如 `docs/POC_VALIDATION_REPORT.md` 所记录，本机已在 `NVIDIA GeForce RTX 5070 Ti` 上完成 `uv sync --frozen --extra gpu`（`torch 2.15.0+cu132`、`onnx 1.23.2`、`pynvml 13.0.1`，零 `ultralytics`）与本地认证 CLI `agy`（`1.5.25`，`subscription_local_cli` 零 API 计费）实盘垂直切片验收（`smoke_live_check.py --provider local_cli --cli-agent agy` `passed=true`、`poc_vertical_slice.py --live` `go_nogo="GO"`、`compile_rate=1.0`、`run_spent_usd=0.0`、`unoverridden_model_edit_ok=true`）。若环境无 Docker Daemon，`--sandbox-mode subprocess_pgroup` 作为验证基线（Docker 守护进程实盘标注 `DOCKER_LIVE_RUN_DEFERRED`）。
- **安装 `[gpu]` 可选依赖组**：在具备 CUDA 驱动的节点执行 `uv sync --frozen --extra gpu`（安装 `torch>=2.2`、`onnx>=1.16` 与 `pynvml>=11.5`，全栈不含 `ultralytics`）。
- **配置环境变量与本地 CLI**：复制 `.env.example` 为本地未跟踪的 `.env`（严禁提交任何 `.env` 文件），支持 `RSI_PROVIDER`（`local_cli|openai|anthropic|mock`）、`RSI_LOCAL_CLI_AGENT`（如 `agy`）、`OPENAI_API_KEY`、`ANTHROPIC_API_KEY`、`RSI_API_BASE_URL`、`RSI_SANDBOX_MODE` 与 `RSI_RUNTIME_PROFILE`。优先级为 `CLI 显式参数 > 进程环境变量 > .env > YAML 默认值`。
- **生产配置约束**：在 `configs/system.yaml` 中将 `runtime_profile` 设为 `live_gpu` 与 `sandbox_mode` 设为 `docker` 后，L0 契约将强制跨字段校验 `min_trials >= 5` 且（`len(eval_seeds) >= 2` 或 `fixed_val_subset: true`），同时 `M16` 要求本地可用 NVML 以采集精确进程级 `process_nvml` / `device_fallback` 显存遥测，Docker 沙盒以 `--read-only --network=none` 运行两阶段隔离。
- **实盘验证命令清单**：

```bash
# 1. 本地认证 AI CLI（零计费配额）有界烟雾校验与 3 轮真机垂直切片验收
uv run --frozen python scripts/smoke_live_check.py --provider local_cli --cli-agent agy
uv run --frozen python scripts/poc_vertical_slice.py --live --provider local_cli --cli-agent agy --max-cli-calls 12 --sandbox-mode subprocess_pgroup

# 2. 若改用云端计量 API，注入 Key 后执行 $0.10 / 64 token 硬封顶烟雾测试，并核验指纹与隐私
uv run --frozen python scripts/smoke_live_check.py --provider openai --model gpt-4o-mini
uv run --frozen python scripts/verify_readonly_hash.py --verify
uv run --frozen python scripts/audit_privacy.py --all
```

---

## 10. 开源合规与验证状态

### 依赖许可策略（严格 `MIT` / `Apache-2.0`）

本项目采用 `MIT` 开源许可，依赖策略严格限定 `MIT` / `Apache-2.0` 许可组件，并由 `R-AUDIT-5` 显式禁止 `ultralytics` 及任何 GPL / AGPL / LGPL / SSPL / BUSL 依赖与重型外部编排框架。

### 工程验证状态（`MS0`–`MS11` & `PS1`–`PS2b`）

截至 `PS2b` 收口，全仓门禁验证结果已完整记录于 `PROGRESS.md`：

- **自动化测试与覆盖率**：`uv run --frozen pytest -m "not hardware and not live_api and not live_cli" --cov=src --cov=tracks` 共 **739** 项离线测试全部通过（`src` + `tracks` 离线覆盖率达 **93%**，覆盖 `LocalCliProvider` 与 `.env` 优先级、Docker 命令行/挂接/故障隔离、`HardwareMonitor` 进程树强杀与 NVML 回退、`M1`–`M18` 边界矩阵、五类红队逃逸攻击与双层四闭环端到端测试）；此外 `uv run --frozen pytest -m "hardware or live_cli"` **4** 项真机 GPU/ONNX/NVML 与 `agy` 实盘测试全部通过。
- **静态分析、CI 与架构/隐私审计**：`ruff check`、`mypy --strict`、`scripts/audit_consistency.py`、`scripts/audit_privacy.py --all` 与 `.github/workflows/ci.yml` 均配置完备；本地容器镜像 `Dockerfile.sandbox` 与根许可 `LICENSE` 已就绪（因离线环境无 Docker Daemon，实盘容器运行标注 `DOCKER_LIVE_RUN_DEFERRED`）。
