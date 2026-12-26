"""Generate and validate universal English + module-ID SVG diagrams for READMEs."""

from __future__ import annotations

import argparse
import html
import sys
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

_DEFAULT_OUT_DIR = Path("docs/assets")


@dataclass(frozen=True, slots=True)
class Rect:
    """Axis-aligned bounding rectangle in SVG user units."""

    x: float
    y: float
    w: float
    h: float

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    def overlaps(self, other: Rect, margin: float = 0.0) -> bool:
        """Return True if two rectangles overlap within the given safety margin."""
        return not (
            self.right + margin <= other.x
            or other.right + margin <= self.x
            or self.bottom + margin <= other.y
            or other.bottom + margin <= self.y
        )

    def contains(self, other: Rect, padding: float = 0.0) -> bool:
        """Return True if other fits completely inside self with optional padding."""
        return (
            other.x >= self.x + padding
            and other.y >= self.y + padding
            and other.right <= self.right - padding
            and other.bottom <= self.bottom - padding
        )


@dataclass(frozen=True, slots=True)
class Zone:
    """Background container zone grouping related boxes."""

    zone_id: str
    rect: Rect
    title: str
    fill: str
    stroke: str
    title_color: str
    dashed: bool = False


@dataclass(frozen=True, slots=True)
class Box:
    """Foreground node box with centered multi-line text."""

    box_id: str
    rect: Rect
    title: str
    lines: tuple[str, ...]
    fill: str
    stroke: str
    title_color: str = "#0f172a"
    text_color: str = "#334155"
    title_size: float = 13.0
    body_size: float = 11.0


@dataclass(frozen=True, slots=True)
class StandaloneLabel:
    """Standalone label outside boxes (header, subtitle, or corridor annotation)."""

    label_id: str
    x: float
    y: float
    text: str
    font_size: float
    color: str = "#1e293b"
    anchor: str = "middle"
    bold: bool = False
    check_box_overlap: bool = True

    def bounding_rect(self) -> Rect:
        """Estimate conservative bounding box for collision checks."""
        est_w = max(12.0, float(len(self.text)) * self.font_size * 0.54)
        est_h = self.font_size * 1.25
        if self.anchor == "middle":
            left = self.x - est_w / 2.0
        elif self.anchor == "end":
            left = self.x - est_w
        else:
            left = self.x
        top = self.y - self.font_size * 0.95
        return Rect(left, top, est_w, est_h)


@dataclass(frozen=True, slots=True)
class Connector:
    """Straight or orthogonal polyline arrow with optional label in whitespace."""

    points: tuple[tuple[float, float], ...]
    color: str = "#475569"
    stroke_width: float = 2.0
    dashed: bool = False
    arrow_end: bool = True


@dataclass(frozen=True, slots=True)
class DiagramSpec:
    """Complete specification of one vector SVG diagram."""

    filename: str
    width: float
    height: float
    title: str
    zones: list[Zone] = field(default_factory=list)
    boxes: list[Box] = field(default_factory=list)
    labels: list[StandaloneLabel] = field(default_factory=list)
    connectors: list[Connector] = field(default_factory=list)


def _estimate_text_width(text: str, font_size: float) -> float:
    return float(len(text)) * font_size * 0.53


def _box_text_rects(box: Box) -> list[Rect]:
    """Compute conservative bounding rects for all text lines inside a Box."""
    rects: list[Rect] = []
    center_x = box.rect.x + box.rect.w / 2.0
    total_lines = 1 + len(box.lines)
    line_step = max(box.title_size, box.body_size) * 1.35
    block_h = float(total_lines) * line_step
    start_y = box.rect.y + (box.rect.h - block_h) / 2.0 + box.title_size

    title_w = _estimate_text_width(box.title, box.title_size)
    rects.append(
        Rect(
            center_x - title_w / 2.0,
            start_y - box.title_size * 0.95,
            title_w,
            box.title_size * 1.25,
        )
    )
    for idx, line in enumerate(box.lines, start=1):
        y = start_y + float(idx) * line_step
        line_w = _estimate_text_width(line, box.body_size)
        rects.append(
            Rect(
                center_x - line_w / 2.0,
                y - box.body_size * 0.95,
                line_w,
                box.body_size * 1.25,
            )
        )
    return rects


