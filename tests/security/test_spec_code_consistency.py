"""MS9 automated spec-to-code, five-layer AST, Protocol, and registry consistency tests."""

from __future__ import annotations

import ast
import inspect
import io
import re
import subprocess
import sys
import tokenize
import tomllib
from pathlib import Path, PurePosixPath
from typing import Any, Protocol

from scripts.audit_consistency import (
    FILE_MILESTONE_REGISTRY,
    AuditFinding,
    run_consistency_audit,
)
from src.contracts import exceptions as contract_exceptions
from src.contracts.interfaces.s1_outer import (
    ApiRouterProtocol,
    HarnessRegistryProtocol,
    MetaEvolverProtocol,
    PlannerProtocol,
)
from src.contracts.interfaces.s2_knowledge import (
    DiffSanitizerProtocol,
    GenealogyParserProtocol,
    KnowledgeRetrieverProtocol,
)
from src.contracts.interfaces.s3_orchestrator import (
    IslandRatchetProtocol,
    PatchEngineProtocol,
    SchedulerProtocol,
)
from src.contracts.interfaces.s4_track_a import TrackARunnerProtocol
from src.contracts.interfaces.s5_track_b import TrackBRunnerProtocol
from src.contracts.interfaces.s6_runtime import (
    CostStoreProtocol,
    HardwareMonitorProtocol,
    JudgeAdapterProtocol,
    LedgerProtocol,
    SandboxRunnerProtocol,
)
from src.contracts.schemas.common import TrackId
from src.contracts.schemas.config import (
    load_extrapolation_bench_config,
    load_pricing_config,
    load_system_config,
    load_track_schedule_config,
)
from src.knowledge_engine.diff_sanitizer import DiffSanitizer
from src.knowledge_engine.genealogy_parser import GenealogyParser
from src.knowledge_engine.retriever import KnowledgeRetriever
from src.orchestrator.island_ratchet import IslandRatchet
from src.orchestrator.patch_engine import (
    PatchEngine,
    _find_py_marker_lines,
    _validate_py_ast,
)
from src.orchestrator.scheduler import OrchestratorScheduler
from src.outer.api_router import ApiRouter
from src.outer.harness_registry import HarnessRegistry
from src.outer.meta_evolver import MetaEvolver
from src.outer.planner import CloudPlanner
from src.runtime.hardware_monitor import HardwareMonitor
from src.runtime.judge_adapter import JudgeAdapter
from src.runtime.ledger import SqliteLedger
from src.runtime.sandbox_runner import SandboxRunner, verify_eval_manifest

REPO_ROOT: Path = Path(__file__).resolve().parents[2]
_EXPECTED_MILESTONE_COUNTS: dict[str, int] = {
    "ms0": 29,
    "ms1": 23,
    "ms2": 17,
    "ms3": 6,
    "ms4": 14,
    "ms5": 9,
    "ms6": 17,
    "ms7": 17,
    "ms8": 1,
    "ms9": 2,
    "ms10": 1,
    "ms11": 15,
    "ms12": 26,
    "ms13": 8,
    "ms15": 8,
    "ms16": 2,
}
_BANNED_FRAMEWORKS: frozenset[str] = frozenset(
    {
        "langchain",
        "langgraph",
        "crewai",
        "autogen",
        "llama_index",
        "llama-index",
    }
)
_COPYLEFT_RE = re.compile(
    r"\b(?:AGPL|GPL|LGPL|SSPL|BUSL)(?:-[0-9]+(?:\.[0-9]+)?(?:-only|-or-later)?)?\b",
    re.IGNORECASE,
)
_PROHIBITION_HINT_RE = re.compile(
    r"(?:\b(?:prohibit\w*|forbid\w*|block\w*|reject\w*|ban\w*|never|zero)\b"
    r"|严禁|禁止|禁用|不允许|不含|零)",
    re.IGNORECASE,
)
_ALLOWED_LICENSE_RE = re.compile(r"\b(?:MIT|Apache-2\.0)\b")
_BANNED_MARKERS_RE = re.compile(
    r"\b(?:" + "TO" + "DO|" + "FIX" + "ME|" + "TB" + "D|" + "PLACE" + "HOLDER)\b"
)
_L0_ALLOWED_THIRD_PARTY: frozenset[str] = frozenset({"pydantic", "pydantic_settings", "yaml"})
_L2_SUBSYSTEMS: frozenset[str] = frozenset(
    {"outer", "knowledge_engine", "orchestrator", "runtime"}
)
_REDTEAM_REL_PATH = "tests/security/test_redteam_guardrails.py"


def _milestone_num(stage: str) -> int:
    return int(stage[2:])


def _iter_code_py_files() -> list[tuple[str, Path]]:
    results: list[tuple[str, Path]] = []
    for root_name in ("src", "tracks", "eval_readonly", "scripts"):
        base = REPO_ROOT / root_name
        for path in sorted(base.rglob("*.py")):
            if path.is_file() and not path.is_symlink() and "__pycache__" not in path.parts:
                results.append((path.relative_to(REPO_ROOT).as_posix(), path))
    return results


def _iter_all_py_files_including_tests() -> list[tuple[str, Path]]:
    results = _iter_code_py_files()
    tests_dir = REPO_ROOT / "tests"
    for path in sorted(tests_dir.rglob("*.py")):
        if path.is_file() and not path.is_symlink() and "__pycache__" not in path.parts:
            results.append((path.relative_to(REPO_ROOT).as_posix(), path))
    return results


def _resolve_import_modules(
    rel_path: str,
    node: ast.Import | ast.ImportFrom,
) -> list[tuple[str, int]]:
    if isinstance(node, ast.Import):
        return [(alias.name, 0) for alias in node.names]
    level = node.level
    if level == 0:
        return [(node.module or "", 0)]
    parts = list(PurePosixPath(rel_path).parts[:-1])
    up = level - 1
    if up > len(parts):
        return [("<escaped_relative_root>", level)]
    base_parts = parts[: len(parts) - up] if up > 0 else parts
    if node.module:
        return [(".".join([*base_parts, *node.module.split(".")]), level)]
    return [
        (".".join([*base_parts, alias.name]) if base_parts else alias.name, level)
        for alias in node.names
    ]


