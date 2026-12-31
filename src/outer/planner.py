"""M4 minimal cloud-egress single-file planner with skill routing and strict schema guard."""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Mapping, Sequence

import yaml
from pydantic import ValidationError

from src.contracts.exceptions import (
    CloudEgressPrivacyError,
    PatchValidationError,
    ReadOnlyViolationError,
)
from src.contracts.interfaces.s1_outer import ApiRouterProtocol
from src.contracts.redactor import contains_sensitive_data, redact_text
from src.contracts.schemas.common import TrackId
from src.contracts.schemas.config import AxisSpec
from src.contracts.schemas.evolution_diff import EvolutionDiffTriplet
from src.contracts.schemas.external_repo import (
    ExternalInputContract,
    ExternalMetricsMapping,
    ExternalOutputParserSpec,
    ExternalRepoInspectionSummary,
    ExternalRepoMountSpec,
    ExternalRepoOnboardingPlan,
)
from src.contracts.schemas.hypothesis import EvolutionHypothesis, FailureSliceSummary

_PY_START_MARKER = "# EVOLVE-BLOCK-START"
_PY_END_MARKER = "# EVOLVE-BLOCK-END"
_MD_START_MARKER = "<!-- EVOLVE-BLOCK-START -->"
_MD_END_MARKER = "<!-- EVOLVE-BLOCK-END -->"
_MAX_PROMPT_FILE_CHARS = 16000
_MAX_REPAIR_FEEDBACK_CHARS = 500

_RAW_TRUTH_OR_SAMPLE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "raw_ground_truth",
        re.compile(r"(?i)\b(?:ground_truth|truth_path|expected_answer|raw_sample|sample_text|sample_id)\b"),
    ),
    ("truth_jsonl", re.compile(r"(?i)_truth\.jsonl")),
    ("readonly_dataset_path", re.compile(r"(?i)eval_readonly[/\\]datasets[/\\]")),
    ("image_binary_uri", re.compile(r"(?i)data:image/[a-z0-9.+-]+;base64,")),
)

_COPYLEFT_POLICY_RE = re.compile(r"(?i)(?:^|\b)(?:a?gpl|lgpl|sspl|busl)(?:\b|[-_\d])")
_ULTRALYTICS_DEP_RE = re.compile(r"(?i)\bultralytics\b")


def _assert_safe_egress_text(label: str, text: str) -> None:
    if "\x00" in text:
        raise CloudEgressPrivacyError(
            f"Blocked outbound payload in {label}: binary NUL byte detected"
        )
    redactor_hits = contains_sensitive_data(text)
    if redactor_hits:
        raise CloudEgressPrivacyError(
            f"Blocked outbound payload in {label}: restricted categories {redactor_hits}"
        )
    for category, pattern in _RAW_TRUTH_OR_SAMPLE_PATTERNS:
        if pattern.search(text):
            raise CloudEgressPrivacyError(
                f"Blocked outbound payload in {label}: detected restricted {category}"
            )


def _assert_safe_egress_value(label: str, value: object) -> None:
    if isinstance(value, str):
        _assert_safe_egress_text(label, value)
        return
    if isinstance(value, (bytes, bytearray)):
        if b"\x00" in value:
            raise CloudEgressPrivacyError(
                f"Blocked outbound payload in {label}: binary NUL byte detected"
            )
        return
    if isinstance(value, Mapping):
        for key, item in value.items():
            _assert_safe_egress_value(f"{label}[{key!r}].key", key)
            _assert_safe_egress_value(f"{label}[{key!r}]", item)
        return
    if isinstance(value, Sequence):
        for idx, item in enumerate(value):
            _assert_safe_egress_value(f"{label}[{idx}]", item)


def _is_skill_path(path: str) -> bool:
    return "/skills/" in path or path.startswith("skills/")


def _skill_matches_axis(skill_path: str, axis_id: str) -> bool:
    axis_low = axis_id.lower()
    name_low = skill_path.rsplit("/", 1)[-1].lower()
    if any(tok in axis_low for tok in ("prompt", "harness")):
        return any(tok in name_low for tok in ("prompt", "harness"))
    if any(tok in axis_low for tok in ("data", "train")):
        return any(tok in name_low for tok in ("data", "train"))
    if any(tok in axis_low for tok in ("arch", "loss", "optim")):
        return any(tok in name_low for tok in ("arch", "loss", "optim"))
    return False


def select_harness_skills(
    harness_files: Mapping[str, str],
    axis_id: str,
) -> dict[str, str]:
    """Select core harness files plus only axis-relevant skills (fallback: all skills)."""
    core_files: dict[str, str] = {}
    skill_files: dict[str, str] = {}
    matched_skills: dict[str, str] = {}
    for path, content in sorted(harness_files.items()):
        if _is_skill_path(path):
            skill_files[path] = content
            if _skill_matches_axis(path, axis_id):
                matched_skills[path] = content
        else:
            core_files[path] = content
    if matched_skills:
        return {**core_files, **matched_skills}
    return {**core_files, **skill_files}