def validate_diagram_geometry(spec: DiagramSpec) -> None:
    """Assert all geometry stays inside canvas and zero text/box collisions occur."""
    canvas = Rect(0.0, 0.0, spec.width, spec.height)
    errors: list[str] = []

    for zone in spec.zones:
        if not canvas.contains(zone.rect, padding=2.0):
            errors.append(f"{spec.filename}: zone `{zone.zone_id}` exceeds canvas bounds")

    for box in spec.boxes:
        if not canvas.contains(box.rect, padding=2.0):
            errors.append(f"{spec.filename}: box `{box.box_id}` exceeds canvas bounds")
        for line_idx, text_rect in enumerate(_box_text_rects(box)):
            if not box.rect.contains(text_rect, padding=3.0):
                errors.append(
                    f"{spec.filename}: text line {line_idx} overflows box `{box.box_id}` "
                    f"(text={text_rect}, box={box.rect})"
                )

    for i, box_a in enumerate(spec.boxes):
        for box_b in spec.boxes[i + 1 :]:
            if box_a.rect.overlaps(box_b.rect, margin=4.0):
                errors.append(
                    f"{spec.filename}: boxes `{box_a.box_id}` and `{box_b.box_id}` overlap"
                )

    label_rects: list[tuple[StandaloneLabel, Rect]] = [
        (lbl, lbl.bounding_rect()) for lbl in spec.labels
    ]
    for lbl, rect in label_rects:
        if not canvas.contains(rect, padding=1.0):
            errors.append(
                f"{spec.filename}: label `{lbl.label_id}` ({lbl.text!r}) exceeds canvas bounds"
            )
        if lbl.check_box_overlap:
            for box in spec.boxes:
                if rect.overlaps(box.rect, margin=2.0):
                    errors.append(
                        f"{spec.filename}: label `{lbl.label_id}` ({lbl.text!r}) "
                        f"overlaps box `{box.box_id}`"
                    )

    for i, (lbl_a, rect_a) in enumerate(label_rects):
        for lbl_b, rect_b in label_rects[i + 1 :]:
            if rect_a.overlaps(rect_b, margin=2.0):
                errors.append(
                    f"{spec.filename}: labels `{lbl_a.label_id}` and `{lbl_b.label_id}` overlap"
                )

    if errors:
        raise ValueError("Geometry validation failed:\n  - " + "\n  - ".join(errors))


