"""Frozen L3 LLM baseline runner implementing the BaseBaselineRunner two-phase contract."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path

from .base_baseline import BaseBaselineRunner

_BASELINE_ENTITY_PATTERNS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("traffic cone", "cone"), "cone"),
    (("traffic signal", "signal"), "signal"),
    (("pedestrians", "pedestrian"), "pedestrian"),
    (("cyclists", "cyclist"), "cyclist"),
    (("triangles", "triangle"), "triangle"),
    (("circles", "circle"), "circle"),
    (("squares", "square"), "square"),
    (("bicycle",), "bicycle"),
    (("motorcycle",), "motorcycle"),
    (("trucks", "truck"), "truck"),
    (("cars", "car"), "cars"),
    (("bus",), "bus"),
    (("amber",), "amber"),
    (("red",), "red"),
    (("green",), "green"),
    (("kv",), "kv"),
    (("json",), "json"),
    (("parser",), "parser"),
    (("fp16",), "fp16"),
    (("int4",), "int4"),
    (("eviction",), "eviction"),
    (("outlier",), "outlier"),
    (("quantized",), "quantized"),
)


def _read_jsonl(path: Path) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        stripped = raw.strip()
        if not stripped:
            continue
        parsed = json.loads(stripped)
        if isinstance(parsed, dict):
            rows.append({str(k): v for k, v in parsed.items()})
    return rows


def _predict_baseline_answer(prompt: str, max_tokens: int) -> str:
    lowered = re.sub(r"[^\w\s-]", " ", prompt.lower())
    tokens = lowered.split()
    matched: list[str] = []
    for keywords, label in _BASELINE_ENTITY_PATTERNS:
        if any(kw in lowered for kw in keywords):
            matched.append(label)
            if len(matched) >= max_tokens:
                break
    if matched:
        return " ".join(matched)
    if tokens:
        return " ".join(tokens[-max_tokens:])
    return "unknown"


class LlmBaselineRunner(BaseBaselineRunner):
    """Deterministic frozen single-pass keyword baseline for Track A LLM."""

    def train(
        self,
        *,
        artifact_out: Path,
        train_data: Path | None = None,
        slices_path: Path | None = None,
        mock: bool = False,
    ) -> None:
        """Persist frozen baseline configuration and calibration metadata into artifact_out."""
        train_count = len(_read_jsonl(train_data)) if train_data and train_data.is_file() else 0
        slice_keys: list[str] = []
        if slices_path is not None and slices_path.is_file():
            raw_slices = json.loads(slices_path.read_text(encoding="utf-8"))
            if isinstance(raw_slices, Mapping):
                buckets = raw_slices.get("error_buckets", raw_slices)
                if isinstance(buckets, Mapping):
                    slice_keys = sorted(str(k) for k in buckets)

        artifact_out.mkdir(parents=True, exist_ok=True)
        manifest = {
            "baseline_name": "single_pass_llm_baseline",
            "track_id": "track_a",
            "mock": bool(mock),
            "train_samples_seen": train_count,
            "slice_keys": slice_keys,
            "max_answer_tokens": 1,
        }
        (artifact_out / "manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )

    def infer(
        self,
        *,
        artifact_in: Path,
        inputs_path: Path,
        output_path: Path,
        mock: bool = False,
    ) -> None:
        """Run deterministic baseline inference and write Track A JSONL predictions."""
        manifest_path = artifact_in / "manifest.json"
        if not manifest_path.is_file():
            raise FileNotFoundError(f"Missing baseline artifact manifest: {manifest_path}")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        raw_tokens = manifest.get("max_answer_tokens", 1) if isinstance(manifest, Mapping) else 1
        max_tokens = int(raw_tokens) if isinstance(raw_tokens, int) and raw_tokens >= 1 else 1
        if not mock:
            max_tokens = min(2, max_tokens + 1)

        input_rows = _read_jsonl(inputs_path)
        lines: list[str] = []
        for row in input_rows:
            sample_id = str(row["sample_id"])
            raw_payload = row.get("payload")
            payload = raw_payload if isinstance(raw_payload, Mapping) else {}
            prompt = str(payload.get("prompt", payload.get("question", "")))
            pred = {
                "sample_id": sample_id,
                "prediction": {
                    "answer_text": _predict_baseline_answer(prompt, max_tokens),
                },
            }
            lines.append(json.dumps(pred, ensure_ascii=True))

        output_path.parent.mkdir(parents=True, exist_ok=True)
        content = "\n".join(lines) + ("\n" if lines else "")
        output_path.write_text(content, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    raise SystemExit(LlmBaselineRunner().main())
