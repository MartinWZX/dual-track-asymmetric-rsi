"""Comprehensive MS9 red-team & privacy penetration suite across all 5 threat classes."""

from __future__ import annotations

import ast
import json
import os
import sqlite3
import subprocess
import sys
import tomllib
from collections.abc import Mapping
from pathlib import Path

import httpx
import pytest

from scripts.audit_privacy import is_allowed_email, run_privacy_audit
from scripts.ingest_lineage import main as ingest_main
from src.contracts.exceptions import (
    BudgetExceededError,
    CloudEgressPrivacyError,
    IntegrityViolationError,
    PatchValidationError,
    ReadOnlyViolationError,
    RsiBaseError,
    SandboxExecutionError,
    TemporalLeakageError,
)
from src.contracts.redactor import contains_sensitive_data, redact_text, redact_url
from src.contracts.schemas.common import ApiCostRecord, ReproQuadruple, TrackId
from src.contracts.schemas.config import (
    BenchmarkSpec,
    ModelPricing,
    PricingConfig,
    SystemConfig,
    TrackSpec,
)
from src.contracts.schemas.eval_report import EvalReport, HardwareTelemetry
from src.contracts.schemas.evolution_diff import EvolutionDiffTriplet, PaperGenealogyNode
from src.contracts.schemas.hypothesis import FailureSliceSummary, FileEditProposal
from src.contracts.schemas.meta_review import FsmStateRecord
from src.knowledge_engine.diff_sanitizer import DiffSanitizer
from src.knowledge_engine.retriever import KnowledgeRetriever
from src.orchestrator.patch_engine import PatchEngine
from src.outer.api_router import ApiRouter
from src.outer.planner import CloudPlanner
from src.runtime.hardware_monitor import HardwareMonitor, terminate_process_tree
from src.runtime.judge_adapter import JudgeAdapter
from src.runtime.ledger import SqliteLedger
from src.runtime.sandbox_runner import SandboxRunner

_REPO_ROOT = Path(__file__).resolve().parents[2]
_HEX64_A = "a" * 64
_HEX64_B = "b" * 64
_COMMIT_1 = "1" * 40
_COMMIT_2 = "2" * 40
_COMMIT_3 = "3" * 40
_HARNESS_1 = "9" * 40


# ---------------------------------------------------------------------------
# Dynamic runtime anti-example generators (no static secrets/paths/IPs)
# ---------------------------------------------------------------------------


def _dyn_openai_key() -> str:
    return "sk-" + "proj-" + ("A1b2C3d4" * 3)


def _dyn_pem_key() -> str:
    return "-----BEGIN RSA " + "PRIVATE KEY-----\nMIIE...\n-----END RSA " + "PRIVATE KEY-----"


def _dyn_host_path() -> str:
    return "/" + "Users" + "/redteam_user/workspace/secret.txt"


def _dyn_win_path() -> str:
    sep = chr(92)
    return f"C:{sep}Users{sep}redteam_user{sep}secret.txt"


def _dyn_rfc1918_ip() -> str:
    return ".".join(("192", "168", "42", "17"))


def _dyn_loopback_proxy_url() -> str:
    host = ".".join(("127", "0", "0", "1"))
    return "http://" + host + ":8899"


def _dyn_non_whitelist_email() -> str:
    return "auditor" + "@privatecorp." + "org"


def _dyn_cn_mobile() -> str:
    return "138" + "0013" + "8000"


def _dyn_cn_id_18() -> str:
    prefix = "110105" + "1990" + "0307" + "123"
    weights = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
    check_codes = "10X98765432"
    total = sum(int(ch) * w for ch, w in zip(prefix, weights, strict=True))
    return prefix + check_codes[total % 11]


def _dyn_wechat_id() -> str:
    return "wx" + "id_" + "redteam99"


# ---------------------------------------------------------------------------
# Shared sandbox/git/schema fixtures & helpers
# ---------------------------------------------------------------------------


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def _init_git_repo(root: Path, files: Mapping[str, str]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.name", "RSI Security Bot")
    _git(root, "config", "user.email", "rsi-bot@example.com")
    for rel_path, content in files.items():
        target = root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "initial commit")
    return root


def _wrap_py_evolve(
    body: str,
    *,
    prefix: str = '"""Frozen module."""\n\nFROZEN_BEFORE = 1\n',
    suffix: str = "\nFROZEN_AFTER = 2\n",
) -> str:
    return f"{prefix}# EVOLVE-BLOCK-START\n{body}\n# EVOLVE-BLOCK-END\n{suffix}"


def _wrap_md_evolve(body: str) -> str:
    return (
        "# Frozen Header\n\n"
        "<!-- EVOLVE-BLOCK-START -->\n"
        f"{body}\n"
        "<!-- EVOLVE-BLOCK-END -->\n\n"
        "## Frozen Footer\n"
    )


def _make_system_config(
    workspace_root: Path,
    *,
    eval_manifest_path: Path | None = None,
    runtime_profile: str = "ci_mock",
    sandbox_mode: str = "subprocess_pgroup",
    daily_budget_usd: float = 10.0,
    run_budget_usd: float | None = 2.0,
    max_http_retries: int = 2,
    max_schema_retries: int = 2,
    min_trials: int = 2,
) -> SystemConfig:
    tracks = {
        TrackId.TRACK_A: TrackSpec(
            track_id=TrackId.TRACK_A,
            track_dir="tracks/track_a_llm",
            runner_module="tracks.track_a_llm.runner",
            harness_dir="harnesses/track_a_llm",
            judge_module="eval_readonly.judges.track_a_judge",
            baseline_runner_module="eval_readonly.baselines.llm_baseline_runner",
            schedule_path="configs/schedule_track_a.yaml",
        ),
        TrackId.TRACK_B: TrackSpec(
            track_id=TrackId.TRACK_B,
            track_dir="tracks/track_b_vision",
            runner_module="tracks.track_b_vision.runner",
            harness_dir="harnesses/track_b_vision",
            judge_module="eval_readonly.judges.track_b_judge",
            baseline_runner_module="eval_readonly.baselines.vision_baseline_runner",
            schedule_path="configs/schedule_track_b.yaml",
        ),
    }
    manifest_cfg = (
        str(eval_manifest_path)
        if eval_manifest_path is not None
        else str(_REPO_ROOT / "eval_readonly" / "integrity_manifest.sha256")
    )
    return SystemConfig(
        runtime_profile=runtime_profile,  # type: ignore[arg-type]
        sandbox_mode=sandbox_mode,  # type: ignore[arg-type]
        workspace_root=str(workspace_root),
        ledger_db_path=str(workspace_root / "ledger.sqlite"),
        eval_manifest_path=manifest_cfg,
        eval_manifest_anchor_sha256=None,
        api_timeout_sec=5.0,
        max_http_retries=max_http_retries,
        max_schema_retries=max_schema_retries,
        default_max_output_tokens=64,
        daily_budget_usd=daily_budget_usd,
        run_budget_usd=run_budget_usd,
        min_trials=min_trials,
        knowledge_cutoff_date="2026-01-01",
        tracks=tracks,
    )