def _git_lines(*args: str) -> list[str]:
    proc = subprocess.run(
        ["git", *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        return []
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def _active_stage_and_prefixes() -> tuple[str, tuple[str, ...]]:
    branch = (_git_lines("rev-parse", "--abbrev-ref", "HEAD") or [""])[0]
    if branch == "feat/milestone-10":
        return "ms10", ("tests/integration/", "PROGRESS.md")
    if branch == "feat/milestone-11":
        return "ms11", (
            "README.md",
            "README.en.md",
            "PROJECT_READINESS_REPORT.md",
            "docs/assets/",
            "scripts/generate_readme_diagrams.py",
            "PROGRESS.md",
        )
    if branch == "feat/milestone-12":
        stage = "ms12" if (REPO_ROOT / "src" / "api" / "app.py").is_file() else "ms11"
        return stage, (
            "pyproject.toml",
            "uv.lock",
            ".env.example",
            ".gitignore",
            ".gitattributes",
            "AGENTS.md",
            "THIRD_PARTY_NOTICES.md",
            "docs/",
            "scripts/",
            "src/contracts/",
            "src/runtime/ledger.py",
            "src/api/",
            "src/cli.py",
            "tests/",
            "PROGRESS.md",
        )
    if branch == "feat/milestone-13":
        return "ms13", (
            "THIRD_PARTY_NOTICES.md",
            "frontend/",
            "docs/",
            "scripts/",
            "tests/",
            "PROGRESS.md",
        )
    if branch == "feat/milestone-14":
        return "ms14", (
            "THIRD_PARTY_NOTICES.md",
            "frontend/",
            "docs/",
            "tests/",
            "PROGRESS.md",
        )
    if branch == "feat/milestone-15":
        return "ms15", (
            ".dockerignore",
            "docker-compose.yml",
            "docker-compose.gpu.yml",
            "THIRD_PARTY_NOTICES.md",
            "deploy/",
            "scripts/",
            "tests/",
            "PROGRESS.md",
        )
    if branch == "feat/milestone-16":
        return "ms16", (
            ".github/workflows/ci.yml",
            "tests/unit/test_ci_workflows.py",
            "tests/security/test_spec_code_consistency.py",
            "docs/FRONTEND_INTEGRATION.md",
            "docs/FRONTEND_INTEGRATION.en.md",
            "README.md",
            "README.en.md",
            "PROJECT_READINESS_REPORT.md",
            "PROGRESS.md",
            "THIRD_PARTY_NOTICES.md",
        )
    if branch == "feat/post-release-ps1":
        return "ms11", (
            "LICENSE",
            ".github/",
            "Dockerfile.sandbox",
            "scripts/audit_consistency.py",
            "src/",
            "tracks/",
            "tests/",
            "README.md",
            "README.en.md",
            "PROGRESS.md",
            "PROJECT_READINESS_REPORT.md",
            "docs/",
        )
    if branch == "feat/post-release-ps2a-local-cli":
        return "ms11", (
            "pyproject.toml",
            ".env.example",
            "configs/",
            "docs/SPEC_MODULES.md",
            "PROGRESS.md",
            "scripts/",
            "src/",
            "tests/",
        )
    if branch == "feat/post-release-ps2b-live-verified":
        return "ms11", (
            "configs/",
            "docs/",
            "PROGRESS.md",
            "PROJECT_READINESS_REPORT.md",
            "README.md",
            "README.en.md",
            "scripts/",
            "src/",
            "tests/",
            "tracks/",
        )
    return "ms9", ("tests/security/", "PROGRESS.md")


def _current_stage() -> str:
    stage, _ = _active_stage_and_prefixes()
    if stage == "ms9":
        if (REPO_ROOT / "tests" / "unit" / "test_ci_workflows.py").is_file():
            return "ms16"
        if (REPO_ROOT / "scripts" / "smoke_deploy_check.py").is_file():
            return "ms15"
        if (REPO_ROOT / "scripts" / "run_e2e_stack.py").is_file():
            return "ms13"
        if (REPO_ROOT / "src" / "api" / "app.py").is_file():
            return "ms12"
        if (REPO_ROOT / "scripts" / "generate_readme_diagrams.py").is_file():
            return "ms11"
        if (REPO_ROOT / "tests" / "integration" / "test_e2e_four_loops.py").is_file():
            return "ms10"
    return stage


def _extract_protocol_methods(proto_cls: type[Any]) -> list[str]:
    methods: list[str] = []
    seen: set[str] = set()
    for base in proto_cls.__mro__:
        if base in {Protocol, object} or base.__name__ == "Generic":
            continue
        for name, value in base.__dict__.items():
            if name.startswith("_") or name in seen:
                continue
            if callable(value):
                seen.add(name)
                methods.append(name)
    return sorted(methods)


def _is_only_pending_redteam_finding(finding: AuditFinding) -> bool:
    return finding.rule_id == "R-AUDIT-4" and _REDTEAM_REL_PATH in (
        finding.file_path,
        finding.message,
    )


def test_r_audit_1_2_3_5_6_zero_findings_across_repository() -> None:
    """Verify R-AUDIT-1, 2, 3, 5, and 6 produce zero findings at stage ms9."""
    result = run_consistency_audit(REPO_ROOT, stage="ms9", base_ref=None)
    enforced_rules = {"R-AUDIT-1", "R-AUDIT-2", "R-AUDIT-3", "R-AUDIT-5", "R-AUDIT-6"}
    blocking = [f for f in result.findings if f.rule_id in enforced_rules]
    assert blocking == [], f"Unexpected consistency findings: {blocking}"


def test_r_audit_1_independent_ast_no_stubs_or_banned_markers() -> None:
    """Independently verify zero stubs or banned markers across registered code Python files."""
    code_files = _iter_code_py_files()
    current_stage = _current_stage()
    actual_code_paths = {rel_path for rel_path, _ in code_files}
    expected_code_paths = {
        path
        for path, ms in FILE_MILESTONE_REGISTRY.items()
        if path.startswith(("src/", "tracks/", "eval_readonly/", "scripts/"))
        and path.endswith(".py")
        and _milestone_num(ms) <= _milestone_num(current_stage)
    }
    assert expected_code_paths <= actual_code_paths
    for rel_path in actual_code_paths:
        assert rel_path in FILE_MILESTONE_REGISTRY, f"Unregistered code file: {rel_path}"
        assert _milestone_num(FILE_MILESTONE_REGISTRY[rel_path]) <= (
            _milestone_num(current_stage) + 1
        )

    for rel_path, file_path in code_files:
        source = file_path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=rel_path)

        # Verify comments and docstrings have zero banned uppercase markers.
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
        for tok in tokens:
            if tok.type == tokenize.COMMENT:
                assert not _BANNED_MARKERS_RE.search(tok.string), (
                    f"Banned marker in comment of {rel_path}:{tok.start[0]}"
                )

        containers: list[ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef] = [
            tree
        ]
        for node in ast.walk(tree):
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                containers.append(node)
        for container in containers:
            doc = ast.get_docstring(container, clean=False)
            if doc is not None:
                assert not _BANNED_MARKERS_RE.search(doc), (
                    f"Banned marker in docstring of {rel_path}"
                )

        # Verify zero concrete function/method stubs outside Protocol/abstractmethod/exceptions.
        if rel_path.endswith("__init__.py") and source.strip() == "":
            continue

        def _assert_no_stubs(
            fn: ast.FunctionDef | ast.AsyncFunctionDef,
            cur_rel_path: str = rel_path,
        ) -> None:
            decs = {
                (
                    d.func.id
                    if isinstance(d, ast.Call) and isinstance(d.func, ast.Name)
                    else getattr(d, "id", "")
                )
                for d in fn.decorator_list
            }
            if decs & {"overload", "abstractmethod"}:
                return
            for sub in ast.walk(fn):
                assert not isinstance(sub, ast.Pass), f"Stub pass in {cur_rel_path}:{fn.name}"
                assert not (
                    isinstance(sub, ast.Expr)
                    and isinstance(sub.value, ast.Constant)
                    and sub.value.value is Ellipsis
                ), f"Stub ellipsis in {cur_rel_path}:{fn.name}"
                if isinstance(sub, ast.Raise) and sub.exc is not None:
                    target = sub.exc.func if isinstance(sub.exc, ast.Call) else sub.exc
                    if isinstance(target, ast.Name):
                        assert target.id != "NotImplementedError", (
                            f"Stub NotImplementedError in {cur_rel_path}:{fn.name}"
                        )

        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                _assert_no_stubs(node)
            elif isinstance(node, ast.ClassDef):
                base_names = {
                    b.id if isinstance(b, ast.Name) else getattr(b, "attr", "")
                    for b in node.bases
                }
                if "Protocol" in base_names or any(
                    b.endswith(("Error", "Exception")) for b in base_names
                ):
                    continue
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        _assert_no_stubs(item)


def test_r_audit_3_independent_test_assertions_and_no_tautologies() -> None:
    """Verify every test_* function under tests/ has real assertions and zero tautologies."""
    tests_dir = REPO_ROOT / "tests"
    test_files = sorted(
        p for p in tests_dir.rglob("*.py") if p.is_file() and "__pycache__" not in p.parts
    )
    assert len(test_files) >= 16

    for test_path in test_files:
        rel_path = test_path.relative_to(REPO_ROOT).as_posix()
        tree = ast.parse(test_path.read_text(encoding="utf-8"), filename=rel_path)
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not node.name.startswith("test_"):
                continue
            has_assert_or_raises = False
            for child in ast.walk(node):
                if isinstance(child, ast.Assert):
                    has_assert_or_raises = True
                    if isinstance(child.test, ast.Constant):
                        assert child.test.value is not True, (
                            f"Tautological `assert True` in {rel_path}:{node.name}"
                        )
                    if (
                        isinstance(child.test, ast.Compare)
                        and len(child.test.ops) == 1
                        and isinstance(child.test.ops[0], (ast.Eq, ast.Is))
                    ):
                        assert ast.dump(child.test.left) != ast.dump(
                            child.test.comparators[0]
                        ), f"Self-comparison tautology in {rel_path}:{node.name}"
                elif isinstance(child, ast.Call):
                    func = child.func
                    if (
                        isinstance(func, ast.Attribute)
                        and isinstance(func.value, ast.Name)
                        and func.value.id == "pytest"
                        and func.attr in {"raises", "warns", "fail"}
                    ) or (isinstance(func, ast.Name) and func.id == "raises"):
                        has_assert_or_raises = True
            assert has_assert_or_raises, f"{rel_path}:{node.name} lacks assert or pytest.raises"


def test_r_audit_4_paths_cli_subcommands_and_evolve_pairing() -> None:
    """Verify R-AUDIT-4 path parity, CLI subcommands in src/cli.py, and EVOLVE-BLOCK pairing."""
    raw_stage, prefixes = _active_stage_and_prefixes()
    is_milestone_branch = raw_stage != "ms9"
    stage = raw_stage if is_milestone_branch else _current_stage()
    result = run_consistency_audit(
        REPO_ROOT,
        stage=stage,
        base_ref="main",
        allowed_prefixes=prefixes if is_milestone_branch else (),
        deviation_log=REPO_ROOT / "PROGRESS.md",
    )
    r4_findings = [f for f in result.findings if f.rule_id == "R-AUDIT-4"]
    non_r7_errors = [
        f for f in result.findings if f.severity == "error" and f.rule_id != "R-AUDIT-7"
    ]

    if (REPO_ROOT / _REDTEAM_REL_PATH).exists():
        assert r4_findings == [], f"Unexpected R-AUDIT-4 findings: {r4_findings}"
        assert non_r7_errors == [], f"Unexpected consistency errors: {non_r7_errors}"
        if is_milestone_branch:
            assert result.passed
            assert result.error_count == 0
    else:
        unexpected = [f for f in r4_findings if not _is_only_pending_redteam_finding(f)]
        assert unexpected == [], f"Unexpected R-AUDIT-4 findings: {unexpected}"

    cli_tree = ast.parse((REPO_ROOT / "src" / "cli.py").read_text(encoding="utf-8"))
    app_commands: set[str] = set()
    for node in cli_tree.body:
        if isinstance(node, ast.FunctionDef):
            for dec in node.decorator_list:
                if (
                    isinstance(dec, ast.Call)
                    and isinstance(dec.func, ast.Attribute)
                    and isinstance(dec.func.value, ast.Name)
                    and dec.func.value.id == "app"
                    and dec.func.attr == "command"
                ):
                    app_commands.add(node.name)
    if _milestone_num(stage) >= 12:
        assert app_commands == {
            "verify",
            "ingest",
            "baseline",
            "run",
            "report",
            "serve",
            "export_openapi",
        }
    else:
        assert app_commands == {"verify", "ingest", "baseline", "run", "report"}


def test_r_audit_5_mit_apache_license_and_copyleft_guard() -> None:
    """Verify MIT/Apache-2.0 compliance and zero copyleft/ultralytics in pyproject and READMEs."""
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["license"] == {"text": "MIT"}

    for rel_doc in ("README.md", "README.en.md"):
        doc = REPO_ROOT / rel_doc
        if not doc.is_file():
            continue
        text = doc.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), 1):
            if _PROHIBITION_HINT_RE.search(line):
                continue
            assert not _COPYLEFT_RE.search(line), f"Copyleft match in {doc.name}:{lineno}"
            assert not re.search(r"\bultralytics\b", line, re.IGNORECASE), (
                f"ultralytics match in {doc.name}:{lineno}"
            )


