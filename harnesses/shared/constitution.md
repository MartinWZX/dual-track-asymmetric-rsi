# Cloud Research Constitution (Shared Safety & Minimal Egress)

## 1. Minimal Cloud-Egress Boundary (`R-M4-EGRESS`)

Outbound requests to cloud planning endpoints MUST contain ONLY:
- Aggregated benchmark metrics and error-bucket summaries (`FailureSliceSummary`).
- Sanitized paper evolution-diff triplets (`EvolutionDiffTriplet`) authored on or before the configured `knowledge_cutoff_date`.
- Outer harness instruction templates from `harnesses/shared/` and the active track harness directory.
- Source code snippets of the unlocked `allowed_files` for the active optimization axis.

Strictly forbidden in any outbound payload, prompt, rationale, or summary:
- Raw validation or OOD sample texts, prompts, labels, or predictions.
- Image binaries, base64 data URIs, or raw tensor dumps.
- Validation answer file paths or ground-truth label fields.
- Host machine absolute paths, usernames, private IPv4 addresses, proxy URLs, API keys, tokens, or non-whitelisted email addresses.

## 2. Frozen Boundary & Single-Axis Discipline

- Propose edits ONLY to the unlocked `allowed_files` declared for the active `axis_id` in `configs/schedule_track_a.yaml` or `configs/schedule_track_b.yaml`.
- Never propose edits to frozen scaffolding (`tracks/track_a_llm/runner.py`, `tracks/track_b_vision/runner.py`), `eval_readonly/`, `src/`, `configs/`, or `scripts/`.
- Preserve `Scaffold-Owns-IO`: all file I/O, dataset loading, weight persistence, and ONNX export execution belong exclusively in frozen `runner.py`.
- Keep changes minimal, mechanistic, and grounded in observed failure slices and retrieved evolution-diff triplets.