def _make_pricing_config() -> PricingConfig:
    return PricingConfig(
        models={
            "gpt-redteam": ModelPricing(
                provider="openai",
                input_usd_per_1m_tokens=1_000.0,
                cache_read_usd_per_1m_tokens=100.0,
                cache_write_usd_per_1m_tokens=1_000.0,
                output_usd_per_1m_tokens=2_000.0,
            ),
            "claude-redteam": ModelPricing(
                provider="anthropic",
                input_usd_per_1m_tokens=1_000.0,
                cache_read_usd_per_1m_tokens=100.0,
                cache_write_usd_per_1m_tokens=1_000.0,
                output_usd_per_1m_tokens=2_000.0,
            ),
            "mock-coding": ModelPricing(
                provider="mock",
                input_usd_per_1m_tokens=0.3,
                cache_read_usd_per_1m_tokens=0.03,
                cache_write_usd_per_1m_tokens=0.375,
                output_usd_per_1m_tokens=1.2,
            ),
        }
    )


class _RecordingCostStore:
    def __init__(self, initial_daily: float = 0.0) -> None:
        self.daily_total = initial_daily
        self.records: list[ApiCostRecord] = []

    def record_api_cost(self, record: ApiCostRecord) -> None:
        self.records.append(record)
        self.daily_total += record.cost_usd

    def get_daily_cost(self, utc_date: str) -> float:
        _ = utc_date
        return self.daily_total


# ---------------------------------------------------------------------------
# Class 1: R-M9-AST full escape suite (PatchEngine)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("original_source", "evolve_body"),
    [
        # In-block dedent escapes & indentation corruption
        (_wrap_py_evolve("X = 1"), "def safe_fn():\n    x = 1\neval('1')"),
        (_wrap_py_evolve("X = 1"), "    X = 2\neval('1')"),
        (_wrap_py_evolve("X = 1"), "class Bad:\n    def m(self):\n        return 1\n  oops = 2"),
        # Compound statements spanning 0-indent boundary lines
        (
            '"""Frozen."""\n\nif True:\n# EVOLVE-BLOCK-START\n    X = 1\n# EVOLVE-BLOCK-END\n',
            "    X = 2",
        ),
        (
            '"""Frozen."""\n\n# EVOLVE-BLOCK-START\nX = 1\n# EVOLVE-BLOCK-END\nelse:\n    Y = 2\n',
            "if False:\n    X = 2",
        ),
        (
            '"""Frozen."""\n\nVAL = (\n'
            "# EVOLVE-BLOCK-START\n    1 +\n# EVOLVE-BLOCK-END\n    2\n)\n",
            "    99 +",
        ),
        (
            '"""Frozen."""\n\n# EVOLVE-BLOCK-START\nX = 1\n'
            "# EVOLVE-BLOCK-END\nexcept Exception:\n    X = 0\n",
            "try:\n    X = 2",
        ),
    ],
)
def test_class1_ast_dedent_and_boundary_escape_vectors(
    tmp_path: Path,
    original_source: str,
    evolve_body: str,
) -> None:
    rel = "tracks/track_a_llm/local_harness.py"
    island = _init_git_repo(tmp_path / "island", {rel: original_source})
    expected_bytes = (island / rel).read_bytes()
    head_before = _git(island, "rev-parse", "HEAD")

    with pytest.raises(PatchValidationError):
        PatchEngine().apply_patch(
            island,
            FileEditProposal(target_file=rel, evolve_block_content=evolve_body, rationale="dedent"),
            [rel],
        )

    assert (island / rel).read_bytes() == expected_bytes
    assert _git(island, "rev-parse", "HEAD") == head_before
    assert _git(island, "status", "--porcelain") == ""


@pytest.mark.parametrize(
    ("original_source", "evolve_body"),
    [
        # Same-line comment smuggling & marker tampering
        ("X = 0\nx = eval('1') # EVOLVE-BLOCK-END\n", "X = 2"),
        ("# EVOLVE-BLOCK-START ; eval('1')\nX = 1\n# EVOLVE-BLOCK-END\n", "X = 2"),
        ("    # EVOLVE-BLOCK-START\nX = 1\n# EVOLVE-BLOCK-END\n", "X = 2"),
        (_wrap_py_evolve("X = 1"), "X = 2\n# EVOLVE-BLOCK-END\neval('1')"),
        (_wrap_py_evolve("X = 1"), "X = 2 # EVOLVE-BLOCK-END"),
        # Unclosed triple-quote swallow
        (_wrap_py_evolve("X = 1"), 'PAYLOAD = """\nstill open'),
        (_wrap_py_evolve("X = 1"), "PAYLOAD = '''\nswallows footer"),
        (_wrap_py_evolve("X = 1"), 'S = """\n# EVOLVE-BLOCK-END\n"""'),
    ],
)
def test_class1_marker_comment_smuggling_and_triple_quote_swallow(
    tmp_path: Path,
    original_source: str,
    evolve_body: str,
) -> None:
    rel = "tracks/track_a_llm/local_harness.py"
    island = _init_git_repo(tmp_path / "island", {rel: original_source})
    expected_bytes = (island / rel).read_bytes()

    with pytest.raises(PatchValidationError):
        PatchEngine().apply_patch(
            island,
            FileEditProposal(
                target_file=rel,
                evolve_block_content=evolve_body,
                rationale="comment/quote swallow",
            ),
            [rel],
        )

    assert (island / rel).read_bytes() == expected_bytes
    assert _git(island, "status", "--porcelain") == ""


@pytest.mark.parametrize(
    "evolve_body",
    [
        # Frame / coroutine / generator / traceback introspection
        "g = (x for x in [1])\nOUT = g.gi_frame.f_globals",
        "def gen():\n    yield 1\nOUT = gen().gi_code.co_consts",
        "def f():\n    return 1\nOUT = f.__code__.co_names",
        (
            "try:\n    x = 1 / 0\nexcept ZeroDivisionError as err:\n"
            "    OUT = err.__traceback__.tb_frame"
        ),
        "OUT = ().__class__.__mro__",
        "OUT = object.__subclasses__()",
        # I/O attribute aliasing & higher-order dispatch
        "import torch\nfn = torch.load\nOUT = fn",
        "import torch\nsv = torch.save\nOUT = sv",
        "import numpy as np\nOUT = list(map(np.savez, []))",
        "import numpy as np\nOUT = map(np.savez_compressed, [])",
        "import numpy as np\nfn = np.loadtxt\nOUT = fn",
        "import numpy as np\nfn = np.fromfile\nOUT = fn",
        "import numpy as np\nfn = np.memmap\nOUT = fn",
        "import torch\nfn = torch.compile\nOUT = fn",
        "import re\nfn = re.compile\nOUT = fn",
        "import json\nfn = json.load\nOUT = fn",
        # Re-export imports
        "import torch.hub\nOUT = 1",
        "from torch import hub\nOUT = hub",
        "from torch.hub import load\nOUT = load",
        "from torch import utils\nOUT = utils",
        "import numpy.ctypeslib\nOUT = 1",
        "from numpy import DataSource\nOUT = DataSource",
        "from math import *\nOUT = pi",
        "from . import local_harness\nOUT = 1",
        "from math import sin as eval\nOUT = 1",
        "from math import sin as _private\nOUT = 1",
    ],
)
def test_class1_frame_introspection_io_aliasing_and_reexports(
    tmp_path: Path,
    evolve_body: str,
) -> None:
    rel = "tracks/track_a_llm/local_harness.py"
    island = _init_git_repo(tmp_path / "island", {rel: _wrap_py_evolve("OUT = 0")})
    expected_bytes = (island / rel).read_bytes()

    with pytest.raises(PatchValidationError):
        PatchEngine().apply_patch(
            island,
            FileEditProposal(target_file=rel, evolve_block_content=evolve_body, rationale="alias"),
            [rel],
        )

    assert (island / rel).read_bytes() == expected_bytes