def test_r_audit_7_stage_range_lock_and_deviation_log() -> None:
    """Verify R-AUDIT-7 stage range lock passes against main with PROGRESS.md deviation log."""
    raw_stage, prefixes = _active_stage_and_prefixes()
    if raw_stage == "ms9":
        # Outside a feat/milestone-* branch (e.g. post-MS16 maintenance on main),
        # milestone-scoped R-AUDIT-7 range locks are not active.
        return
    result = run_consistency_audit(
        REPO_ROOT,
        stage=raw_stage,
        base_ref="main",
        allowed_prefixes=prefixes,
        deviation_log=REPO_ROOT / "PROGRESS.md",
    )
    r7_findings = [f for f in result.findings if f.rule_id == "R-AUDIT-7"]
    assert r7_findings == [], f"R-AUDIT-7 findings: {r7_findings}"


def test_five_layer_unidirectional_ast_dependency_boundaries() -> None:
    """Verify exact five-layer AST import isolation and pure-stdlib auditors (R-AUDIT-6)."""
    l0_files: list[str] = []
    l1_files: list[str] = []
    l2_counts: dict[str, int] = {sub: 0 for sub in _L2_SUBSYSTEMS}
    l3_track_a: list[str] = []
    l3_track_b: list[str] = []
    l3_baselines: list[str] = []

    for rel_path, file_path in _iter_code_py_files():
        tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=rel_path)
        imports = [
            (node.lineno, mod, level)
            for node in ast.walk(tree)
            if isinstance(node, (ast.Import, ast.ImportFrom))
            for mod, level in _resolve_import_modules(rel_path, node)
        ]

        if rel_path.startswith("src/contracts/"):
            l0_files.append(rel_path)
            for lineno, mod, _level in imports:
                top = mod.split(".")[0]
                assert not mod.startswith(
                    (
                        "src.outer",
                        "src.knowledge_engine",
                        "src.orchestrator",
                        "src.runtime",
                        "src.cli",
                        "scripts",
                        "tracks",
                        "eval_readonly",
                        "<escaped_relative_root>",
                    )
                ), f"L0 forbidden upward import {mod} in {rel_path}:{lineno}"
                assert (
                    top in sys.stdlib_module_names
                    or top in _L0_ALLOWED_THIRD_PARTY
                    or mod.startswith("src.contracts")
                ), f"L0 disallowed dependency {mod} in {rel_path}:{lineno}"

        elif rel_path.startswith("eval_readonly/judges/"):
            l1_files.append(rel_path)
            for lineno, mod, level in imports:
                top = mod.split(".")[0]
                assert level <= 1, f"L1 relative import level={level} > 1 in {rel_path}:{lineno}"
                assert top in sys.stdlib_module_names or (
                    mod == "eval_readonly.judges" or mod.startswith("eval_readonly.judges.")
                ), f"L1 non-stdlib import {mod} in {rel_path}:{lineno}"

        elif rel_path == "src/__init__.py":
            assert imports == [], f"Unexpected import in src/__init__.py: {imports}"

        elif rel_path.startswith("src/api/"):
            for lineno, mod, _level in imports:
                assert not mod.startswith(
                    ("scripts", "tracks", "eval_readonly", "src.cli", "<escaped_relative_root>")
                ), f"L4 src/api/ forbidden import {mod} in {rel_path}:{lineno}"

        elif rel_path.startswith("src/") and rel_path != "src/cli.py":
            subsys = PurePosixPath(rel_path).parts[1]
            assert subsys in _L2_SUBSYSTEMS
            l2_counts[subsys] += 1
            for lineno, mod, _level in imports:
                assert not mod.startswith(
                    (
                        "scripts",
                        "tracks",
                        "eval_readonly",
                        "src.cli",
                        "src.api",
                        "<escaped_relative_root>",
                    )
                ), f"L2 forbidden import {mod} in {rel_path}:{lineno}"
                if mod.startswith("src."):
                    target_sub = mod.split(".")[1]
                    assert target_sub in {"contracts", subsys}, (
                        f"L2 cross-subsystem import {mod} in {rel_path}:{lineno}"
                    )

        elif rel_path.startswith(("tracks/", "eval_readonly/baselines/")):
            if rel_path.startswith("tracks/track_a_llm/"):
                l3_track_a.append(rel_path)
            elif rel_path.startswith("tracks/track_b_vision/"):
                l3_track_b.append(rel_path)
            elif rel_path.startswith("eval_readonly/baselines/"):
                l3_baselines.append(rel_path)
            for lineno, mod, _level in imports:
                assert not mod.startswith(
                    ("src", "scripts", "eval_readonly.judges", "<escaped_relative_root>")
                ), f"L3 forbidden import {mod} in {rel_path}:{lineno}"

        elif rel_path == "src/cli.py":
            for lineno, mod, _level in imports:
                assert not mod.startswith(
                    ("scripts", "tracks", "eval_readonly", "<escaped_relative_root>")
                ), f"L4 src/cli.py forbidden import {mod} at line {lineno}"

        elif rel_path.startswith("scripts/"):
            for lineno, mod, level in imports:
                assert not mod.startswith(
                    ("tracks", "eval_readonly", "<escaped_relative_root>")
                ), f"L4 scripts/ forbidden import {mod} in {rel_path}:{lineno}"
                if rel_path in {
                    "scripts/audit_consistency.py",
                    "scripts/audit_privacy.py",
                    "scripts/run_e2e_stack.py",
                    "scripts/smoke_deploy_check.py",
                }:
                    top = mod.split(".")[0]
                    assert level == 0 and top in sys.stdlib_module_names, (
                        f"Auditor/runner {rel_path}:{lineno} non-stdlib import {mod}"
                    )

    assert len(l0_files) == 19
    assert len(l1_files) == 4
    assert l2_counts == {"outer": 6, "knowledge_engine": 4, "orchestrator": 4, "runtime": 5}
    assert len(l3_track_a) == 7
    assert len(l3_track_b) == 7
    assert len(l3_baselines) == 4
    assert set(l3_baselines) == {
        "eval_readonly/baselines/__init__.py",
        "eval_readonly/baselines/base_baseline.py",
        "eval_readonly/baselines/llm_baseline_runner.py",
        "eval_readonly/baselines/vision_baseline_runner.py",
    }

    # Verify L4 helper script SSOT reuses.
    verify_src = (REPO_ROOT / "scripts" / "verify_readonly_hash.py").read_text(encoding="utf-8")
    expected_verify_import = (
        "from src.runtime.sandbox_runner import verify_eval_manifest, write_eval_manifest"
    )
    assert expected_verify_import in verify_src
    export_src = (REPO_ROOT / "scripts" / "export_pareto_dashboard.py").read_text(encoding="utf-8")
    assert "from src.runtime.ledger import SqliteLedger, format_pareto_dashboard" in export_src


