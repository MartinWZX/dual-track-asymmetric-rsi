"""M6 fail-closed ISO 8601 temporal cutoff and concept anonymizer (R-M6-TIME)."""

from __future__ import annotations

import datetime
import re
import unicodedata
from collections.abc import Sequence

from src.contracts.exceptions import TemporalLeakageError
from src.contracts.redactor import redact_text
from src.contracts.schemas.evolution_diff import (
    EvolutionDiffTriplet,
    PaperGenealogyNode,
    SanitizedKnowledgeBatch,
)

_STRICT_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_INVISIBLE_CHARS_RE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff\u00ad]")

_VERSION_TAIL = (
    r"(?:[\s._-]*(?:v?\d+(?:\.\d+)*[a-z0-9-]*|r\d+|vl|omni|turbo|mini"
    r"|sonnet|opus|haiku|world|coder|instruct|chat|1k|21k|22k))*"
)

_MODEL_BRAND_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        rf"(?i)(?<![A-Za-z0-9])(?:c[\s._-]*h[\s._-]*[a@4][\s._-]*t[\s._-]*)?"
        rf"g[\s._-]*p[\s._-]*t{_VERSION_TAIL}(?![A-Za-z0-9])"
    ),
    re.compile(r"(?i)(?<![A-Za-z0-9])4o(?:[\s._-]*mini)?(?![A-Za-z0-9])"),
    re.compile(
        rf"(?i)(?<![A-Za-z0-9])c[\s._-]*[l1|][\s._-]*[a@4][\s._-]*u[\s._-]*d[\s._-]*[e3]"
        rf"{_VERSION_TAIL}(?![A-Za-z0-9])"
    ),
    re.compile(
        rf"(?i)(?<![A-Za-z0-9])q[\s._-]*w[\s._-]*[e3][\s._-]*n"
        rf"{_VERSION_TAIL}(?![A-Za-z0-9])"
    ),
    re.compile(
        rf"(?i)(?<![A-Za-z0-9])[l1|]{{1,2}}[\s._-]*[a@4][\s._-]*m[\s._-]*[a@4]"
        rf"{_VERSION_TAIL}(?![A-Za-z0-9])"
    ),
    re.compile(
        rf"(?i)(?<![A-Za-z0-9])y[\s._-]*[o0][\s._-]*[l1|][\s._-]*[o0]"
        rf"{_VERSION_TAIL}(?![A-Za-z0-9])"
    ),
    re.compile(
        rf"(?i)(?<![A-Za-z0-9])d[\s._-]*[e3][\s._-]*[e3][\s._-]*p[\s._-]*"
        rf"[s$5][\s._-]*[e3][\s._-]*[e3][\s._-]*k{_VERSION_TAIL}(?![A-Za-z0-9])"
    ),
    re.compile(
        rf"(?i)(?<![A-Za-z0-9])g[\s._-]*[e3][\s._-]*m[\s._-]*[i1!][\s._-]*n[\s._-]*[i1!]"
        rf"{_VERSION_TAIL}(?![A-Za-z0-9])"
    ),
    re.compile(
        rf"(?i)(?<![A-Za-z0-9])m[\s._-]*[i1!][\s._-]*[sx][\s._-]*t[\s._-]*r[\s._-]*"
        rf"[a@4][\s._-]*[l1|]{_VERSION_TAIL}(?![A-Za-z0-9])"
    ),
    re.compile(
        rf"(?i)(?<![A-Za-z0-9])g[\s._-]*[e3][\s._-]*m[\s._-]*m[\s._-]*[a@4]"
        rf"{_VERSION_TAIL}(?![A-Za-z0-9])"
    ),
    re.compile(
        rf"(?i)(?<![A-Za-z0-9])g[\s._-]*r[\s._-]*[o0][\s._-]*k"
        rf"{_VERSION_TAIL}(?![A-Za-z0-9])"
    ),
)