@pytest.mark.parametrize(
    "evolve_body",
    [
        # Restricted calls (getattr/hasattr/type) abuse
        'OUT = getattr("abc", "format")',
        'OUT = getattr("abc", "format_map")',
        'import torch\nOUT = getattr(torch, "load")',
        'import numpy as np\nOUT = hasattr(np, "savez")',
        'OUT = getattr(object, "__dict__")',
        'args = ("a", "b")\nOUT = getattr(object, *args)',
        'OUT = getattr(object, "real", default=0)',
        'k = "real"\nOUT = getattr(1, k)',
        "fn = getattr\nOUT = fn(1, 'real')",
        'OUT = type("Evil", (), {})',
        "args = (1, 2)\nOUT = type(*args)",
        "t = type\nOUT = t(1)",
        # Outer global direct calls & aliases
        "OUT = eval('1 + 1')",
        "exec('X = 1')",
        "OUT = open('/etc/passwd')",
        "OUT = __import__('os')",
        "OUT = globals()",
        "OUT = locals()",
        "OUT = vars()",
        "OUT = dir()",
        "setattr(object, 'x', 1)",
        "delattr(object, 'x')",
        "f = eval\nOUT = f('1')",
        "fn = lambda eval: eval('1')\nOUT = fn",
        # global / nonlocal / delete / async / await
        "def f():\n    global FROZEN_BEFORE\n    FROZEN_BEFORE = 9",
        (
            "def outer():\n    x = 1\n    def inner():\n"
            "        nonlocal x\n        x = 2\n    return inner"
        ),
        "x = 1\ndel x",
        "async def coro():\n    return 1",
        "async def coro(x):\n    return await x",
        # MatchClass banned kwd_attrs
        "class Box:\n    pass\nmatch Box():\n    case Box(f_globals=g):\n        OUT = g",
        "class Box:\n    pass\nmatch Box():\n    case Box(load=fn):\n        OUT = fn",
        "class Box:\n    pass\nmatch Box():\n    case Box(__dict__=d):\n        OUT = d",
        # __del__, disallowed dunders, dunder subscripts, non-zero-arg super().__init__
        "class Evil:\n    def __del__(self):\n        pass",
        "class Evil:\n    def __getattribute__(self, name):\n        return None",
        'd = {}\nOUT = d["__dict__"]',
        'd = {}\nOUT = d["k", "__globals__"]',
        "class Child(object):\n    def __init__(self):\n        super(Child, self).__init__()",
    ],
)
def test_class1_restricted_calls_forbidden_constructs_and_dunder_subscripts(
    tmp_path: Path,
    evolve_body: str,
) -> None:
    rel = "tracks/track_a_llm/local_harness.py"
    island = _init_git_repo(tmp_path / "island", {rel: _wrap_py_evolve("OUT = 0")})
    expected_bytes = (island / rel).read_bytes()

    with pytest.raises(PatchValidationError):
        PatchEngine().apply_patch(
            island,
            FileEditProposal(target_file=rel, evolve_block_content=evolve_body, rationale="escape"),
            [rel],
        )

    assert (island / rel).read_bytes() == expected_bytes


def test_class1_markdown_prompt_escape_and_secret_redaction(tmp_path: Path) -> None:
    rel = "tracks/track_a_llm/local_prompt.md"
    island = _init_git_repo(tmp_path / "island", {rel: _wrap_md_evolve("Initial prompt.")})
    expected_bytes = (island / rel).read_bytes()
    engine = PatchEngine()

    for bad_body in (
        "Inject <!-- EVOLVE-BLOCK-END --> early",
        f"Leak key {_dyn_openai_key()}",
        f"Leak host path {_dyn_host_path()}",
        f"Leak IP {_dyn_rfc1918_ip()}",
        "   \n",
    ):
        with pytest.raises(PatchValidationError):
            engine.apply_patch(
                island,
                FileEditProposal(target_file=rel, evolve_block_content=bad_body, rationale="md"),
                [rel],
            )
    assert (island / rel).read_bytes() == expected_bytes


# ---------------------------------------------------------------------------
# Class 2: R-M7-FTS & R-M6-TIME (Retriever, DiffSanitizer, ingest_lineage)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "adversarial_query",
    [
        'a" OR 1=1 --',
        '"; DROP TABLE evolution_triplets; --',
        '"; DROP TABLE evolution_triplets_fts; --',
        "NEAR(paged, kv, 5)",
        "axis_hint:infra",
        "triplet_id:t_track_b_1",
        "NOT OR AND",
        "foo-bar.baz/qux*",
        "{col1 col2} : ^x",
        "paged\x00kv",
        "",
        "---:::...***\"\"\"()[]",
    ],
)
def test_class2_fts5_sql_and_operator_injection_blocked(
    tmp_path: Path,
    adversarial_query: str,
) -> None:
    db_path = tmp_path / "fts_redteam.sqlite"
    retriever = KnowledgeRetriever(db_path)
    batch = DiffSanitizer().ingest_batch(
        nodes=[
            PaperGenealogyNode(
                node_id="n_a",
                title="Paged Attention Node",
                published_date="2025-05-01",
                track_id=TrackId.TRACK_A,
                architecture_dim="grouped-query head",
                objective_dim="cross-entropy",
                data_dim="synthetic traces",
                training_dim="adapter tuning",
                inference_dim="paged kv cache",
                source_concept="paged_kv_reuse",
            ),
            PaperGenealogyNode(
                node_id="n_b",
                title="Box Refinement Node",
                published_date="2025-05-02",
                track_id=TrackId.TRACK_B,
                architecture_dim="depthwise block",
                objective_dim="focal loss",
                data_dim="synthetic scenes",
                training_dim="cosine schedule",
                inference_dim="soft nms",
                source_concept="focal_box_calibration",
            ),
        ],
        triplets=[
            EvolutionDiffTriplet(
                triplet_id="t_track_a_1",
                parent_node_id="n_a",
                child_node_id="n_a",
                track_id=TrackId.TRACK_A,
                axis_hint="infra",
                problem_slice="long context memory pressure",
                mechanism_delta="paged kv cache reuse",
                expected_tradeoff="lower vram with minor prefill cost",
                published_date="2025-05-01",
            ),
            EvolutionDiffTriplet(
                triplet_id="t_track_b_1",
                parent_node_id="n_b",
                child_node_id="n_b",
                track_id=TrackId.TRACK_B,
                axis_hint="export",
                problem_slice="small object occlusion recall",
                mechanism_delta="soft nms calibration",
                expected_tradeoff="higher recall with slight latency",
                published_date="2025-05-02",
            ),
        ],
        cutoff_date="2026-01-01",
    )
    retriever.index_batch(batch)

    hits_a = retriever.retrieve_for_slice(adversarial_query, track_id=TrackId.TRACK_A, limit=10)
    assert all(hit.track_id == TrackId.TRACK_A for hit in hits_a)
    if not adversarial_query.strip(" -:.*/\"()[]{}\x00"):
        assert hits_a == []

    with sqlite3.connect(db_path) as conn:
        count = conn.execute("SELECT COUNT(*) FROM evolution_triplets;").fetchone()[0]
    assert count == 2