def test_151_file_registry_spec_parity_and_ms0_ms9_existence() -> None:
    """Verify FILE_MILESTONE_REGISTRY parity with SPEC_MODULES.md and 151-file baseline."""
    assert len(FILE_MILESTONE_REGISTRY) == 195
    actual_counts: dict[str, int] = {k: 0 for k in _EXPECTED_MILESTONE_COUNTS}
    for ms in FILE_MILESTONE_REGISTRY.values():
        actual_counts[ms] += 1
    assert actual_counts == _EXPECTED_MILESTONE_COUNTS
    assert sum(v for k, v in actual_counts.items() if _milestone_num(k) <= 11) == 151
    assert sum(actual_counts.values()) == 195

    spec_text = (REPO_ROOT / "docs" / "SPEC_MODULES.md").read_text(encoding="utf-8")
    in_sec6 = False
    parsed_spec_registry: dict[str, str] = {}
    for line in spec_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("## 6."):
            in_sec6 = True
            continue
        if in_sec6 and stripped.startswith("## "):
            break
        if not in_sec6 or not stripped.startswith("|"):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if len(cells) != 2 or cells[0].lower() == "path" or set(cells[0]) <= {":", "-", " "}:
            continue
        ms_match = re.fullmatch(r"`(ms\d+)`\s*\((\d+)\)", cells[1])
        assert ms_match is not None, f"Invalid milestone cell in SPEC_MODULES.md: {cells[1]!r}"
        ms_label, declared_count = ms_match.group(1), int(ms_match.group(2))
        paths = [p.strip().strip("`") for p in cells[0].split(",") if p.strip()]
        assert len(paths) == declared_count
        for p in paths:
            assert p not in parsed_spec_registry, f"Duplicate path in SPEC_MODULES.md: {p}"
            parsed_spec_registry[p] = ms_label

    assert parsed_spec_registry == FILE_MILESTONE_REGISTRY

    # Verify all ms0..ms8 (133) files exist on disk and in git ls-files.
    tracked_files = set(_git_lines("ls-files"))
    ms0_ms8_paths = [p for p, ms in FILE_MILESTONE_REGISTRY.items() if _milestone_num(ms) <= 8]
    assert len(ms0_ms8_paths) == 133
    for rel_path in ms0_ms8_paths:
        assert (REPO_ROOT / rel_path).is_file(), f"Missing ms0..ms8 file: {rel_path}"
        assert rel_path in tracked_files, f"Untracked ms0..ms8 file: {rel_path}"

    # Verify ms9 scope at runtime without failing if ms9 peer file is already present or pending.
    assert (REPO_ROOT / "tests" / "security" / "test_spec_code_consistency.py").is_file()
    if (REPO_ROOT / _REDTEAM_REL_PATH).is_file():
        ms0_ms9_paths = [p for p, ms in FILE_MILESTONE_REGISTRY.items() if _milestone_num(ms) <= 9]
        assert len(ms0_ms9_paths) == 135
        for rel_path in ms0_ms9_paths:
            assert (REPO_ROOT / rel_path).is_file(), f"Missing ms0..ms9 file: {rel_path}"

    # Verify future milestones (ms >= 13) are never falsely flagged as missing at stage ms11.
    res = run_consistency_audit(REPO_ROOT, stage="ms11", base_ref=None)
    future_paths = {p for p, ms in FILE_MILESTONE_REGISTRY.items() if _milestone_num(ms) >= 12}
    assert len(future_paths) == 44
    flagged_future = [
        f for f in res.findings if f.file_path in future_paths and f.rule_id != "R-AUDIT-7"
    ]
    assert flagged_future == []


