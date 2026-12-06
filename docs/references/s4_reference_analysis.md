# S4 Reference Analysis: Track A LLM Prompt/Harness, LoRA/Proxy Architecture & KV/Quantization Config (`M11`–`M13`)

- **Target Subsystem**: `S4` (`M11`–`M13`: `tracks/track_a_llm/local_prompt.md`, `tracks/track_a_llm/local_harness.py`, `tracks/track_a_llm/data_flywheel.py`, `tracks/track_a_llm/train_lora.py`, `tracks/track_a_llm/proxy_arch.py`, `tracks/track_a_llm/infra_config.py`, converged under frozen `tracks/track_a_llm/runner.py`)
- **Upstream Reference**: `ggml-org/llama.cpp` (`https://github.com/ggml-org/llama.cpp`)
- **SPDX License**: `MIT`
- **License Verification Record**:
  - `gh api repos/ggml-org/llama.cpp/license` returned `spdx_id: "MIT"` (`license.name: "MIT License"`, `html_url: "https://github.com/ggml-org/llama.cpp/blob/master/LICENSE"`).
  - The root `LICENSE` file contains the verbatim MIT License text (`Copyright (c) 2023-2026 The ggml authors`) with no copyleft or conflicting license clauses.
  - Any `GPL`/`AGPL`/`LGPL`/`SSPL`/`BUSL` or `ultralytics` dependencies remain strictly forbidden under `AGENTS.md` and `R-AUDIT-5`.
- **Copyright Holder(s) & Year(s)** (personal email addresses intentionally omitted):
  - `ggml-org/llama.cpp`: `The ggml authors` (`2023`–`2026`; `LICENSE` at repository root)
- **Clean-Room Boundary**: This document extracts architectural patterns only. Zero upstream source code is copied into `<REPO_ROOT>`.

---

## 1. Upstream Architectural Summary (`ggml-org/llama.cpp`)

`ggml-org/llama.cpp` separates pure declarative model/context parameter structures, inference-time grammar/budget constraints, adapter scaling, and KV-cache quantization policies from binary model/checkpoint I/O:

1. **Grammar-Constrained Parsing, Tool Extraction & Reasoning Budgets (`llama.cpp/common/json-schema-to-grammar.cpp`, `llama.cpp/common/chat-peg-parser.cpp`, `llama.cpp/common/reasoning-budget.cpp`, `llama.cpp/tools/mtmd/`)**:
   - Converts declarative output schemas into deterministic parsing rules (`json-schema-to-grammar`, `chat-peg-parser`) to eliminate malformed tool invocations and structural drift.
   - Enforces bounded reasoning token budgets (`reasoning-budget`) before forcing final structured output, preventing runaway decoding latency.
   - Isolates multimodal/vision token preprocessing and chunking (`tools/mtmd/`) from core text decoding.
2. **Decoupled Low-Rank Adapters & Calibration Importance Weighting (`llama.cpp/src/llama-adapter.cpp`, `llama.cpp/tools/imatrix/`, `llama.cpp/common/imatrix-loader.cpp`)**:
   - Represents LoRA weights as separate rank-parameterized delta tensors (`alpha / rank` scaling) applied dynamically without mutating base model weights.
   - Uses representative calibration slices (`imatrix`) to measure token/activation salience so compression and adaptation prioritize failure-prone numerical and structured regimes.
3. **Declarative Architecture & Hyperparameter Registry (`llama.cpp/src/llama-arch.cpp`, `llama.cpp/src/llama-hparams.cpp`)**:
   - Centralizes transformer topology descriptors (head counts, GQA key-value head sharing `n_head_kv`, sliding-window attention sizes, FFN intermediate dimensions, RoPE scaling) as typed metadata decoupled from tensor execution.
