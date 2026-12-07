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
    """Build Five-Layer Architecture & M1-M18 overview diagram."""
    spec = DiagramSpec(
        filename="architecture_overview.svg",
        width=1200.0,
        height=790.0,
        title="Dual-Track Asymmetric L4 RSI Five-Layer Architecture",
    )
    spec.labels.extend(
        [
            StandaloneLabel(
                "arch_title",
                600.0,
                34.0,
                "Dual-Track Asymmetric L4 RSI — Five-Layer Architecture (L0-L4 & M1-M18)",
                20.0,
                color="#0f172a",
                bold=True,
            ),
            StandaloneLabel(
                "arch_sub",
                600.0,
                56.0,
                "ADR-001 Pure Python 3.11+ | Dual-Mode Outer Brain (Cloud REST + Local CLI) | "
                "AST Downward Deps (R-AUDIT-6)",
                12.5,
                color="#475569",
            ),
        ]
    )

    spec.zones.extend(
        [
            Zone(
                "z_l4",
                Rect(24.0, 74.0, 1152.0, 122.0),
                "L4  Composition Root, Scripts, Configs, Harnesses & Knowledge",
                "#eff6ff",
                "#93c5fd",
                "#1e40af",
            ),
            Zone(
                "z_l3",
                Rect(24.0, 212.0, 1152.0, 128.0),
                "L3  Dual-Track Asymmetric Execution (Scaffold-Owns-IO)",
                "#f0fdfa",
                "#5eead4",
                "#115e59",
            ),
            Zone(
                "z_l2",
                Rect(24.0, 356.0, 1152.0, 146.0),
                "L2  Four Isolated Core Subsystems [ABS-RO] — Zero Cross-Imports",
                "#fefce8",
                "#fde047",
                "#854d0e",
            ),
            Zone(
                "z_l1",
                Rect(24.0, 518.0, 1152.0, 124.0),
                "L1  Frozen Read-Only Evaluation [ABS-RO] — SHA256 Manifest Anchored",
                "#fef2f2",
                "#fca5a5",
                "#991b1b",
            ),
            Zone(
                "z_l0",
                Rect(24.0, 658.0, 1152.0, 116.0),
                "L0  Pure Contracts & Protocols [ABS-RO] — Stdlib + Pydantic/PyYAML Only",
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
                Rect(44.0, 108.0, 260.0, 76.0),
                "src/cli.py  (rsi)",
                (
                    "verify / ingest / baseline / run / report",
                    "Sole L4 root | .env & --provider/--cli",
                ),
                "#ffffff",
                "#60a5fa",
            ),
            Box(
                "l4_scripts",
                Rect(324.0, 108.0, 270.0, 76.0),
                "scripts/  (L4 CLIs & Auditors)",
                (
                    "verify_readonly_hash / export_pareto",
                    "audit_consistency & audit_privacy (stdlib)",
                ),
                "#ffffff",
                "#60a5fa",
            ),
            Box(
                "l4_configs",
                Rect(614.0, 108.0, 260.0, 76.0),
                "configs/*.yaml  [ABS-RO]",
                (
                    "system, pricing, extrapolation_bench",
                    "schedule_track_{a,b}.yaml",
                ),
                "#ffffff",
                "#60a5fa",
            ),
            Box(
                "l4_harnesses",
                Rect(894.0, 108.0, 262.0, 76.0),
                "harnesses/ [M3-RW] & knowledge/",
                (
                    "shared + track_a/b prompts & skills",
                    "knowledge/seed_lineages/ [OFF-RO]",
                ),
                "#ffffff",
                "#60a5fa",
            ),
            # L3
            Box(
                "l3_track_a",
                Rect(44.0, 246.0, 360.0, 82.0),
                "S4 Track A: tracks/track_a_llm/",
                (
                    "runner.py [ABS-RO] | M11 local_prompt/harness",
                    "M12 data_flywheel, train_lora, proxy_arch",
                    "M13 infra_config (5+1 axis files)",
                ),
                "#ffffff",
                "#2dd4bf",
            ),
            Box(
                "l3_track_b",
                Rect(424.0, 246.0, 360.0, 82.0),
                "S5 Track B: tracks/track_b_vision/",
                (
                    "runner.py [ABS-RO] | M14 data_augment,",
                    "model_blocks, loss_and_optim, train_vision",
                    "M15 export_and_kernel (Zero ultralytics)",
                ),
                "#ffffff",
                "#2dd4bf",
            ),
            Box(
                "l3_baselines",
                Rect(804.0, 246.0, 352.0, 82.0),
                "eval_readonly/baselines/ [ABS-RO]",
                (
                    "base_baseline.py (2-Phase CLI contract)",
                    "llm_baseline_runner.py (Track A ref)",
                    "vision_baseline_runner.py (Track B ref)",
                ),
                "#ffffff",
                "#2dd4bf",
            ),
            # L2
            Box(
                "l2_s1",
                Rect(44.0, 390.0, 266.0, 98.0),
                "S1 Outer  (src/outer/)",
                (
                    "M1 ApiRouter + LocalCliProvider (CLI)",
                    "M2 HarnessRegistry (cand-r<rev_id>)",
                    "M3 MetaEvolver (OLS A/B, 3-step exit)",
                    "M4 CloudPlanner (minimal egress)",
                ),
                "#ffffff",
                "#eab308",
            ),
            Box(
                "l2_s2",
                Rect(330.0, 390.0, 260.0, 98.0),
                "S2 Knowledge (knowledge_engine/)",
                (
                    "M5 GenealogyParser (5D node + triplet)",
                    "M6 DiffSanitizer (cutoff fail-closed)",
                    "M7 KnowledgeRetriever (SQLite FTS5)",
                    "R-M6-TIME & R-M7-FTS enforcement",
                ),
                "#ffffff",
                "#eab308",
            ),
            Box(
                "l2_s3",
                Rect(610.0, 390.0, 266.0, 98.0),
                "S3 Orchestrator (orchestrator/)",
                (
                    "M8 Scheduler (axis freeze & self-heal)",
                    "M9 PatchEngine (0-indent AST guard)",
                    "M10 IslandRatchet (frontier-<bench>)",
                    "R-M8-HEAL, R-M9-AST, R-M10-RATCHET",
                ),
                "#ffffff",
                "#eab308",
            ),
            Box(
                "l2_s6",
                Rect(896.0, 390.0, 260.0, 98.0),
                "S6 Runtime  (src/runtime/)",
                (
                    "M16 HardwareMonitor & SandboxRunner",
                    "M17 JudgeAdapter (Pareto gate)",
                    "M18 SqliteLedger (5-table WAL SSOT)",
                    "Manifest SSOT & repro quadruple",
                ),
                "#ffffff",
                "#eab308",
            ),
            # L1
            Box(
                "l1_judges",
                Rect(44.0, 552.0, 546.0, 76.0),
                "M17  eval_readonly/judges/  (100% Pure Stdlib)",
                (
                    "pareto_scorer.py | track_a_judge.py | track_b_judge.py",
                    "3-obj total order: (primary_score, effective_fps, -peak_vram_mb, -id)",
                ),
                "#ffffff",
                "#f87171",
            ),
            Box(
                "l1_datasets",
                Rect(610.0, 552.0, 546.0, 76.0),
                "eval_readonly/datasets/  &  integrity_manifest.sha256",
                (
                    "ci_mock | Layer A: lineage_bench_{llm,vision} | "
                    "Layer B: ood_bench_{llm,vision}",
                    "LF deterministic SHA256 anchor checked pre-eval (R-M16-CLI)",
                ),
                "#ffffff",
                "#f87171",
            ),
            # L0
            Box(
                "l0_contracts",
                Rect(44.0, 690.0, 1112.0, 72.0),
                "src/contracts/  — Frozen L0 Contracts & Protocol Interfaces",
                (
                    "exceptions.py (11 errors) | redactor.py | process_utils.py | "
                    "schemas/ (EffectiveRunConfig, EvalReport)",
                    "interfaces/s1..s6 (@runtime_checkable Protocols + ProviderProtocol, "
                    "zero L2 cross-imports)",
                ),
                "#ffffff",
                "#64748b",
            ),
        ]
    )

    spec.connectors.extend(
        [
            # L2 -> L0 downward imports routed via x=600 gap between L1 boxes
            Connector(
                ((177.0, 488.0), (177.0, 509.0), (600.0, 509.0), (600.0, 690.0)),
                color="#2563eb",
                stroke_width=1.6,
            ),
            Connector(
                ((460.0, 488.0), (460.0, 509.0), (600.0, 509.0), (600.0, 690.0)),
                color="#2563eb",
                stroke_width=1.6,
            ),
            Connector(
                ((743.0, 488.0), (743.0, 509.0), (600.0, 509.0), (600.0, 690.0)),
                color="#2563eb",
                stroke_width=1.6,
            ),
            Connector(
                ((1026.0, 488.0), (1026.0, 509.0), (600.0, 509.0), (600.0, 690.0)),
                color="#2563eb",
                stroke_width=1.6,
            ),
            # L4 cli -> L2 routed along left margin x=34
            Connector(
                ((44.0, 146.0), (34.0, 146.0), (34.0, 439.0), (44.0, 439.0)),
                color="#475569",
                stroke_width=1.5,
                dashed=True,
            ),
            # L2 M16 -> L3 tracks subprocess invocation
            Connector(
                ((1026.0, 390.0), (1026.0, 348.0), (604.0, 348.0), (604.0, 328.0)),
                color="#0d9488",
                stroke_width=1.6,
                dashed=True,
            ),
            Connector(
                ((1026.0, 390.0), (1026.0, 348.0), (224.0, 348.0), (224.0, 328.0)),
                color="#0d9488",
                stroke_width=1.6,
                dashed=True,
            ),
            # L2 M17 -> L1 judges subprocess invocation
            Connector(
                ((960.0, 488.0), (960.0, 505.0), (540.0, 505.0), (540.0, 552.0)),
                color="#dc2626",
                stroke_width=1.6,
                dashed=True,
            ),
        ]
    )
    return spec