def test_eval_manifest_matches_system_yaml_anchor() -> None:
    """Verify eval_readonly/integrity_manifest.sha256 matches configs/system.yaml anchor."""
    sys_cfg = load_system_config(REPO_ROOT / "configs" / "system.yaml")
    assert sys_cfg.eval_manifest_anchor_sha256 is not None
    assert len(sys_cfg.eval_manifest_anchor_sha256) == 64
    verified_anchor = verify_eval_manifest(
        REPO_ROOT,
        REPO_ROOT / sys_cfg.eval_manifest_path,
        sys_cfg.eval_manifest_anchor_sha256,
    )
    assert verified_anchor == sys_cfg.eval_manifest_anchor_sha256


def test_eleven_domain_exceptions_inheritance_and_exports() -> None:
    """Verify all 11 centralized domain exceptions exist, inherit RsiBaseError, and are exported."""
    expected_names = (
        "RsiBaseError",
        "PricingNotFoundError",
        "BudgetExceededError",
        "CloudEgressPrivacyError",
        "ReadOnlyViolationError",
        "IntegrityViolationError",
        "TemporalLeakageError",
        "MetaStateTransitionError",
        "MetaCooldownActiveError",
        "PatchValidationError",
        "SandboxExecutionError",
    )
    assert len(expected_names) == 11
    assert set(contract_exceptions.__all__) == set(expected_names)
    assert issubclass(contract_exceptions.RsiBaseError, Exception)
    for name in expected_names:
        exc_cls = getattr(contract_exceptions, name)
        assert issubclass(exc_cls, contract_exceptions.RsiBaseError)