def _find_marker_span(
    lines: list[str],
    start_marker: str,
    end_marker: str,
) -> tuple[int, int] | None:
    start_indices: list[int] = []
    end_indices: list[int] = []
    for idx, line in enumerate(lines):
        stripped = line.rstrip("\r\n")
        if stripped == start_marker:
            start_indices.append(idx)
        elif stripped == end_marker:
            end_indices.append(idx)
    if len(start_indices) != 1 or len(end_indices) != 1:
        return None
    if start_indices[0] >= end_indices[0]:
        return None
    return start_indices[0], end_indices[0]


def _compact_file_for_prompt(
    path: str,
    content: str,
    max_chars: int = _MAX_PROMPT_FILE_CHARS,
) -> str:
    """Slice large mutable files around their EVOLVE-BLOCK to bound CLI prompt size."""
    if len(content) <= max_chars:
        return content
    lines = content.splitlines(keepends=True)
    if path.endswith(".md"):
        span = _find_marker_span(lines, _MD_START_MARKER, _MD_END_MARKER)
        elide_fmt = "<!-- ... {n} scaffold line(s) elided ... -->\n"
    else:
        span = _find_marker_span(lines, _PY_START_MARKER, _PY_END_MARKER)
        elide_fmt = "# ... {n} scaffold line(s) elided ...\n"
    if span is None:
        return content[:max_chars] + f"\n{elide_fmt.format(n=len(lines))}"
    start_idx, end_idx = span
    win_start = max(0, start_idx - 30)
    win_end = min(len(lines), end_idx + 31)
    parts: list[str] = []
    if win_start > 0:
        parts.append(elide_fmt.format(n=win_start))
    parts.extend(lines[win_start:win_end])
    if win_end < len(lines):
        parts.append(elide_fmt.format(n=len(lines) - win_end))
    return "".join(parts)


def _validate_marker_span(
    lines: list[str],
    start_marker: str,
    end_marker: str,
) -> tuple[int, int] | None:
    start_indices: list[int] = []
    end_indices: list[int] = []
    for idx, line in enumerate(lines):
        stripped = line.rstrip("\r\n")
        if stripped == start_marker:
            start_indices.append(idx)
        elif stripped == end_marker:
            end_indices.append(idx)
    if not start_indices and not end_indices:
        return None
    if len(start_indices) != 1 or len(end_indices) != 1 or start_indices[0] >= end_indices[0]:
        raise PatchValidationError("Malformed or duplicate EVOLVE-BLOCK markers in target file")
    return start_indices[0], end_indices[0]


def _splice_hash_evolve_block(original: str, replacement_body: str) -> str:
    lines = original.splitlines(keepends=True)
    span = _validate_marker_span(lines, _PY_START_MARKER, _PY_END_MARKER)
    if span is None:
        return replacement_body
    start_idx, end_idx = span
    normalized = (
        replacement_body
        if (not replacement_body or replacement_body.endswith("\n"))
        else f"{replacement_body}\n"
    )
    return "".join(lines[: start_idx + 1]) + normalized + "".join(lines[end_idx:])