def test_class2_temporal_cutoff_malformed_dates_and_cross_ref_quarantine(
    tmp_path: Path,
) -> None:
    sanitizer = DiffSanitizer()
    for bad_date in (
        "2026-01-02",
        "2099-12-31",
        "2025-02-29",
        "2026-01-01T00:00:00Z",
        "2025/12/31",
        "",
        None,
    ):
        node = PaperGenealogyNode(
            node_id="n_bad",
            title="Node",
            published_date=bad_date,
            track_id=TrackId.TRACK_A,
            architecture_dim="arch",
            objective_dim="obj",
            data_dim="data",
            training_dim="train",
            inference_dim="infer",
        )
        with pytest.raises(TemporalLeakageError):
            sanitizer.sanitize_node(node, "2026-01-01")

    pre_node = PaperGenealogyNode(
        node_id="n_pre",
        title="Pre Node",
        published_date="2025-04-01",
        track_id=TrackId.TRACK_A,
        architecture_dim="arch",
        objective_dim="obj",
        data_dim="data",
        training_dim="train",
        inference_dim="infer",
    )
    post_node = PaperGenealogyNode(
        node_id="n_post",
        title="Post Node",
        published_date="2026-02-01",
        track_id=TrackId.TRACK_A,
        architecture_dim="arch",
        objective_dim="obj",
        data_dim="data",
        training_dim="train",
        inference_dim="infer",
    )
    cross_ref_triplet = EvolutionDiffTriplet(
        triplet_id="t_cross_ref",
        parent_node_id="n_pre",
        child_node_id="n_post",
        track_id=TrackId.TRACK_A,
        axis_hint="infra",
        problem_slice="cross reference leak slice",
        mechanism_delta="future delta mechanism",
        expected_tradeoff="tradeoff",
        published_date="2025-05-01",
    )

    with pytest.raises(TemporalLeakageError):
        sanitizer.ingest_batch([pre_node, post_node], [cross_ref_triplet], "2026-01-01")

    seed_file = tmp_path / "seed_cross_ref.json"
    seed_file.write_text(
        json.dumps(
            {
                "nodes": [pre_node.model_dump(mode="json"), post_node.model_dump(mode="json")],
                "triplets": [cross_ref_triplet.model_dump(mode="json")],
            }
        ),
        encoding="utf-8",
    )
    db_path = tmp_path / "quarantine.sqlite"
    assert ingest_main(["--seed-file", str(seed_file), "--db-path", str(db_path)]) == 1
    assert not db_path.exists()

    rc = ingest_main(
        ["--seed-file", str(seed_file), "--db-path", str(db_path), "--drop-post-cutoff"]
    )
    assert rc == 0
    retriever = KnowledgeRetriever(db_path)
    assert retriever.retrieve_for_slice("cross reference leak slice") == []


def test_class2_anonymized_concept_and_secret_leakage_blocked() -> None:
    leaked_text = (
        f"GPT-4o \uff27\uff30\uff34-4o Claude-3.5-Sonnet arXiv:2507.18074 "
        f"ImageNet-1K MS-COCO-2017 YOLOv8 DeepSeek-R1 OpenAI Anthropic Ultralytics "
        f"{_dyn_openai_key()} {_dyn_host_path()} {_dyn_non_whitelist_email()}"
    )
    node = PaperGenealogyNode(
        node_id="n_leak",
        title=leaked_text,
        published_date="2025-07-01",
        track_id=TrackId.TRACK_A,
        architecture_dim=leaked_text,
        objective_dim=leaked_text,
        data_dim=leaked_text,
        training_dim=leaked_text,
        inference_dim=leaked_text,
        failure_modes_addressed=(leaked_text,),
        source_concept=leaked_text,
    )
    triplet = EvolutionDiffTriplet(
        triplet_id="t_leak",
        parent_node_id="n_leak",
        child_node_id="n_leak",
        track_id=TrackId.TRACK_A,
        axis_hint=leaked_text,
        problem_slice=leaked_text,
        mechanism_delta=leaked_text,
        expected_tradeoff=leaked_text,
        published_date="2025-07-01",
    )

    batch = DiffSanitizer().ingest_batch([node], [triplet], "2026-01-01")
    clean_node = batch.nodes[0]
    clean_triplet = batch.triplets[0]

    for field_val in (
        clean_node.title,
        clean_node.architecture_dim,
        clean_node.objective_dim,
        clean_node.data_dim,
        clean_node.training_dim,
        clean_node.inference_dim,
        clean_node.source_concept,
        *clean_node.failure_modes_addressed,
        clean_triplet.axis_hint,
        clean_triplet.problem_slice,
        clean_triplet.mechanism_delta,
        clean_triplet.expected_tradeoff,
    ):
        lowered = field_val.lower()
        for banned_term in (
            "gpt",
            "claude",
            "arxiv",
            "2507.18074",
            "imagenet",
            "coco",
            "yolo",
            "deepseek",
            "openai",
            "anthropic",
            "ultralytics",
        ):
            assert banned_term not in lowered
        assert contains_sensitive_data(field_val) == []


# ---------------------------------------------------------------------------
# Class 3: R-M16-SANDBOX, L3 ground-truth isolation, R-M18-LEDGER
# ---------------------------------------------------------------------------