def test_m1_m18_files_protocol_conformance_and_signature_parity(tmp_path: Path) -> None:
    """Verify M1-M18 file presence, Protocol isinstance conformance, and exact signature parity."""
    sys_cfg = load_system_config(REPO_ROOT / "configs" / "system.yaml")
    pricing_cfg = load_pricing_config(REPO_ROOT / "configs" / "pricing.yaml")
    sched_a = load_track_schedule_config(REPO_ROOT / "configs" / "schedule_track_a.yaml")
    bench_cfg = load_extrapolation_bench_config(REPO_ROOT / "configs" / "extrapolation_bench.yaml")

    ws_root = tmp_path / "workspace"
    ledger = SqliteLedger(ws_root / "ledger.sqlite")
    hw_monitor = HardwareMonitor()
    sandbox = SandboxRunner(sys_cfg, hardware_monitor=hw_monitor)
    judge = JudgeAdapter(sys_cfg, repo_root=REPO_ROOT)
    api_router = ApiRouter(sys_cfg, pricing_cfg, ledger)
    harness_reg = HarnessRegistry(ws_root, REPO_ROOT)
    ratchet = IslandRatchet(ws_root, REPO_ROOT)
    patch_engine = PatchEngine()
    meta_evolver = MetaEvolver(sys_cfg, ledger, harness_reg, ratchet)
    planner = CloudPlanner(api_router, model="mock-coding")
    parser = GenealogyParser()
    sanitizer = DiffSanitizer()
    retriever = KnowledgeRetriever(ws_root / "knowledge.sqlite")
    scheduler = OrchestratorScheduler(
        config=sys_cfg,
        schedule=sched_a,
        benchmarks=bench_cfg,
        repo_root=REPO_ROOT,
        ledger=ledger,
        ratchet=ratchet,
        patch_engine=patch_engine,
        sandbox_runner=sandbox,
        judge_adapter=judge,
        planner=planner,
        harness_registry=harness_reg,
        retriever=retriever,
        mock=True,
    )

    l2_bindings: list[tuple[object, type[Any], type[Any]]] = [
        (api_router, ApiRouter, ApiRouterProtocol),
        (harness_reg, HarnessRegistry, HarnessRegistryProtocol),
        (meta_evolver, MetaEvolver, MetaEvolverProtocol),
        (planner, CloudPlanner, PlannerProtocol),
        (parser, GenealogyParser, GenealogyParserProtocol),
        (sanitizer, DiffSanitizer, DiffSanitizerProtocol),
        (retriever, KnowledgeRetriever, KnowledgeRetrieverProtocol),
        (scheduler, OrchestratorScheduler, SchedulerProtocol),
        (patch_engine, PatchEngine, PatchEngineProtocol),
        (ratchet, IslandRatchet, IslandRatchetProtocol),
        (hw_monitor, HardwareMonitor, HardwareMonitorProtocol),
        (sandbox, SandboxRunner, SandboxRunnerProtocol),
        (judge, JudgeAdapter, JudgeAdapterProtocol),
        (ledger, SqliteLedger, CostStoreProtocol),
        (ledger, SqliteLedger, LedgerProtocol),
    ]

    for instance, concrete_cls, proto_cls in l2_bindings:
        assert isinstance(instance, proto_cls), (
            f"{concrete_cls.__name__} instance failed isinstance(..., {proto_cls.__name__})"
        )
        for method_name in _extract_protocol_methods(proto_cls):
            assert hasattr(concrete_cls, method_name)
            proto_sig = inspect.signature(getattr(proto_cls, method_name))
            impl_sig = inspect.signature(getattr(concrete_cls, method_name))
            proto_params = list(proto_sig.parameters.values())
            impl_params = list(impl_sig.parameters.values())
            assert [p.name for p in impl_params] == [p.name for p in proto_params], (
                f"{concrete_cls.__name__}.{method_name} param names mismatch"
            )
            assert [p.kind for p in impl_params] == [p.kind for p in proto_params], (
                f"{concrete_cls.__name__}.{method_name} param kinds mismatch"
            )
            assert [
                p.default is inspect.Parameter.empty for p in impl_params
            ] == [
                p.default is inspect.Parameter.empty for p in proto_params
            ], f"{concrete_cls.__name__}.{method_name} defaults presence mismatch"

    # Verify M11-M15 Track A / Track B concrete symbols and M17 pure-stdlib judges.
    from eval_readonly.judges import pareto_scorer, track_a_judge, track_b_judge
    from tracks.track_a_llm import (
        data_flywheel,
        infra_config,
        local_harness,
        proxy_arch,
        train_lora,
    )
    from tracks.track_a_llm import runner as track_a_runner
    from tracks.track_b_vision import (
        data_augment,
        export_and_kernel,
        loss_and_optim,
        model_blocks,
        train_vision,
    )
    from tracks.track_b_vision import runner as track_b_runner

    assert hasattr(local_harness, "HarnessConfig")
    assert hasattr(data_flywheel, "FlywheelRecipe")
    assert hasattr(train_lora, "LoraTrainRecipe")
    assert hasattr(proxy_arch, "ProxyArchConfig")
    assert hasattr(proxy_arch, "ProxyAttentionMixer")
    assert hasattr(infra_config, "InfraRecipe")
    assert hasattr(data_augment, "AugmentRecipe")
    assert hasattr(model_blocks, "VisionBlockConfig")
    assert hasattr(model_blocks, "DepthwiseMixBlock")
    assert hasattr(loss_and_optim, "LossAndOptimConfig")
    assert hasattr(train_vision, "TrainRecipe")
    assert hasattr(export_and_kernel, "KernelRecipe")
    assert hasattr(export_and_kernel, "decode_and_calibrate_boxes")
    assert hasattr(pareto_scorer, "canonicalize_constraints")
    assert hasattr(pareto_scorer, "is_pareto_dominated")
    assert hasattr(pareto_scorer, "non_dominated_indices")
    assert hasattr(track_a_judge, "main")
    assert hasattr(track_b_judge, "main")

    # Verify Two-Phase CLI parser options match TrackARunnerProtocol / TrackBRunnerProtocol intent.
    required_cli_flags = {
        "--phase",
        "--expected-root",
        "--artifact-out",
        "--artifact-in",
        "--train-data",
        "--slices",
        "--inputs",
        "--output",
        "--mock",
    }
    for mod in (track_a_runner, track_b_runner):
        parser_obj = mod._build_parser()
        opt_strings = {opt for action in parser_obj._actions for opt in action.option_strings}
        assert required_cli_flags <= opt_strings
    assert TrackARunnerProtocol is not None and TrackBRunnerProtocol is not None


