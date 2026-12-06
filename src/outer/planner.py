"""M4 minimal cloud-egress single-file planner with fail-closed privacy gate."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence

from src.contracts.exceptions import CloudEgressPrivacyError, PatchValidationError
from src.contracts.interfaces.s1_outer import ApiRouterProtocol
from src.contracts.redactor import contains_sensitive_data
from src.contracts.schemas.common import TrackId
from src.contracts.schemas.evolution_diff import EvolutionDiffTriplet
from src.contracts.schemas.hypothesis import EvolutionHypothesis, FailureSliceSummary

_RAW_TRUTH_OR_SAMPLE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "raw_ground_truth",
        re.compile(r"(?i)\b(?:ground_truth|truth_path|expected_answer|raw_sample|sample_text|sample_id)\b"),
    ),
    ("truth_jsonl", re.compile(r"(?i)_truth\.jsonl")),
    ("readonly_dataset_path", re.compile(r"eval_readonly/datasets/")),
    ("image_binary_uri", re.compile(r"(?i)data:image/[a-z0-9.+-]+;base64,")),
)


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
    """Minimal cloud-egress planner emitting single-file EvolutionHypothesis proposals."""

    def __init__(
        self,
        api_router: ApiRouterProtocol,
        model: str,
        max_output_tokens: int | None = None,
    ) -> None:
        self._api_router = api_router
        self._model = model
        self._max_output_tokens = max_output_tokens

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
        """Validate minimal egress, call api_router, and return validated single-file hypothesis."""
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

        system_prompt = _build_system_prompt(harness_files)
        payload_context = {
            "track_id": track_id.value,
            "benchmark_id": benchmark_id,
            "axis_id": axis_id,
            "parent_commit": parent_commit,
            "allowed_files": list(allowed_files),
            "slice_summary": slice_summary.model_dump(mode="json"),
            "retrieved_triplets": [t.model_dump(mode="json") for t in retrieved_triplets],
            "file_contents": {k: file_contents[k] for k in sorted(file_contents.keys())},
        }
        user_prompt = json.dumps(payload_context, ensure_ascii=False, sort_keys=True)

        _assert_safe_egress_text("system_prompt", system_prompt)
        _assert_safe_egress_text("user_prompt", user_prompt)

        raw_response = self._api_router.complete_json(
            model=self._model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_output_tokens=self._max_output_tokens,
            call_kind="planner",
        )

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
        return hypothesis


__all__ = ["CloudPlanner"]