4. **KV-Cache Memory Layout, Sliding-Window/ISWA & Quantized Inference Configuration (`llama.cpp/src/llama-kv-cache.cpp`, `llama.cpp/src/llama-kv-cells.h`, `llama.cpp/src/llama-kv-cache-iswa.cpp`, `llama.cpp/src/llama-quant.cpp`, `llama.cpp/src/llama-cparams.h`, `llama.cpp/common/fit.cpp`)**:
   - Separates logical KV-cache cell state, sliding-window / attention-sink retention, and K/V precision selection (`type_k`, `type_v`) inside `llama_cparams` from underlying memory allocation and device fitting (`fit.cpp`).
   - Parameterizes mixed-precision blockwise quantization (retaining sensitive attention/output projections or sink tokens at higher precision while compressing bulk tensors/KV blocks) via pure configuration tables.
5. **Strict Serialization & File I/O Boundary (`llama.cpp/src/llama-io.cpp`, `llama.cpp/src/llama-model-loader.cpp`, `llama.cpp/src/llama-model-saver.cpp`)**:
   - Isolates mmap/file reads, GGUF header parsing, and state persistence into dedicated loader/saver/io modules rather than embedding filesystem operations inside parameter structs or sampler rules.

---

## 2. Clean-Room Patterns Mapped to S4 (`M11`–`M13`)

All `M11`–`M13` evolvable modules adhere strictly to `Scaffold-Owns-IO / Evolve-Block-Is-Pure-Compute` (`R-M9-AST`), `configs/schedule_track_a.yaml`, and the Two-Phase Runner CLI contract (`--phase train` / `--phase infer`, `TrackARunnerProtocol` in `src/contracts/interfaces/s4_track_a.py`).

### 2.1 Local Prompt, Visual Token Pruning & Bounded Tool Retry Harness (`M11`: `tracks/track_a_llm/local_prompt.md`, `tracks/track_a_llm/local_harness.py`)

- **Upstream Pattern**: `llama.cpp`'s `chat-peg-parser`, `reasoning-budget`, and `mtmd` multimodal chunking bound reasoning verbosity, enforce deterministic output extraction, and prune redundant multimodal context tokens before decoding.
- **S4 Adaptation (`harness_prompt` axis)**:
  - **`tracks/track_a_llm/local_prompt.md` (`[EVOLVE]`)**: Evolves only inside `<!-- EVOLVE-BLOCK-START -->` / `<!-- EVOLVE-BLOCK-END -->` with compact schema/delimiter cues and explicit step-budget instructions to curb `format_error` / `tool_parse_error` without inflating prompt length or degrading `effective_fps`.
  - **`tracks/track_a_llm/local_harness.py` (`[EVOLVE]`)**: Implements pure in-memory post-processing inside `# EVOLVE-BLOCK-START` / `# EVOLVE-BLOCK-END`:
    - Visual/context token pruning heuristics (budget-capped token/chunk retention preserving salient cues).
    - Bounded tool-call / JSON extraction and single-step diagnostic retry policies using `re.search`, `re.sub`, and `re.findall` (avoiding banned identifiers such as `format`, `format_map`, `load`, `save`, `dump`, or `_`-prefixed helpers per `R-M9-AST`).
    - Zero filesystem reads/writes and zero network calls.

### 2.2 Hard-Case Data Flywheel, LoRA/GRPO Recipe & Proxy Architecture Ablation (`M12`: `tracks/track_a_llm/data_flywheel.py`, `tracks/track_a_llm/train_lora.py`, `tracks/track_a_llm/proxy_arch.py`)

