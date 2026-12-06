# Track B Skill: Augmentation & Export/Kernel Tuning

Use this skill when `axis_id` is `"data_augment"` (`tracks/track_b_vision/data_augment.py`) or `"export_and_kernel"` (`tracks/track_b_vision/export_and_kernel.py`).

## Guidelines

1. **Hard-Case Vision Augmentation (`data_augment.py`)**:
   - Tune pure-tensor / `numpy` photometric and geometric transforms (e.g., scale jitter, mixup ratio, cutout probability) in memory to reduce small-object or occlusion error buckets.
2. **Export Recipe & Pure-Tensor Post-Processing (`export_and_kernel.py`)**:
   - Remember `Scaffold-Owns-IO`: `tracks/track_b_vision/runner.py` performs actual `onnx` loading and `torch.onnx.export` calls.
   - Inside `export_and_kernel.py`, provide pure-data export parameter configs (e.g., opset, quantization calibration settings) and pure-tensor post-processing operators (NMS/thresholding/decoding).
   - Never use banned identifiers (`export`, `onnx`, `storage`, `lib`, `load`, `save`, `dump`, `compile`, `format`) inside the evolved block.