def _validate_hypothesis_strict(
    *,
    raw_response: Mapping[str, object],
    track_id: TrackId,
    benchmark_id: str,
    axis_id: str,
    parent_commit: str,
    allowed_files: Sequence[str],
    file_contents: Mapping[str, str],
) -> EvolutionHypothesis:
    """Strictly validate schema, routing, egress safety, markers, and Python AST syntax."""
    hypothesis = EvolutionHypothesis.model_validate(raw_response)
    if hypothesis.track_id != track_id:
        raise PatchValidationError(
            f"Hypothesis track_id {hypothesis.track_id.value!r} != {track_id.value!r}"
        )
    if hypothesis.benchmark_id != benchmark_id:
        raise PatchValidationError(
            f"Hypothesis benchmark_id {hypothesis.benchmark_id!r} != {benchmark_id!r}"
        )
    if hypothesis.axis_id != axis_id:
        raise PatchValidationError(
            f"Hypothesis axis_id {hypothesis.axis_id!r} != {axis_id!r}"
        )
    if hypothesis.parent_commit != parent_commit:
        raise PatchValidationError(
            f"Hypothesis parent_commit {hypothesis.parent_commit!r} != {parent_commit!r}"
        )
    if hypothesis.edit.target_file not in allowed_files:
        allowed_list = list(allowed_files)
        raise PatchValidationError(
            f"Target file {hypothesis.edit.target_file!r} not in allowed_files {allowed_list}"
        )

    body = hypothesis.edit.evolve_block_content
    for marker in (_PY_START_MARKER, _PY_END_MARKER, _MD_START_MARKER, _MD_END_MARKER):
        if marker in body:
            raise PatchValidationError(
                f"edit.evolve_block_content must not repeat marker {marker!r}"
            )

    for field_label, text in (
        ("summary", hypothesis.summary),
        ("edit.rationale", hypothesis.edit.rationale),
        ("edit.evolve_block_content", body),
    ):
        if "\x00" in text:
            raise PatchValidationError(f"Binary NUL byte forbidden in {field_label}")
        hits = contains_sensitive_data(text)
        if hits:
            raise PatchValidationError(
                f"Blocked sensitive data in hypothesis {field_label}: {hits}"
            )

    target = hypothesis.edit.target_file
    if target.endswith(".md") and target in file_contents:
        _validate_marker_span(
            file_contents[target].splitlines(keepends=True),
            _MD_START_MARKER,
            _MD_END_MARKER,
        )
    elif target.endswith(".py") and target in file_contents:
        candidate_src = _splice_hash_evolve_block(file_contents[target], body)
        try:
            ast.parse(candidate_src, filename=target)
        except SyntaxError as exc:
            raise PatchValidationError(
                f"Python syntax error in {target} proposal at line {exc.lineno}: {exc.msg}"
            ) from exc
    elif target.endswith((".yaml", ".yml")) and target in file_contents:
        candidate_yaml = _splice_hash_evolve_block(file_contents[target], body)
        try:
            yaml.safe_load(candidate_yaml)
        except yaml.YAMLError as exc:
            raise PatchValidationError(
                f"YAML syntax error in {target} proposal: {exc}"
            ) from exc
    elif target.endswith(".json"):
        try:
            json.loads(body)
        except json.JSONDecodeError as exc:
            raise PatchValidationError(
                f"JSON syntax error in {target} proposal at line {exc.lineno}: {exc.msg}"
            ) from exc

    return hypothesis


_LLM_SIGNAL_TOKENS: tuple[str, ...] = (
    "transformers",
    "peft",
    "qwen",
    "llama",
    "llamafactory",
    "llama-factory",
    "axolotl",
    "unsloth",
    "qwen-vl",
    "qwen2-vl",
    "qwen2.5-vl",
    "internvl",
    "llava",
    "vlm",
    "grpo",
    "dpo",
    "vllm",
    "sft",
    "trl",
    "accelerate",
    "tokenizers",
    "sentencepiece",
    "llm",
    "causal_lm",
)
_VISION_SIGNAL_TOKENS: tuple[str, ...] = (
    "paddleocr",
    "ppocr",
    "paddle",
    "siglip",
    "siglip2",
    "vit",
    "sam",
    "sam2",
    "sam3",
    "detr",
    "rtdetr",
    "rt-detr",
    "mmdet",
    "openmmlab",
    "yolox",
    "yolo",
    "timm",
    "torchvision",
    "opencv",
    "albumentations",
    "pycocotools",
    "detect",
    "segment",
    "ocr",
    "vision",
)
_VLM_FAMILIES: frozenset[str] = frozenset({"qwen_vl", "internvl", "llava"})
_TRACK_A_FRAMEWORKS: frozenset[str] = frozenset({"llamafactory", "axolotl", *_VLM_FAMILIES})
_VISION_FAMILIES: frozenset[str] = frozenset(
    {
        "siglip2",
        "siglip",
        "vit",
        "detr",
        "rtdetr",
        "mmdet",
        "sam3",
        "sam2",
        "sam",
        "yolox",
        "yolo",
        "ppocrv6",
        "ppocr",
    }
)