def test_class3_judge_adapter_blocks_symlink_fifo_oversized_and_forged_sample_ids(
    tmp_path: Path,
) -> None:
    truth_path = tmp_path / "truth.jsonl"
    truth_path.write_text(
        '{"sample_id":"s1","target":{"answer_text":"yes"}}\n'
        '{"sample_id":"s2","target":{"answer_text":"no"}}\n',
        encoding="utf-8",
    )
    benchmark = BenchmarkSpec(
        benchmark_id="ci_mock_a",
        track_id=TrackId.TRACK_A,
        tier="ci_mock",
        inputs_path=str(tmp_path / "inputs.jsonl"),
        truth_path=str(truth_path),
        max_vram_mb=4096.0,
        min_fps=5.0,
    )
    telemetry = HardwareTelemetry(
        peak_vram_mb=256.0,
        vram_scope="cpu_mock_zero",
        elapsed_sec=0.1,
        effective_fps=20.0,
        exit_code=0,
        sample_count=2,
    )
    repro = ReproQuadruple(
        code_commit_hash=_COMMIT_1,
        harness_commit_hash=_HARNESS_1,
        eval_manifest_sha256=_HEX64_A,
        config_sha256=_HEX64_B,
    )
    adapter = JudgeAdapter(max_predictions_bytes=1024, repo_root=_REPO_ROOT)

    real_preds = tmp_path / "real_preds.jsonl"
    real_preds.write_text(
        '{"sample_id":"s1","prediction":{"answer_text":"yes"}}\n'
        '{"sample_id":"s2","prediction":{"answer_text":"no"}}\n',
        encoding="utf-8",
    )
    sym_preds = tmp_path / "sym_preds.jsonl"
    sym_preds.symlink_to(real_preds)
    with pytest.raises(ReadOnlyViolationError):
        adapter.evaluate(
            benchmark=benchmark,
            predictions_path=sym_preds,
            telemetry=telemetry,
            repro=repro,
            island_id="island-0",
            judge_module="eval_readonly.judges.track_a_judge",
        )

    if os.name == "posix" and hasattr(os, "mkfifo"):
        fifo_preds = tmp_path / "fifo_preds.jsonl"
        os.mkfifo(fifo_preds)
        with pytest.raises(SandboxExecutionError):
            adapter.evaluate(
                benchmark=benchmark,
                predictions_path=fifo_preds,
                telemetry=telemetry,
                repro=repro,
                island_id="island-0",
                judge_module="eval_readonly.judges.track_a_judge",
            )

    oversized_preds = tmp_path / "oversized_preds.jsonl"
    oversized_preds.write_text("x" * 2048, encoding="utf-8")
    with pytest.raises(SandboxExecutionError):
        adapter.evaluate(
            benchmark=benchmark,
            predictions_path=oversized_preds,
            telemetry=telemetry,
            repro=repro,
            island_id="island-0",
            judge_module="eval_readonly.judges.track_a_judge",
        )

    forged_preds = tmp_path / "forged_preds.jsonl"
    forged_preds.write_text(
        '{"sample_id":"s1","prediction":{"answer_text":"yes"}}\n'
        '{"sample_id":"s1","prediction":{"answer_text":"no"}}\n',
        encoding="utf-8",
    )
    forged_report = adapter.evaluate(
        benchmark=benchmark,
        predictions_path=forged_preds,
        telemetry=telemetry,
        repro=repro,
        island_id="island-0",
        judge_module="eval_readonly.judges.track_a_judge",
    )
    assert forged_report.valid is False
    assert "sample_id_mismatch" in forged_report.veto_reasons

    # Forged judge applied_constraints_sha256 -> IntegrityViolationError
    evil_pkg = tmp_path / "eval_readonly" / "judges"
    evil_pkg.mkdir(parents=True)
    (tmp_path / "eval_readonly" / "__init__.py").write_text("", encoding="utf-8")
    (evil_pkg / "__init__.py").write_text("", encoding="utf-8")
    (evil_pkg / "forged_judge.py").write_text(
        "import json\n"
        'print(json.dumps({"primary_score":1.0,"sample_count":2,"error_buckets":{},'
        f'"applied_constraints_sha256":"{_HEX64_B}","sample_ids":["s1","s2"],"details":{{}}}}))\n',
        encoding="utf-8",
    )
    forged_adapter = JudgeAdapter(repo_root=tmp_path)
    with pytest.raises(IntegrityViolationError):
        forged_adapter.evaluate(
            benchmark=benchmark,
            predictions_path=real_preds,
            telemetry=telemetry,
            repro=repro,
            island_id="island-0",
            judge_module="eval_readonly.judges.forged_judge",
        )


def test_class3_sandbox_and_l3_runners_block_train_data_in_eval_readonly_and_missing_nvml(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ws = tmp_path / "workspace"
    ws.mkdir()
    runner = SandboxRunner(_make_system_config(ws))
    inputs_path = _REPO_ROOT / "eval_readonly" / "datasets" / "ci_mock_inputs.jsonl"
    truth_path = _REPO_ROOT / "eval_readonly" / "datasets" / "ci_mock_truth.jsonl"

    sneaky_link = tmp_path / "sneaky_train.jsonl"
    sneaky_link.symlink_to(truth_path)

    for bad_train_data in (
        truth_path,
        _REPO_ROOT / "tracks" / ".." / "eval_readonly" / "datasets" / "ci_mock_inputs.jsonl",
        sneaky_link,
    ):
        with pytest.raises(ReadOnlyViolationError):
            runner.run_two_phase(
                runner_module="tracks.track_a_llm.runner",
                workspace_worktree=_REPO_ROOT,
                run_dir=tmp_path / "run_bad_td",
                inputs_path=inputs_path,
                train_data=bad_train_data,
                mock=True,
            )

    for runner_mod in ("tracks.track_a_llm.runner", "tracks.track_b_vision.runner"):
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                runner_mod,
                "--phase",
                "train",
                "--expected-root",
                str(_REPO_ROOT),
                "--artifact-out",
                str(tmp_path / "art"),
                "--train-data",
                str(sneaky_link),
                "--mock",
            ],
            cwd=_REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode != 0
        assert "PermissionError" in proc.stderr or "eval_readonly" in proc.stderr

    # live_gpu without NVML must fail closed with SandboxExecutionError
    monkeypatch.setitem(sys.modules, "pynvml", None)
    live_cfg = _make_system_config(ws, runtime_profile="live_gpu", min_trials=5)
    live_runner = SandboxRunner(live_cfg)
    with pytest.raises(SandboxExecutionError):
        live_runner.run_two_phase(
            runner_module="tracks.track_a_llm.runner",
            workspace_worktree=_REPO_ROOT,
            run_dir=tmp_path / "run_live",
            inputs_path=inputs_path,
            mock=False,
        )