def render_svg(spec: DiagramSpec) -> str:
    """Render DiagramSpec into clean deterministic UTF-8 SVG XML."""
    w_int = int(spec.width)
    h_int = int(spec.height)
    out: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w_int} {h_int}" '
        f'width="{w_int}" height="{h_int}" role="img" '
        f'aria-label="{html.escape(spec.title, quote=True)}">',
        "  <defs>",
        '    <marker id="arrow-slate" viewBox="0 0 10 10" refX="9" refY="5" '
        'markerWidth="7" markerHeight="7" orient="auto-start-reverse">',
        '      <path d="M 0 1 L 10 5 L 0 9 z" fill="#475569"/>',
        "    </marker>",
        '    <marker id="arrow-blue" viewBox="0 0 10 10" refX="9" refY="5" '
        'markerWidth="7" markerHeight="7" orient="auto-start-reverse">',
        '      <path d="M 0 1 L 10 5 L 0 9 z" fill="#2563eb"/>',
        "    </marker>",
        '    <marker id="arrow-teal" viewBox="0 0 10 10" refX="9" refY="5" '
        'markerWidth="7" markerHeight="7" orient="auto-start-reverse">',
        '      <path d="M 0 1 L 10 5 L 0 9 z" fill="#0d9488"/>',
        "    </marker>",
        '    <marker id="arrow-amber" viewBox="0 0 10 10" refX="9" refY="5" '
        'markerWidth="7" markerHeight="7" orient="auto-start-reverse">',
        '      <path d="M 0 1 L 10 5 L 0 9 z" fill="#d97706"/>',
        "    </marker>",
        '    <marker id="arrow-red" viewBox="0 0 10 10" refX="9" refY="5" '
        'markerWidth="7" markerHeight="7" orient="auto-start-reverse">',
        '      <path d="M 0 1 L 10 5 L 0 9 z" fill="#dc2626"/>',
        "    </marker>",
        "  </defs>",
        '  <style>',
        '    text { font-family: "DejaVu Sans", "Liberation Sans", Arial, sans-serif; }',
        "  </style>",
        f'  <rect x="0" y="0" width="{w_int}" height="{h_int}" fill="#f8fafc" rx="10"/>',
    ]

    for zone in spec.zones:
        dash = ' stroke-dasharray="6,4"' if zone.dashed else ""
        out.append(
            f'  <rect x="{zone.rect.x:.1f}" y="{zone.rect.y:.1f}" '
            f'width="{zone.rect.w:.1f}" height="{zone.rect.h:.1f}" '
            f'rx="12" fill="{zone.fill}" stroke="{zone.stroke}" stroke-width="1.5"{dash}/>'
        )
        out.append(
            f'  <text x="{zone.rect.x + 16.0:.1f}" y="{zone.rect.y + 24.0:.1f}" '
            f'font-size="14" font-weight="700" fill="{zone.title_color}">'
            f"{html.escape(zone.title)}</text>"
        )

    marker_map = {
        "#475569": "url(#arrow-slate)",
        "#2563eb": "url(#arrow-blue)",
        "#0d9488": "url(#arrow-teal)",
        "#d97706": "url(#arrow-amber)",
        "#dc2626": "url(#arrow-red)",
    }
    for conn in spec.connectors:
        pts_str = " ".join(f"{px:.1f},{py:.1f}" for px, py in conn.points)
        dash = ' stroke-dasharray="5,4"' if conn.dashed else ""
        marker = f' marker-end="{marker_map.get(conn.color, "url(#arrow-slate)")}"' if (
            conn.arrow_end
        ) else ""
        out.append(
            f'  <polyline points="{pts_str}" fill="none" stroke="{conn.color}" '
            f'stroke-width="{conn.stroke_width:.1f}"{dash}{marker}/>'
        )

    for box in spec.boxes:
        out.append(
            f'  <rect x="{box.rect.x:.1f}" y="{box.rect.y:.1f}" '
            f'width="{box.rect.w:.1f}" height="{box.rect.h:.1f}" '
            f'rx="8" fill="{box.fill}" stroke="{box.stroke}" stroke-width="1.5"/>'
        )
        cx = box.rect.x + box.rect.w / 2.0
        total_lines = 1 + len(box.lines)
        line_step = max(box.title_size, box.body_size) * 1.35
        block_h = float(total_lines) * line_step
        start_y = box.rect.y + (box.rect.h - block_h) / 2.0 + box.title_size
        out.append(
            f'  <text x="{cx:.1f}" y="{start_y:.1f}" text-anchor="middle" '
            f'font-size="{box.title_size:.1f}" font-weight="700" fill="{box.title_color}">'
            f"{html.escape(box.title)}</text>"
        )
        for idx, line in enumerate(box.lines, start=1):
            ly = start_y + float(idx) * line_step
            out.append(
                f'  <text x="{cx:.1f}" y="{ly:.1f}" text-anchor="middle" '
                f'font-size="{box.body_size:.1f}" fill="{box.text_color}">'
                f"{html.escape(line)}</text>"
            )

    for lbl in spec.labels:
        weight = ' font-weight="700"' if lbl.bold else ""
        out.append(
            f'  <text x="{lbl.x:.1f}" y="{lbl.y:.1f}" text-anchor="{lbl.anchor}" '
            f'font-size="{lbl.font_size:.1f}"{weight} fill="{lbl.color}">'
            f"{html.escape(lbl.text)}</text>"
        )

    out.append("</svg>")
    return "\n".join(out) + "\n"


