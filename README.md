[简体中文](./README.md) | [English](./README.en.md)

# Dual-Track Asymmetric RSI：面向中小企业的“外脑驱内脑”双轨非对称模型自动优化平台

> 以**固定不变的外层前沿智能体协调者**（Claude Code / Antigravity `agy` / Codex + 双轨专属系统性提示词工程）驱动**纯聚焦训练的内层双轨非对称优化框架**与**外部自有 GitHub 训练仓库统一接入**。

---

## 1. 需求说明与核心设计原则

- **第一部分（稳定的外层高智商协调者，保持完全不变）**：直接以命令行（CLI）调用 **Claude Code**、**Antigravity (`agy`)**、**Codex**、**Pi** 等大厂智能体（同时兼容 Web API，并对固定系统提示词启用 Anthropic Prompt Caching），搭配面向 Track A 与 Track B 各自固化的系统性提示词工程，默认由 `outer_coordinator_frozen: true` 锁死，避免外层与内层双变量耦合干扰优化效果。
- **第二部分（内层双轨非对称训练优化框架，纯聚焦训练、零知识蒸馏）**：仅围绕模型训练与客观训练/评测指标闭环迭代，不耦合下游导出与部署环节，且**两条轨道均不包含知识蒸馏**；支持**全量训练（Full FT，0.5B–3B 适配单卡 24–48GB；7B+ 约 88GB 显存需优先 PEFT）**、**参数高效微调（PEFT：LoRA / QLoRA / Adapter）**以及**监督学习 / 强化学习（RLHF / DPO / GRPO） / 无监督·自监督学习**。
- **外部自有 GitHub 训练仓库统一接入接口**：通过标准化适配器直接挂载企业或官方 GitHub 训练仓库（内置 **LLaMA-Factory** 纯文本/多模态 VLM、**Axolotl/TRL**、**Unsloth/TRL** 固定封装模板、Qwen、DETR、**SAM 3**（`SAM-License`）、**SigLIP**、ViT、Apache-2.0 YOLOX 与 **MMDetection** 模板），并在挂载/注册/运行期拦截 copyleft 许可证与禁用依赖，无需重写训练代码即可纳入代际对比与晋升/回退循环。
- **单卡独占互斥、冒烟 OOM 自动退避、封存终检与主动学习回流**：所有非 mock 实机运行（Track A / Track B / 外部仓库）共享全局 `gpu:exclusive` 互斥锁，确保单次仅激活一条轨道独占显卡；候选代际在冒烟预检（`smoke_entrypoint`）及训练阶段捕获 CUDA OOM 后均先在本地执行有界退避（批次减半、梯度累积翻倍、多模态/视觉像素收敛），不白烧外部 API；外部评估脚本支持 `eval_script_sha256` 只读哈希锁定与可写路径隔离；晋升须超过显著性噪声门槛（`min_promotion_delta`）、支持多种子复验（`confirm_seeds`）及本地显存/时间/幻觉率/防遗忘硬约束，封存留出测试集（`POST /api/v1/external-repos/{repo_id}/holdout`）严格隔离在闭环之外；结束后自动输出脱敏聚合的 `hard_case_feedback.json` 指导人工补采难例，达标后直接导出模型。视觉轨道默认严格禁用内置 AGPL `ultralytics` YOLO。

---

## 2. 系统两大部分与双轨非对称分层

- **Track A：本地轻量级大模型与多模态 VLM 轨道（如 Qwen / Qwen-VL / InternVL / LLaVA）—— 3 层优化**：
  - `local_prompt_harness`（`tracks/track_a_llm/local_prompt.md`、`tracks/track_a_llm/local_harness.py`）：本地系统提示词、任务模板（含图文防幻觉与拒答边界）与本地交互 Harness（上下文与视觉 Token 剪枝、工具调用容错与重试）。
  - `data_and_training`（`tracks/track_a_llm/data_flywheel.py`、`tracks/track_a_llm/train_lora.py`）：人工采集语料与图文样本清洗、困难样本挖掘与数据飞轮、纯文本/多模态配比与图像分辨率/动态切图预算（`max_image_pixels`、`max_visual_tiles`），结合全量/PEFT（LoRA/QLoRA/Adapter）、视觉编码器冻结策略与 SFT/RL（GRPO/PPO/DPO/RLHF）/无监督范式。
  - `model_arch_loss_optim`（`tracks/track_a_llm/proxy_arch.py`、`tracks/track_a_llm/loss_and_optim.py`）：模型微架构、视觉编码器/投影层选型、提示/视觉占位符 Token Loss 掩码、差异化学习率（`vision_encoder_lr_mult`）、优化器选型、学习率调度与正则化。
- **Track B：本地基础视觉模型轨道（DETR / SAM 3 / SigLIP / ViT / Apache-2.0 YOLOX / MMDetection）—— 无提示词的 2 层优化**：
  - `data_and_training`（`tracks/track_b_vision/data_augment.py`、`tracks/track_b_vision/train_vision.py`）：人工标注清洗去噪、困难样本挖掘与视觉增强（Mosaic/MixUp/CutMix、小目标裁剪拼接、低光照/雨雾增强），并对 **SAM 3 / SigLIP 少量原子名词短语标签**做数据层规范化与正负概念配对（不设对话式提示词或 Harness 层），配合全量/PEFT、主干/文本编码器分阶段冻结解冻与监督/强化/无监督·自监督训练。
  - `model_arch_loss_optim`（`tracks/track_b_vision/model_blocks.py`、`tracks/track_b_vision/loss_and_optim.py`）：Backbone / Neck / Head 与轻量文本分支/Presence Head 微架构、CIoU/GIoU/Focal/Dice/Cross-Entropy、**SigLIP 成对 Sigmoid 对比损失**（小批次友好）与 SAM 3 存在性损失配比、优化器与学习率调度。