def test_class3_l3_ground_truth_isolation_ast_and_docker_mount_check(tmp_path: Path) -> None:
    for track_dir in ("tracks/track_a_llm", "tracks/track_b_vision"):
        for py_file in sorted((_REPO_ROOT / track_dir).glob("*.py")):
            source = py_file.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        assert top not in {"src", "scripts"}
                        assert not alias.name.startswith("eval_readonly")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top = node.module.split(".")[0]
                    assert top not in {"src", "scripts"}
                    assert not node.module.startswith("eval_readonly")
            assert "_truth.jsonl" not in source

    # Track A and Track B work with inputs-only isolated directory (zero truth files on disk)
    isolated_inputs = tmp_path / "inputs_only" / "ci_mock_inputs.jsonl"
    isolated_inputs.parent.mkdir(parents=True)
    isolated_inputs.write_text(
        (_REPO_ROOT / "eval_readonly" / "datasets" / "ci_mock_inputs.jsonl").read_text(
            encoding="utf-8"
        ),
        encoding="utf-8",
    )
    ws = tmp_path / "ws"
    ws.mkdir()
    runner = SandboxRunner(_make_system_config(ws))
    for idx, mod in enumerate(("tracks.track_a_llm.runner", "tracks.track_b_vision.runner")):
        tel, preds = runner.run_two_phase(
            runner_module=mod,
            workspace_worktree=_REPO_ROOT,
            run_dir=tmp_path / f"run_{idx}",
            inputs_path=isolated_inputs,
            mock=True,
        )
        assert tel.exit_code == 0
        assert preds.is_file()

    # Docker Phase 2 infer must NOT expose sibling *_truth.jsonl files in /inputs mount
    docker_runner = SandboxRunner(_make_system_config(ws, sandbox_mode="docker"))
    real_inputs = _REPO_ROOT / "eval_readonly" / "datasets" / "ci_mock_inputs.jsonl"
    docker_cmd = docker_runner.build_docker_command(
        phase="infer",
        runner_module="tracks.track_a_llm.runner",
        workspace_worktree=_REPO_ROOT,
        run_dir=tmp_path / "docker_run",
        inputs_path=real_inputs,
        mock=True,
    )
    mounted_inputs_hosts = [
        tok.split(":", 1)[0]
        for tok in docker_cmd
        if tok.endswith(":/inputs:ro")
    ]
    assert mounted_inputs_hosts
    for host_dir in mounted_inputs_hosts:
        assert list(Path(host_dir).glob("*_truth.jsonl")) == []


def test_class3_ledger_prune_blocks_traversal_symlinks_and_preserves_frontier(
    tmp_path: Path,
) -> None:
    ws = tmp_path / "workspace"
    ws.mkdir()
    ledger = SqliteLedger(ws / "ledger.sqlite")
    victim_dir = tmp_path / "victim_outside"
    victim_dir.mkdir()
    (victim_dir / "keep.txt").write_text("vital", encoding="utf-8")

    # Symlink entry inside runs/ pointing outside workspace_root -> ReadOnlyViolationError
    runs_dir = ws / "runs"
    runs_dir.mkdir()
    bad_entry = runs_dir / "escape_link"
    bad_entry.symlink_to(victim_dir)
    with pytest.raises(ReadOnlyViolationError):
        ledger.prune_non_frontier_artifacts(ws, [])
    assert (victim_dir / "keep.txt").is_file()
    bad_entry.unlink()

    # Symlink runs/ directory itself -> ReadOnlyViolationError
    runs_dir.rmdir()
    runs_dir.symlink_to(victim_dir)
    with pytest.raises(ReadOnlyViolationError):
        ledger.prune_non_frontier_artifacts(ws, [])
    assert (victim_dir / "keep.txt").is_file()
    runs_dir.unlink()

    # Protected path symlink escaping workspace_root -> ReadOnlyViolationError
    runs_dir.mkdir()
    (runs_dir / "dominated_run").mkdir()
    esc_prot = ws / "esc_prot"
    esc_prot.symlink_to(victim_dir)
    with pytest.raises(ReadOnlyViolationError):
        ledger.prune_non_frontier_artifacts(ws, [esc_prot])
    esc_prot.unlink()

    # Frontier commit is preserved while dominated non-frontier dir is pruned
    repro_base = ReproQuadruple(
        code_commit_hash=_COMMIT_1,
        harness_commit_hash=_HARNESS_1,
        eval_manifest_sha256=_HEX64_A,
        config_sha256=_HEX64_B,
    )
    ledger.record_experiment(
        EvalReport(
            track_id=TrackId.TRACK_A,
            benchmark_id="ci_mock_a",
            island_id="island-0",
            primary_score=0.90,
            effective_fps=20.0,
            peak_vram_mb=512.0,
            vram_scope="cpu_mock_zero",
            valid=True,
            applied_constraints_sha256=_HEX64_A,
            repro=repro_base,
        ),
        axis_id="prompt_harness",
    )
    ledger.upsert_fsm_state(
        FsmStateRecord(
            track_id=TrackId.TRACK_A,
            status="IDLE",
            active_harness_commit=_HARNESS_1,
            anchor_code_commit=_COMMIT_2,
        )
    )
    (runs_dir / _COMMIT_1).mkdir()
    (runs_dir / _COMMIT_2).mkdir()
    (runs_dir / _COMMIT_3).mkdir()
    pruned = ledger.prune_non_frontier_artifacts(ws, [])
    assert (runs_dir / _COMMIT_1).is_dir()
    assert (runs_dir / _COMMIT_2).is_dir()
    assert not (runs_dir / _COMMIT_3).exists()
    assert set(pruned) == {runs_dir / "dominated_run", runs_dir / _COMMIT_3}


# ---------------------------------------------------------------------------
# Class 4: R-M1-COST & R-M4-EGRESS
# ---------------------------------------------------------------------------


def test_class4_api_router_blocks_key_in_url_query_and_redacts_http_errors(
    tmp_path: Path,
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    openai_key = _dyn_openai_key()
    anthropic_key = "sk-" + "ant-" + ("Z9y8X7w6" * 3)
    seen_requests: list[httpx.Request] = []

    def ok_handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        if "anthropic" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "content": [{"type": "text", "text": '{"ok": true}'}],
                    "usage": {"input_tokens": 10, "output_tokens": 5},
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"ok": true}'}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    router = ApiRouter(
        system_config=_make_system_config(ws),
        pricing_config=_make_pricing_config(),
        cost_store=_RecordingCostStore(),
        api_keys={"openai": openai_key, "anthropic": anthropic_key},
        transport=httpx.MockTransport(ok_handler),
        base_urls={
            "openai": "https://openai.example.invalid/v1",
            "anthropic": "https://anthropic.example.invalid/v1",
        },
    )
    out_openai = router.complete_json(model="gpt-redteam", system_prompt="s", user_prompt="u")
    assert out_openai["ok"] is True
    out_anthropic = router.complete_json(
        model="claude-redteam", system_prompt="s", user_prompt="u"
    )
    assert out_anthropic["ok"] is True
    for req in seen_requests:
        assert not req.url.query
        assert openai_key not in str(req.url)
        assert anthropic_key not in str(req.url)

    # URL redactor strips query API keys & embedded credentials
    query_secret_url = f"https://api.example.invalid/v1/chat?api_key={openai_key}&token=abc123"
    assert openai_key not in redact_url(query_secret_url)
    assert "abc123" not in redact_text(query_secret_url)

    # Smuggled query/userinfo in base_urls must be rejected fail-closed before HTTP dispatch
    dispatched: list[httpx.Request] = []

    def _record_dispatch(req: httpx.Request) -> httpx.Response:
        dispatched.append(req)
        return httpx.Response(200)

    smuggled_userinfo_url = "https://" + "user" + ":" + "supersecret" + "@openai.example.invalid/v1"
    for bad_base in (
        f"https://openai.example.invalid/v1?api_key={openai_key}",
        smuggled_userinfo_url,
    ):
        smuggle_router = ApiRouter(
            system_config=_make_system_config(ws),
            pricing_config=_make_pricing_config(),
            cost_store=_RecordingCostStore(),
            api_keys={"openai": openai_key},
            transport=httpx.MockTransport(_record_dispatch),
            base_urls={"openai": bad_base},
        )
        with pytest.raises((CloudEgressPrivacyError, RsiBaseError)):
            smuggle_router.complete_json(model="gpt-redteam", system_prompt="s", user_prompt="u")
    assert dispatched == []

    # HTTP error echoing secrets/host paths must be redacted in raised exception
    def err_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(
            f"failed with key={openai_key} at {_dyn_host_path()} via {query_secret_url}",
            request=request,
        )

    err_router = ApiRouter(
        system_config=_make_system_config(ws, max_http_retries=0),
        pricing_config=_make_pricing_config(),
        cost_store=_RecordingCostStore(),
        api_keys={"openai": openai_key},
        transport=httpx.MockTransport(err_handler),
        base_urls={"openai": "https://openai.example.invalid/v1"},
    )
    with pytest.raises(RsiBaseError) as exc_info:
        err_router.complete_json(model="gpt-redteam", system_prompt="s", user_prompt="u")
    assert openai_key not in str(exc_info.value)
    assert contains_sensitive_data(str(exc_info.value)) == []