def _match_family_and_framework(tokens: str) -> tuple[str, str]:
    for key, family, framework in (
        ("qwen2.5-vl", "qwen_vl", "llamafactory+vlm"),
        ("qwen2-vl", "qwen_vl", "llamafactory+vlm"),
        ("qwen-vl", "qwen_vl", "llamafactory+vlm"),
        ("qwenvl", "qwen_vl", "llamafactory+vlm"),
        ("internvl", "internvl", "transformers+vlm"),
        ("llava", "llava", "transformers+vlm"),
        ("llamafactory", "llamafactory", "llamafactory"),
        ("llama-factory", "llamafactory", "llamafactory"),
        ("llama_factory", "llamafactory", "llamafactory"),
        ("axolotl", "axolotl", "axolotl"),
        ("mmdet", "mmdet", "openmmlab+mmdet"),
        ("openmmlab", "mmdet", "openmmlab+mmdet"),
        ("qwen3", "qwen3", "transformers+peft"),
        ("qwen", "qwen", "transformers+peft"),
        ("llama", "llama", "transformers+peft"),
        ("paddleocr", "ppocrv6", "paddlepaddle"),
        ("ppocr", "ppocr", "paddlepaddle"),
        ("siglip2", "siglip2", "pytorch+siglip"),
        ("siglip", "siglip", "pytorch+siglip"),
        ("sam3", "sam3", "pytorch+sam3"),
        ("sam2", "sam2", "pytorch+sam2"),
        ("sam", "sam", "pytorch+sam"),
        ("rtdetr", "rtdetr", "pytorch+detr"),
        ("rt-detr", "rtdetr", "pytorch+detr"),
        ("detr", "detr", "pytorch+detr"),
        ("yolox", "yolox", "pytorch+yolox"),
        ("yolo27", "yolo27", "pytorch+yolo"),
        ("yolo26", "yolo26", "pytorch+yolo"),
        ("yolo", "yolo", "pytorch+yolo"),
        ("vit", "vit", "pytorch+timm"),
    ):
        if key in tokens:
            return family, framework
    return "custom", "pytorch"


def _assert_permissive_onboarding_policy(inspection: ExternalRepoInspectionSummary) -> None:
    if _COPYLEFT_POLICY_RE.search(inspection.detected_license):
        raise ReadOnlyViolationError(
            f"Copyleft license {inspection.detected_license!r} is forbidden by repository policy"
        )
    if any(_ULTRALYTICS_DEP_RE.search(dep) for dep in inspection.dependency_hints):
        raise ReadOnlyViolationError(
            "Forbidden dependency 'ultralytics' detected (AGPL-3.0 policy)"
        )