_BENCHMARK_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?i)(?<![A-Za-z0-9])(?:m[\s._-]*[s$5][\s._-]*)?"
        r"c[\s._-]*[o0][\s._-]*c[\s._-]*[o0](?:[\s._-]*\d{4})?(?![A-Za-z0-9])"
    ),
    re.compile(
        r"(?i)(?<![A-Za-z0-9])[i1!][\s._-]*m[\s._-]*[a@4][\s._-]*g[\s._-]*[e3][\s._-]*"
        r"n[\s._-]*[e3][\s._-]*t(?:[\s._-]*(?:\d+k|2012|1k|21k|22k))?(?![A-Za-z0-9])"
    ),
    re.compile(
        r"(?i)(?<![A-Za-z0-9])(?:"
        r"[o0][\s._-]*b[\s._-]*j[\s._-]*[e3][\s._-]*c[\s._-]*t[\s._-]*[s$5][\s._-]*3[\s._-]*6[\s._-]*5"
        r"|[o0][\s._-]*p[\s._-]*[e3][\s._-]*n[\s._-]*[i1!][\s._-]*m[\s._-]*[a@4][\s._-]*g[\s._-]*[e3][\s._-]*[s$5]"
        r"|c[\s._-]*[i1!][\s._-]*t[\s._-]*y[\s._-]*[s$5][\s._-]*c[\s._-]*[a@4][\s._-]*p[\s._-]*[e3][\s._-]*[s$5]"
        r"|[l1|][\s._-]*v[\s._-]*[i1!][\s._-]*[s$5]"
        r"|p[\s._-]*[a@4][\s._-]*[s$5][\s._-]*c[\s._-]*[a@4][\s._-]*[l1|][\s._-]*v[\s._-]*[o0][\s._-]*c"
        r"|v[\s._-]*[o0][\s._-]*c[\s._-]*2[\s._-]*0[\s._-]*(?:0[\s._-]*7|1[\s._-]*2)"
        r"|m[\s._-]*m[\s._-]*[l1|][\s._-]*u(?:[\s._-]*p[\s._-]*r[\s._-]*[o0])?"
        r"|h[\s._-]*u[\s._-]*m[\s._-]*[a@4][\s._-]*n[\s._-]*[e3][\s._-]*v[\s._-]*[a@4][\s._-]*[l1|]"
        r"|g[\s._-]*[s$5][\s._-]*m[\s._-]*8[\s._-]*k"
        r"|[s$5][\s._-]*w[\s._-]*[e3][\s._-]*b[\s._-]*[e3][\s._-]*n[\s._-]*c[\s._-]*h"
        r"|g[\s._-]*p[\s._-]*q[\s._-]*[a@4]"
        r")(?![A-Za-z0-9])"
    ),
)

_PAPER_REF_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?i)(?:https?://)?[a@4][\s._-]*r[\s._-]*x[\s._-]*[i1!][\s._-]*v"
        r"(?:\.org/(?:abs|pdf|html)/)?(?:[\s:._/-]*\d{4}\.\d{4,5}(?:v\d+)?)?"
    ),
    re.compile(r"(?i)(?<![A-Za-z0-9])(?:biorxiv|medrxiv|openreview)(?![A-Za-z0-9])"),
)

_VENDOR_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?i)(?<![A-Za-z0-9])(?:"
        r"[o0][\s._-]*p[\s._-]*[e3][\s._-]*n[\s._-]*[a@4][\s._-]*[i1!]"
        r"|[a@4][\s._-]*n[\s._-]*t[\s._-]*h[\s._-]*r[\s._-]*[o0][\s._-]*p[\s._-]*[i1!][\s._-]*c"
        r"|d[\s._-]*[e3][\s._-]*[e3][\s._-]*p[\s._-]*m[\s._-]*[i1!][\s._-]*n[\s._-]*d"
        r"|u[\s._-]*[l1|][\s._-]*t[\s._-]*r[\s._-]*[a@4][\s._-]*[l1|][\s._-]*"
        r"y[\s._-]*t[\s._-]*[i1!][\s._-]*c[\s._-]*[s$5])(?![A-Za-z0-9])"
    ),
)

_WHITESPACE_COLLAPSE_RE = re.compile(r"[ \t]{2,}")
_EMPTY_ANONYMIZED_FALLBACK = "[ANONYMIZED]"


def _parse_iso_date(value: str | None, *, label: str) -> datetime.date:
    """Parse a strict YYYY-MM-DD calendar date or fail closed with TemporalLeakageError."""
    if value is None or not _STRICT_ISO_DATE_RE.fullmatch(value):
        raise TemporalLeakageError(f"Missing or malformed {label}: {value!r}")
    try:
        return datetime.date.fromisoformat(value)
    except ValueError as exc:
        raise TemporalLeakageError(f"Invalid calendar date for {label}: {value!r}") from exc


def _anonymize_concepts(text: str) -> str:
    """Replace proprietary model, benchmark, vendor, and paper identifiers."""
    if not text:
        return ""
    cleaned = unicodedata.normalize("NFKC", text)
    cleaned = _INVISIBLE_CHARS_RE.sub("", cleaned)
    cleaned = redact_text(cleaned)
    for pattern in _PAPER_REF_PATTERNS:
        cleaned = pattern.sub("[PAPER_REF]", cleaned)
    for pattern in _MODEL_BRAND_PATTERNS:
        cleaned = pattern.sub("[MODEL_FAMILY]", cleaned)
    for pattern in _BENCHMARK_PATTERNS:
        cleaned = pattern.sub("[BENCHMARK]", cleaned)
    for pattern in _VENDOR_PATTERNS:
        cleaned = pattern.sub("[VENDOR]", cleaned)
    return _WHITESPACE_COLLAPSE_RE.sub(" ", cleaned).strip()