def validate_svg_xml(svg_text: str, filename: str) -> None:
    """Validate XML well-formedness and root <svg> element via ElementTree."""
    root = ET.fromstring(svg_text)
    if not root.tag.endswith("svg"):
        raise ValueError(f"{filename}: unexpected root tag {root.tag!r}")
    if "viewBox" not in root.attrib:
        raise ValueError(f"{filename}: missing viewBox attribute")


def build_architecture_overview() -> DiagramSpec:
    """Build clean, at-a-glance Full-Stack & Five-Layer Architecture diagram."""
    spec = DiagramSpec(
        filename="architecture_overview.svg",
        width=960.0,
        height=560.0,
        title="Dual-Track Asymmetric L4 RSI System Architecture",
    )
    spec.labels.extend(
        [
            StandaloneLabel(
                "arch_title",
                480.0,
                34.0,
                "Dual-Track Asymmetric RSI — Outer-Brain Driven Architecture",
                20.0,
                color="#0f172a",
                bold=True,
            ),
            StandaloneLabel(
                "arch_sub",
                480.0,
                56.0,
                (
                    "Part 1 Frozen Outer Coordinator  ->  "
                    "Part 2 Training Tracks & External Repos  ->  Ratchet"
                ),
                12.5,
                color="#475569",
            ),
        ]
    )

    spec.zones.extend(
        [
            Zone(
                "z_entry",
                Rect(28.0, 74.0, 904.0, 106.0),
                "Control Plane & Entry (L4)",
                "#eff6ff",
                "#93c5fd",
                "#1e40af",
            ),
            Zone(
                "z_core",
                Rect(28.0, 198.0, 904.0, 114.0),
                "Core RSI Engine (L2 · Isolated Subsystems)",
                "#fefce8",
                "#fde047",
                "#854d0e",
            ),
            Zone(
                "z_tracks",
                Rect(28.0, 330.0, 904.0, 108.0),
                "Part 2: Asymmetric Pure-Training Tracks & External Repo Adapter (L3)",
                "#f0fdfa",
                "#5eead4",
                "#115e59",
            ),
            Zone(
                "z_eval",
                Rect(28.0, 454.0, 560.0, 86.0),
                "Frozen Read-Only Eval (L1 · SHA256)",
                "#fef2f2",
                "#fca5a5",
                "#991b1b",
            ),
            Zone(
                "z_contracts",
                Rect(604.0, 454.0, 328.0, 86.0),
                "Shared Contracts (L0)",
                "#f1f5f9",
                "#94a3b8",
                "#334155",
            ),
        ]
    )

    spec.boxes.extend(
        [
            # L4 Control Plane & Entry
            Box(
                "l4_web",
                Rect(44.0, 108.0, 276.0, 58.0),
                "React Web Console",
                ("6-Page Observatory + Live SSE",),
                "#ffffff",
                "#3b82f6",
                title_size=14.5,
                body_size=12.5,
            ),
            Box(
                "l4_api",
                Rect(352.0, 108.0, 286.0, 58.0),
                "FastAPI Control Plane",
                ("Auth, Job Queue & OpenAPI",),
                "#ffffff",
                "#3b82f6",
                title_size=14.5,
                body_size=12.5,
            ),
            Box(
                "l4_cli",
                Rect(670.0, 108.0, 246.0, 58.0),
                "CLI & Configs",
                ("rsi CLI, YAML & Harnesses",),
                "#ffffff",
                "#60a5fa",
                title_size=14.5,
                body_size=12.5,
            ),
            # L2 Core RSI Engine
            Box(
                "l2_outer",
                Rect(44.0, 232.0, 206.0, 66.0),
                "Part 1: Outer Brain",
                ("Claude/agy/Codex (Frozen)",),
                "#ffffff",
                "#eab308",
                title_size=14.0,
                body_size=11.5,
            ),
            Box(
                "l2_knowledge",
                Rect(266.0, 232.0, 206.0, 66.0),
                "Knowledge Engine",
                ("Time-Cutoff FTS5",),
                "#ffffff",
                "#eab308",
                title_size=14.5,
                body_size=12.5,
            ),
            Box(
                "l2_orchestrator",
                Rect(488.0, 232.0, 206.0, 66.0),
                "Orchestrator",
                ("Axis Lock & Git Ratchet",),
                "#ffffff",
                "#eab308",
                title_size=14.5,
                body_size=12.5,
            ),
            Box(
                "l2_runtime",
                Rect(710.0, 232.0, 206.0, 66.0),
                "Runtime & Ledger",
                ("Sandbox & SQLite WAL",),
                "#ffffff",
                "#eab308",
                title_size=14.5,
                body_size=12.5,
            ),
            # L3 Dual-Track Targets & External Repo Adapter
            Box(
                "l3_track_a",
                Rect(44.0, 364.0, 276.0, 60.0),
                "Track A: LLM (Qwen)",
                ("3 Layers: Prompt/Data/Arch",),
                "#ffffff",
                "#14b8a6",
                title_size=14.0,
                body_size=11.8,
            ),
            Box(
                "l3_track_b",
                Rect(342.0, 364.0, 276.0, 60.0),
                "Track B: Vision (DETR/SAM)",
                ("2 Layers: Data/Arch (No Prompt)",),
                "#ffffff",
                "#14b8a6",
                title_size=13.5,
                body_size=11.2,
            ),
            Box(
                "l3_baselines",
                Rect(640.0, 364.0, 276.0, 60.0),
                "External GitHub Repos",
                ("Unified Mount & Compare",),
                "#ffffff",
                "#2dd4bf",
                title_size=14.0,
                body_size=11.8,
            ),
            # L1 Frozen Eval & L0 Contracts
            Box(
                "l1_eval",
                Rect(44.0, 486.0, 528.0, 42.0),
                "Pure-Stdlib Judges & Dual-Layer Benchmarks",
                (),
                "#ffffff",
                "#ef4444",
                title_size=13.5,
                body_size=12.0,
            ),
            Box(
                "l0_contracts",
                Rect(620.0, 486.0, 296.0, 42.0),
                "Pydantic Schemas & Protocols",
                (),
                "#ffffff",
                "#64748b",
                title_size=13.5,
                body_size=12.0,
            ),
        ]
    )

    spec.connectors.extend(
        [
            # Web Console -> FastAPI
            Connector(((320.0, 137.0), (352.0, 137.0)), color="#2563eb", stroke_width=2.0),
            # Entry -> Core Engine
            Connector(((495.0, 166.0), (495.0, 198.0)), color="#2563eb", stroke_width=2.0),
            Connector(
                ((793.0, 166.0), (793.0, 198.0)),
                color="#475569",
                stroke_width=2.0,
                dashed=True,
            ),
            # Runtime -> Dual-Track Sandbox
            Connector(((813.0, 298.0), (813.0, 330.0)), color="#0d9488", stroke_width=2.0),
            # Dual-Track -> Frozen Eval
            Connector(((308.0, 424.0), (308.0, 454.0)), color="#dc2626", stroke_width=2.0),
        ]
    )
    return spec


