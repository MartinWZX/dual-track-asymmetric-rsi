"""Frozen L3 vision baseline runner implementing the BaseBaselineRunner two-phase contract."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

from .base_baseline import BaseBaselineRunner

_BASELINE_LABEL_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("traffic_signal", "signal", "traffic light", "amber", "red light"), "traffic_signal"),
    (("cone", "traffic cone"), "cone"),
    (("bicycle", "bike", "cyclist"), "bicycle"),
    (("person", "pedestrian", "pedestrians", "walker", "crowd"), "person"),
    (("motorcycle", "motorbike", "scooter"), "motorcycle"),
    (("truck", "lorry"), "truck"),
    (("bus", "shuttle"), "bus"),
    (("car", "vehicle", "sedan", "suv", "taxi"), "car"),
    (("circle", "ring", "disc"), "circle"),
    (("square", "rectangle", "box"), "square"),
    (("triangle", "pyramid"), "triangle"),
    (("sign", "stop sign", "crosswalk"), "sign"),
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


def _predict_baseline_label(prompt: str) -> str:
    lowered = prompt.lower()
    for keywords, label in _BASELINE_LABEL_RULES:
        if any(kw in lowered for kw in keywords):
            return label
    return "car"


class VisionBaselineRunner(BaseBaselineRunner):
    """Deterministic frozen single-scale detector baseline for Track B Vision."""

    def train(
        self,
        *,
        artifact_out: Path,
        train_data: Path | None = None,
        slices_path: Path | None = None,
        mock: bool = False,
    ) -> None:
        """Persist frozen baseline configuration and calibration state into artifact_out."""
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
            "baseline_name": "single_scale_vision_baseline",
            "track_id": "track_b",
            "mock": bool(mock),
            "train_samples_seen": train_count,
            "slice_keys": slice_keys,
            "box_ratio": 0.36,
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
        """Run deterministic single-scale baseline inference and write JSONL predictions."""
        manifest_path = artifact_in / "manifest.json"
        if not manifest_path.is_file():
            raise FileNotFoundError(f"Missing baseline artifact manifest: {manifest_path}")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        raw_ratio = manifest.get("box_ratio", 0.36) if isinstance(manifest, Mapping) else 0.36
        box_ratio = float(raw_ratio) if isinstance(raw_ratio, (int, float)) else 0.36
        if not mock:
            box_ratio = min(0.5, box_ratio + 0.02)

        input_rows = _read_jsonl(inputs_path)
        lines: list[str] = []
        for row in input_rows:
            sample_id = str(row["sample_id"])
            raw_payload = row.get("payload")
            payload = raw_payload if isinstance(raw_payload, Mapping) else {}
            prompt = str(payload.get("prompt", ""))
            raw_w = payload.get("width", 64)
            raw_h = payload.get("height", 64)
            width = max(16, raw_w) if isinstance(raw_w, int) and not isinstance(raw_w, bool) else 64
            height = (
                max(16, raw_h) if isinstance(raw_h, int) and not isinstance(raw_h, bool) else 64
            )
            half_w = max(2.0, 0.5 * box_ratio * float(width))
            half_h = max(2.0, 0.5 * box_ratio * float(height))
            cx = 0.45 * float(width)
            cy = 0.48 * float(height)
            box = [
                round(max(0.0, cx - half_w), 3),
                round(max(0.0, cy - half_h), 3),
                round(min(float(width), cx + half_w), 3),
                round(min(float(height), cy + half_h), 3),
            ]
            pred = {
                "sample_id": sample_id,
                "prediction": {
                    "label": _predict_baseline_label(prompt),
                    "boxes": [box],
                },
            }
            lines.append(json.dumps(pred, ensure_ascii=True))

        output_path.parent.mkdir(parents=True, exist_ok=True)
        content = "\n".join(lines) + ("\n" if lines else "")
        output_path.write_text(content, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    raise SystemExit(VisionBaselineRunner().main())