def _anonymize_non_empty(text: str) -> str:
    """Anonymize text while guaranteeing a non-empty safe fallback for min_length=1 fields."""
    return _anonymize_concepts(text) or _EMPTY_ANONYMIZED_FALLBACK


def _anonymize_identifier(identifier: str) -> str:
    """Sanitize proprietary tokens inside node/triplet IDs while keeping clean IDs intact."""
    cleaned = _anonymize_concepts(identifier)
    if cleaned == identifier:
        return identifier
    normalized = re.sub(r"[^A-Za-z0-9_.-]+", "_", cleaned.lower()).strip("_")
    return normalized or "anonymized_id"


class DiffSanitizer:
    """Enforce R-M6-TIME temporal cutoffs and strip proprietary identifiers."""

    def sanitize_node(
        self,
        node: PaperGenealogyNode,
        cutoff_date: str,
    ) -> PaperGenealogyNode:
        """Validate node date <= cutoff_date and anonymize all genealogy text fields."""
        cutoff = _parse_iso_date(cutoff_date, label="cutoff_date")
        node_date = _parse_iso_date(
            node.published_date, label=f"node {node.node_id} published_date"
        )
        if node_date > cutoff:
            raise TemporalLeakageError(
                f"Node {node.node_id} date {node.published_date} exceeds cutoff {cutoff_date}"
            )
        anonymized_failure_modes = tuple(
            _anonymize_non_empty(mode) if mode else ""
            for mode in node.failure_modes_addressed
        )
        return node.model_copy(
            update={
                "node_id": _anonymize_identifier(node.node_id),
                "title": _anonymize_non_empty(node.title),
                "architecture_dim": _anonymize_non_empty(node.architecture_dim),
                "objective_dim": _anonymize_non_empty(node.objective_dim),
                "data_dim": _anonymize_non_empty(node.data_dim),
                "training_dim": _anonymize_non_empty(node.training_dim),
                "inference_dim": _anonymize_non_empty(node.inference_dim),
                "failure_modes_addressed": anonymized_failure_modes,
                "source_concept": _anonymize_concepts(node.source_concept),
            }
        )

    def ingest_batch(
        self,
        nodes: Sequence[PaperGenealogyNode],
        triplets: Sequence[EvolutionDiffTriplet],
        cutoff_date: str,
        *,
        drop_post_cutoff: bool = False,
    ) -> SanitizedKnowledgeBatch:
        """Sanitize a batch of nodes and triplets with optional post-cutoff quarantine."""
        cutoff = _parse_iso_date(cutoff_date, label="cutoff_date")

        sanitized_nodes: list[PaperGenealogyNode] = []
        quarantined_node_ids: set[str] = set()
        quarantined_count = 0

        for node in nodes:
            node_date = _parse_iso_date(
                node.published_date, label=f"node {node.node_id} published_date"
            )
            if node_date > cutoff:
                if not drop_post_cutoff:
                    raise TemporalLeakageError(
                        f"Node {node.node_id} date {node.published_date} "
                        f"exceeds cutoff {cutoff_date}"
                    )
                quarantined_node_ids.add(node.node_id)
                quarantined_count += 1
                continue
            sanitized_nodes.append(self.sanitize_node(node, cutoff_date))

        sanitized_triplets: list[EvolutionDiffTriplet] = []
        for triplet in triplets:
            triplet_date = _parse_iso_date(
                triplet.published_date,
                label=f"triplet {triplet.triplet_id} published_date",
            )
            refs_quarantined_node = (
                triplet.parent_node_id in quarantined_node_ids
                or triplet.child_node_id in quarantined_node_ids
            )
            if triplet_date > cutoff or refs_quarantined_node:
                if not drop_post_cutoff:
                    raise TemporalLeakageError(
                        f"Triplet {triplet.triplet_id} date {triplet.published_date} "
                        f"exceeds cutoff {cutoff_date}"
                    )
                quarantined_count += 1
                continue

            sanitized_triplets.append(
                triplet.model_copy(
                    update={
                        "triplet_id": _anonymize_identifier(triplet.triplet_id),
                        "parent_node_id": _anonymize_identifier(triplet.parent_node_id),
                        "child_node_id": _anonymize_identifier(triplet.child_node_id),
                        "axis_hint": _anonymize_non_empty(triplet.axis_hint),
                        "problem_slice": _anonymize_non_empty(triplet.problem_slice),
                        "mechanism_delta": _anonymize_non_empty(triplet.mechanism_delta),
                        "expected_tradeoff": _anonymize_non_empty(triplet.expected_tradeoff),
                    }
                )
            )

        return SanitizedKnowledgeBatch(
            nodes=tuple(sanitized_nodes),
            triplets=tuple(sanitized_triplets),
            cutoff_date=cutoff_date,
            quarantined_post_cutoff_count=quarantined_count,
        )


__all__ = ["DiffSanitizer"]