def build_four_loops_workflow() -> DiagramSpec:
    """Build Four Closed Loops (L1-L4) & Dual-Repo Ratchet workflow diagram."""
    spec = DiagramSpec(
        filename="four_loops_workflow.svg",
        width=1200.0,
        height=740.0,
        title="Dual-Track Asymmetric L4 RSI Four Closed Loops Workflow",
    )
    spec.labels.extend(
        [
            StandaloneLabel(
                "fl_title",
                600.0,
                34.0,
                "Four Closed Loops (L1-L4) & Dual-Repo Ratchet Execution Flow",
                20.0,
                color="#0f172a",
                bold=True,
            ),
            StandaloneLabel(
                "fl_sub",
                600.0,
                56.0,
                "M1-M18 End-to-End Cycle: Anchor Calibration -> Axis-Locked Evolution -> "
                "Anti-Leak Knowledge -> Paired A/B OLS",
                12.5,
                color="#475569",
            ),
        ]
    )

    spec.zones.extend(
        [
            Zone(
                "z_loop1",
                Rect(24.0, 74.0, 560.0, 290.0),
                "Loop 1 (L1): Integrity Anchor & Frozen Baseline Calibration",
                "#f0fdfa",
                "#5eead4",
                "#115e59",
            ),
            Zone(
                "z_loop2",
                Rect(616.0, 74.0, 560.0, 356.0),
                "Loop 2 (L2): Axis-Locked Code Evolution & Island Ratchet",
                "#eff6ff",
                "#93c5fd",
                "#1e40af",
            ),
            Zone(
                "z_loop3",
                Rect(24.0, 384.0, 560.0, 332.0),
                "Loop 3 (L3): Anti-Leak Knowledge Ingestion & Slice Retrieval",
                "#fefce8",
                "#fde047",
                "#854d0e",
            ),
            Zone(
                "z_loop4",
                Rect(616.0, 448.0, 560.0, 268.0),
                "Loop 4 (L4): Paired Same-Anchor Equal-Step OLS Meta-Evolution",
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
                Rect(44.0, 114.0, 240.0, 68.0),
                "1. Manifest Anchor (M16)",
                (
                    "verify_eval_manifest (LF SHA256)",
                    "Fail-closed IntegrityViolationError",
                ),
                "#ffffff",
                "#14b8a6",
            ),
            Box(
                "l1_base",
                Rect(324.0, 114.0, 240.0, 68.0),
                "2. Baseline 2-Phase (L1+M16)",
                (
                    "llm/vision_baseline_runner",
                    "--phase train -> artifact -> infer",
                ),
                "#ffffff",
                "#14b8a6",
            ),
            Box(
                "l1_judge",
                Rect(44.0, 226.0, 240.0, 72.0),
                "3. Pure-Stdlib Judge (M17)",
                (
                    "track_{a,b}_judge.py",
                    "Sample alignment + VRAM/FPS veto",
                ),
                "#ffffff",
                "#14b8a6",
            ),
            Box(
                "l1_ledger",
                Rect(324.0, 226.0, 240.0, 72.0),
                "4. Anchor s_0 Recorded (M18)",
                (
                    "SqliteLedger baselines table",
                    "Fallback anchor for M3 OLS",
                ),
                "#ffffff",
                "#14b8a6",
            ),
            # Loop 2
            Box(
                "l2_sched",
                Rect(636.0, 114.0, 244.0, 70.0),
                "1. Axis Freeze & Heal (M8)",
                (
                    "reconcile_on_startup (SSOT M18)",
                    "Unlock 1 axis from schedule YAML",
                ),
                "#ffffff",
                "#3b82f6",
            ),
            Box(
                "l2_plan",
                Rect(912.0, 114.0, 244.0, 70.0),
                "2. Proposal & AST Guard (M4+M9)",
                (
                    "M1/LocalCLI/M4 budget-capped edit",
                    "M9 0-indent + AST whitelist + compile",
                ),
                "#ffffff",
                "#3b82f6",
            ),
            Box(
                "l2_exec",
                Rect(636.0, 224.0, 244.0, 74.0),
                "3. Two-Phase Sandbox (M16)",
                (
                    "Phase 1 ro /workspace -> /outputs",
                    "Phase 2 ro /artifact + single /inputs",
                ),
                "#ffffff",
                "#3b82f6",
            ),
            Box(
                "l2_ratchet",
                Rect(912.0, 224.0, 244.0, 74.0),
                "4. Pareto & Ratchet (M17+M10)",
                (
                    "M17 total order + ReproQuadruple",
                    "M10 frontier-<benchmark_id> advance",
                ),
                "#ffffff",
                "#3b82f6",
            ),
            Box(
                "l2_dual",
                Rect(636.0, 336.0, 520.0, 72.0),
                "Dual Sub-Git Mirrors under workspace/<track_id>/ (R-M2 / R-M10)",
                (
                    "track_repo (bootstrap + frontier-<bench>)",
                    "harness_repo (active + cand-r<rev_id>)",
                ),
                "#dbeafe",
                "#2563eb",
            ),
            # Loop 3
            Box(
                "l3_parse",
                Rect(44.0, 424.0, 240.0, 76.0),
                "1. Genealogy Parse (M5)",
                (
                    "5D PaperGenealogyNode",
                    "EvolutionDiffTriplet extraction",
                ),
                "#ffffff",
                "#eab308",
            ),
            Box(
                "l3_sanitize",
                Rect(324.0, 424.0, 240.0, 76.0),
                "2. Cutoff Sanitize (M6)",
                (
                    "Fail-closed date <= cutoff_date",
                    "--drop-post-cutoff quarantine",
                ),
                "#ffffff",
                "#eab308",
            ),
            Box(
                "l3_fts",
                Rect(44.0, 540.0, 240.0, 76.0),
                "3. FTS5 Slice Query (M7)",
                (
                    "Tokenize -> quoted OR terms",
                    "R-M7-FTS injection-safe SQL",
                ),
                "#ffffff",
                "#eab308",
            ),
            Box(
                "l3_inject",
                Rect(324.0, 540.0, 240.0, 76.0),
                "4. Zero-Leak Feedback",
                (
                    "FailureSliceSummary error buckets",
                    "Feeds M4 Planner & M12/M14 recipes",
                ),
                "#ffffff",
                "#eab308",
            ),
            Box(
                "l3_note",
                Rect(44.0, 642.0, 520.0, 56.0),
                "Zero-Truth Boundary (R-M4-EGRESS & R-M6-TIME)",
                (
                    "Never leaks post-cutoff papers, raw samples, or *_truth.jsonl to planner",
                ),
                "#fef9c3",
                "#ca8a04",
            ),
            # Loop 4
            Box(
                "l4_fsm",
                Rect(636.0, 484.0, 244.0, 82.0),
                "1. Propose & Lock Anchor (M3+M2)",
                (
                    "IDLE -> PENDING_AB_EVAL",
                    "Lock anchor_code_commit & s_0",
                    "M2 commits refs/heads/cand-r<rev>",
                ),
                "#ffffff",
                "#ef4444",
            ),
            Box(
                "l4_ab",
                Rect(912.0, 484.0, 244.0, 82.0),
                "2. Paired Equal-Step A/B (M8)",
                (
                    "ab-base-r<rev> vs ab-cand-r<rev>",
                    "Common prefix n >= min_trials",
                    "Monotonic running frontier s_j",
                ),
                "#ffffff",
                "#ef4444",
            ),
            Box(
                "l4_ols",
                Rect(636.0, 594.0, 520.0, 102.0),
                "3. Zero-Intercept OLS Slope & Crash-Safe 3-Step Exit (R-M3-OLS)",
                (
                    "k = 6 * sum(j * (s_j - s_0)) / (n * (n + 1) * (2n + 1))   |   "
                    "delta_k = k_cand - k_base",
                    "ACCEPT_MERGE (delta_k > eps & r_valid >= floor)  |  REJECT_FLAT  |  "
                    "ROLLBACK -> COOLDOWN",
                    "Exit: (1) M10 advance_frontier -> (2) M18 commit_meta -> (3) M2/M10 cleanup",
                ),
                "#fee2e2",
                "#dc2626",
            ),
        ]
    )

    spec.connectors.extend(
        [
            # Loop 1 internal
            Connector(((284.0, 148.0), (324.0, 148.0)), color="#0d9488"),
            Connector(
                ((444.0, 182.0), (444.0, 204.0), (164.0, 204.0), (164.0, 226.0)),
                color="#0d9488",
            ),
            Connector(((284.0, 262.0), (324.0, 262.0)), color="#0d9488"),
            # Loop 1 -> Loop 2
            Connector(
                ((564.0, 262.0), (600.0, 262.0), (600.0, 149.0), (636.0, 149.0)),
                color="#2563eb",
            ),
            # Loop 2 internal
            Connector(((880.0, 149.0), (912.0, 149.0)), color="#2563eb"),
            Connector(
                ((1034.0, 184.0), (1034.0, 204.0), (758.0, 204.0), (758.0, 224.0)),
                color="#2563eb",
            ),
            Connector(((880.0, 261.0), (912.0, 261.0)), color="#2563eb"),
            # Loop 3 internal
            Connector(((284.0, 462.0), (324.0, 462.0)), color="#d97706"),
            Connector(
                ((444.0, 500.0), (444.0, 520.0), (164.0, 520.0), (164.0, 540.0)),
                color="#d97706",
            ),
            Connector(((284.0, 578.0), (324.0, 578.0)), color="#d97706"),
            # Loop 3 -> Loop 2 Planner (M4)
            Connector(
                (
                    (564.0, 578.0),
                    (600.0, 578.0),
                    (600.0, 316.0),
                    (896.0, 316.0),
                    (896.0, 166.0),
                    (912.0, 166.0),
                ),
                color="#d97706",
                dashed=True,
            ),
            # Loop 4 internal
            Connector(((880.0, 525.0), (912.0, 525.0)), color="#dc2626"),
            Connector(((1034.0, 566.0), (1034.0, 594.0)), color="#dc2626"),
        ]
    )
    return spec