def build_four_loops_workflow() -> DiagramSpec:
    """Build clean, high-readability Four Closed Loops (L1-L4) workflow diagram."""
    spec = DiagramSpec(
        filename="four_loops_workflow.svg",
        width=960.0,
        height=480.0,
        title="Dual-Track Asymmetric L4 RSI Four Closed Loops Workflow",
    )
    spec.labels.extend(
        [
            StandaloneLabel(
                "fl_title",
                480.0,
                34.0,
                "Generational Training Optimization Loop",
                21.0,
                color="#0f172a",
                bold=True,
            ),
            StandaloneLabel(
                "fl_sub",
                480.0,
                56.0,
                (
                    "Part 1 Frozen Diagnosis  ->  Part 2 Single-Layer Train  ->  "
                    "Metrics  ->  Promote or Rollback"
                ),
                12.5,
                color="#475569",
            ),
        ]
    )

    spec.zones.extend(
        [
            Zone(
                "z_loop1",
                Rect(28.0, 76.0, 434.0, 178.0),
                "Loop 1 · Baseline Calibration",
                "#f0fdfa",
                "#5eead4",
                "#115e59",
            ),
            Zone(
                "z_loop2",
                Rect(498.0, 76.0, 434.0, 178.0),
                "Loop 2 · Single-Axis Code Evolution",
                "#eff6ff",
                "#93c5fd",
                "#1e40af",
            ),
            Zone(
                "z_loop3",
                Rect(28.0, 282.0, 434.0, 178.0),
                "Loop 3 · Anti-Leak Knowledge Feedback",
                "#fefce8",
                "#fde047",
                "#854d0e",
            ),
            Zone(
                "z_loop4",
                Rect(498.0, 282.0, 434.0, 178.0),
                "Loop 4 · Frozen Part 1 & External Repos",
                "#fef2f2",
                "#fca5a5",
                "#991b1b",
            ),
        ]
    )

    spec.boxes.extend(
        [
            # Loop 1
            Box(
                "l1_verify",
                Rect(46.0, 118.0, 184.0, 114.0),
                "1. Verify Anchor",
                ("SHA256 Manifest", "Frozen Datasets"),
                "#ffffff",
                "#14b8a6",
                title_size=14.0,
                body_size=12.5,
            ),
            Box(
                "l1_score",
                Rect(260.0, 118.0, 184.0, 114.0),
                "2. Score Baseline",
                ("2-Phase Sandbox", "Record Anchor s0"),
                "#ffffff",
                "#14b8a6",
                title_size=14.0,
                body_size=12.5,
            ),
            # Loop 2
            Box(
                "l2_propose",
                Rect(516.0, 118.0, 184.0, 114.0),
                "1. Propose Edit",
                ("1 Axis / 1 File", "AST Whitelist Check"),
                "#ffffff",
                "#3b82f6",
                title_size=14.0,
                body_size=12.5,
            ),
            Box(
                "l2_ratchet",
                Rect(730.0, 118.0, 184.0, 114.0),
                "2. Judge & Ratchet",
                ("Pareto Frontier", "Advance Git Branch"),
                "#ffffff",
                "#3b82f6",
                title_size=14.0,
                body_size=12.5,
            ),
            # Loop 3
            Box(
                "l3_cutoff",
                Rect(46.0, 324.0, 184.0, 114.0),
                "1. Time Cutoff",
                ("Drop Future Papers", "Anonymize Leaks"),
                "#ffffff",
                "#eab308",
                title_size=14.0,
                body_size=12.5,
            ),
            Box(
                "l3_retrieve",
                Rect(260.0, 324.0, 184.0, 114.0),
                "2. FTS5 Retrieval",
                ("Error-Slice Hints", "Zero Truth Leakage"),
                "#ffffff",
                "#eab308",
                title_size=14.0,
                body_size=12.5,
            ),
            # Loop 4
            Box(
                "l4_ab",
                Rect(516.0, 324.0, 184.0, 114.0),
                "1. Frozen Part 1",
                ("Claude / agy / Codex", "Fixed Track Prompts"),
                "#ffffff",
                "#ef4444",
                title_size=13.5,
                body_size=12.0,
            ),
            Box(
                "l4_ols",
                Rect(730.0, 324.0, 184.0, 114.0),
                "2. Gen Comparison",
                ("Better -> Promote", "Worse -> Rollback"),
                "#fee2e2",
                "#dc2626",
                title_size=13.5,
                body_size=12.0,
            ),
        ]
    )

    spec.connectors.extend(
        [
            # Internal step arrows
            Connector(((230.0, 175.0), (260.0, 175.0)), color="#0d9488", stroke_width=2.0),
            Connector(((700.0, 175.0), (730.0, 175.0)), color="#2563eb", stroke_width=2.0),
            Connector(((230.0, 381.0), (260.0, 381.0)), color="#d97706", stroke_width=2.0),
            Connector(((700.0, 381.0), (730.0, 381.0)), color="#dc2626", stroke_width=2.0),
            # Loop 1 -> Loop 2
            Connector(((462.0, 175.0), (498.0, 175.0)), color="#2563eb", stroke_width=2.2),
            # Loop 3 -> Loop 2 (knowledge feeds proposals)
            Connector(
                ((462.0, 381.0), (480.0, 381.0), (480.0, 210.0), (498.0, 210.0)),
                color="#d97706",
                stroke_width=2.0,
                dashed=True,
            ),
            # Loop 2 -> Loop 4 (trigger meta-evolution)
            Connector(
                ((715.0, 254.0), (715.0, 282.0)),
                color="#dc2626",
                stroke_width=2.0,
                dashed=True,
            ),
        ]
    )
    return spec