- **Upstream Pattern**: `imatrix` importance-weighted calibration, `llama-adapter` decoupled low-rank updates, and `llama-arch`/`llama-hparams` declarative topology descriptors.
- **S4 Adaptation (`data_train_arch` axis)**:
  - **`tracks/track_a_llm/data_flywheel.py` (`[EVOLVE]`)**: Pure in-memory curriculum sampler and sample-weighting recipe operating on already-loaded training/slice records. Re-weights or oversamples aggregated failure buckets (e.g., `tool_parse_error`, `kv_oom`, `quant_drop`) while capping per-bucket dominance to prevent catastrophic forgetting or overfitting to single examples.
  - **`tracks/track_a_llm/train_lora.py` (`[EVOLVE]`)**: Pure-`torch` / `torch.optim` LoRA & GRPO-style policy/KL-regularized training recipe (rank `r`, scaling `alpha`, target module projections, warmup + cosine LR schedule, gradient clipping norm, KL penalty). Returns in-memory adapter weights and metrics to frozen `tracks/track_a_llm/runner.py` without touching disk checkpoints.
  - **`tracks/track_a_llm/proxy_arch.py` (`[EVOLVE]`)**: Defines lightweight surrogate/proxy transformer building blocks (e.g., grouped-query head ratios, RMSNorm, SwiGLU MLP scaling, RoPE / sliding-window attention hyperparameters) using zero-argument `super().__init__()` and `named_children()`/`parameters()` traversal (`R-M9-AST`).
  - **Explicit Proxy-Architecture Transfer Limitations**:
    1. **Scale & Emergence Gap**: Compact proxy models (narrower hidden width, fewer layers, shorter context) cannot reliably reproduce emergent multi-step tool-calling, instruction-following, or long-context retrieval phase transitions exhibited by full-scale target LLMs.
    2. **KV-Cache & Quantization Sensitivity Divergence**: Activation outlier magnitudes and attention-sink distributions differ between proxy and target models; a GQA ratio or INT4 group size optimal on a proxy block can underperform or trigger `quant_drop` on the target backbone.
    3. **Non-Monotonic Hyperparameter Scaling**: Learning rates, LoRA rank/alpha ratios, and KL penalties tuned at proxy width/depth do not transfer linearly without width-aware/depth-aware rescaling and empirical validation against target-scale failure slices.
    4. **Gating Policy**: Consequently, `proxy_arch.py` serves strictly as a fast directional ablation filter within `M12`; candidate promotion always remains gated by target-runner Pareto constraints (`peak_vram_mb <= max_vram_mb`, `effective_fps >= min_fps`, and Layer A/B benchmark scores in `M17`).

### 2.3 Quantization & KV-Cache Inference Config Recipe (`M13`: `tracks/track_a_llm/infra_config.py`)

- **Upstream Pattern**: `llama.cpp`'s `llama_cparams` (`type_k`, `type_v`, KV-cache defragmentation/sliding-window flags), `llama-quant` mixed-precision policies, and `fit.cpp` memory-budget sizing decouple inference configuration from runtime I/O.
- **S4 Adaptation (`infra` axis)**:
  - **`tracks/track_a_llm/infra_config.py` (`[EVOLVE]`)**: Exposes pure-data configuration recipes (typed `dataclass` or dictionary) specifying weight quantization bit-width/scheme, KV-cache quantization (`fp16` / `int8` / `int4` with group size), attention-sink FP16 token retention count, KV eviction / sliding-window policy, and micro-batch / prefill chunk thresholds to maximize `effective_fps` within `max_vram_mb`.
  - Strictly avoids all `R-M9-AST` banned attributes and I/O methods (`load`, `save`, `dump`, `export`, `compile`, `format`, `storage`, `lib`).

### 2.4 Frozen File I/O & Execution Convergence (`tracks/track_a_llm/runner.py` `[ABS-RO]`)

- **Upstream Pattern**: Mirrors `llama.cpp`'s strict separation of `llama-io` / `llama-model-loader` / `llama-model-saver` from pure parameter structs and sampling/grammar transforms.
- **S4 Adaptation**:
  - All filesystem reads/writes, dataset/slice loading, `--phase train` artifact directory persistence, `--phase infer` artifact loading and JSONL prediction emission, `--expected-root` module-location self-verification, `--mock` deterministic fallback execution, and CLI adherence to `TrackARunnerProtocol` (`src/contracts/interfaces/s4_track_a.py`) converge exclusively inside frozen `tracks/track_a_llm/runner.py`.
  - Evolvable `M11`–`M13` modules contain zero file I/O, zero network I/O, and zero `eval_readonly/` awareness.
