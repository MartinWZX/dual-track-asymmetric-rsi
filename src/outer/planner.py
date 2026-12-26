"""M4 minimal cloud-egress single-file planner with skill routing and strict schema guard."""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Mapping, Sequence

from pydantic import ValidationError

from src.contracts.exceptions import CloudEgressPrivacyError, PatchValidationError
from src.contracts.interfaces.s1_outer import ApiRouterProtocol
from src.contracts.redactor import contains_sensitive_data, redact_text
from src.contracts.schemas.common import TrackId
from src.contracts.schemas.evolution_diff import EvolutionDiffTriplet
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
    start_idx: int | None = None
    end_idx: int | None = None
    for idx, line in enumerate(lines):
        stripped = line.rstrip("\r\n")
        if stripped == start_marker:
            start_idx = idx
        elif stripped == end_marker:
            end_idx = idx
    if start_idx is None or end_idx is None or start_idx >= end_idx:
        return None
    return start_idx, end_idx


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


def _splice_py_evolve_block(original: str, replacement_body: str) -> str:
    lines = original.splitlines(keepends=True)
    span = _find_marker_span(lines, _PY_START_MARKER, _PY_END_MARKER)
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
    if target.endswith(".py") and target in file_contents:
        candidate_src = _splice_py_evolve_block(file_contents[target], body)
        try:
            ast.parse(candidate_src, filename=target)
        except SyntaxError as exc:
            raise PatchValidationError(
                f"Python syntax error in {target} proposal at line {exc.lineno}: {exc.msg}"
            ) from exc

    return hypothesis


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


__all__ = ["CloudPlanner", "select_harness_skills"]