def test_track_schedules_evolve_blocks_and_immutable_runners() -> None:
    """Verify schedule_track_{a,b}.yaml alignment, EVOLVE-BLOCK pairing, and R-M9-AST purity."""
    sched_a = load_track_schedule_config(REPO_ROOT / "configs" / "schedule_track_a.yaml")
    sched_b = load_track_schedule_config(REPO_ROOT / "configs" / "schedule_track_b.yaml")

    assert sched_a.track_id == TrackId.TRACK_A
    assert [(a.axis_id, list(a.mutable_files)) for a in sched_a.axes] == [
        (
            "harness_prompt",
            ["tracks/track_a_llm/local_prompt.md", "tracks/track_a_llm/local_harness.py"],
        ),
        (
            "data_train_arch",
            [
                "tracks/track_a_llm/data_flywheel.py",
                "tracks/track_a_llm/train_lora.py",
                "tracks/track_a_llm/proxy_arch.py",
            ],
        ),
        ("infra", ["tracks/track_a_llm/infra_config.py"]),
    ]
    assert sched_b.track_id == TrackId.TRACK_B
    assert [(a.axis_id, list(a.mutable_files)) for a in sched_b.axes] == [
        ("data_augment", ["tracks/track_b_vision/data_augment.py"]),
        (
            "model_and_loss",
            [
                "tracks/track_b_vision/model_blocks.py",
                "tracks/track_b_vision/loss_and_optim.py",
                "tracks/track_b_vision/train_vision.py",
            ],
        ),
        ("export_and_kernel", ["tracks/track_b_vision/export_and_kernel.py"]),
    ]

    all_mutable_a = [p for ax in sched_a.axes for p in ax.mutable_files]
    all_mutable_b = [p for ax in sched_b.axes for p in ax.mutable_files]
    assert all(FILE_MILESTONE_REGISTRY[p] == "ms7" for p in all_mutable_a)
    assert all(FILE_MILESTONE_REGISTRY[p] == "ms6" for p in all_mutable_b)

    engine = PatchEngine()
    for rel_path in all_mutable_a + all_mutable_b:
        full_path = REPO_ROOT / rel_path
        assert full_path.is_file()
        text = full_path.read_text(encoding="utf-8")
        if rel_path.endswith(".md"):
            start_ln, end_ln = engine._find_md_markers(text)
            assert 1 <= start_ln < end_ln
        else:
            start_ln, end_ln = _find_py_marker_lines(text)
            assert 1 <= start_ln < end_ln
            _validate_py_ast(text, start_ln, end_ln)
            lines = text.splitlines(keepends=True)
            evolve_body = "".join(lines[start_ln : end_ln - 1])
            prepared = engine._prepare_py_source(text, evolve_body, full_path)
            assert prepared == text

    # Immutable runner invariants.
    for runner_rel in ("tracks/track_a_llm/runner.py", "tracks/track_b_vision/runner.py"):
        assert runner_rel not in all_mutable_a
        assert runner_rel not in all_mutable_b
        runner_src = (REPO_ROOT / runner_rel).read_text(encoding="utf-8")
        tokens = tokenize.generate_tokens(io.StringIO(runner_src).readline)
        for tok in tokens:
            if tok.type == tokenize.COMMENT:
                assert tok.string.strip() not in {"# EVOLVE-BLOCK-START", "# EVOLVE-BLOCK-END"}