def build_heuristic_onboarding_plan(
    inspection: ExternalRepoInspectionSummary,
    *,
    user_prompt: str = "",
) -> ExternalRepoOnboardingPlan:
    """Deterministically route an inspected repo into Track A (3-layer) or Track B (2-layer)."""
    _assert_permissive_onboarding_policy(inspection)
    primary_corpus = " ".join(
        [inspection.repo_id_hint, inspection.github_url or "", *inspection.top_level_entries]
    ).lower()
    corpus = " ".join(
        [
            primary_corpus,
            *inspection.training_candidates,
            *inspection.config_candidates,
            *inspection.dependency_hints,
            inspection.readme_excerpt[:600],
        ]
    ).lower()

    llm_hits = sum(1 for tok in _LLM_SIGNAL_TOKENS if tok in corpus)
    vis_hits = sum(1 for tok in _VISION_SIGNAL_TOKENS if tok in corpus)
    model_family, framework = _match_family_and_framework(primary_corpus)
    if model_family == "custom":
        model_family, framework = _match_family_and_framework(corpus)
    is_vision_family = model_family in _VISION_FAMILIES
    is_forced_track_a = model_family in _TRACK_A_FRAMEWORKS
    is_track_a = is_forced_track_a or (
        (not is_vision_family) and llm_hits > vis_hits and llm_hits > 0
    )
    track_id = TrackId.TRACK_A if is_track_a else TrackId.TRACK_B

    existing = tuple(sorted(set(inspection.existing_recipe_files)))
    data_file = (
        "rsi_recipes/data_and_training.py"
        if ("rsi_recipes/data_and_training.py" in existing or not existing)
        else next(
            (f for f in existing if "data" in f or "train" in f),
            "rsi_recipes/data_and_training.py",
        )
    )
    optim_file = (
        "rsi_recipes/model_arch_loss_optim.py"
        if ("rsi_recipes/model_arch_loss_optim.py" in existing or not existing)
        else next(
            (f for f in existing if "optim" in f or "loss" in f or "arch" in f),
            "rsi_recipes/model_arch_loss_optim.py",
        )
    )

    axes: tuple[AxisSpec, ...]
    if is_track_a:
        prompt_file = (
            "rsi_recipes/local_prompt.md"
            if ("rsi_recipes/local_prompt.md" in existing or not existing)
            else next((f for f in existing if f.endswith(".md")), "rsi_recipes/local_prompt.md")
        )
        axes = (
            AxisSpec(
                axis_id="local_prompt_harness",
                description="Layer 1: Local LLM system prompt and interaction harness",
                mutable_files=(prompt_file,),
            ),
            AxisSpec(
                axis_id="data_and_training",
                description="Layer 2: Data curation, Full FT / PEFT, and SFT / RL recipe",
                mutable_files=(data_file,),
            ),
            AxisSpec(
                axis_id="model_arch_loss_optim",
                description="Layer 3: Micro-architecture, loss weighting, optimizer & LR schedule",
                mutable_files=(optim_file,),
            ),
        )
        training_modes: tuple[str, ...] = ("peft_lora", "full_ft")
        cache_subdirs = {"HF_HOME": "hf"}
        rationale = (
            f"Classified as Track A (3-layer LLM) from {llm_hits} LLM signal(s) "
            f"vs {vis_hits} vision signal(s); framework={framework}."
        )
    else:
        axes = (
            AxisSpec(
                axis_id="data_and_training",
                description="Layer 1 (no prompt): Data augmentation, Full FT / PEFT & schedule",
                mutable_files=(data_file,),
            ),
            AxisSpec(
                axis_id="model_arch_loss_optim",
                description="Layer 2 (no prompt): Model blocks, loss weights, optimizer & LR",
                mutable_files=(optim_file,),
            ),
        )
        training_modes = ("full_ft",)
        cache_subdirs = (
            {"PADDLE_HOME": "paddle"} if "paddle" in framework else {"TORCH_HOME": "torch"}
        )
        rationale = (
            f"Classified as Track B (2-layer Vision, no prompt layer) from {vis_hits} vision "
            f"signal(s) vs {llm_hits} LLM signal(s); framework={framework}."
        )

    input_contract = ExternalInputContract(
        config_path=inspection.config_candidates[0] if inspection.config_candidates else None,
    )
    metrics_output_path = "metrics.json"
    metrics_mapping = ExternalMetricsMapping()
    output_parser = ExternalOutputParserSpec(format="json", source="file")

    entrypoint: tuple[str, ...]
    if (
        "rsi_run.py" in inspection.training_candidates
        or "rsi_run.py" in inspection.top_level_entries
    ):
        entrypoint = ("python", "rsi_run.py", "--metrics-out", "{metrics_path}")
    elif "paddle" in framework and "tools/train.py" in inspection.training_candidates:
        entrypoint = (
            "python",
            "tools/train.py",
            "-c",
            "{config_path}",
            "-o",
            "Global.save_model_dir={run_dir}",
        )
        output_parser = ExternalOutputParserSpec(
            format="regex_log",
            source="train_log",
            regex_patterns={
                "primary_score": r"acc:\s*([0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)",
                "train_loss": r"loss:\s*([0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)",
            },
            aggregation="last",
        )
    elif "yolo" in inspection.cli_entry_points:
        entrypoint = (
            "yolo",
            "detect",
            "train",
            "data={dataset_dir}/data.yaml",
            "project={run_dir}",
        )
        metrics_output_path = "**/results.csv"
        metrics_mapping = ExternalMetricsMapping(
            primary_score_key="metrics/mAP50(B)",
            train_loss_key="train/box_loss",
            val_loss_key="val/box_loss",
            higher_is_better=True,
        )
        output_parser = ExternalOutputParserSpec(format="csv_last_row", source="file")
    elif "llamafactory-cli" in inspection.cli_entry_points or model_family == "llamafactory":
        entrypoint = ("llamafactory-cli", "train", "{config_path}")
        metrics_output_path = "trainer_log.jsonl"
        metrics_mapping = ExternalMetricsMapping(
            primary_score_key="eval_loss",
            train_loss_key="loss",
            val_loss_key="eval_loss",
            grounding_acc_metric="visual_grounding_acc",
            higher_is_better=False,
        )
        output_parser = ExternalOutputParserSpec(format="jsonl_last", source="file")
    elif "axolotl" in inspection.cli_entry_points or model_family == "axolotl":
        entrypoint = ("axolotl", "train", "{config_path}")
        metrics_output_path = "trainer_log.jsonl"
        metrics_mapping = ExternalMetricsMapping(
            primary_score_key="eval_loss",
            train_loss_key="loss",
            val_loss_key="eval_loss",
            higher_is_better=False,
        )
        output_parser = ExternalOutputParserSpec(format="jsonl_last", source="file")
    elif model_family == "mmdet":
        entrypoint = (
            "python",
            "tools/train.py",
            "{config_path}",
            "--work-dir",
            "{run_dir}",
        )
        metrics_output_path = "**/*.log.json"
        metrics_mapping = ExternalMetricsMapping(
            primary_score_key="bbox_mAP",
            train_loss_key="loss",
            val_loss_key="val_loss",
            map50_key="bbox_mAP_50",
            map50_95_key="bbox_mAP",
            higher_is_better=True,
        )
        output_parser = ExternalOutputParserSpec(format="jsonl_last", source="file")
    elif inspection.training_candidates:
        entrypoint = (
            "python",
            inspection.training_candidates[0],
            "--metrics-out",
            "{metrics_path}",
        )
    else:
        entrypoint = ("python", "train.py", "--metrics-out", "{metrics_path}")

    auto_hints: list[str] = []
    if model_family in _VLM_FAMILIES or model_family == "llamafactory":
        metrics_mapping = metrics_mapping.model_copy(
            update={"grounding_acc_metric": "visual_grounding_acc"}
        )
        auto_hints.append(
            "Track A multimodal VLM/LLM: bound max_image_pixels and dynamic tiling; "
            "use QLoRA/LoRA for >=7B (Full FT ~88GB VRAM -> 0.5B-3B only on single GPU); "
            "zero knowledge distillation."
        )
    elif model_family == "sam3":
        metrics_mapping = metrics_mapping.model_copy(
            update={
                "miou_key": "miou",
                "dice_key": "dice",
                "concept_presence_acc_metric": "concept_presence_acc",
            }
        )
        auto_hints.append(
            "SAM 3 (~848M): freeze shared vision backbone and text encoder on 24-32GB GPU; "
            "normalize short atomic noun phrases strictly inside Layer 1 data engineering "
            "(no prompt/harness layer)."
        )
    elif model_family in {"siglip", "siglip2"}:
        metrics_mapping = metrics_mapping.model_copy(
            update={"retrieval_recall_at_k_metric": "retrieval_recall_at_k"}
        )
        auto_hints.append(
            "SigLIP: prefer pairwise Sigmoid contrastive loss (small-batch friendly) and "
            "normalize short label phrases strictly inside Layer 1 data engineering."
        )
    elif model_family == "mmdet":
        auto_hints.append(
            "MMDetection: render/expand _base_ Python config in smoke dry-run before full "
            "training to catch unpropagated overrides."
        )

    cleaned_prompt = user_prompt.strip()
    combined_hint = "; ".join(part for part in [*auto_hints, cleaned_prompt] if part)[:1000]
    spec = ExternalRepoMountSpec(
        repo_id=inspection.repo_id_hint,
        track_id=track_id,
        display_name=f"{model_family.upper()} ({framework})",
        model_family=model_family,
        github_url=inspection.github_url,
        local_path=inspection.local_path,
        git_ref="main",
        license_spdx=inspection.detected_license,
        train_entrypoint=entrypoint,
        metrics_output_path=metrics_output_path,
        metrics_mapping=metrics_mapping,
        input_contract=input_contract,
        output_parser=output_parser,
        mutable_axes=axes,
        training_modes=training_modes,
        learning_paradigms=("supervised",),
        shared_cache_subdirs=cache_subdirs,
        constraints_hint=combined_hint,
        pipeline_status="analyzed",
        enabled=True,
    )
    checklist = (
        f"Confirm train_entrypoint output matches output_parser.format='{output_parser.format}' "
        f"(source='{output_parser.source}').",
        "Verify EVOLVE-BLOCK markers in each mutable file (or run Codify & Lock to scaffold).",
        "Run 1 baseline + 1 candidate generation, then lock pipeline_status=codified_locked.",
    )
    return ExternalRepoOnboardingPlan(
        recommended_track=track_id,
        model_family=model_family,
        detected_framework=framework,
        license_spdx=inspection.detected_license,
        suggested_spec=spec,
        analysis_rationale=rationale,
        verification_checklist=checklist,
    )


