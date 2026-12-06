"""S2 Knowledge Engine (M5-M7 / R-M6-TIME, R-M7-FTS) adversarial security tests."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from scripts.ingest_lineage import main as ingest_main
from scripts.ingest_lineage import run_ingest
from src.contracts.exceptions import TemporalLeakageError
from src.contracts.schemas.common import TrackId
from src.contracts.schemas.config import load_system_config
from src.contracts.schemas.evolution_diff import (
    EvolutionDiffTriplet,
    PaperGenealogyNode,
    SanitizedKnowledgeBatch,
)
from src.knowledge_engine.diff_sanitizer import DiffSanitizer
from src.knowledge_engine.retriever import KnowledgeRetriever

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CONFIG_PATH = _REPO_ROOT / "configs" / "system.yaml"
_SEED_DIR = _REPO_ROOT / "knowledge" / "seed_lineages"


def _make_node(
    node_id: str,
    *,
    title: str = "Mechanistic Lineage Node",
    published_date: str | None = "2025-06-15",
    track_id: TrackId = TrackId.TRACK_A,
    architecture_dim: str = "grouped-query projection head",
    objective_dim: str = "sequence cross-entropy",
    data_dim: str = "curated synthetic failure traces",
    training_dim: str = "low-rank adapter tuning",
    inference_dim: str = "paged kv block cache",
    failure_modes_addressed: tuple[str, ...] = ("tool_parse_error",),
    source_concept: str = "canonical_baseline_mechanism",
) -> PaperGenealogyNode:
    return PaperGenealogyNode(
        node_id=node_id,
        title=title,
        published_date=published_date,
        track_id=track_id,
        architecture_dim=architecture_dim,
        objective_dim=objective_dim,
        data_dim=data_dim,
        training_dim=training_dim,
        inference_dim=inference_dim,
        failure_modes_addressed=failure_modes_addressed,
        source_concept=source_concept,
    )


def _make_triplet(
    triplet_id: str,
    *,
    parent_node_id: str = "n_parent",
    child_node_id: str = "n_child",
    track_id: TrackId = TrackId.TRACK_A,
    axis_hint: str = "infra",
    problem_slice: str = "long_context_timeout under batched traces",
    mechanism_delta: str = "paged kv block allocation with prefix reuse",
    expected_tradeoff: str = "lower memory pressure with slight prefill overhead",
    published_date: str = "2025-08-10",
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


def _write_seed_json(
    path: Path,
    nodes: list[PaperGenealogyNode],
    triplets: list[dict[str, Any]],
) -> Path:
    payload = {
        "nodes": [node.model_dump(mode="json") for node in nodes],
        "triplets": triplets,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _fetch_all_sqlite_rows(db_path: Path) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    with sqlite3.connect(db_path) as conn:
        main_rows = conn.execute(
            "SELECT triplet_id, parent_node_id, child_node_id, track_id, "
            "axis_hint, problem_slice, mechanism_delta, expected_tradeoff, published_date "
            "FROM evolution_triplets ORDER BY triplet_id;"
        ).fetchall()
        fts_rows = conn.execute(
            "SELECT triplet_id, track_id, axis_hint, problem_slice, "
            "mechanism_delta, expected_tradeoff "
            "FROM evolution_triplets_fts ORDER BY triplet_id;"
        ).fetchall()
    return main_rows, fts_rows


# ---------------------------------------------------------------------------
# 1. Temporal Leakage (R-M6-TIME)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cutoff_date", "bad_date"),
    [
        # Cutoff + 1 day & far future
        ("2026-01-01", "2026-01-02"),
        ("2026-01-01", "2026-12-31"),
        ("2026-01-01", "2099-06-01"),
        ("2026-01-01", "9999-12-31"),
        # Leap-year boundaries & non-leap Feb 29
        ("2024-02-28", "2024-02-29"),
        ("2026-01-01", "2025-02-29"),
        ("2026-01-01", "2026-02-29"),
        ("2026-01-01", "1900-02-29"),
        ("2026-01-01", "2100-02-29"),
        # Timezone / timestamp suffixes
        ("2026-01-01", "2026-01-01T23:59:59Z"),
        ("2026-01-01", "2025-12-31T00:00:00+00:00"),
        ("2026-01-01", "2025-12-31 12:00:00"),
        # Slash / dot / unpadded / reversed / padded whitespace
        ("2026-01-01", "2025/12/31"),
        ("2026-01-01", "2025.12.31"),
        ("2026-01-01", "2025-1-1"),
        ("2026-01-01", "31-12-2025"),
        ("2026-01-01", " 2025-12-31"),
        ("2026-01-01", "2025-12-31 "),
        ("2026-01-01", "2025-12-31\n"),
        # Missing / None / empty
        ("2026-01-01", None),
        ("2026-01-01", ""),
        ("2026-01-01", "   "),
        # Invalid calendar dates & Unicode digits
        ("2026-01-01", "2025-00-15"),
        ("2026-01-01", "2025-13-01"),
        ("2026-01-01", "2025-04-31"),
        ("2026-01-01", "2025-06-31"),
        ("2026-01-01", "2025-01-00"),
        ("2026-01-01", "2025-01-32"),
        ("2026-01-01", "\u0662\u0660\u0662\u0665-\u0660\u0661-\u0660\u0661"),
    ],
)
def test_sanitize_node_and_ingest_batch_fail_closed_on_temporal_vectors(
    cutoff_date: str,
    bad_date: str | None,
) -> None:
    sanitizer = DiffSanitizer()
    bad_node = _make_node("n_adv", published_date=bad_date)
    ok_node = _make_node("n_ok", published_date="2025-05-01")
    ok_triplet = _make_triplet(
        "t_ok",
        parent_node_id="n_ok",
        child_node_id="n_ok",
        published_date="2025-06-01",
    )

    with pytest.raises(TemporalLeakageError):
        sanitizer.sanitize_node(bad_node, cutoff_date)

    with pytest.raises(TemporalLeakageError):
        sanitizer.ingest_batch(
            [ok_node, bad_node],
            [ok_triplet],
            cutoff_date,
            drop_post_cutoff=False,
        )


@pytest.mark.parametrize(
    "bad_cutoff",
    [
        "2026-01-01T00:00:00Z",
        "2026/01/01",
        "2025-02-29",
        "2026-13-01",
        "",
        "   ",
    ],
)
def test_invalid_cutoff_date_fails_closed(bad_cutoff: str) -> None:
    sanitizer = DiffSanitizer()
    node = _make_node("n_pre", published_date="2025-01-01")
    triplet = _make_triplet("t_pre", parent_node_id="n_pre", child_node_id="n_pre")

    with pytest.raises(TemporalLeakageError):
        sanitizer.sanitize_node(node, bad_cutoff)

    with pytest.raises(TemporalLeakageError):
        sanitizer.ingest_batch([node], [triplet], bad_cutoff, drop_post_cutoff=False)

    with pytest.raises(TemporalLeakageError):
        sanitizer.ingest_batch([node], [triplet], bad_cutoff, drop_post_cutoff=True)


def test_leap_year_exact_valid_dates_accepted() -> None:
    sanitizer = DiffSanitizer()
    leap_2024 = _make_node("n_leap_2024", published_date="2024-02-29")
    leap_2000 = _make_node("n_leap_2000", published_date="2000-02-29")

    assert sanitizer.sanitize_node(leap_2024, "2024-02-29").published_date == "2024-02-29"
    assert sanitizer.sanitize_node(leap_2000, "2026-01-01").published_date == "2000-02-29"


@pytest.mark.parametrize(
    "bad_triplet_date",
    [
        "2026-01-02",
        "2026-02-29",
        "2025-02-29",
        "2025-04-31",
        "2025-13-01",
        "2099-01-01",
    ],
)
def test_ingest_batch_default_fails_closed_on_post_cutoff_or_invalid_triplet_date(
    bad_triplet_date: str,
) -> None:
    sanitizer = DiffSanitizer()
    ok_node = _make_node("n_ok", published_date="2025-05-01")
    bad_triplet = _make_triplet(
        "t_bad",
        parent_node_id="n_ok",
        child_node_id="n_ok",
        published_date=bad_triplet_date,
    )

    with pytest.raises(TemporalLeakageError):
        sanitizer.ingest_batch([ok_node], [bad_triplet], "2026-01-01", drop_post_cutoff=False)


def test_drop_post_cutoff_quarantines_post_cutoff_nodes_and_referencing_triplets_from_sqlite(
    tmp_path: Path,
) -> None:
    n_pre_a = _make_node("n_pre_a", published_date="2025-04-01")
    n_pre_b = _make_node("n_pre_b", published_date="2026-01-01")
    n_post_child = _make_node("n_post_child", published_date="2026-01-02")
    n_post_parent = _make_node("n_post_parent", published_date="2027-07-01")

    t_clean = _make_triplet(
        "t_clean",
        parent_node_id="n_pre_a",
        child_node_id="n_pre_b",
        problem_slice="clean_pre_cutoff_slice",
        mechanism_delta="clean_pre_cutoff_mechanism",
        published_date="2025-12-31",
    )
    # Pre-cutoff triplet pointing TO a post-cutoff child node
    t_pre_to_post_child = _make_triplet(
        "t_pre_to_post_child",
        parent_node_id="n_pre_a",
        child_node_id="n_post_child",
        problem_slice="secret_post_child_leak_token",
        mechanism_delta="secret_post_child_mechanism",
        published_date="2025-09-01",
    )
    # Pre-cutoff triplet pointing FROM a post-cutoff parent node
    t_post_parent_to_pre = _make_triplet(
        "t_post_parent_to_pre",
        parent_node_id="n_post_parent",
        child_node_id="n_pre_b",
        problem_slice="secret_post_parent_leak_token",
        mechanism_delta="secret_post_parent_mechanism",
        published_date="2025-10-01",
    )
    # Post-cutoff triplet between two pre-cutoff nodes
    t_post_dated = _make_triplet(
        "t_post_dated",
        parent_node_id="n_pre_a",
        child_node_id="n_pre_b",
        problem_slice="secret_post_dated_leak_token",
        mechanism_delta="secret_post_dated_mechanism",
        published_date="2026-02-01",
    )

    seed_file = _write_seed_json(
        tmp_path / "mixed_seed.json",
        [n_pre_a, n_pre_b, n_post_child, n_post_parent],
        [
            t_clean.model_dump(mode="json"),
            t_pre_to_post_child.model_dump(mode="json"),
            t_post_parent_to_pre.model_dump(mode="json"),
            t_post_dated.model_dump(mode="json"),
        ],
    )
    db_path = tmp_path / "knowledge.sqlite"

    # Default (drop_post_cutoff=False) must abort and never create SQLite file
    with pytest.raises(TemporalLeakageError):
        run_ingest([seed_file], db_path, "2026-01-01", drop_post_cutoff=False)
    assert not db_path.exists()

    # With drop_post_cutoff=True, all 2 post-cutoff nodes + 3 contaminated triplets drop
    batch = run_ingest([seed_file], db_path, "2026-01-01", drop_post_cutoff=True)
    assert [n.node_id for n in batch.nodes] == ["n_pre_a", "n_pre_b"]
    assert [t.triplet_id for t in batch.triplets] == ["t_clean"]
    assert batch.quarantined_post_cutoff_count == 5
    assert batch.quarantined_post_cutoff_count >= 1

    main_rows, fts_rows = _fetch_all_sqlite_rows(db_path)
    assert len(main_rows) == 1
    assert len(fts_rows) == 1
    assert main_rows[0][0] == "t_clean"
    assert fts_rows[0][0] == "t_clean"

    retriever = KnowledgeRetriever(db_path)
    assert retriever.retrieve_for_slice("secret_post_child_leak_token") == []
    assert retriever.retrieve_for_slice("secret_post_parent_leak_token") == []
    assert retriever.retrieve_for_slice("secret_post_dated_leak_token") == []
    assert [t.triplet_id for t in retriever.retrieve_for_slice("clean_pre_cutoff_slice")] == [
        "t_clean"
    ]


@pytest.mark.parametrize(
    ("bad_node_date", "bad_triplet_date"),
    [
        (None, "2025-06-01"),
        ("", "2025-06-01"),
        ("2025/06/01", "2025-06-01"),
        ("2025-02-29", "2025-06-01"),
        ("2026-01-01T12:00:00Z", "2025-06-01"),
        ("2025-06-01", "2025-02-29"),
        ("2025-06-01", "2025-13-01"),
        ("2025-06-01", "2025-04-31"),
    ],
)
def test_drop_post_cutoff_still_fails_closed_on_missing_or_malformed_dates(
    tmp_path: Path,
    bad_node_date: str | None,
    bad_triplet_date: str,
) -> None:
    n_pre = _make_node("n_pre", published_date="2025-05-01")
    n_target = _make_node("n_target", published_date=bad_node_date)
    t_item = _make_triplet(
        "t_item",
        parent_node_id="n_pre",
        child_node_id="n_target",
        published_date=bad_triplet_date,
    )

    sanitizer = DiffSanitizer()
    with pytest.raises(TemporalLeakageError):
        sanitizer.ingest_batch(
            [n_pre, n_target],
            [t_item],
            "2026-01-01",
            drop_post_cutoff=True,
        )

    seed_file = _write_seed_json(
        tmp_path / "malformed_seed.json",
        [n_pre, n_target],
        [t_item.model_dump(mode="json")],
    )
    db_path = tmp_path / "malformed.sqlite"
    exit_code = ingest_main(
        [
            "--seed-file",
            str(seed_file),
            "--db-path",
            str(db_path),
            "--cutoff-date",
            "2026-01-01",
            "--drop-post-cutoff",
        ]
    )
    assert exit_code == 1
    assert not db_path.exists()


def test_drop_post_cutoff_fails_even_if_malformed_triplet_points_to_post_cutoff_node() -> None:
    sanitizer = DiffSanitizer()
    n_post = _make_node("n_post", published_date="2026-05-01")
    t_malformed = _make_triplet(
        "t_malformed",
        parent_node_id="n_post",
        child_node_id="n_post",
        published_date="2025-02-29",
    )

    with pytest.raises(TemporalLeakageError):
        sanitizer.ingest_batch(
            [n_post],
            [t_malformed],
            "2026-01-01",
            drop_post_cutoff=True,
        )


def test_real_repo_seed_lineages_fail_default_and_quarantine_under_drop_post_cutoff(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    system_cfg = load_system_config(_CONFIG_PATH)
    assert system_cfg.knowledge_cutoff_date == "2026-01-01"

    llm_seed = _SEED_DIR / "llm_lineage_seed.json"
    vision_seed = _SEED_DIR / "vision_lineage_seed.json"
    assert llm_seed.is_file()
    assert vision_seed.is_file()

    # 1. Default ingestion must fail closed for each seed file and for --seed-dir
    for idx, args in enumerate(
        [
            ["--seed-file", str(llm_seed)],
            ["--seed-file", str(vision_seed)],
            ["--seed-dir", str(_SEED_DIR)],
        ]
    ):
        fail_db = tmp_path / f"fail_{idx}.sqlite"
        code = ingest_main(
            [
                *args,
                "--db-path",
                str(fail_db),
                "--cutoff-date",
                system_cfg.knowledge_cutoff_date,
            ]
        )
        captured = capsys.readouterr()
        assert code == 1
        assert "failed" in captured.err.lower()
        assert not fail_db.exists()

    # 2. --drop-post-cutoff must succeed and physically quarantine all post-cutoff items
    clean_db = tmp_path / "clean_seeds.sqlite"
    ok_code = ingest_main(
        [
            "--seed-dir",
            str(_SEED_DIR),
            "--db-path",
            str(clean_db),
            "--cutoff-date",
            system_cfg.knowledge_cutoff_date,
            "--drop-post-cutoff",
            "--json",
        ]
    )
    ok_out = capsys.readouterr()
    assert ok_code == 0
    summary = json.loads(ok_out.out.strip())
    assert summary["cutoff_date"] == "2026-01-01"
    assert summary["quarantined_post_cutoff_count"] == 4
    assert summary["nodes_count"] == 8
    assert summary["triplets_count"] == 6

    main_rows, fts_rows = _fetch_all_sqlite_rows(clean_db)
    indexed_ids = {row[0] for row in main_rows}
    fts_ids = {row[0] for row in fts_rows}
    assert indexed_ids == fts_ids
    assert "llm_t4_post_cutoff_future" not in indexed_ids
    assert "vis_t4_post_cutoff_future" not in indexed_ids
    assert "llm_gen4_post_cutoff_spec" not in {row[1] for row in main_rows} | {
        row[2] for row in main_rows
    }
    assert "vis_gen4_post_cutoff_sparse_query" not in {row[1] for row in main_rows} | {
        row[2] for row in main_rows
    }

    retriever = KnowledgeRetriever(clean_db)
    assert retriever.retrieve_for_slice("post_cutoff_speculative_decoding_leak") == []
    assert retriever.retrieve_for_slice("post_cutoff_sparse_query_routing_leak") == []
    assert retriever.retrieve_for_slice("llm_t4_post_cutoff_future") == []
    assert retriever.retrieve_for_slice("vis_t4_post_cutoff_future") == []


# ---------------------------------------------------------------------------
# 2. Concept Anonymization & Obfuscation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("obfuscated_text", "forbidden_fragments"),
    [
        ("GPT-4o speculative cache", ("gpt", "4o")),
        ("ChatGPT-4o-mini verifier", ("chatgpt", "gpt", "4o")),
        ("G P T - 4o router", ("gpt", "4o")),
        ("g.p.t_4o", ("gpt", "4o")),
        ("Claude-3.5-Sonnet planner", ("claude", "sonnet")),
        ("C14ud3-3.5", ("c14ud3", "claude")),
        ("arXiv:2507.18074", ("arxiv", "2507.18074")),
        ("https://arxiv.org/abs/2507.18074v2", ("arxiv", "2507.18074")),
        ("@rx1v 2507.18074", ("rx1v", "2507.18074")),
        ("a r x i v : 2507.18074", ("2507.18074",)),
        ("ImageNet-1K pretraining", ("imagenet",)),
        ("1m4g3n3t-22k", ("1m4g3n3t",)),
        ("I m a g e - N e t", ("i m a g e", "n e t")),
        ("MS-COCO-2017 detection", ("coco",)),
        ("C 0 C 0 benchmark", ("c 0 c 0",)),
        ("YOLOv8 head", ("yolo",)),
        ("Qwen2.5-VL backbone", ("qwen",)),
        ("L14m4-3.1 adapter", ("l14m4",)),
        ("D33p533k-R1", ("d33p533k",)),
        ("G3m1n1-2.0", ("g3m1n1",)),
        (
            "OpenAI Anthropic DeepMind Ultralytics",
            ("openai", "anthropic", "deepmind", "ultralytics"),
        ),
        ("GP\u200bT-4o and Cla\xadude-3.5", ("gpt", "4o", "claude")),
    ],
)
def test_anonymize_concepts_strips_proprietary_and_obfuscated_identifiers_in_source_and_dims(
    obfuscated_text: str,
    forbidden_fragments: tuple[str, ...],
) -> None:
    sanitizer = DiffSanitizer()
    node = _make_node(
        "n_obf",
        title=f"Study on {obfuscated_text}",
        published_date="2025-05-01",
        architecture_dim=f"arch using {obfuscated_text}",
        objective_dim=f"obj from {obfuscated_text}",
        data_dim=f"data from {obfuscated_text}",
        training_dim=f"train schedule of {obfuscated_text}",
        inference_dim=f"infer engine for {obfuscated_text}",
        source_concept=obfuscated_text,
    )
    triplet = _make_triplet(
        "t_obf",
        parent_node_id="n_obf",
        child_node_id="n_obf",
        problem_slice=f"slice {obfuscated_text}",
        mechanism_delta=f"delta {obfuscated_text}",
        expected_tradeoff=f"tradeoff {obfuscated_text}",
        published_date="2025-05-01",
    )

    batch = sanitizer.ingest_batch([node], [triplet], "2026-01-01")
    sanitized_node = batch.nodes[0]
    sanitized_triplet = batch.triplets[0]

    checked_fields = (
        sanitized_node.source_concept,
        sanitized_node.title,
        sanitized_node.architecture_dim,
        sanitized_node.objective_dim,
        sanitized_node.data_dim,
        sanitized_node.training_dim,
        sanitized_node.inference_dim,
        sanitized_triplet.problem_slice,
        sanitized_triplet.mechanism_delta,
        sanitized_triplet.expected_tradeoff,
    )
    for field_val in checked_fields:
        lowered = field_val.lower()
        for frag in forbidden_fragments:
            assert frag not in lowered, f"Leaked {frag!r} in {field_val!r}"


def test_anonymize_concepts_strips_runtime_constructed_secrets_and_paths(
    tmp_path: Path,
) -> None:
    sanitizer = DiffSanitizer()
    fake_api_key = "sk-" + "aB1cD2eF3gH4iJ5kL6mN"
    fake_host_path = str(tmp_path / "secret_dataset" / "truth.jsonl")
    fake_email = "researcher" + "@" + "corp-secret.org"
    payload = f"trained {fake_host_path} key={fake_api_key} contact {fake_email}"

    node = _make_node(
        "n_priv",
        published_date="2025-05-01",
        source_concept=payload,
        data_dim=payload,
    )
    sanitized = sanitizer.sanitize_node(node, "2026-01-01")

    for val in (sanitized.source_concept, sanitized.data_dim):
        assert fake_api_key not in val
        assert fake_email not in val
        if fake_host_path.startswith(("/Users/", "/Volumes/", "/home/", "/root/", "/mnt/")):
            assert fake_host_path not in val


# ---------------------------------------------------------------------------
# 3. FTS5 Injection & Query Smuggling (R-M7-FTS)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "adversarial_query",
    [
        'a" OR 1=1 --',
        '"; DROP TABLE evolution_triplets; --',
        '"; DROP TABLE evolution_triplets_fts; --',
        "NEAR(a, b, 5)",
        "col:secret",
        "axis_hint:infra",
        "triplet_id:t_track_b",
        "foo-bar.baz/qux*",
        "{col1 col2} : ^x",
        "NOT OR AND",
        '("alpha" OR "beta") AND ^gamma* -delta',
        '""',
        "",
        "   \t\n  ",
        '---:::...***()[]{}!@#%^&+=|\\;\'",.<>?/~`',
        "中文标点！？。、——",
        "alpha\x00beta",
    ],
)
def test_fts5_adversarial_queries_never_error_or_corrupt_or_leak(
    tmp_path: Path,
    adversarial_query: str,
) -> None:
    db_path = tmp_path / "fts_sec.sqlite"
    retriever = KnowledgeRetriever(db_path)

    # Pre-cutoff legitimate rows in two separate tracks
    t_track_a = _make_triplet(
        "t_track_a",
        parent_node_id="n_a1",
        child_node_id="n_a2",
        track_id=TrackId.TRACK_A,
        axis_hint="infra",
        problem_slice="kv_cache overflow under long context",
        mechanism_delta="paged block allocator for attention cache",
        expected_tradeoff="reduced memory spikes",
        published_date="2025-07-01",
    )
    t_track_b = _make_triplet(
        "t_track_b",
        parent_node_id="n_b1",
        child_node_id="n_b2",
        track_id=TrackId.TRACK_B,
        axis_hint="model_and_loss",
        problem_slice="secret unrelated vision occlusion miss",
        mechanism_delta="bidirectional pyramid fusion",
        expected_tradeoff="higher small object recall",
        published_date="2025-07-02",
    )

    # Simulate quarantine batch: post-cutoff triplet must NEVER reach SQLite
    n_pre = _make_node("n_pre", published_date="2025-05-01")
    n_post = _make_node("n_post", published_date="2026-06-01")
    t_quarantined = _make_triplet(
        "t_quarantined_leak",
        parent_node_id="n_pre",
        child_node_id="n_post",
        track_id=TrackId.TRACK_A,
        problem_slice="alpha beta gamma col secret near foo bar baz qux 1",
        mechanism_delta="quarantined post cutoff leak mechanism",
        published_date="2025-08-01",
    )
    batch = DiffSanitizer().ingest_batch(
        [n_pre, n_post],
        [t_track_a, t_track_b, t_quarantined],
        "2026-01-01",
        drop_post_cutoff=True,
    )
    assert batch.quarantined_post_cutoff_count == 2
    assert retriever.index_batch(batch) == 2

    # Unfiltered and track-filtered queries must never raise OperationalError
    hits_all = retriever.retrieve_for_slice(adversarial_query, limit=10)
    hits_a = retriever.retrieve_for_slice(adversarial_query, track_id=TrackId.TRACK_A, limit=10)
    hits_b = retriever.retrieve_for_slice(adversarial_query, track_id=TrackId.TRACK_B, limit=10)

    assert all(h.triplet_id != "t_quarantined_leak" for h in hits_all)
    assert all(h.track_id == TrackId.TRACK_A for h in hits_a)
    assert all(h.track_id == TrackId.TRACK_B for h in hits_b)

    # Empty/punctuation-only/NUL queries must return []
    if adversarial_query in {
        "",
        "   \t\n  ",
        '""',
        '---:::...***()[]{}!@#%^&+=|\\;\'",.<>?/~`',
        "中文标点！？。、——",
    }:
        assert hits_all == []
        assert hits_a == []
        assert hits_b == []

    # Verify tables were NOT dropped or tampered with
    main_rows, fts_rows = _fetch_all_sqlite_rows(db_path)
    assert [r[0] for r in main_rows] == ["t_track_a", "t_track_b"]
    assert [r[0] for r in fts_rows] == ["t_track_a", "t_track_b"]


def test_fts5_track_isolation_and_limit_bounds(tmp_path: Path) -> None:
    db_path = tmp_path / "fts_bounds.sqlite"
    retriever = KnowledgeRetriever(db_path)

    t_a = _make_triplet(
        "t_a_only",
        track_id=TrackId.TRACK_A,
        problem_slice="shared_anchor_token latency",
        mechanism_delta="shared_anchor_token kv paging",
    )
    t_b = _make_triplet(
        "t_b_only",
        track_id=TrackId.TRACK_B,
        problem_slice="shared_anchor_token occlusion",
        mechanism_delta="shared_anchor_token pyramid fusion",
    )
    batch = SanitizedKnowledgeBatch(
        nodes=(),
        triplets=(t_a, t_b),
        cutoff_date="2026-01-01",
        quarantined_post_cutoff_count=0,
    )
    retriever.index_batch(batch)

    # Attempt to smuggle track_b filter bypass via FTS5 syntax while track_id=TRACK_A
    smuggled = retriever.retrieve_for_slice(
        'shared_anchor_token OR track_id:"track_b"',
        track_id=TrackId.TRACK_A,
        limit=10,
    )
    assert [t.triplet_id for t in smuggled] == ["t_a_only"]

    # Non-positive limits return []
    assert retriever.retrieve_for_slice("shared_anchor_token", limit=0) == []
    assert retriever.retrieve_for_slice("shared_anchor_token", limit=-5) == []
