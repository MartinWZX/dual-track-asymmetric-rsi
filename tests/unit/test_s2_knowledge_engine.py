"""Blind-box unit tests for S2 knowledge engine (M5-M7) and scripts/ingest_lineage.py."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from scripts.ingest_lineage import main as ingest_main
from scripts.ingest_lineage import run_ingest
from src.contracts.exceptions import RsiBaseError, TemporalLeakageError
from src.contracts.interfaces.s2_knowledge import (
    DiffSanitizerProtocol,
    GenealogyParserProtocol,
    KnowledgeRetrieverProtocol,
)
from src.contracts.schemas.common import TrackId
from src.contracts.schemas.evolution_diff import (
    EvolutionDiffTriplet,
    PaperGenealogyNode,
    SanitizedKnowledgeBatch,
)
from src.knowledge_engine.diff_sanitizer import DiffSanitizer
from src.knowledge_engine.genealogy_parser import GenealogyParser
from src.knowledge_engine.retriever import KnowledgeRetriever


def _make_node(
    node_id: str,
    *,
    published_date: str | None = "2025-08-01",
    track_id: TrackId = TrackId.TRACK_A,
    source_concept: str = "grouped_query_attention_kv_quantization",
    failure_modes: tuple[str, ...] = ("json_format_error",),
) -> PaperGenealogyNode:
    return PaperGenealogyNode(
        node_id=node_id,
        title=f"Mechanistic Study {node_id}",
        published_date=published_date,
        track_id=track_id,
        architecture_dim="multi-head latent projection",
        objective_dim="calibrated focal cross-entropy",
        data_dim="balanced hard-slice replay",
        training_dim="cosine warmup with gradient clipping",
        inference_dim="int8 kv cache paging",
        failure_modes_addressed=failure_modes,
        source_concept=source_concept,
    )


def _make_triplet(
    triplet_id: str,
    *,
    parent_node_id: str = "node_parent",
    child_node_id: str = "node_child",
    track_id: TrackId = TrackId.TRACK_A,
    axis_hint: str = "infra",
    problem_slice: str = "small_object iou drop under occlusion",
    mechanism_delta: str = "replace strided stem with multi_scale depthwise conv",
    expected_tradeoff: str = "+accuracy on dense scenes, slight latency cost",
    published_date: str = "2025-09-15",
) -> EvolutionDiffTriplet:
    return EvolutionDiffTriplet(
        triplet_id=triplet_id,
        parent_node_id=parent_node_id,
        child_node_id=child_node_id,
        track_id=track_id,
        axis_hint=axis_hint,
        problem_slice=problem_slice,
        mechanism_delta=mechanism_delta,
        expected_tradeoff=expected_tradeoff,
        published_date=published_date,
    )


def _node_to_dict(node: PaperGenealogyNode) -> dict[str, Any]:
    return node.model_dump(mode="json")


def _triplet_to_dict(triplet: EvolutionDiffTriplet) -> dict[str, Any]:
    return triplet.model_dump(mode="json")


def test_s2_protocols_conformance(tmp_path: Path) -> None:
    parser = GenealogyParser()
    sanitizer = DiffSanitizer()
    retriever = KnowledgeRetriever(tmp_path / "knowledge.sqlite")

    assert isinstance(parser, GenealogyParserProtocol)
    assert isinstance(sanitizer, DiffSanitizerProtocol)
    assert isinstance(retriever, KnowledgeRetrieverProtocol)


def test_genealogy_parser_parses_valid_seed_file(tmp_path: Path) -> None:
    n1 = _make_node("n_a1", track_id=TrackId.TRACK_A, published_date="2025-03-10")
    n2 = _make_node("n_b1", track_id=TrackId.TRACK_B, published_date="2025-05-22")
    t1 = _make_triplet(
        "t_1",
        parent_node_id="n_a1",
        child_node_id="n_b1",
        track_id=TrackId.TRACK_B,
        published_date="2025-06-01",
    )

    seed_path = tmp_path / "seed.json"
    seed_path.write_text(
        json.dumps(
            {
                "nodes": [_node_to_dict(n1), _node_to_dict(n2)],
                "triplets": [_triplet_to_dict(t1)],
            }
        ),
        encoding="utf-8",
    )

    nodes, triplets = GenealogyParser().parse_file(seed_path)
    assert isinstance(nodes, tuple)
    assert isinstance(triplets, tuple)
    assert nodes == (n1, n2)
    assert triplets == (t1,)


@pytest.mark.parametrize(
    "payload_text",
    [
        "{invalid-json",
        "[]",
        json.dumps({"unexpected_key": []}),
        json.dumps({"nodes": "not-a-list", "triplets": []}),
        json.dumps({"nodes": [], "triplets": "not-a-list"}),
        json.dumps(
            {
                "nodes": [{"node_id": "n1", "track_id": "track_a"}],
                "triplets": [],
            }
        ),
        json.dumps(
            {
                "nodes": [
                    {
                        **_node_to_dict(_make_node("n1")),
                        "extra_forbidden_field": "boom",
                    }
                ],
                "triplets": [],
            }
        ),
    ],
)
def test_genealogy_parser_rejects_malformed_inputs(
    tmp_path: Path, payload_text: str
) -> None:
    seed_path = tmp_path / "bad_seed.json"
    seed_path.write_text(payload_text, encoding="utf-8")

    with pytest.raises((ValueError, RsiBaseError)):
        GenealogyParser().parse_file(seed_path)


def test_genealogy_parser_missing_file_raises(tmp_path: Path) -> None:
    missing = tmp_path / "does_not_exist.json"
    with pytest.raises((FileNotFoundError, OSError, ValueError, RsiBaseError)):
        GenealogyParser().parse_file(missing)


def test_sanitize_node_accepts_pre_cutoff_and_exact_boundary() -> None:
    sanitizer = DiffSanitizer()
    pre_node = _make_node("n_pre", published_date="2025-12-31")
    boundary_node = _make_node("n_eq", published_date="2026-01-01")

    sanitized_pre = sanitizer.sanitize_node(pre_node, "2026-01-01")
    sanitized_eq = sanitizer.sanitize_node(boundary_node, "2026-01-01")

    assert sanitized_pre.node_id == "n_pre"
    assert sanitized_pre.published_date == "2025-12-31"
    assert sanitized_eq.node_id == "n_eq"
    assert sanitized_eq.published_date == "2026-01-01"


@pytest.mark.parametrize(
    "bad_date",
    [
        None,
        "",
        "   ",
        "not-a-date",
        "2025/01/01",
        "2025-1-1",
        "2025-13-40",
        "2025-02-30",
        "2026-01-02",
        "2027-07-15",
    ],
)
def test_sanitize_node_rejects_missing_malformed_and_post_cutoff_dates(
    bad_date: str | None,
) -> None:
    sanitizer = DiffSanitizer()
    node = _make_node("n_bad", published_date=bad_date)

    with pytest.raises(TemporalLeakageError):
        sanitizer.sanitize_node(node, "2026-01-01")


def test_sanitize_node_rejects_malformed_cutoff_date() -> None:
    sanitizer = DiffSanitizer()
    node = _make_node("n_ok", published_date="2025-05-01")

    with pytest.raises((TemporalLeakageError, ValueError)):
        sanitizer.sanitize_node(node, "2026/01/01")


@pytest.mark.parametrize(
    ("raw_concept", "forbidden_tokens"),
    [
        ("GPT-4o speculative decoding", ("gpt", "4o")),
        ("Claude-3.5 structured output verifier", ("claude",)),
        ("Qwen2.5-VL visual token pruning", ("qwen",)),
        ("Llama-3 grouped-query kv paging", ("llama",)),
        (
            "YOLOv8 decoupled head trained on COCO-2017 (arXiv:2401.12345)",
            ("yolo", "coco", "arxiv"),
        ),
        ("DeepSeek-R1 reinforcement reasoning on ImageNet-1K", ("deepseek", "imagenet")),
    ],
)
def test_sanitize_node_anonymizes_proprietary_concepts(
    raw_concept: str, forbidden_tokens: tuple[str, ...]
) -> None:
    sanitizer = DiffSanitizer()
    node = _make_node("n_brand", published_date="2025-04-01", source_concept=raw_concept)

    sanitized = sanitizer.sanitize_node(node, "2026-01-01")
    lowered = sanitized.source_concept.lower()

    for token in forbidden_tokens:
        assert token not in lowered
    assert sanitized.node_id == node.node_id
    assert sanitized.architecture_dim == node.architecture_dim
    assert sanitized.inference_dim == node.inference_dim


def test_ingest_batch_default_aborts_on_post_cutoff_node_or_triplet() -> None:
    sanitizer = DiffSanitizer()
    pre_node = _make_node("n_pre", published_date="2025-05-01")
    post_node = _make_node("n_post", published_date="2026-01-02")
    pre_triplet = _make_triplet(
        "t_pre",
        parent_node_id="n_pre",
        child_node_id="n_pre",
        published_date="2025-06-01",
    )
    post_triplet = _make_triplet(
        "t_post",
        parent_node_id="n_pre",
        child_node_id="n_pre",
        published_date="2026-02-01",
    )

    with pytest.raises(TemporalLeakageError):
        sanitizer.ingest_batch([pre_node, post_node], [pre_triplet], "2026-01-01")

    with pytest.raises(TemporalLeakageError):
        sanitizer.ingest_batch([pre_node], [post_triplet], "2026-01-01")


def test_ingest_batch_drop_post_cutoff_quarantines_post_cutoff_items() -> None:
    sanitizer = DiffSanitizer()
    n_pre_1 = _make_node(
        "n_pre_1",
        published_date="2025-04-01",
        source_concept="GPT-4o latency cache",
    )
    n_pre_2 = _make_node("n_pre_2", published_date="2026-01-01")
    n_post = _make_node("n_post", published_date="2026-01-02")

    t_valid = _make_triplet(
        "t_valid",
        parent_node_id="n_pre_1",
        child_node_id="n_pre_2",
        published_date="2025-11-11",
    )
    t_refs_dropped = _make_triplet(
        "t_refs_dropped",
        parent_node_id="n_pre_1",
        child_node_id="n_post",
        published_date="2025-12-01",
    )
    t_post_dated = _make_triplet(
        "t_post_dated",
        parent_node_id="n_pre_1",
        child_node_id="n_pre_2",
        published_date="2026-03-01",
    )

    # Single unreferenced post-cutoff node -> quarantined_post_cutoff_count == 1
    simple_batch = sanitizer.ingest_batch(
        [n_pre_1, n_post],
        [t_valid],
        "2026-01-01",
        drop_post_cutoff=True,
    )
    assert [n.node_id for n in simple_batch.nodes] == ["n_pre_1"]
    assert [t.triplet_id for t in simple_batch.triplets] == ["t_valid"]
    assert simple_batch.quarantined_post_cutoff_count == 1
    assert "gpt" not in simple_batch.nodes[0].source_concept.lower()

    # Post-cutoff node + referencing triplet + post-cutoff triplet all excluded
    complex_batch = sanitizer.ingest_batch(
        [n_pre_1, n_pre_2, n_post],
        [t_valid, t_refs_dropped, t_post_dated],
        "2026-01-01",
        drop_post_cutoff=True,
    )
    assert [n.node_id for n in complex_batch.nodes] == ["n_pre_1", "n_pre_2"]
    assert [t.triplet_id for t in complex_batch.triplets] == ["t_valid"]
    assert complex_batch.quarantined_post_cutoff_count >= 1
    assert complex_batch.cutoff_date == "2026-01-01"


def test_ingest_batch_drop_post_cutoff_still_fails_on_missing_or_malformed_dates() -> None:
    sanitizer = DiffSanitizer()
    valid_node = _make_node("n_ok", published_date="2025-05-01")
    missing_date_node = _make_node("n_missing", published_date=None)
    malformed_date_node = _make_node("n_malformed", published_date="2025-13-40")
    malformed_triplet = _make_triplet(
        "t_bad_date",
        parent_node_id="n_ok",
        child_node_id="n_ok",
        published_date="2025-13-40",
    )

    with pytest.raises(TemporalLeakageError):
        sanitizer.ingest_batch(
            [valid_node, missing_date_node],
            [],
            "2026-01-01",
            drop_post_cutoff=True,
        )

    with pytest.raises(TemporalLeakageError):
        sanitizer.ingest_batch(
            [valid_node, malformed_date_node],
            [],
            "2026-01-01",
            drop_post_cutoff=True,
        )

    with pytest.raises(TemporalLeakageError):
        sanitizer.ingest_batch(
            [valid_node],
            [malformed_triplet],
            "2026-01-01",
            drop_post_cutoff=True,
        )


def test_retriever_initializes_wal_fts5_and_indexes_idempotently(tmp_path: Path) -> None:
    db_path = tmp_path / "nested" / "knowledge.sqlite"
    retriever = KnowledgeRetriever(db_path)

    with sqlite3.connect(db_path) as conn:
        mode_row = conn.execute("PRAGMA journal_mode;").fetchone()
        assert mode_row is not None
        assert str(mode_row[0]).lower() == "wal"

        fts_rows = conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' AND sql LIKE '%fts5%';"
        ).fetchall()
        assert len(fts_rows) >= 1

    empty_batch = SanitizedKnowledgeBatch(
        nodes=(),
        triplets=(),
        cutoff_date="2026-01-01",
        quarantined_post_cutoff_count=0,
    )
    assert retriever.index_batch(empty_batch) == 0

    t1 = _make_triplet(
        "t_idemp_1",
        track_id=TrackId.TRACK_A,
        problem_slice="long_context_timeout",
        mechanism_delta="paged kv cache eviction",
    )
    t2 = _make_triplet(
        "t_idemp_2",
        track_id=TrackId.TRACK_B,
        problem_slice="small_object_iou_drop",
        mechanism_delta="high_res feature pyramid fusion",
    )
    batch = SanitizedKnowledgeBatch(
        nodes=(),
        triplets=(t1, t2),
        cutoff_date="2026-01-01",
        quarantined_post_cutoff_count=0,
    )

    first_count = retriever.index_batch(batch)
    second_count = retriever.index_batch(batch)
    assert first_count == 2
    assert second_count == 2

    hits = retriever.retrieve_for_slice("paged kv cache", limit=10)
    assert len(hits) == 1
    assert hits[0] == t1


def test_retriever_safe_fts5_tokenization_and_empty_queries(tmp_path: Path) -> None:
    db_path = tmp_path / "fts.sqlite"
    retriever = KnowledgeRetriever(db_path)

    t_vision = _make_triplet(
        "t_vis_1",
        track_id=TrackId.TRACK_B,
        axis_hint="model_blocks",
        problem_slice="small_object iou drop under dense crowd",
        mechanism_delta="bi-directional spatial attention neck",
    )
    t_llm = _make_triplet(
        "t_llm_1",
        track_id=TrackId.TRACK_A,
        axis_hint="infra_config",
        problem_slice="kv_cache overflow on 8k_prompt",
        mechanism_delta="grouped int8 kv quantization",
    )
    batch = SanitizedKnowledgeBatch(
        nodes=(),
        triplets=(t_vision, t_llm),
        cutoff_date="2026-01-01",
        quarantined_post_cutoff_count=0,
    )
    retriever.index_batch(batch)

    adversarial_hits = retriever.retrieve_for_slice(
        'small-object:iou.drop AND NOT OR* "unclosed', limit=5
    )
    assert len(adversarial_hits) >= 1
    assert any(item.triplet_id == "t_vis_1" for item in adversarial_hits)

    operator_hits = retriever.retrieve_for_slice(
        'kv_cache NEAR(a, b) ^prefix -negated "8k_prompt"', limit=5
    )
    assert len(operator_hits) >= 1
    assert any(item.triplet_id == "t_llm_1" for item in operator_hits)

    for empty_query in ("", "   ", "---:::...***\"\"\"()[]"):
        assert retriever.retrieve_for_slice(empty_query, limit=5) == []


def test_retriever_respects_track_filter_and_limit(tmp_path: Path) -> None:
    db_path = tmp_path / "filter.sqlite"
    retriever = KnowledgeRetriever(db_path)

    triplets = (
        _make_triplet(
            "ta_1",
            track_id=TrackId.TRACK_A,
            problem_slice="latency_budget_overflow batching",
        ),
        _make_triplet(
            "ta_2",
            track_id=TrackId.TRACK_A,
            problem_slice="latency_budget_overflow decoding",
        ),
        _make_triplet(
            "tb_1",
            track_id=TrackId.TRACK_B,
            problem_slice="latency_budget_overflow backbone",
        ),
        _make_triplet(
            "tb_2",
            track_id=TrackId.TRACK_B,
            problem_slice="latency_budget_overflow export",
        ),
        _make_triplet(
            "tb_3",
            track_id=TrackId.TRACK_B,
            problem_slice="latency_budget_overflow nms",
        ),
    )
    batch = SanitizedKnowledgeBatch(
        nodes=(),
        triplets=triplets,
        cutoff_date="2026-01-01",
        quarantined_post_cutoff_count=0,
    )
    retriever.index_batch(batch)

    track_a_hits = retriever.retrieve_for_slice(
        "latency_budget_overflow", track_id=TrackId.TRACK_A, limit=10
    )
    assert {item.triplet_id for item in track_a_hits} == {"ta_1", "ta_2"}
    assert all(item.track_id == TrackId.TRACK_A for item in track_a_hits)

    track_b_limited = retriever.retrieve_for_slice(
        "latency_budget_overflow", track_id=TrackId.TRACK_B, limit=2
    )
    assert len(track_b_limited) == 2
    assert all(item.track_id == TrackId.TRACK_B for item in track_b_limited)

    all_limited = retriever.retrieve_for_slice("latency_budget_overflow", track_id=None, limit=4)
    assert len(all_limited) == 4
    assert retriever.retrieve_for_slice("latency_budget_overflow", limit=0) == []


def test_ingest_lineage_abort_vs_drop_post_cutoff_e2e(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    n_pre = _make_node(
        "n_pre",
        published_date="2025-10-15",
        track_id=TrackId.TRACK_B,
        source_concept="YOLOv8 neck refinement",
    )
    n_boundary = _make_node("n_boundary", published_date="2026-01-01", track_id=TrackId.TRACK_B)
    n_future = _make_node("n_future", published_date="2026-02-15", track_id=TrackId.TRACK_B)

    t_pre = _make_triplet(
        "t_pre",
        parent_node_id="n_pre",
        child_node_id="n_boundary",
        track_id=TrackId.TRACK_B,
        problem_slice="small_object_miss_rate boundary_marker",
        published_date="2025-12-20",
    )
    t_future = _make_triplet(
        "t_future",
        parent_node_id="n_boundary",
        child_node_id="n_future",
        track_id=TrackId.TRACK_B,
        problem_slice="future_leak_marker small_object_miss_rate",
        published_date="2026-02-20",
    )

    seed_path = tmp_path / "mixed_seed.json"
    seed_path.write_text(
        json.dumps(
            {
                "nodes": [
                    _node_to_dict(n_pre),
                    _node_to_dict(n_boundary),
                    _node_to_dict(n_future),
                ],
                "triplets": [_triplet_to_dict(t_pre), _triplet_to_dict(t_future)],
            }
        ),
        encoding="utf-8",
    )

    db_abort = tmp_path / "abort.sqlite"
    abort_rc = ingest_main(
        [
            "--seed-file",
            str(seed_path),
            "--db-path",
            str(db_abort),
            "--cutoff-date",
            "2026-01-01",
        ]
    )
    assert abort_rc != 0
    assert (
        KnowledgeRetriever(db_abort).retrieve_for_slice("small_object_miss_rate", limit=10)
        == []
    )

    with pytest.raises(TemporalLeakageError):
        run_ingest(
            [seed_path],
            tmp_path / "abort_direct.sqlite",
            "2026-01-01",
            drop_post_cutoff=False,
        )

    db_quarantine = tmp_path / "quarantine.sqlite"
    ok_rc = ingest_main(
        [
            "--seed-file",
            str(seed_path),
            "--db-path",
            str(db_quarantine),
            "--cutoff-date",
            "2026-01-01",
            "--drop-post-cutoff",
            "--json",
        ]
    )
    assert ok_rc == 0

    captured = capsys.readouterr()
    summary = json.loads(captured.out)
    assert summary["quarantined_post_cutoff_count"] >= 1

    retriever = KnowledgeRetriever(db_quarantine)
    pre_hits = retriever.retrieve_for_slice(
        "small-object:small_object_miss_rate AND boundary_marker",
        track_id=TrackId.TRACK_B,
        limit=10,
    )
    assert [hit.triplet_id for hit in pre_hits] == ["t_pre"]
    assert retriever.retrieve_for_slice("future_leak_marker", limit=10) == []

    # Verify multi-seed run_ingest combines pre-cutoff batches cleanly
    seed_extra = tmp_path / "extra_seed.json"
    n_extra = _make_node("n_extra", published_date="2025-11-01", track_id=TrackId.TRACK_A)
    t_extra = _make_triplet(
        "t_extra",
        parent_node_id="n_extra",
        child_node_id="n_extra",
        track_id=TrackId.TRACK_A,
        problem_slice="multi_seed_token_probe",
        published_date="2025-11-05",
    )
    seed_extra.write_text(
        json.dumps(
            {
                "nodes": [_node_to_dict(n_extra)],
                "triplets": [_triplet_to_dict(t_extra)],
            }
        ),
        encoding="utf-8",
    )

    db_multi = tmp_path / "multi.sqlite"
    batch = run_ingest(
        [seed_path, seed_extra],
        db_multi,
        "2026-01-01",
        drop_post_cutoff=True,
    )
    assert batch.quarantined_post_cutoff_count >= 1
    assert {t.triplet_id for t in batch.triplets} == {"t_pre", "t_extra"}
    multi_hits = KnowledgeRetriever(db_multi).retrieve_for_slice("multi_seed_token_probe", limit=5)
    assert [hit.triplet_id for hit in multi_hits] == ["t_extra"]


def test_batch4_retriever_unicode_cjk_query_and_diff_sanitizer_html_and_ids(
    tmp_path: Path,
) -> None:
    """DEF-040: FTS5 supports Unicode/CJK queries; DiffSanitizer scrubs arxiv /html/ and IDs."""
    sanitizer = DiffSanitizer()
    node = _make_node(
        "gpt4o_lineage_node",
        published_date="2025-05-01",
        source_concept="See https://arxiv.org/html/2501.12345v1 for details",
    )
    triplet = _make_triplet(
        "claude_triplet_1",
        parent_node_id="gpt4o_lineage_node",
        child_node_id="gpt4o_lineage_node",
        problem_slice="小目标漏检 dense crowd occlusion",
        mechanism_delta="高分辨率多尺度特征融合 pyramid fusion",
        published_date="2025-05-02",
    )
    batch = sanitizer.ingest_batch([node], [triplet], "2026-01-01")
    san_node = batch.nodes[0]
    san_triplet = batch.triplets[0]

    assert "arxiv" not in san_node.source_concept.lower()
    assert "2501.12345" not in san_node.source_concept
    assert "gpt" not in san_node.node_id.lower()
    assert "claude" not in san_triplet.triplet_id.lower()
    assert san_triplet.parent_node_id == san_node.node_id

    db_path = tmp_path / "cjk_fts.sqlite"
    retriever = KnowledgeRetriever(db_path)
    assert retriever.index_batch(batch) == 1
    assert retriever.index_batch(batch) == 1

    cjk_hits, total = retriever.query_for_slice("小目标漏检", limit=5)
    assert total == 1
    assert len(cjk_hits) == 1
    assert cjk_hits[0].triplet_id == san_triplet.triplet_id

    with sqlite3.connect(db_path) as conn:
        uv = conn.execute("PRAGMA user_version;").fetchone()[0]
        fts_count = conn.execute("SELECT COUNT(*) FROM evolution_triplets_fts;").fetchone()[0]
    assert int(uv) == 1
    assert int(fts_count) == 1