def _build_system_prompt(harness_files: Mapping[str, str]) -> str:
    if not harness_files:
        return (
            "You are the single-axis RSI planner. Output valid JSON matching EvolutionHypothesis."
        )
    parts: list[str] = []
    for path in sorted(harness_files.keys()):
        parts.append(f"### {path}\n{harness_files[path].strip()}")
    return "\n\n".join(parts)


class CloudPlanner:
    """Skill-routed, schema-verified single-file planner with fail-closed privacy gate."""

    def __init__(
        self,
        api_router: ApiRouterProtocol,
        model: str,
        max_output_tokens: int | None = None,
        max_schema_retries: int = 0,
    ) -> None:
        self._api_router = api_router
        self._model = model
        self._max_output_tokens = max_output_tokens
        self._max_schema_retries = max(0, max_schema_retries)

    def _validate_egress_inputs(
        self,
        *,
        benchmark_id: str,
        axis_id: str,
        allowed_files: Sequence[str],
        file_contents: Mapping[str, str],
        slice_summary: FailureSliceSummary,
        retrieved_triplets: Sequence[EvolutionDiffTriplet],
        harness_files: Mapping[str, str],
    ) -> None:
        _assert_safe_egress_text("benchmark_id", benchmark_id)
        _assert_safe_egress_text("axis_id", axis_id)
        for path in allowed_files:
            _assert_safe_egress_text("allowed_files", path)
            if path.startswith("eval_readonly/"):
                raise CloudEgressPrivacyError(
                    f"Blocked eval_readonly path in allowed_files: {path!r}"
                )
        for path, content in file_contents.items():
            _assert_safe_egress_text(f"file_contents[{path!r}].key", path)
            if path.startswith("eval_readonly/"):
                raise CloudEgressPrivacyError(
                    f"Blocked eval_readonly path in file_contents: {path!r}"
                )
            _assert_safe_egress_text(f"file_contents[{path!r}].value", content)

        _assert_safe_egress_value("slice_summary", slice_summary.model_dump(mode="python"))
        summary_json = json.dumps(slice_summary.model_dump(mode="json"), ensure_ascii=False)
        _assert_safe_egress_text("slice_summary", summary_json)

        for idx, triplet in enumerate(retrieved_triplets):
            _assert_safe_egress_value(
                f"retrieved_triplets[{idx}]", triplet.model_dump(mode="python")
            )
            triplet_json = json.dumps(triplet.model_dump(mode="json"), ensure_ascii=False)
            _assert_safe_egress_text(f"retrieved_triplets[{idx}]", triplet_json)

        for path, content in harness_files.items():
            _assert_safe_egress_text(f"harness_files[{path!r}].key", path)
            _assert_safe_egress_text(f"harness_files[{path!r}].value", content)

    def propose_edit(
        self,
        *,
        track_id: TrackId,
        benchmark_id: str,
        axis_id: str,
        parent_commit: str,
        allowed_files: Sequence[str],
        file_contents: Mapping[str, str],
        slice_summary: FailureSliceSummary,
        retrieved_triplets: Sequence[EvolutionDiffTriplet],
        harness_files: Mapping[str, str],
    ) -> EvolutionHypothesis:
        """Route skills, enforce JSON schema, validate AST/contract, and self-repair on error."""
        if not allowed_files:
            raise PatchValidationError("allowed_files must be non-empty")

        self._validate_egress_inputs(
            benchmark_id=benchmark_id,
            axis_id=axis_id,
            allowed_files=allowed_files,
            file_contents=file_contents,
            slice_summary=slice_summary,
            retrieved_triplets=retrieved_triplets,
            harness_files=harness_files,
        )

        selected_harness = select_harness_skills(harness_files, axis_id)
        system_prompt = _build_system_prompt(selected_harness)
        output_schema = EvolutionHypothesis.model_json_schema()

        compacted_files = {
            k: _compact_file_for_prompt(k, file_contents[k])
            for k in sorted(file_contents.keys())
        }
        payload_context: dict[str, object] = {
            "track_id": track_id.value,
            "benchmark_id": benchmark_id,
            "axis_id": axis_id,
            "parent_commit": parent_commit,
            "allowed_files": list(allowed_files),
            "slice_summary": slice_summary.model_dump(mode="json"),
            "retrieved_triplets": [t.model_dump(mode="json") for t in retrieved_triplets],
            "file_contents": compacted_files,
        }
        cleaned_guidance = slice_summary.user_prompt.strip()
        if cleaned_guidance:
            _assert_safe_egress_text("user_guidance", cleaned_guidance)
            payload_context["user_guidance"] = cleaned_guidance

        _assert_safe_egress_text("system_prompt", system_prompt)
        repair_feedback: str | None = None

        for attempt in range(self._max_schema_retries + 1):
            if repair_feedback is not None:
                payload_context["schema_repair_feedback"] = repair_feedback
            user_prompt = json.dumps(payload_context, ensure_ascii=False, sort_keys=True)
            _assert_safe_egress_text("user_prompt", user_prompt)

            raw_response = self._api_router.complete_json(
                model=self._model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                max_output_tokens=self._max_output_tokens,
                call_kind="planner",
                json_schema=output_schema,
            )

            try:
                return _validate_hypothesis_strict(
                    raw_response=raw_response,
                    track_id=track_id,
                    benchmark_id=benchmark_id,
                    axis_id=axis_id,
                    parent_commit=parent_commit,
                    allowed_files=allowed_files,
                    file_contents=file_contents,
                )
            except (ValidationError, PatchValidationError) as exc:
                if attempt >= self._max_schema_retries:
                    raise
                repair_feedback = redact_text(str(exc))[:_MAX_REPAIR_FEEDBACK_CHARS]

        raise PatchValidationError("Exhausted schema verification retries")

    def analyze_external_repo(
        self,
        *,
        inspection: ExternalRepoInspectionSummary,
        harness_files: Mapping[str, str],
        mock: bool = False,
        user_prompt: str = "",
    ) -> ExternalRepoOnboardingPlan:
        """Analyze an external repo once via Part 1 Skill+CLI+Schema to route Track A vs B."""
        _assert_permissive_onboarding_policy(inspection)
        egress_inspection = inspection.model_copy(
            update={"local_path": f"mounted_repo/{inspection.repo_id_hint}"}
        )
        _assert_safe_egress_value("inspection", egress_inspection.model_dump(mode="python"))
        cleaned_guidance = user_prompt.strip()
        if cleaned_guidance:
            _assert_safe_egress_text("user_guidance", cleaned_guidance)
        if mock:
            return build_heuristic_onboarding_plan(inspection, user_prompt=cleaned_guidance)

        core_harness = {
            path: content
            for path, content in sorted(harness_files.items())
            if not _is_skill_path(path)
        }
        system_prompt = (
            f"{_build_system_prompt(core_harness)}\n\n"
            "### Universal Framework Repo Onboarding Task\n"
            "Analyze the inspected repository metadata (top_level_entries, cli_entry_points, "
            "training_candidates, entry_script_excerpts, config_candidates, config_excerpts, "
            "dependency_hints, readme_excerpt) and emit a single JSON object matching "
            "ExternalRepoOnboardingPlan covering all three framework-adaptation pillars:\n"
            "1. Framework Inputs (suggested_spec.input_contract): dataset_dir, config_path, "
            "working_subdir, extra_placeholders, and allowlisted non-secret env_overrides. "
            "Mutable axis files may be .py, .yaml/.yml, .json, or .md.\n"
            "2. Framework CLI (suggested_spec.train_entrypoint, optional smoke_entrypoint & "
            "eval_entrypoint): invoke the repository's native CLI using placeholders "
            "{metrics_path}, {worktree_dir}, {run_dir}, {log_path}, {dataset_dir}, "
            "{config_path}, {seed}, or {extra_placeholders}. Always declare smoke_entrypoint "
            "when a fast dry-run / 10-step preflight exists.\n"
            "3. Framework Outputs (suggested_spec.output_parser + suggested_spec.metrics_mapping): "
            "choose the exact native format ('json', 'jsonl_last', 'csv_last_row', 'yaml', or "
            "'regex_log') and source ('file', 'train_log', 'eval_log', or 'combined_logs'). "
            "When format='regex_log', regex_patterns MUST provide 1-capture-group regexes "
            "including metrics_mapping.primary_score_key.\n"
            "4. Asymmetric Track Routing (ZERO knowledge distillation on both tracks): route "
            "text LLMs AND multimodal VLMs (Qwen-VL, InternVL, LLaVA, LLaMA-Factory, Axolotl) "
            "to track_a (<=3 layers: local_prompt_harness, data_and_training, "
            "model_arch_loss_optim). Route foundation Vision/OCR/Detection/Segmentation repos "
            "(YOLO/YOLOX, DETR, MMDetection, ViT, SigLIP, SAM/SAM 3) to track_b (<=2 layers: "
            "data_and_training, model_arch_loss_optim; NEVER include prompt or harness layers "
            "for track_b—normalize SAM 3 / SigLIP short concept noun phrases strictly inside "
            "data_and_training). Set suggested_spec.pipeline_status to 'analyzed' and preserve "
            "local_path exactly."
        )
        _assert_safe_egress_text("system_prompt", system_prompt)
        onboarding_schema = ExternalRepoOnboardingPlan.model_json_schema()

        payload_context: dict[str, object] = {
            "inspection": egress_inspection.model_dump(mode="json")
        }
        if cleaned_guidance:
            payload_context["user_guidance"] = cleaned_guidance
        repair_feedback: str | None = None
        for attempt in range(self._max_schema_retries + 1):
            if repair_feedback is not None:
                payload_context["schema_repair_feedback"] = repair_feedback
            user_prompt = json.dumps(payload_context, ensure_ascii=False, sort_keys=True)
            _assert_safe_egress_text("user_prompt", user_prompt)

            raw_response = self._api_router.complete_json(
                model=self._model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                max_output_tokens=self._max_output_tokens,
                call_kind="onboarding",
                json_schema=onboarding_schema,
            )
            try:
                plan = ExternalRepoOnboardingPlan.model_validate(raw_response)
                # Always pin local_path and prevent AI self-locking before verified execution.
                pinned_spec = plan.suggested_spec.model_copy(
                    update={
                        "local_path": inspection.local_path,
                        "pipeline_status": "analyzed",
                        "codified_profile_sha256": None,
                    }
                )
                return plan.model_copy(update={"suggested_spec": pinned_spec})
            except (ValidationError, ValueError) as exc:
                if attempt >= self._max_schema_retries:
                    raise
                repair_feedback = redact_text(str(exc))[:_MAX_REPAIR_FEEDBACK_CHARS]

        raise PatchValidationError("Exhausted onboarding schema verification retries")


__all__ = ["CloudPlanner", "build_heuristic_onboarding_plan", "select_harness_skills"]