- **外部 GitHub 训练仓库统一接口**：`configs/external_repos.yaml` + `src/contracts/schemas/external_repo.py` + `src/runtime/external_repo_adapter.py` + `src/api/routers/external_repos.py`，提供隔离镜像、挂载校验、训练入口调用、标准化指标映射与代际晋升/回退。
- **FastAPI 控制面与 Web 控制台**：`src/api/` 暴露 System、Knowledge、Tracks、Ledger、Outer Coordinator（只读检视 + 冻结保护）、Jobs 与 External Repos 七大域；`frontend/` 提供暗/亮双主题 Precision Lab Observatory 控制台，实时展示固定外层状态、双轨非对称层级与外部仓库运行流。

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
- `RSI_PROVIDER`：外层协调者后端（`local_cli`、`openai`、`anthropic`、`mock`）
- `RSI_LOCAL_CLI_AGENT`：本地智能体 CLI 预设（`agy`、`claude`、`codex`、`gemini`、`pi`、`custom`）
- `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `RSI_API_BASE_URL`：可选 Web API 凭据与兼容端点
- `RSI_SANDBOX_MODE` / `RSI_RUNTIME_PROFILE`：沙盒模式（`subprocess_pgroup` / `docker`）与运行模式（`ci_mock` / `live_gpu`）
- `RSI_API_TOKEN` / `RSI_API_HOST` / `RSI_API_PORT` / `RSI_API_ENABLE_DOCS` / `RSI_API_CORS_ORIGINS`：FastAPI 控制面 Bearer 认证、监听地址、文档开关与显式 CORS 源站
- `RSI_WEB_BIND_IP` / `RSI_WEB_PORT`：Docker/Nginx Web 控制台绑定接口与端口（默认仅绑定本地回环接口）

### 基本命令（仅限网页端操作）

> 所有业务操作（完整性校验、知识库导入、双轨基线/演进迭代、外部 GitHub 仓库挂载与运行、帕累托看板与报告导出）均严格限制在 **WebUI 网页端**执行；命令行仅保留 Web 服务启动入口 `rsi serve`。

```bash
# 1. 一键直接启动本地网页版（免登录直接进入，FastAPI 默认直接托管 frontend/dist）
./start.sh

# 2. 或直接通过唯一 CLI 入口启动 Web 服务（检测到 frontend/dist 时自动托管，免登录直入）
uv run --frozen rsi serve

# 3. 运行静态检查、隐私一致性审计与离线测试套件
uv run --frozen ruff check src tracks eval_readonly scripts tests
uv run --frozen mypy --strict src tracks eval_readonly scripts && uv run --frozen mypy tests
uv run --frozen python scripts/audit_consistency.py --stage ms16 --base-ref HEAD --allowed-prefixes "" --deviation-log PROGRESS.md
uv run --frozen python scripts/audit_privacy.py --all
uv run --frozen pytest -v -m "not hardware and not live_api and not live_cli"
```

### FastAPI 控制面与 Web 控制台

- **控制面与 OpenAPI 单一真源**：由 [`docs/API_SPEC.md`](./docs/API_SPEC.md) 与冻结的 [`docs/openapi.json`](./docs/openapi.json) 约束，通过 `rsi serve` 启动单 worker 服务，通过 `scripts/export_openapi.py` 校验或导出 Schema。
- **Web 控制台（`frontend/`）**：遵循 [`docs/FRONTEND_SPEC.md`](./docs/FRONTEND_SPEC.md)、[`docs/UI_DESIGN_SPEC.md`](./docs/UI_DESIGN_SPEC.md) 与 [`docs/FRONTEND_INTEGRATION.md`](./docs/FRONTEND_INTEGRATION.md)，提供 Overview、Tracks Studio（含外部 GitHub 仓库挂载与运行）、Pareto & Ledger、Outer Coordinator（第一部分冻结状态与只读提示词检视）、Knowledge 与 Jobs & Stream。

```bash
# 校验 OpenAPI 3.1 单一真源并启动单进程 WebUI 服务
uv run --frozen python scripts/export_openapi.py --check --output docs/openapi.json
uv run --frozen rsi serve --host localhost --port 8000

# 前端依赖安装、OpenAPI 类型一致性校验、静态门禁、Vitest 与构建
cd frontend && npm ci
npm run check:api && npm run typecheck && npm run lint && npm run test -- --run && npm run build
```

### Playwright E2E 与 Docker 同源部署

- **真实浏览器全链路 E2E（`frontend/e2e/console.spec.ts`）**：由纯标准库脚本 `scripts/run_e2e_stack.py` 动态分配双空闲端口与隔离临时工作区，验证全按钮操作、冻结外层保护与外部仓库接入流程。
- **Docker Compose + Nginx 同源部署**：`docker-compose.yml` 通过 `deploy/nginx.conf` 仅暴露 `web` 同源网关（私有 `api` 零宿主机端口暴露，SSE 零缓冲路由，离线 CSP 与 `404 /docs`），可选叠加 `docker-compose.gpu.yml`。

```bash
# 运行隔离全栈 Playwright 端到端测试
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
