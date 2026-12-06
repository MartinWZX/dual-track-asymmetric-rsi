# S5 Reference Analysis: Track B Vision Micro-Architecture, Augmentation & Pure-Tensor Export (`M14`–`M15`)

- **Target Subsystem**: `S5` (`M14`–`M15`: `tracks/track_b_vision/data_augment.py`, `tracks/track_b_vision/model_blocks.py`, `tracks/track_b_vision/loss_and_optim.py`, `tracks/track_b_vision/train_vision.py`, `tracks/track_b_vision/export_and_kernel.py`, converged under frozen `tracks/track_b_vision/runner.py`)
- **Upstream References**:
  1. `lyuwenyu/RT-DETR` (`https://github.com/lyuwenyu/RT-DETR`)
  2. `facebookresearch/sam2` (`https://github.com/facebookresearch/sam2`)
- **SPDX Licenses**: `Apache-2.0` (`lyuwenyu/RT-DETR`), `Apache-2.0` (`facebookresearch/sam2`)
- **License Verification Records**:
  - `gh api repos/lyuwenyu/RT-DETR/license` returned `spdx_id: "Apache-2.0"` (`license.name: "Apache License 2.0"`, `html_url: "https://github.com/lyuwenyu/RT-DETR/blob/main/LICENSE"`). `LICENSE` at repository root contains the full Apache License Version 2.0 text with the standard appendix boilerplate, and `README.md` displays the `Apache-2.0` badge.
  - `gh api repos/facebookresearch/sam2/license` returned `spdx_id: "Apache-2.0"` (`license.name: "Apache License 2.0"`, `html_url: "https://github.com/facebookresearch/sam2/blob/main/LICENSE"`). `LICENSE` at repository root contains the full Apache License Version 2.0 text, `README.md` declares `Apache 2.0` for model checkpoints and training code, and source headers declare `Copyright (c) Meta Platforms, Inc. and affiliates.`.
  - **Explicit Copyleft Rejection**: `ultralytics` (`AGPL-3.0`) and any `GPL`/`AGPL`/`LGPL`/`SSPL`/`BUSL` vision packages are strictly **forbidden**, **prohibited**, and rejected under `AGENTS.md` and `R-AUDIT-5`. Zero `ultralytics` code, patterns, or imports are permitted anywhere in `<REPO_ROOT>`.
- **Copyright Holder(s) & Year(s)** (personal email addresses intentionally omitted):
  - `lyuwenyu/RT-DETR`: `lyuwenyu` / RT-DETR authors (`2023`–`2024`; repository created `2023-05-10`, RT-DETR & RT-DETRv2 releases `2023`–`2024`)
  - `facebookresearch/sam2`: `Meta Platforms, Inc. and affiliates` (`2024`; repository created `2024-07-29`, explicit file-header copyright notice)
- **Clean-Room Boundary**: This document extracts architectural patterns only. Zero upstream source code is copied into `<REPO_ROOT>`.

---

## 1. Upstream Architectural Summary

1. **`lyuwenyu/RT-DETR` (`Apache-2.0`)**:
   - **Composable Vision Augmentation (`rtdetr_pytorch/src/data/transforms.py`)**: Chains photometric distortion, zoom-out, random horizontal flip, resize, crop, and bounding-box sanitization (`SanitizeBoundingBox`) prior to tensor batching.
   - **Lightweight Backbone & Hybrid Encoder Blocks (`rtdetr_pytorch/src/nn/backbone/common.py`, `rtdetr_pytorch/src/zoo/rtdetr/hybrid_encoder.py`)**: Builds modular convolutional/reparameterizable blocks (`ConvNormLayer`, `RepVggBlock`, `CSPRepLayer`) and multi-scale transformer fusion (`HybridEncoder`) parameterized by string-keyed activation lookup (`get_activation`).
   - **Set-Based Loss & EMA Optimization (`rtdetr_pytorch/src/zoo/rtdetr/rtdetr_criterion.py`, `rtdetr_pytorch/src/optim/ema.py`)**: Pairs focal classification loss and box geometry losses (L1 / GIoU) with `ExponentialMovingAverage` (`ModelEMA`) and AMP-compatible optimizer scheduling.
   - **Deploy-Mode Post-Processing & ONNX Export (`rtdetr_pytorch/src/zoo/rtdetr/rtdetr_postprocessor.py`, `rtdetr_pytorch/tools/export_onnx.py`)**: Separates pure-tensor decoding (`cxcywh` to `xyxy` box conversion, sigmoid/softmax scoring, `torch.topk` query selection) inside `RTDETRPostProcessor` (`deploy_mode=True`) from checkpoint loading, `torch.onnx.export`, and `onnx.checker` I/O inside `export_onnx.py`.

2. **`facebookresearch/sam2` (`Apache-2.0`)**:
   - **Hierarchical Multi-Scale Vision Blocks (`sam2/modeling/backbones/hieradet.py`)**: Uses staged `MultiScaleAttention` and `MultiScaleBlock` modules with query pooling (`do_pool`) and window partitioning to trade off spatial resolution against memory and FLOPs.
   - **Pure-Tensor Utilities & Activation Lookup (`sam2/modeling/sam2_utils.py`)**: Isolates reusable tensor helpers (`get_1d_sine_pe`, `get_activation_fn`, `MLP`, `DropPath`) from checkpoint/weight management (`sam2/build_sam.py`).

---

## 2. Clean-Room Patterns Mapped to S5 (`M14`–`M15`)

