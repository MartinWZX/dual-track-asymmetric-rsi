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
            f'rx="10" fill="{zone.fill}" stroke="{zone.stroke}" stroke-width="1.5"{dash}/>'
        )
        out.append(
            f'  <text x="{zone.rect.x + 14.0:.1f}" y="{zone.rect.y + 21.0:.1f}" '
            f'font-size="13" font-weight="700" fill="{zone.title_color}">'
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
    """Build concise, easy-to-read Five-Layer Architecture & M1-M18 diagram."""
    spec = DiagramSpec(
        filename="architecture_overview.svg",
        width=1040.0,
        height=620.0,
        title="Dual-Track Asymmetric L4 RSI Five-Layer Architecture",
    )
    spec.labels.extend(
        [
            StandaloneLabel(
                "arch_title",
                520.0,
                30.0,
                "Dual-Track Asymmetric L4 RSI — Five-Layer Architecture",
                19.0,
                color="#0f172a",
                bold=True,
            ),
            StandaloneLabel(
                "arch_sub",
                520.0,
                50.0,
                "Pure Python 3.11+ Core (ADR-001) | Zero Heavy Frameworks | "
                "Downward Dependencies Only (R-AUDIT-6)",
                11.5,
                color="#475569",
            ),
        ]
    )

    spec.zones.extend(
        [
            Zone(
                "z_l4",
                Rect(28.0, 68.0, 960.0, 90.0),
                "L4  Entry, Configs & Knowledge",
                "#eff6ff",
                "#93c5fd",
                "#1e40af",
            ),
            Zone(
                "z_l3",
                Rect(28.0, 174.0, 960.0, 96.0),
                "L3  Dual-Track Execution (Scaffold-Owns-IO)",
                "#f0fdfa",
                "#5eead4",
                "#115e59",
            ),
            Zone(
                "z_l2",
                Rect(28.0, 286.0, 960.0, 114.0),
                "L2  Four Isolated Core Engines [ABS-RO] (Zero Cross-Imports)",
                "#fefce8",
                "#fde047",
                "#854d0e",
            ),
            Zone(
                "z_l1",
                Rect(28.0, 416.0, 960.0, 88.0),
                "L1  Frozen Read-Only Eval [ABS-RO] (SHA256 Anchored)",
                "#fef2f2",
                "#fca5a5",
                "#991b1b",
            ),
            Zone(
                "z_l0",
                Rect(28.0, 520.0, 960.0, 82.0),
                "L0  Contracts & Protocols [ABS-RO] (Stdlib + Pydantic / YAML)",
                "#f1f5f9",
                "#94a3b8",
                "#334155",
            ),
        ]
    )

    spec.boxes.extend(
        [
            # L4
            Box(
                "l4_cli",
                Rect(44.0, 98.0, 290.0, 48.0),
                "src/cli.py  (rsi)",
                ("verify / ingest / baseline / run / report",),
                "#ffffff",
                "#60a5fa",
                title_size=12.5,
                body_size=10.5,
            ),
            Box(
                "l4_scripts",
                Rect(354.0, 98.0, 300.0, 48.0),
                "scripts/  (L4 CLIs & Auditors)",
                ("audit_* | verify_readonly_hash | smoke | poc",),
                "#ffffff",
                "#60a5fa",
                title_size=12.5,
                body_size=10.5,
            ),
            Box(
                "l4_cfg",
                Rect(674.0, 98.0, 298.0, 48.0),
                "configs/  harnesses/  knowledge/",
                ("YAML schedules, prompts & seed lineages",),
                "#ffffff",
                "#60a5fa",
                title_size=12.5,
                body_size=10.5,
            ),
            # L3
            Box(
                "l3_track_a",
                Rect(44.0, 204.0, 308.0, 54.0),
                "S4 Track A: LLM (M11-M13)",
                ("runner.py [RO] + 5+1 axis targets",),
                "#ffffff",
                "#2dd4bf",
                title_size=12.5,
                body_size=10.5,
            ),
            Box(
                "l3_track_b",
                Rect(370.0, 204.0, 308.0, 54.0),
                "S5 Track B: Vision (M14-M15)",
                ("runner.py [RO] + 5 axis files (0 ultralytics)",),
                "#ffffff",
                "#2dd4bf",
                title_size=12.5,
                body_size=10.5,
            ),
            Box(
                "l3_baselines",
                Rect(696.0, 204.0, 276.0, 54.0),
                "eval_readonly/baselines/ [RO]",
                ("2-phase LLM & Vision baselines",),
                "#ffffff",
                "#2dd4bf",
                title_size=12.5,
                body_size=10.5,
            ),
            # L2
            Box(
                "l2_s1",
                Rect(44.0, 316.0, 224.0, 72.0),
                "S1 Outer  (src/outer/)",
                (
                    "M1 ApiRouter + LocalCliProvider",
                    "M2 Harness | M3 OLS | M4 Planner",
                ),
                "#ffffff",
                "#eab308",
                title_size=12.5,
                body_size=10.5,
            ),
            Box(
                "l2_s2",
                Rect(284.0, 316.0, 220.0, 72.0),
                "S2 Knowledge",
                (
                    "M5 Parser | M6 Cutoff",
                    "M7 SQLite FTS5 Retriever",
                ),
                "#ffffff",
                "#eab308",
                title_size=12.5,
                body_size=10.5,
            ),
            Box(
                "l2_s3",
                Rect(520.0, 316.0, 224.0, 72.0),
                "S3 Orchestrator",
                (
                    "M8 FSM Scheduler & Self-Heal",
                    "M9 AST Guard | M10 Ratchet",
                ),
                "#ffffff",
                "#eab308",
                title_size=12.5,
                body_size=10.5,
            ),
            Box(
                "l2_s6",
                Rect(760.0, 316.0, 212.0, 72.0),
                "S6 Runtime",
                (
                    "M16 Sandbox & VRAM Monitor",
                    "M17 Judge | M18 SQLite Ledger",
                ),
                "#ffffff",
                "#eab308",
                title_size=12.5,
                body_size=10.5,
            ),
            # L1
            Box(
                "l1_judges",
                Rect(44.0, 446.0, 456.0, 46.0),
                "M17 Judges  (100% Pure Stdlib)",
                ("pareto_scorer | track_a_judge | track_b_judge",),
                "#ffffff",
                "#f87171",
                title_size=12.5,
                body_size=10.5,
            ),
            Box(
                "l1_datasets",
                Rect(516.0, 446.0, 456.0, 46.0),
                "Datasets & SHA256 Manifest",
                ("ci_mock | Layer A Lineage | Layer B OOD",),
                "#ffffff",
                "#f87171",
                title_size=12.5,
                body_size=10.5,
            ),
            # L0
            Box(
                "l0_contracts",
                Rect(44.0, 548.0, 928.0, 44.0),
                "src/contracts/",
                ("11 Exceptions | Redactor | process_utils | Pydantic Schemas | S1-S6 Protocols",),
                "#ffffff",
                "#64748b",
                title_size=12.5,
                body_size=10.5,
            ),
        ]
    )

    spec.connectors.extend(
        [
            # L4 -> L2 wiring along left gutter
            Connector(
                ((44.0, 122.0), (14.0, 122.0), (14.0, 352.0), (44.0, 352.0)),
                color="#475569",
                stroke_width=1.8,
                dashed=True,
            ),
            # L2 -> L0 downward imports along right gutter
            Connector(
                ((972.0, 352.0), (1012.0, 352.0), (1012.0, 570.0), (972.0, 570.0)),
                color="#2563eb",
                stroke_width=1.8,
            ),
            # S6 -> L3 subprocess execution
            Connector(
                ((866.0, 316.0), (866.0, 278.0), (524.0, 278.0), (524.0, 258.0)),
                color="#0d9488",
                stroke_width=1.6,
                dashed=True,
            ),
            Connector(
                ((866.0, 316.0), (866.0, 278.0), (198.0, 278.0), (198.0, 258.0)),
                color="#0d9488",
                stroke_width=1.6,
                dashed=True,
            ),
            # S6 -> L1 judge subprocess
            Connector(
                ((866.0, 388.0), (866.0, 406.0), (272.0, 406.0), (272.0, 446.0)),
                color="#dc2626",
                stroke_width=1.6,
                dashed=True,
            ),
        ]
    )
    return spec


def build_four_loops_workflow() -> DiagramSpec:
    """Build concise Four Closed Loops (L1-L4) workflow diagram."""
    spec = DiagramSpec(
        filename="four_loops_workflow.svg",
        width=1040.0,
        height=560.0,
        title="Dual-Track Asymmetric L4 RSI Four Closed Loops Workflow",
    )
    spec.labels.extend(
        [
            StandaloneLabel(
                "fl_title",
                520.0,
                30.0,
                "Four Closed Loops (L1-L4) & Dual-Repo Ratchet",
                19.0,
                color="#0f172a",
                bold=True,
            ),
            StandaloneLabel(
                "fl_sub",
                520.0,
                50.0,
                "Baseline Calibration -> Axis-Locked Evolution -> "
                "Anti-Leak Knowledge -> Paired A/B OLS",
                11.5,
                color="#475569",
            ),
        ]
    )

    spec.zones.extend(
        [
            Zone(
                "z_loop1",
                Rect(28.0, 68.0, 476.0, 214.0),
                "Loop 1 (L1): Anchor & Baseline Calibration",
                "#f0fdfa",
                "#5eead4",
                "#115e59",
            ),
            Zone(
                "z_loop2",
                Rect(536.0, 68.0, 476.0, 214.0),
                "Loop 2 (L2): Axis-Locked Evolution & Ratchet",
                "#eff6ff",
                "#93c5fd",
                "#1e40af",
            ),
            Zone(
                "z_loop3",
                Rect(28.0, 304.0, 476.0, 232.0),
                "Loop 3 (L3): Anti-Leak Knowledge Feedback",
                "#fefce8",
                "#fde047",
                "#854d0e",
            ),
            Zone(
                "z_loop4",
                Rect(536.0, 304.0, 476.0, 232.0),
                "Loop 4 (L4): Paired Same-Anchor OLS Meta-Evolution",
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
                Rect(44.0, 104.0, 212.0, 62.0),
                "1. Manifest (M16)",
                ("LF SHA256 anchor verify",),
                "#ffffff",
                "#14b8a6",
                title_size=12.0,
                body_size=10.5,
            ),
            Box(
                "l1_base",
                Rect(276.0, 104.0, 212.0, 62.0),
                "2. Baseline 2-Phase",
                ("train -> artifact -> infer",),
                "#ffffff",
                "#14b8a6",
                title_size=12.0,
                body_size=10.5,
            ),
            Box(
                "l1_judge",
                Rect(44.0, 196.0, 212.0, 66.0),
                "3. Stdlib Judge (M17)",
                ("ID match + VRAM/FPS veto",),
                "#ffffff",
                "#14b8a6",
                title_size=12.0,
                body_size=10.5,
            ),
            Box(
                "l1_ledger",
                Rect(276.0, 196.0, 212.0, 66.0),
                "4. Anchor s_0 (M18)",
                ("Saved in SQLite baselines",),
                "#ffffff",
                "#14b8a6",
                title_size=12.0,
                body_size=10.5,
            ),
            # Loop 2
            Box(
                "l2_sched",
                Rect(552.0, 104.0, 212.0, 62.0),
                "1. Heal & Unlock (M8)",
                ("1 axis from schedule YAML",),
                "#ffffff",
                "#3b82f6",
                title_size=12.0,
                body_size=10.5,
            ),
            Box(
                "l2_plan",
                Rect(784.0, 104.0, 212.0, 62.0),
                "2. Edit & AST (M4+M9)",
                ("1-file edit + AST whitelist",),
                "#ffffff",
                "#3b82f6",
                title_size=12.0,
                body_size=10.5,
            ),
            Box(
                "l2_exec",
                Rect(552.0, 196.0, 212.0, 66.0),
                "3. 2-Phase Run (M16)",
                ("Isolated train & infer",),
                "#ffffff",
                "#3b82f6",
                title_size=12.0,
                body_size=10.5,
            ),
            Box(
                "l2_ratchet",
                Rect(784.0, 196.0, 212.0, 66.0),
                "4. Ratchet (M17+M10)",
                ("Advance frontier-<bench>",),
                "#ffffff",
                "#3b82f6",
                title_size=12.0,
                body_size=10.5,
            ),
            # Loop 3
            Box(
                "l3_parse",
                Rect(44.0, 340.0, 212.0, 64.0),
                "1. Parse (M5)",
                ("5D nodes & diff triplets",),
                "#ffffff",
                "#eab308",
                title_size=12.0,
                body_size=10.5,
            ),
            Box(
                "l3_sanitize",
                Rect(276.0, 340.0, 212.0, 64.0),
                "2. Cutoff (M6)",
                ("Fail-closed <= cutoff_date",),
                "#ffffff",
                "#eab308",
                title_size=12.0,
                body_size=10.5,
            ),
            Box(
                "l3_fts",
                Rect(44.0, 434.0, 212.0, 82.0),
                "3. FTS5 Query (M7)",
                ("Quoted OR token retrieval",),
                "#ffffff",
                "#eab308",
                title_size=12.0,
                body_size=10.5,
            ),
            Box(
                "l3_inject",
                Rect(276.0, 434.0, 212.0, 82.0),
                "4. Slice Feedback",
                ("Zero-truth error buckets", "-> M4 Planner & M12/M14"),
                "#ffffff",
                "#eab308",
                title_size=12.0,
                body_size=10.5,
            ),
            # Loop 4
            Box(
                "l4_fsm",
                Rect(552.0, 340.0, 212.0, 68.0),
                "1. Lock Anchor (M3+M2)",
                ("cand-r<rev> + s_0 anchor",),
                "#ffffff",
                "#ef4444",
                title_size=12.0,
                body_size=10.5,
            ),
            Box(
                "l4_ab",
                Rect(784.0, 340.0, 212.0, 68.0),
                "2. Paired A/B (M8)",
                ("Equal-step base vs cand",),
                "#ffffff",
                "#ef4444",
                title_size=12.0,
                body_size=10.5,
            ),
            Box(
                "l4_ols",
                Rect(552.0, 434.0, 444.0, 82.0),
                "3. Zero-Intercept OLS & 3-Step Exit (R-M3-OLS)",
                (
                    "delta_k = k_cand - k_base  (slope through (0, s_0))",
                    "ACCEPT_MERGE  |  REJECT_FLAT  |  ROLLBACK -> COOLDOWN",
                ),
                "#fee2e2",
                "#dc2626",
                title_size=12.0,
                body_size=10.5,
            ),
        ]
    )

    spec.connectors.extend(
        [
            # L1 internal
            Connector(((256.0, 135.0), (276.0, 135.0)), color="#0d9488"),
            Connector(
                ((382.0, 166.0), (382.0, 181.0), (150.0, 181.0), (150.0, 196.0)),
                color="#0d9488",
            ),
            Connector(((256.0, 229.0), (276.0, 229.0)), color="#0d9488"),
            # L1 -> L2
            Connector(
                ((488.0, 229.0), (520.0, 229.0), (520.0, 135.0), (552.0, 135.0)),
                color="#2563eb",
            ),
            # L2 internal
            Connector(((764.0, 135.0), (784.0, 135.0)), color="#2563eb"),
            Connector(
                ((890.0, 166.0), (890.0, 181.0), (658.0, 181.0), (658.0, 196.0)),
                color="#2563eb",
            ),
            Connector(((764.0, 229.0), (784.0, 229.0)), color="#2563eb"),
            # L3 internal
            Connector(((256.0, 372.0), (276.0, 372.0)), color="#d97706"),
            Connector(
                ((382.0, 404.0), (382.0, 419.0), (150.0, 419.0), (150.0, 434.0)),
                color="#d97706",
            ),
            Connector(((256.0, 475.0), (276.0, 475.0)), color="#d97706"),
            # L3 -> L2 Planner (cleanly around right margin without crossing boxes)
            Connector(
                (
                    (488.0, 475.0),
                    (520.0, 475.0),
                    (520.0, 293.0),
                    (1024.0, 293.0),
                    (1024.0, 135.0),
                    (996.0, 135.0),
                ),
                color="#d97706",
                dashed=True,
            ),
            # L4 internal
            Connector(((764.0, 374.0), (784.0, 374.0)), color="#dc2626"),
            Connector(((890.0, 408.0), (890.0, 434.0)), color="#dc2626"),
        ]
    )
    return spec


def build_permission_boundaries() -> DiagramSpec:
    """Build concise Security, Privacy & Isolation Boundaries diagram."""
    spec = DiagramSpec(
        filename="permission_boundaries.svg",
        width=1040.0,
        height=560.0,
        title="Dual-Track Asymmetric L4 RSI Security, Privacy and Isolation Boundaries",
    )
    spec.labels.extend(
        [
            StandaloneLabel(
                "pb_title",
                520.0,
                30.0,
                "Security, Privacy & Isolation Boundaries",
                19.0,
                color="#0f172a",
                bold=True,
            ),
            StandaloneLabel(
                "pb_sub",
                520.0,
                50.0,
                "Egress Firewall, Two-Phase Sandbox, AST Whitelist & Repo Privacy Gates (R-*)",
                11.5,
                color="#475569",
            ),
        ]
    )

    spec.zones.extend(
        [
            Zone(
                "z_egress",
                Rect(28.0, 68.0, 476.0, 220.0),
                "1. Egress & Budget Firewall (R-M1-COST, R-M4-EGRESS)",
                "#eff6ff",
                "#93c5fd",
                "#1e40af",
            ),
            Zone(
                "z_sandbox",
                Rect(536.0, 68.0, 476.0, 220.0),
                "2. Two-Phase Sandbox (R-M16-SANDBOX, R-M17-PARETO)",
                "#f0fdfa",
                "#5eead4",
                "#115e59",
            ),
            Zone(
                "z_ast",
                Rect(28.0, 308.0, 476.0, 228.0),
                "3. AST Patch & Temporal Guard (R-M9-AST, R-M6/M7)",
                "#fefce8",
                "#fde047",
                "#854d0e",
            ),
            Zone(
                "z_hygiene",
                Rect(536.0, 308.0, 476.0, 228.0),
                "4. Ledger & Privacy Hygiene (R-M18-LEDGER, R-PRIV)",
                "#fef2f2",
                "#fca5a5",
                "#991b1b",
            ),
        ]
    )

    spec.boxes.extend(
        [
            # Zone 1
            Box(
                "pb_egress_allow",
                Rect(44.0, 104.0, 212.0, 74.0),
                "Allowed Outbound (M4)",
                ("Metrics, FailureSliceSummary", "tracks/ code & sanitized diffs"),
                "#ffffff",
                "#3b82f6",
                title_size=12.0,
                body_size=10.5,
            ),
            Box(
                "pb_egress_block",
                Rect(276.0, 104.0, 212.0, 74.0),
                "Blocked -> PrivacyError",
                ("Raw samples, *_truth.jsonl", "Host paths, NUL, URL query keys"),
                "#fee2e2",
                "#ef4444",
                title_size=12.0,
                body_size=10.5,
            ),
            Box(
                "pb_budget",
                Rect(44.0, 196.0, 444.0, 76.0),
                "Dual-Mode Budget & Local CLI Isolation (M1 + M18)",
                (
                    "HTTP pre-flights daily/run USD; CLI enforces empty cwd + max_cli_calls",
                    "Every HTTP 200 / CLI attempt logged via BEGIN IMMEDIATE",
                ),
                "#ffffff",
                "#2563eb",
                title_size=12.0,
                body_size=10.5,
            ),
            # Zone 2
            Box(
                "pb_p1",
                Rect(552.0, 104.0, 212.0, 74.0),
                "Phase 1 (--phase train)",
                ("RO /workspace & /train_data", "RW /outputs -> artifact dir"),
                "#ffffff",
                "#14b8a6",
                title_size=12.0,
                body_size=10.5,
            ),
            Box(
                "pb_p2",
                Rect(784.0, 104.0, 212.0, 74.0),
                "Phase 2 (--phase infer)",
                ("RO /artifact + single /inputs", "Never mounts *_truth.jsonl"),
                "#ffffff",
                "#14b8a6",
                title_size=12.0,
                body_size=10.5,
            ),
            Box(
                "pb_judge",
                Rect(552.0, 196.0, 444.0, 76.0),
                "Subprocess Isolation & Pure-Stdlib Judge (M16 + M17)",
                (
                    "Docker --read-only --network=none | Stripped env + process-tree kill",
                    "Judge verifies 100% sample_id alignment & constraints SHA256",
                ),
                "#ffffff",
                "#0d9488",
                title_size=12.0,
                body_size=10.5,
            ),
            # Zone 3
            Box(
                "pb_ast",
                Rect(44.0, 344.0, 444.0, 82.0),
                "M9 AST Whitelist & Scaffold-Owns-IO (R-M9-AST)",
                (
                    "0-indent EVOLVE-BLOCK | Exterior bytes strictly unchanged",
                    "Blocks os/sys/io/BANNED_IO_METHODS, frames, getattr unpacking",
                ),
                "#ffffff",
                "#eab308",
                title_size=12.0,
                body_size=10.5,
            ),
            Box(
                "pb_s2_guard",
                Rect(44.0, 442.0, 444.0, 78.0),
                "M6 Temporal Cutoff & M7 FTS5 Guard (R-M6-TIME, R-M7-FTS)",
                (
                    "Fail-closed date <= cutoff_date (--drop-post-cutoff quarantines)",
                    "Alphanumeric/underscore tokens quoted & joined with OR",
                ),
                "#ffffff",
                "#ca8a04",
                title_size=12.0,
                body_size=10.5,
            ),
            # Zone 4
            Box(
                "pb_ledger",
                Rect(552.0, 344.0, 444.0, 82.0),
                "M18 Ledger & Safe Pruning Guard (R-M18-LEDGER)",
                (
                    "5-table SQLite WAL SSOT preserves Pareto fronts & A/B anchors",
                    "prune_non_frontier_artifacts checks is_relative_to(workspace_root)",
                ),
                "#ffffff",
                "#ef4444",
                title_size=12.0,
                body_size=10.5,
            ),
            Box(
                "pb_priv",
                Rect(552.0, 442.0, 444.0, 78.0),
                "Static Privacy & Consistency Gates (R-PRIV-1..5, R-AUDIT-1..7)",
                (
                    "Blocks secrets, host paths, RFC1918, PII, symlinks & >2MB files",
                    "Strict email whitelist & MIT/Apache-2.0 only (0 ultralytics)",
                ),
                "#ffffff",
                "#dc2626",
                title_size=12.0,
                body_size=10.5,
            ),
        ]
    )

    spec.connectors.extend(
        [
            Connector(((256.0, 141.0), (276.0, 141.0)), color="#dc2626", dashed=True),
            Connector(((764.0, 141.0), (784.0, 141.0)), color="#0d9488"),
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