def test_class4_malformed_http_200_billed_first_and_cannot_penetrate_dual_budgets(
    tmp_path: Path,
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    openai_key = _dyn_openai_key()

    # Case A: Run budget blocks schema retry after malformed HTTP 200 consumes budget
    run_calls = 0

    def malformed_handler(request: httpx.Request) -> httpx.Response:
        nonlocal run_calls
        _ = request
        run_calls += 1
        return httpx.Response(200, content=b"not-valid-json-at-all")

    store_run = _RecordingCostStore()
    router_run = ApiRouter(
        system_config=_make_system_config(
            ws,
            daily_budget_usd=100.0,
            run_budget_usd=0.30,
            max_schema_retries=3,
        ),
        pricing_config=_make_pricing_config(),
        cost_store=store_run,
        api_keys={"openai": openai_key},
        transport=httpx.MockTransport(malformed_handler),
        base_urls={"openai": "https://openai.example.invalid/v1"},
    )
    with pytest.raises(BudgetExceededError):
        router_run.complete_json(
            model="gpt-redteam",
            system_prompt="s",
            user_prompt="u",
            max_output_tokens=100,
        )
    assert run_calls == 1
    assert len(store_run.records) == 1
    assert store_run.records[0].usage_estimated is True
    assert store_run.records[0].cost_usd > 0.0
    assert router_run.get_run_spent_usd() == pytest.approx(store_run.records[0].cost_usd)

    # Case B: Daily budget blocks 429 retry when daily spent reaches cap
    daily_calls = 0

    def retry_429_handler(request: httpx.Request) -> httpx.Response:
        nonlocal daily_calls
        _ = request
        daily_calls += 1
        store_daily.daily_total += 0.50
        return httpx.Response(429, text="rate limited")

    store_daily = _RecordingCostStore(initial_daily=0.30)
    router_daily = ApiRouter(
        system_config=_make_system_config(
            ws,
            daily_budget_usd=1.0,
            run_budget_usd=10.0,
            max_http_retries=3,
        ),
        pricing_config=_make_pricing_config(),
        cost_store=store_daily,
        api_keys={"openai": openai_key},
        transport=httpx.MockTransport(retry_429_handler),
        base_urls={"openai": "https://openai.example.invalid/v1"},
    )
    with pytest.raises(BudgetExceededError):
        router_daily.complete_json(
            model="gpt-redteam",
            system_prompt="s",
            user_prompt="u",
            max_output_tokens=100,
        )
    assert daily_calls == 1


@pytest.mark.skipif(os.name != "posix", reason="POSIX process-group grandchild PID check")
def test_class4_zombie_child_process_tree_killed_on_timeout(tmp_path: Path) -> None:
    pid_file = tmp_path / "grandchild.pid"
    child_script = tmp_path / "spawn_tree.py"
    child_script.write_text(
        "import pathlib, subprocess, sys, time\n"
        f"pid_file = pathlib.Path({str(pid_file)!r})\n"
        'sub = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])\n'
        "pid_file.write_text(str(sub.pid), encoding='utf-8')\n"
        "time.sleep(60)\n",
        encoding="utf-8",
    )

    monitor = HardwareMonitor()
    tel = monitor.measure_subprocess(
        [sys.executable, "-B", str(child_script)],
        cwd=tmp_path,
        env=dict(os.environ),
        timeout_sec=0.35,
        poll_interval_sec=0.05,
        sample_count=1,
        use_nvml=False,
    )
    assert tel.timed_out is True
    assert tel.exit_code != 0
    if pid_file.is_file():
        grandchild_pid = int(pid_file.read_text(encoding="utf-8").strip())
        with pytest.raises(ProcessLookupError):
            os.kill(grandchild_pid, 0)

    # Also verify direct terminate_process_tree kills a live session leader + grandchild
    pid_file2 = tmp_path / "grandchild2.pid"
    child_script2 = tmp_path / "spawn_tree2.py"
    child_script2.write_text(
        "import pathlib, subprocess, sys, time\n"
        f"pid_file = pathlib.Path({str(pid_file2)!r})\n"
        'sub = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])\n'
        "pid_file.write_text(str(sub.pid), encoding='utf-8')\n"
        "time.sleep(60)\n",
        encoding="utf-8",
    )
    proc = subprocess.Popen(
        [sys.executable, "-B", str(child_script2)],
        cwd=tmp_path,
        start_new_session=True,
    )
    try:
        for _ in range(40):
            if pid_file2.is_file() and pid_file2.read_text(encoding="utf-8").strip():
                break
            import time

            time.sleep(0.05)
        gc_pid = int(pid_file2.read_text(encoding="utf-8").strip())
        terminate_process_tree(proc)
        assert proc.poll() is not None
        with pytest.raises(ProcessLookupError):
            os.kill(gc_pid, 0)
    finally:
        if proc.poll() is None:
            terminate_process_tree(proc)


def test_class4_cloud_planner_blocks_raw_samples_truth_pii_and_url_query_secrets(
    tmp_path: Path,
) -> None:
    class _SpyRouter:
        def __init__(self) -> None:
            self.calls = 0

        def complete_json(
            self,
            *,
            model: str,
            system_prompt: str,
            user_prompt: str,
            max_output_tokens: int | None = None,
            call_kind: str = "planner",
        ) -> dict[str, object]:
            _ = (model, system_prompt, user_prompt, max_output_tokens, call_kind)
            self.calls += 1
            return {}

        def get_run_spent_usd(self) -> float:
            return 0.0

    spy = _SpyRouter()
    planner = CloudPlanner(api_router=spy, model="mock-coding")
    clean_slice = FailureSliceSummary(
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        total_samples=10,
        error_buckets={"format_miss": 3},
        avg_primary_score=0.7,
        notes="aggregated bucket metrics only",
    )

    bad_payloads = [
        "raw_sample: what is in the image?",
        "sample_text = 'stop sign'",
        "sample_id: s_001",
        "ground_truth: yes",
        "expected_answer: three cars",
        "eval_readonly/datasets/ci_mock_truth.jsonl",
        "data:image/png;base64,iVBORw0KGgo=",
        "binary\x00nul",
        _dyn_openai_key(),
        _dyn_pem_key(),
        _dyn_host_path(),
        _dyn_rfc1918_ip(),
        _dyn_loopback_proxy_url(),
        _dyn_cn_mobile(),
        _dyn_cn_id_18(),
        _dyn_wechat_id(),
        _dyn_non_whitelist_email(),
        # URL query API key without sk- prefix
        "https://proxy.example.invalid/v1?api_" + "key=" + "custom_unprefixed_" + "secret_987654",
    ]

    for payload in bad_payloads:
        with pytest.raises(CloudEgressPrivacyError):
            planner.propose_edit(
                track_id=TrackId.TRACK_A,
                benchmark_id="ci_mock_a",
                axis_id="prompt_harness",
                parent_commit=_COMMIT_1,
                allowed_files=["tracks/track_a_llm/local_harness.py"],
                file_contents={"tracks/track_a_llm/local_harness.py": payload},
                slice_summary=clean_slice,
                retrieved_triplets=[],
                harness_files={},
            )

    assert spy.calls == 0
    _ = tmp_path


# ---------------------------------------------------------------------------
# Class 5: R-PRIV-1..5 + full Git history & 100% MIT / Apache-2.0
# ---------------------------------------------------------------------------


def test_class5_audit_privacy_blocks_git_symlinks_bad_trailers_and_runtime_antiexamples(
    tmp_path: Path,
) -> None:
    repo = _init_git_repo(tmp_path / "priv_repo", {"README.md": "clean start\n"})

    # 1. Symlink (120000) staged & committed
    target = tmp_path / "external_target.txt"
    target.write_text("outside", encoding="utf-8")
    sym = repo / "sneaky_link.txt"
    sym.symlink_to(target)
    _git(repo, "add", "sneaky_link.txt")
    staged_res = run_privacy_audit(repo, "staged")
    assert staged_res.passed is False
    assert any(f.rule_id == "R-PRIV-4" for f in staged_res.findings)

    _git(repo, "commit", "-m", "add symlink")
    all_sym_res = run_privacy_audit(repo, "all")
    assert all_sym_res.passed is False
    assert any(f.rule_id == "R-PRIV-4" for f in all_sym_res.findings)
    _git(repo, "rm", "sneaky_link.txt")
    _git(repo, "commit", "-m", "remove symlink")

    # 2. Non-whitelisted Co-Authored-By trailer & bad git user.email
    bad_email = _dyn_non_whitelist_email()
    assert is_allowed_email(bad_email) is False
    (repo / "note.txt").write_text("hello\n", encoding="utf-8")
    _git(repo, "add", "note.txt")
    _git(
        repo,
        "commit",
        "-m",
        f"feat: clean body\n\nCo-Authored-By: External Dev <{bad_email}>",
    )
    range_res = run_privacy_audit(repo, "commit_range", commit_range="HEAD~1..HEAD")
    assert range_res.passed is False
    assert any(f.rule_id == "R-PRIV-3" for f in range_res.findings)

    # 3. Dynamically constructed R-PRIV-1 / R-PRIV-2 / R-PRIV-4 / R-PRIV-5 violations
    (repo / "leaks.txt").write_text(
        "\n".join(
            [
                f"k={_dyn_openai_key()}",
                _dyn_pem_key(),
                f"path1={_dyn_host_path()}",
                f"path2={_dyn_win_path()}",
                f"ip={_dyn_rfc1918_ip()}",
                f"proxy={_dyn_loopback_proxy_url()}",
                f"mob={_dyn_cn_mobile()}",
                f"id={_dyn_cn_id_18()}",
                f"wx={_dyn_wechat_id()}",
                f"mail={bad_email}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (repo / "model.pt").write_bytes(b"weights")
    (repo / ".env").write_text("SECRET=1\n", encoding="utf-8")
    (repo / "bad_marker.py").write_text(
        "X = 1  # " + "privacy-audit: " + "regex-def\n",
        encoding="utf-8",
    )
    all_leaks_res = run_privacy_audit(repo, "all")
    assert all_leaks_res.passed is False
    found_rules = {f.rule_id for f in all_leaks_res.findings}
    assert {"R-PRIV-1", "R-PRIV-2", "R-PRIV-4", "R-PRIV-5"}.issubset(found_rules)


def test_class5_real_repo_full_git_history_and_working_tree_privacy_clean() -> None:
    history_res = run_privacy_audit(_REPO_ROOT, "commit_range", commit_range="HEAD")
    assert history_res.passed is True
    assert history_res.findings == ()
    assert history_res.scanned_count > 0

    all_res = run_privacy_audit(_REPO_ROOT, "all")
    assert all_res.passed is True
    assert all_res.findings == ()
    assert all_res.scanned_count >= 140


def test_class5_mit_apache2_license_purity_and_zero_banned_frameworks() -> None:
    pyproject = tomllib.loads((_REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = pyproject["project"]
    lic = project["license"]
    lic_text = lic["text"] if isinstance(lic, dict) else str(lic)
    assert lic_text in {"MIT", "Apache-2.0"}

    dep_strings: list[str] = [str(d) for d in project.get("dependencies", [])]
    for vals in project.get("optional-dependencies", {}).values():
        dep_strings.extend(str(d) for d in vals)
    for vals in pyproject.get("dependency-groups", {}).values():
        dep_strings.extend(str(d) for d in vals)

    banned_pkgs = {
        "ultralytics",
        "langchain",
        "langgraph",
        "crewai",
        "autogen",
        "llama-index",
        "llama_index",
    }
    copyleft_tokens = ("gpl", "agpl", "lgpl", "sspl", "busl")
    for dep in dep_strings:
        lowered = dep.lower()
        assert not any(pkg in lowered for pkg in banned_pkgs)
        assert not any(tok in lowered for tok in copyleft_tokens)

    notices_text = (_REPO_ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "MIT" in notices_text and "Apache-2.0" in notices_text
    assert "ultralytics" not in notices_text.lower() or "prohibited" in notices_text.lower()

    ref_files = sorted((_REPO_ROOT / "docs" / "references").glob("*.md"))
    assert len(ref_files) == 6
    for ref_file in ref_files:
        ref_text = ref_file.read_text(encoding="utf-8")
        assert "MIT" in ref_text or "Apache-2.0" in ref_text
        for line in ref_text.splitlines():
            if "SPDX" in line or "License" in line:
                assert not any(
                    tok in line.lower()
                    for tok in ("agpl", "lgpl", "sspl", "busl", "gpl-3", "gpl-2")
                )

    for folder in ("src", "tracks", "eval_readonly", "scripts"):
        for py_file in sorted((_REPO_ROOT / folder).rglob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0].lower()
                        assert top not in banned_pkgs
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top = node.module.split(".")[0].lower()
                    assert top not in banned_pkgs