All `M14`–`M15` evolvable modules adhere strictly to `Scaffold-Owns-IO / Evolve-Block-Is-Pure-Compute` (`R-M9-AST`), `configs/schedule_track_b.yaml`, and the Two-Phase Runner CLI contract (`--phase train` / `--phase infer`, `TrackBRunnerProtocol` in `src/contracts/interfaces/s5_track_b.py`).

### 2.1 Hard-Case Vision Augmentation (`M14`: `tracks/track_b_vision/data_augment.py`)

- **Upstream Pattern**: RT-DETR's `rtdetr_pytorch/src/data/transforms.py` composes geometric and photometric perturbations (photometric jitter, zoom-out / scale jitter, horizontal flip, crop, and box validity filtering) to harden detectors against small objects and occlusion.
- **S5 Adaptation (`data_augment` axis)**:
  - `tracks/track_b_vision/data_augment.py` operates strictly in memory on `torch.Tensor` / `numpy.ndarray` image batches and target dictionaries inside its `# EVOLVE-BLOCK-START` / `# EVOLVE-BLOCK-END` region.
  - Zero disk image decoding (`PIL.Image.open`), zero filesystem reads, and zero `eval_readonly/` access occur in `data_augment.py`; `tracks/track_b_vision/runner.py` loads all training/slice inputs before invoking augmentation transforms.

### 2.2 Micro-Architecture Blocks & `ACTIVATION_REGISTRY` (`M14`: `tracks/track_b_vision/model_blocks.py`)

- **Upstream Pattern**: RT-DETR's `ConvNormLayer` / `RepVggBlock` / `CSPRepLayer` (`get_activation`) and SAM 2's `MultiScaleBlock` / `get_activation_fn` encapsulate reusable convolutional, residual, and attention-gated blocks with declarative activation selection.
- **S5 Adaptation (`model_and_loss` axis)**:
  - Defines an explicit `ACTIVATION_REGISTRY` mapping canonical lowercase strings (e.g., `"relu"`, `"silu"`, `"gelu"`, `"leaky_relu"`, `"identity"`) to pure `nn.Module` constructors/factories without `getattr` reflection or leading `_` private attributes, satisfying `R-M9-AST`.
  - All evolvable `nn.Module` micro-blocks (depthwise-separable convolutions, residual bottlenecks, channel/spatial attention gates) use zero-argument `super().__init__()`, inspect submodules via `named_children()` or `parameters()` (never `modules()`), and preserve exact input/output tensor shapes expected by `tracks/track_b_vision/runner.py`.

### 2.3 Loss, Optimizer & Wall-Clock Vision Training Recipe (`M14`: `tracks/track_b_vision/loss_and_optim.py`, `tracks/track_b_vision/train_vision.py`)

- **Upstream Pattern**: RT-DETR's `SetCriterion` (focal classification + L1/GIoU localization losses) and `ModelEMA` / cosine LR / AMP optimization loop decouple loss formulation from training loop orchestration.
- **S5 Adaptation (`model_and_loss` axis)**:
  - `tracks/track_b_vision/loss_and_optim.py` implements pure-`torch` / `torch.nn.functional` multi-task vision losses (e.g., focal/cross-entropy with label smoothing + smooth-L1/IoU box regression) and pure-parameter optimizer/scheduler builders (AdamW/SGD, cosine annealing, weight decay, gradient-clipping norms).
  - `tracks/track_b_vision/train_vision.py` implements the pure-compute epoch/step training loop (forward, loss, backward, gradient clip, optimizer/scheduler step, optional EMA update) with bounded step/wall-clock discipline, returning trained model state and in-memory metrics to frozen `tracks/track_b_vision/runner.py` without touching disk checkpoints.

### 2.4 Export Config, Pure-Tensor Post-Processing & Frozen `runner.py` Convergence (`M15`: `tracks/track_b_vision/export_and_kernel.py`, `tracks/track_b_vision/runner.py`)

- **Upstream Pattern**: RT-DETR cleanly separates deploy-mode pure-tensor decoding (`RTDETRPostProcessor`: box coordinate conversion `cxcywh -> xyxy`, sigmoid/softmax calibration, `torch.topk` selection) from the ONNX graph serialization script (`rtdetr_pytorch/tools/export_onnx.py` calling `torch.onnx.export` and `onnx.checker.check_model`).
- **S5 Adaptation (`export_and_kernel` axis + `[ABS-RO]` `runner.py`)**:
  - **Pure-Compute `tracks/track_b_vision/export_and_kernel.py` (`[EVOLVE]`)**: Contains ONLY pure-data export/quantization recipe parameters (e.g., `opset_version`, dynamic batch settings, INT8 calibration/threshold parameters in a `dataclass` or typed dict) and pure-tensor post-processing operators (confidence calibration, box coordinate decoding, thresholding, and pure-`torch` NMS/top-k filtering). Strictly avoids all `R-M9-AST` banned identifiers (`onnx`, `export`, `load`, `save`, `dump`, `compile`, `storage`, `lib`, `format`).
  - **Frozen I/O & ONNX Convergence in `tracks/track_b_vision/runner.py` (`[ABS-RO]`)**: All filesystem reads/writes, `--phase train` artifact serialization, `--phase infer` artifact loading, `onnx` imports, `torch.onnx.export` invocation, `--expected-root` self-check, and JSONL prediction emission converge exclusively inside frozen `tracks/track_b_vision/runner.py`.