def build_permission_boundaries() -> DiagramSpec:
    """Build clean, high-readability Security, Privacy & Layer Boundaries diagram."""
    spec = DiagramSpec(
        filename="permission_boundaries.svg",
        width=960.0,
        height=490.0,
        title="Dual-Track Asymmetric L4 RSI Security, Privacy and Layer Boundaries",
    )
    spec.labels.extend(
        [
            StandaloneLabel(
                "pb_title",
                480.0,
                34.0,
                "Security, Isolation & Dependency Boundaries",
                21.0,
                color="#0f172a",
                bold=True,
            ),
            StandaloneLabel(
                "pb_sub",
                480.0,
                56.0,
                "Zero Data Leakage  ·  Two-Phase Sandbox  ·  AST Guard  ·  Unidirectional Layers",
                13.0,
                color="#475569",
            ),
        ]
    )

    spec.zones.extend(
        [
            Zone(
                "z_egress",
                Rect(28.0, 76.0, 440.0, 134.0),
                "1. Outbound & Budget Firewall",
                "#eff6ff",
                "#93c5fd",
                "#1e40af",
            ),
            Zone(
                "z_sandbox",
                Rect(492.0, 76.0, 440.0, 134.0),
                "2. Two-Phase Isolated Sandbox",
                "#f0fdfa",
                "#5eead4",
                "#115e59",
            ),
            Zone(
                "z_code",
                Rect(28.0, 226.0, 440.0, 134.0),
                "3. Code & Knowledge Guardrails",
                "#fefce8",
                "#fde047",
                "#854d0e",
            ),
            Zone(
                "z_access",
                Rect(492.0, 226.0, 440.0, 134.0),
                "4. Control Plane & Privacy Gates",
                "#fef2f2",
                "#fca5a5",
                "#991b1b",
            ),
            Zone(
                "z_layers",
                Rect(28.0, 378.0, 904.0, 92.0),
                "5. Five-Layer Zero-Cycle Dependency Rule (Downward Imports Only)",
                "#f1f5f9",
                "#94a3b8",
                "#334155",
            ),
        ]
    )

    spec.boxes.extend(
        [
            # 1. Outbound
            Box(
                "pb_allow",
                Rect(44.0, 114.0, 196.0, 80.0),
                "Allowed Outbound",
                ("Metrics & Code Diffs", "Daily/Run Budget Cap"),
                "#ffffff",
                "#3b82f6",
                title_size=13.5,
                body_size=12.0,
            ),
            Box(
                "pb_block",
                Rect(256.0, 114.0, 196.0, 80.0),
                "Blocked Egress",
                ("Raw Data & Truth", "Host Paths & Secrets"),
                "#fee2e2",
                "#ef4444",
                title_size=13.5,
                body_size=12.0,
            ),
            # 2. Sandbox
            Box(
                "pb_train",
                Rect(508.0, 114.0, 194.0, 80.0),
                "Phase 1: Train",
                ("Read-Only Code", "No Eval Inputs"),
                "#ffffff",
                "#14b8a6",
                title_size=13.5,
                body_size=12.0,
            ),
            Box(
                "pb_infer",
                Rect(722.0, 114.0, 194.0, 80.0),
                "Phase 2: Infer",
                ("Network Off", "Never Mounts Truth"),
                "#ffffff",
                "#14b8a6",
                title_size=13.5,
                body_size=12.0,
            ),
            # 3. Code & Knowledge
            Box(
                "pb_ast",
                Rect(44.0, 264.0, 196.0, 80.0),
                "AST Whitelist",
                ("EVOLVE-BLOCK Only", "Blocks IO / OS Calls"),
                "#ffffff",
                "#eab308",
                title_size=13.5,
                body_size=12.0,
            ),
            Box(
                "pb_time",
                Rect(256.0, 264.0, 196.0, 80.0),
                "Temporal Cutoff",
                ("No Future Leakage", "Safe FTS5 Queries"),
                "#ffffff",
                "#ca8a04",
                title_size=13.5,
                body_size=12.0,
            ),
            # 4. Control Plane & Privacy
            Box(
                "pb_api",
                Rect(508.0, 264.0, 194.0, 80.0),
                "API Auth & LIVE Gate",
                ("Bearer Fail-Closed", "Confirm + Budget > 0"),
                "#ffffff",
                "#ef4444",
                title_size=13.5,
                body_size=12.0,
            ),
            Box(
                "pb_ci",
                Rect(722.0, 264.0, 194.0, 80.0),
                "Static Privacy CI",
                ("Zero Secrets / PII", "MIT/Apache Only"),
                "#ffffff",
                "#dc2626",
                title_size=13.5,
                body_size=12.0,
            ),
            # 5. Five-layer unidirectional chain
            Box(
                "pb_l4",
                Rect(44.0, 412.0, 154.0, 44.0),
                "L4  Entry / UI",
                (),
                "#eff6ff",
                "#3b82f6",
                title_size=13.0,
                body_size=11.0,
            ),
            Box(
                "pb_l3",
                Rect(224.0, 412.0, 154.0, 44.0),
                "L3  Dual Tracks",
                (),
                "#f0fdfa",
                "#14b8a6",
                title_size=13.0,
                body_size=11.0,
            ),
            Box(
                "pb_l2",
                Rect(404.0, 412.0, 154.0, 44.0),
                "L2  4 Core Engines",
                (),
                "#fefce8",
                "#eab308",
                title_size=13.0,
                body_size=11.0,
            ),
            Box(
                "pb_l1",
                Rect(584.0, 412.0, 154.0, 44.0),
                "L1  Frozen Eval",
                (),
                "#fef2f2",
                "#ef4444",
                title_size=13.0,
                body_size=11.0,
            ),
            Box(
                "pb_l0",
                Rect(764.0, 412.0, 152.0, 44.0),
                "L0  Contracts",
                (),
                "#ffffff",
                "#64748b",
                title_size=13.0,
                body_size=11.0,
            ),
        ]
    )

    spec.connectors.extend(
        [
            Connector(((702.0, 154.0), (722.0, 154.0)), color="#0d9488", stroke_width=2.0),
            Connector(((198.0, 434.0), (224.0, 434.0)), color="#475569", stroke_width=2.0),
            Connector(((378.0, 434.0), (404.0, 434.0)), color="#475569", stroke_width=2.0),
            Connector(((558.0, 434.0), (584.0, 434.0)), color="#475569", stroke_width=2.0),
            Connector(((738.0, 434.0), (764.0, 434.0)), color="#475569", stroke_width=2.0),
        ]
    )
    return spec


def generate_all_diagrams(out_dir: Path) -> list[Path]:
    """Validate geometry & XML and write all three universal SVG diagrams."""
    out_dir.mkdir(parents=True, exist_ok=True)
    specs = [
        build_architecture_overview(),
        build_four_loops_workflow(),
        build_permission_boundaries(),
    ]
    written: list[Path] = []
    for spec in specs:
        validate_diagram_geometry(spec)
        svg_text = render_svg(spec)
        validate_svg_xml(svg_text, spec.filename)
        target = out_dir / spec.filename
        target.write_text(svg_text, encoding="utf-8", newline="\n")
        written.append(target)
    return written


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for generating and validating README SVG diagrams."""
    parser = argparse.ArgumentParser(
        description="Generate XML- and geometry-validated SVG diagrams for READMEs"
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=_DEFAULT_OUT_DIR,
        help="Output directory for generated SVG files (default: docs/assets)",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        written = generate_all_diagrams(args.out_dir)
    except (OSError, ET.ParseError, ValueError) as exc:
        sys.stderr.write(f"Diagram generation failed: {exc}\n")
        return 1
    for path in written:
        sys.stdout.write(f"Generated and validated {path.as_posix()}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