def build_permission_boundaries() -> DiagramSpec:
    """Build Security, Privacy & Isolation Boundaries diagram."""
    spec = DiagramSpec(
        filename="permission_boundaries.svg",
        width=1200.0,
        height=740.0,
        title="Dual-Track Asymmetric L4 RSI Security, Privacy and Isolation Boundaries",
    )
    spec.labels.extend(
        [
            StandaloneLabel(
                "pb_title",
                600.0,
                34.0,
                "Security, Privacy & Isolation Boundaries (R-* & R-PRIV-1..5)",
                20.0,
                color="#0f172a",
                bold=True,
            ),
            StandaloneLabel(
                "pb_sub",
                600.0,
                56.0,
                "Fail-Closed Cloud Egress, Two-Phase Docker/Subprocess Sandbox, "
                "AST Whitelist & Local Repo Hygiene",
                12.5,
                color="#475569",
            ),
        ]
    )

    spec.zones.extend(
        [
            Zone(
                "z_egress",
                Rect(24.0, 74.0, 564.0, 314.0),
                "1. Cloud Egress, Local CLI & Budget Firewall (R-M1-COST, R-M4-EGRESS)",
                "#eff6ff",
                "#93c5fd",
                "#1e40af",
            ),
            Zone(
                "z_sandbox",
                Rect(612.0, 74.0, 564.0, 314.0),
                "2. Two-Phase Sandbox & Eval Isolation (R-M16-SANDBOX, R-M17-PARETO)",
                "#f0fdfa",
                "#5eead4",
                "#115e59",
            ),
            Zone(
                "z_ast",
                Rect(24.0, 408.0, 564.0, 308.0),
                "3. AST Patch Guard & Temporal Cutoff (R-M9-AST, R-M6-TIME, R-M7-FTS)",
                "#fefce8",
                "#fde047",
                "#854d0e",
            ),
            Zone(
                "z_hygiene",
                Rect(612.0, 408.0, 564.0, 308.0),
                "4. Ledger Path Guard & Git Privacy Gates (R-M18-LEDGER, R-PRIV-1..5)",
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
                Rect(44.0, 114.0, 250.0, 116.0),
                "Allowed Outbound (M4)",
                (
                    "Aggregated metrics & scores",
                    "FailureSliceSummary buckets",
                    "Sanitized EvolutionDiffTriplet",
                    "tracks/ unlocked source snippet",
                ),
                "#ffffff",
                "#3b82f6",
            ),
            Box(
                "pb_egress_block",
                Rect(318.0, 114.0, 250.0, 116.0),
                "Blocked -> CloudEgressPrivacyError",
                (
                    "Raw sample text / image binaries",
                    "Validation *_truth.jsonl rows",
                    "Host paths, NUL bytes, PII/secrets",
                    "API keys in URL query / error msgs",
                ),
                "#fee2e2",
                "#ef4444",
            ),
            Box(
                "pb_budget",
                Rect(44.0, 250.0, 524.0, 118.0),
                "Dual-Mode Budget & Local CLI Isolation (M1 + LocalCliProvider + M18)",
                (
                    "HTTP/schema retries pre-flight UTC daily_budget_usd & run_budget_usd",
                    "LocalCliProvider: empty cwd + disable-tools + max_cli_calls_per_run cap",
                    "Every HTTP 200 / CLI attempt logged via BEGIN IMMEDIATE in api_cost_ledger",
                ),
                "#ffffff",
                "#2563eb",
            ),
            # Zone 2
            Box(
                "pb_p1",
                Rect(632.0, 114.0, 252.0, 116.0),
                "Phase 1 (--phase train)",
                (
                    "RO /workspace (island worktree)",
                    "RO /train_data (never eval_readonly/)",
                    "RW /outputs -> artifact directory",
                    "--read-only --network=none (docker)",
                ),
                "#ffffff",
                "#14b8a6",
            ),
            Box(
                "pb_p2",
                Rect(904.0, 114.0, 252.0, 116.0),
                "Phase 2 (--phase infer)",
                (
                    "RO /workspace & RO /artifact",
                    "RO /inputs/<single_inputs_file>",
                    "Sibling *_truth.jsonl NEVER mounted",
                    "RW /outputs/predictions.jsonl <=20MB",
                ),
                "#ffffff",
                "#14b8a6",
            ),
            Box(
                "pb_judge",
                Rect(632.0, 250.0, 524.0, 118.0),
                "Subprocess Strip & Pure-Stdlib Judge Gate (M16 + M17)",
                (
                    "Stripped env + PYTHONUTF8=1 + isolated TMP/HOME + terminate_process_tree",
                    "Never mounts src/, configs/, harnesses/, or eval_readonly/judges/",
                    "Judge enforces 100% sample_id alignment & applied_constraints_sha256",
                ),
                "#ffffff",
                "#0d9488",
            ),
            # Zone 3
            Box(
                "pb_ast_py",
                Rect(44.0, 448.0, 250.0, 118.0),
                "PatchEngine AST Whitelist (M9)",
                (
                    "0-indent EVOLVE-BLOCK boundary",
                    "Exterior bytes strictly unchanged",
                    "Blocks os/sys/io/BANNED_IO_METHODS",
                    "Blocks frames, getattr unpacking",
                ),
                "#ffffff",
                "#eab308",
            ),
            Box(
                "pb_ast_md",
                Rect(318.0, 448.0, 250.0, 118.0),
                "Scaffold-Owns-IO & Prompt Guard",
                (
                    "runner.py [ABS-RO] owns all I/O",
                    "Axis files [EVOLVE] pure compute",
                    "local_prompt.md HTML comment lock",
                    "Rejects secrets, host paths, symlinks",
                ),
                "#ffffff",
                "#eab308",
            ),
            Box(
                "pb_s2_guard",
                Rect(44.0, 586.0, 524.0, 110.0),
                "S2 Temporal & FTS5 Injection Guard (M6 + M7)",
                (
                    "Missing/malformed/post-cutoff date -> fail-closed TemporalLeakageError",
                    "ingest --drop-post-cutoff quarantines post-cutoff nodes before SQLite",
                    "M7 tokenizes queries into quoted alphanumeric/underscore OR clauses",
                ),
                "#ffffff",
                "#ca8a04",
            ),
            # Zone 4
            Box(
                "pb_ledger",
                Rect(632.0, 448.0, 524.0, 114.0),
                "M18 Ledger & Artifact Pruning Path Guard (R-M18-LEDGER)",
                (
                    "5-table SQLite WAL SSOT | Preserves Pareto fronts & active A/B anchors",
                    "prune_non_frontier_artifacts checks is_relative_to(workspace_root)",
                ),
                "#ffffff",
                "#ef4444",
            ),
            Box(
                "pb_priv",
                Rect(632.0, 582.0, 524.0, 114.0),
                "Audit & Privacy Gates (R-AUDIT-1..7 & R-PRIV-1..5)",
                (
                    "Blocks secrets, host paths, RFC1918, proxy URLs, PII, symlinks, >2MB",
                    "Strict email whitelist & MIT/Apache-2.0 only (zero ultralytics)",
                ),
                "#ffffff",
                "#dc2626",
            ),
        ]
    )

    spec.connectors.extend(
        [
            Connector(((294.0, 172.0), (318.0, 172.0)), color="#dc2626", dashed=True),
            Connector(((884.0, 172.0), (904.0, 172.0)), color="#0d9488"),
            Connector(((294.0, 507.0), (318.0, 507.0)), color="#d97706"),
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