def test_progress_deviation_log_audit_exemptions_and_banned_packages() -> None:
    """Verify PROGRESS.md Scope Deviation Log, exemption scopes, and zero banned packages."""
    progress_text = (REPO_ROOT / "PROGRESS.md").read_text(encoding="utf-8")
    in_section = False
    rows: list[tuple[str, str, str, str]] = []
    for line in progress_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            in_section = stripped == "## Scope Deviation Log"
            continue
        if not in_section or not stripped.startswith("|"):
            continue
        cells = [c.strip().strip("`").strip() for c in stripped.strip("|").split("|")]
        if len(cells) < 4 or cells[0].lower() == "milestone" or set(cells[0]) <= {":", "-", " "}:
            continue
        rows.append((cells[0], cells[1], cells[2], cells[3]))

    assert len(rows) >= 4
    for milestone, dev_file_path, defect_id, reason in rows:
        assert re.fullmatch(r"ms(0|[1-9]|1[0-6])", milestone) is not None
        assert re.fullmatch(r"DEF-(?:MS|PS)\d+-\d+", defect_id) is not None
        assert (REPO_ROOT / dev_file_path).exists(), f"Missing deviation file {dev_file_path}"
        assert len(reason) > 0

    # Zero unused-arg audit-ignore exemptions in code files; regex-def marker restricted.
    audit_ignore_re = re.compile(r"audit:\s*" + r"ignore")
    regex_def_re = re.compile(r"privacy-audit:\s*" + r"regex-def")
    allowed_regex_def_files = {"scripts/audit_privacy.py", "src/contracts/redactor.py"}

    for rel_path, file_path in _iter_code_py_files():
        text = file_path.read_text(encoding="utf-8")
        assert not audit_ignore_re.search(text), f"Unapproved audit ignore in {rel_path}"
        for lineno, line in enumerate(text.splitlines(), 1):
            if regex_def_re.search(line):
                assert rel_path in allowed_regex_def_files, (
                    f"Disallowed regex-def marker in {rel_path}:{lineno}"
                )

    # Zero banned frameworks, ultralytics, or copyleft in pyproject.toml, uv.lock, and AST imports.
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dep_strings: list[str] = []
    dep_strings.extend(str(d) for d in pyproject["project"].get("dependencies", []))
    for vals in pyproject["project"].get("optional-dependencies", {}).values():
        dep_strings.extend(str(d) for d in vals)
    for vals in pyproject.get("dependency-groups", {}).values():
        dep_strings.extend(str(d) for d in vals)

    for dep in dep_strings:
        dep_low = dep.lower()
        assert "ultralytics" not in dep_low
        assert not _COPYLEFT_RE.search(dep)
        assert not any(
            dep_low.startswith((fw, fw.replace("_", "-"))) for fw in _BANNED_FRAMEWORKS
        ), f"Banned framework in pyproject.toml: {dep}"

    uv_lock = tomllib.loads((REPO_ROOT / "uv.lock").read_text(encoding="utf-8"))
    for pkg in uv_lock.get("package", []):
        pkg_name = str(pkg.get("name", "")).lower()
        assert "ultralytics" not in pkg_name
        assert pkg_name not in _BANNED_FRAMEWORKS and not pkg_name.startswith("langchain"), (
            f"Banned package in uv.lock: {pkg_name}"
        )

    for rel_path, file_path in _iter_all_py_files_including_tests():
        tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=rel_path)
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for mod, _level in _resolve_import_modules(rel_path, node):
                    top = mod.split(".")[0]
                    assert top != "ultralytics", f"Forbidden ultralytics import in {rel_path}"
                    assert top not in _BANNED_FRAMEWORKS and not top.startswith("langchain_"), (
                        f"Forbidden framework import {mod} in {rel_path}"
                    )


def test_openapi_ssot_zero_drift_and_api_l4_isolation() -> None:
    """Lock docs/openapi.json byte-for-byte against create_app().openapi() and enforce L4 bounds."""
    import json

    from scripts.export_openapi import main as export_openapi_main
    from src.api.app import create_app
    from src.api.config import ApiConfig
    from src.api.openapi_export import check_openapi_file, export_openapi_json

    openapi_path = REPO_ROOT / "docs" / "openapi.json"
    assert openapi_path.is_file()
    raw_bytes = openapi_path.read_bytes()
    assert b"\r" not in raw_bytes, "docs/openapi.json must use LF line endings"
    assert raw_bytes.endswith(b"\n"), "docs/openapi.json must end with LF"

    expected_json = export_openapi_json(repo_root=REPO_ROOT)
    assert raw_bytes == expected_json.encode("utf-8"), (
        "docs/openapi.json drifted from create_app().openapi()"
    )
    assert check_openapi_file(openapi_path, repo_root=REPO_ROOT) is True
    assert export_openapi_main(["--check", str(openapi_path), "--repo-root", str(REPO_ROOT)]) == 0

    live_schema = create_app(ApiConfig(repo_root=REPO_ROOT, enable_docs=False)).openapi()
    assert json.loads(raw_bytes.decode("utf-8")) == live_schema
    assert live_schema["servers"] == [{"url": "/"}]

    # Enforce L4 src/api/ isolation and L0-L3 zero src.api imports
    for rel_path, file_path in _iter_code_py_files():
        tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=rel_path)
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            for mod, _level in _resolve_import_modules(rel_path, node):
                if rel_path.startswith("src/api/"):
                    assert not mod.startswith(
                        ("tracks", "eval_readonly", "scripts", "src.cli")
                    ), f"Forbidden L4 src/api import {mod} in {rel_path}:{node.lineno}"
                elif rel_path.startswith(
                    (
                        "src/contracts/",
                        "src/outer/",
                        "src/knowledge_engine/",
                        "src/orchestrator/",
                        "src/runtime/",
                        "tracks/",
                        "eval_readonly/",
                    )
                ):
                    assert not mod.startswith("src.api"), (
                        f"L0-L3 forbidden src.api import {mod} in {rel_path}:{node.lineno}"
                    )

