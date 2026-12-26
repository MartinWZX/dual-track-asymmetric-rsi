from __future__ import annotations

import argparse
import ast
import io
import json
import re
import subprocess
import sys
import tokenize
import tomllib
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from typing import Literal

AuditSeverity = Literal["error", "warning"]


@dataclass(frozen=True, slots=True)
class AuditFinding:
    rule_id: str
    severity: AuditSeverity
    file_path: str
    line: int | None
    message: str


@dataclass(frozen=True, slots=True)
class AuditResult:
    passed: bool
    stage: str
    findings: tuple[AuditFinding, ...]
    error_count: int
    warning_count: int


FILE_MILESTONE_REGISTRY: dict[str, str] = {
    # ms0 (29)
    ".env.example": "ms0",
    ".gitattributes": "ms0",
    ".gitignore": "ms0",
    "AGENTS.md": "ms0",
    "PROGRESS.md": "ms0",
    "pyproject.toml": "ms0",
    "uv.lock": "ms0",
    ".githooks/pre-commit": "ms0",
    ".githooks/pre-push": "ms0",
    ".agents/roles/a0_orchestrator.md": "ms0",
    ".agents/roles/a1_oss_scout.md": "ms0",
    ".agents/roles/a2_code_builder.md": "ms0",
    ".agents/roles/a3_independent_qa.md": "ms0",
    ".agents/roles/a4_spec_reviewer.md": "ms0",
    ".agents/roles/a5_redteam_privacy.md": "ms0",
    ".agents/roles/a6_tech_writer.md": "ms0",
    "docs/SPEC_MODULES.md": "ms0",
    "docs/MILESTONE_PLAYBOOK.md": "ms0",
    "src/__init__.py": "ms0",
    "tracks/__init__.py": "ms0",
    "eval_readonly/__init__.py": "ms0",
    "scripts/__init__.py": "ms0",
    "scripts/audit_consistency.py": "ms0",
    "scripts/audit_privacy.py": "ms0",
    "tests/__init__.py": "ms0",
    "tests/unit/__init__.py": "ms0",
    "tests/unit/test_audit_and_privacy.py": "ms0",
    "tests/security/__init__.py": "ms0",
    "tests/integration/__init__.py": "ms0",
    # ms1 (23)
    "configs/system.yaml": "ms1",
    "configs/pricing.yaml": "ms1",
    "configs/schedule_track_a.yaml": "ms1",
    "configs/schedule_track_b.yaml": "ms1",
    "configs/extrapolation_bench.yaml": "ms1",
    "configs/external_repos.yaml": "ms1",
    "src/contracts/__init__.py": "ms1",
    "src/contracts/exceptions.py": "ms1",
    "src/contracts/redactor.py": "ms1",
    "src/contracts/schemas/__init__.py": "ms1",
    "src/contracts/schemas/common.py": "ms1",
    "src/contracts/schemas/config.py": "ms1",
    "src/contracts/schemas/evolution_diff.py": "ms1",
    "src/contracts/schemas/external_repo.py": "ms1",
    "src/contracts/schemas/hypothesis.py": "ms1",
    "src/contracts/schemas/eval_report.py": "ms1",
    "src/contracts/schemas/meta_review.py": "ms1",
    "src/contracts/interfaces/__init__.py": "ms1",
    "src/contracts/interfaces/s1_outer.py": "ms1",
    "src/contracts/interfaces/s2_knowledge.py": "ms1",
    "src/contracts/interfaces/s3_orchestrator.py": "ms1",
    "src/contracts/interfaces/s4_track_a.py": "ms1",
    "src/contracts/interfaces/s5_track_b.py": "ms1",
    "src/contracts/interfaces/s6_runtime.py": "ms1",
    "tests/unit/test_contracts_and_config.py": "ms1",
    # ms2 (17)
    "src/runtime/__init__.py": "ms2",
    "src/runtime/hardware_monitor.py": "ms2",
    "src/runtime/sandbox_runner.py": "ms2",
    "src/runtime/judge_adapter.py": "ms2",
    "src/runtime/ledger.py": "ms2",
    "src/runtime/external_repo_adapter.py": "ms2",
    "eval_readonly/integrity_manifest.sha256": "ms2",
    "eval_readonly/judges/__init__.py": "ms2",
    "eval_readonly/judges/pareto_scorer.py": "ms2",
    "eval_readonly/judges/track_a_judge.py": "ms2",
    "eval_readonly/judges/track_b_judge.py": "ms2",
    "eval_readonly/baselines/__init__.py": "ms2",
    "eval_readonly/baselines/base_baseline.py": "ms2",
    "eval_readonly/datasets/ci_mock_inputs.jsonl": "ms2",
    "eval_readonly/datasets/ci_mock_truth.jsonl": "ms2",
    "scripts/verify_readonly_hash.py": "ms2",
    "tests/unit/test_s6_runtime_and_judge.py": "ms2",
    "tests/security/test_s6_tamper.py": "ms2",
    # ms3 (6)
    "src/orchestrator/__init__.py": "ms3",
    "src/orchestrator/scheduler.py": "ms3",
    "src/orchestrator/patch_engine.py": "ms3",
    "src/orchestrator/island_ratchet.py": "ms3",
    "tests/unit/test_s3_orchestrator.py": "ms3",
    "tests/security/test_s3_patch_escape.py": "ms3",
    # ms4 (14)
    "harnesses/shared/constitution.md": "ms4",
    "harnesses/shared/output_contract.md": "ms4",
    "harnesses/track_a_llm/system_prompt.md": "ms4",
    "harnesses/track_a_llm/skills/prompt_harness_tuning.md": "ms4",
    "harnesses/track_a_llm/skills/data_training_arch_tuning.md": "ms4",
    "harnesses/track_b_vision/system_prompt.md": "ms4",
    "harnesses/track_b_vision/skills/arch_loss_tuning.md": "ms4",
    "harnesses/track_b_vision/skills/data_training_tuning.md": "ms4",
    "src/outer/__init__.py": "ms4",
    "src/outer/api_router.py": "ms4",
    "src/outer/harness_registry.py": "ms4",
    "src/outer/meta_evolver.py": "ms4",
    "src/outer/planner.py": "ms4",
    "tests/unit/test_s1_outer_and_meta.py": "ms4",
    # ms5 (9)
    "knowledge/seed_lineages/llm_lineage_seed.json": "ms5",
    "knowledge/seed_lineages/vision_lineage_seed.json": "ms5",
    "src/knowledge_engine/__init__.py": "ms5",
    "src/knowledge_engine/genealogy_parser.py": "ms5",
    "src/knowledge_engine/diff_sanitizer.py": "ms5",
    "src/knowledge_engine/retriever.py": "ms5",
    "scripts/ingest_lineage.py": "ms5",
    "tests/unit/test_s2_knowledge_engine.py": "ms5",
    "tests/security/test_s2_temporal_leakage.py": "ms5",
    # ms6 (17)
    "docs/POC_VALIDATION_REPORT.md": "ms6",
    "tracks/track_b_vision/__init__.py": "ms6",
    "tracks/track_b_vision/runner.py": "ms6",
    "tracks/track_b_vision/data_augment.py": "ms6",
    "tracks/track_b_vision/model_blocks.py": "ms6",
    "tracks/track_b_vision/loss_and_optim.py": "ms6",
    "tracks/track_b_vision/train_vision.py": "ms6",
    "eval_readonly/baselines/vision_baseline_runner.py": "ms6",
    "eval_readonly/datasets/ood_bench_vision_inputs.jsonl": "ms6",
    "eval_readonly/datasets/ood_bench_vision_truth.jsonl": "ms6",
    "eval_readonly/datasets/lineage_bench_vision_inputs.jsonl": "ms6",
    "eval_readonly/datasets/lineage_bench_vision_truth.jsonl": "ms6",
    "scripts/smoke_live_check.py": "ms6",
    "scripts/poc_vertical_slice.py": "ms6",
    "tests/unit/test_s5_track_b.py": "ms6",
    "tests/unit/test_smoke_and_poc_mock.py": "ms6",
    # ms7 (17)
    "src/cli.py": "ms7",
    "tracks/track_a_llm/__init__.py": "ms7",
    "tracks/track_a_llm/runner.py": "ms7",
    "tracks/track_a_llm/local_prompt.md": "ms7",
    "tracks/track_a_llm/local_harness.py": "ms7",
    "tracks/track_a_llm/data_flywheel.py": "ms7",
    "tracks/track_a_llm/train_lora.py": "ms7",
    "tracks/track_a_llm/proxy_arch.py": "ms7",
    "tracks/track_a_llm/loss_and_optim.py": "ms7",
    "eval_readonly/baselines/llm_baseline_runner.py": "ms7",
    "eval_readonly/datasets/ood_bench_llm_inputs.jsonl": "ms7",
    "eval_readonly/datasets/ood_bench_llm_truth.jsonl": "ms7",
    "eval_readonly/datasets/lineage_bench_llm_inputs.jsonl": "ms7",
    "eval_readonly/datasets/lineage_bench_llm_truth.jsonl": "ms7",
    "scripts/export_pareto_dashboard.py": "ms7",
    "tests/unit/test_s4_track_a.py": "ms7",
    "tests/unit/test_cli_wiring.py": "ms7",
    # ms8 (1)
    "tests/unit/test_m1_m18_edge_matrix.py": "ms8",
    # ms9 (2)
    "tests/security/test_redteam_guardrails.py": "ms9",
    "tests/security/test_spec_code_consistency.py": "ms9",
    # ms10 (1)
    "tests/integration/test_e2e_four_loops.py": "ms10",
    # ms11 (11)
    "LICENSE": "ms11",
    ".github/workflows/ci.yml": "ms11",
    "Dockerfile.sandbox": "ms11",
    "README.md": "ms11",
    "README.en.md": "ms11",
    "PROJECT_READINESS_REPORT.md": "ms11",
    "docs/assets/architecture_overview.svg": "ms11",
    "docs/assets/four_loops_workflow.svg": "ms11",
    "docs/assets/permission_boundaries.svg": "ms11",
    "scripts/generate_readme_diagrams.py": "ms11",
    "tests/unit/test_ps1_docker_and_coverage.py": "ms11",
    "src/contracts/process_utils.py": "ms11",
    "src/outer/local_cli_provider.py": "ms11",
    "tests/unit/test_ps2a_local_cli_and_env.py": "ms11",
    "tests/unit/test_ps2b_gpu_hardware.py": "ms11",
    # ms12 (26)
    "THIRD_PARTY_NOTICES.md": "ms12",
    "docs/API_DISCOVERY_REPORT.md": "ms12",
    "docs/API_SPEC.md": "ms12",
    "docs/openapi.json": "ms12",
    "docs/references/api_reference_analysis.md": "ms12",
    "src/contracts/schemas/api.py": "ms12",
    "src/api/__init__.py": "ms12",
    "src/api/config.py": "ms12",
    "src/api/security.py": "ms12",
    "src/api/middleware.py": "ms12",
    "src/api/job_store.py": "ms12",
    "src/api/job_manager.py": "ms12",
    "src/api/sse.py": "ms12",
    "src/api/dependencies.py": "ms12",
    "src/api/app.py": "ms12",
    "src/api/openapi_export.py": "ms12",
    "src/api/routers/__init__.py": "ms12",
    "src/api/routers/system.py": "ms12",
    "src/api/routers/knowledge.py": "ms12",
    "src/api/routers/tracks.py": "ms12",
    "src/api/routers/ledger.py": "ms12",
    "src/api/routers/meta.py": "ms12",
    "src/api/routers/jobs.py": "ms12",
    "src/api/routers/external_repos.py": "ms12",
    "scripts/export_openapi.py": "ms12",
    "tests/unit/test_api_infra_and_jobs.py": "ms12",
    "tests/unit/test_api_routers.py": "ms12",
    # ms13 (8)
    "scripts/run_e2e_stack.py": "ms13",
    "tests/security/test_api_security.py": "ms13",
    "tests/integration/test_api_e2e.py": "ms13",
    "docs/FRONTEND_INTEGRATION.md": "ms13",
    "docs/FRONTEND_INTEGRATION.en.md": "ms13",
    "docs/FRONTEND_SPEC.md": "ms13",
    "docs/UI_DESIGN_SPEC.md": "ms13",
    "docs/references/frontend_reference_analysis.md": "ms13",
    # ms15 (8)
    ".dockerignore": "ms15",
    "docker-compose.yml": "ms15",
    "docker-compose.gpu.yml": "ms15",
    "deploy/Dockerfile.api": "ms15",
    "deploy/Dockerfile.web": "ms15",
    "deploy/nginx.conf": "ms15",
    "scripts/smoke_deploy_check.py": "ms15",
    "tests/unit/test_deploy_configs.py": "ms15",
    # ms16 (2; .github/workflows/ci.yml is already registered in ms11; start.sh added in PS3)
    "tests/unit/test_ci_workflows.py": "ms16",
    "tests/unit/test_external_repo_adapter.py": "ms16",
    "start.sh": "ms16",
}

FRONTEND_PREFIX_MILESTONE_REGISTRY: dict[str, str] = {
    "frontend/package.json": "ms13",
    "frontend/package-lock.json": "ms13",
    "frontend/tsconfig.json": "ms13",
    "frontend/vite.config.ts": "ms13",
    "frontend/index.html": "ms13",
    "frontend/.env.example": "ms13",
    "frontend/scripts/sync_api_types.mjs": "ms13",
    "frontend/src/": "ms13",
    "frontend/tests/setup.ts": "ms13",
    "frontend/tests/unit/": "ms13",
    "frontend/playwright.config.ts": "ms14",
    "frontend/e2e/": "ms14",
    "frontend/tests/security/": "ms14",
    "frontend/tests/integration/": "ms14",
}

CLI_SUBCOMMAND_MILESTONE_REGISTRY: dict[str, str] = {
    "serve": "ms12",
}

RUNTIME_AND_IGNORED_WHITELIST: frozenset[str] = frozenset(
    {
        "HANDOFF.md",
        ".env",
        ".agents/handoff/",
        "workspace/",
        ".worktrees/",
        "ledger.sqlite",
        "m16_telemetry.json",
        "predictions.jsonl",
        "artifact",
        "frontend/node_modules/",
        "frontend/dist/",
        "frontend/.env",
        "frontend/coverage/",
        "frontend/playwright-report/",
        "frontend/test-results/",
        "frontend/.playwright/",
    }
)

_KNOWN_TOP_DIRS: tuple[str, ...] = (
    "src/",
    "tracks/",
    "eval_readonly/",
    "scripts/",
    "configs/",
    "docs/",
    "harnesses/",
    "knowledge/",
    "tests/",
    "frontend/",
    "deploy/",
    ".agents/",
    ".githooks/",
    ".github/",
)

_EXACT_ROOT_FILES: frozenset[str] = frozenset(
    {
        "AGENTS.md",
        "LICENSE",
        "THIRD_PARTY_NOTICES.md",
        "Dockerfile.sandbox",
        ".dockerignore",
        "docker-compose.yml",
        "docker-compose.gpu.yml",
        "pyproject.toml",
        "uv.lock",
        "PROGRESS.md",
        "README.md",
        "README.en.md",
        "PROJECT_READINESS_REPORT.md",
        "HANDOFF.md",
        ".gitignore",
        ".gitattributes",
        ".env.example",
    }
)

_IGNORED_WALK_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "workspace",
        ".worktrees",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "node_modules",
        "dist",
        "coverage",
        "playwright-report",
        "test-results",
        ".playwright",
    }
)

_DERIVED_DIR_PREFIXES: frozenset[str] = frozenset(
    str(parent)
    for path in (*FILE_MILESTONE_REGISTRY, *FRONTEND_PREFIX_MILESTONE_REGISTRY)
    for parent in PurePosixPath(path.rstrip("/")).parents
    if str(parent) != "."
) | frozenset(
    entry.rstrip("/")
    for entry in FRONTEND_PREFIX_MILESTONE_REGISTRY
    if entry.endswith("/")
)

_BANNED_MARKERS_RE = re.compile(
    r"\b(?:" + r"TO" + r"DO|" + r"FIX" + r"ME|" + r"TB" + r"D|" + r"PLACE" + r"HOLDER)\b"
)
_AUDIT_IGNORE_ARG_RE = re.compile(r"#\s*audit:\s*ignore\[unused-arg\]\s+reason=\S+")
_MARKDOWN_LINK_RE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)|\[[^\]]*\]\(([^)]+)\)")
_RSI_SUBCMD_RE = re.compile(r"\brsi\s+([a-z][a-z0-9_-]*(?:/[a-z][a-z0-9_-]*)*)")
_COPYLEFT_RE = re.compile(
    r"\b(?:AGPL|GPL|LGPL|SSPL|BUSL)(?:-[0-9]+(?:\.[0-9]+)?(?:-only|-or-later)?)?\b",
    re.IGNORECASE,
)
_ALLOWED_LICENSE_RE = re.compile(r"\b(?:MIT|Apache-2\.0)\b")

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

_L0_ALLOWED_THIRD_PARTY: frozenset[str] = frozenset(
    {"pydantic", "pydantic_settings", "yaml"}
)

_L2_SUBSYSTEMS: frozenset[str] = frozenset(
    {"outer", "knowledge_engine", "orchestrator", "runtime"}
)

_REQUIRED_SVGS: tuple[str, ...] = (
    "docs/assets/architecture_overview.svg",
    "docs/assets/four_loops_workflow.svg",
    "docs/assets/permission_boundaries.svg",
)

_STOP_DELIMITERS: frozenset[str] = frozenset(
    " \t\r\n`'\"()[]|,;!?=\u3001\uff0c\u3002\uff1b\uff1a\uff08\uff09"
    "\u3010\u3011\u300a\u300b\u201c\u201d\u2018\u2019"
)

_DIRECT_DEP_ALLOWED_LICENSES: frozenset[str] = frozenset(
    {"MIT", "Apache-2.0", "BSD-3-Clause", "BSD-2-Clause", "ISC"}
)
_FRONTEND_TRANSITIVE_ALLOWED_LICENSES: frozenset[str] = (
    _DIRECT_DEP_ALLOWED_LICENSES
    | frozenset({"MPL-2.0", "0BSD", "CC-BY-4.0", "Unlicense", "CC0-1.0", "Python-2.0"})
)
_PURE_STDLIB_SCRIPTS: frozenset[str] = frozenset(
    {
        "scripts/audit_consistency.py",
        "scripts/audit_privacy.py",
        "scripts/run_e2e_stack.py",
        "scripts/smoke_deploy_check.py",
    }
)

_STAGE_RE = re.compile(r"^ms(0|[1-9]|1[0-6])$")


def _milestone_num(stage: str) -> int:
    if not _STAGE_RE.match(stage):
        raise ValueError(f"Invalid milestone stage: {stage!r}")
    return int(stage[2:])


def _is_ignored_rel(rel_path: str) -> bool:
    parts = PurePosixPath(rel_path).parts
    if any(part in _IGNORED_WALK_DIRS for part in parts):
        return True
    if rel_path == "HANDOFF.md" or rel_path.startswith(".agents/handoff/"):
        return True
    return rel_path == ".env"


def _iter_repo_files(repo_root: Path, suffixes: tuple[str, ...]) -> list[tuple[str, Path]]:
    results: list[tuple[str, Path]] = []
    if not repo_root.exists():
        return results
    for path in sorted(repo_root.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        rel_path = path.relative_to(repo_root).as_posix()
        if _is_ignored_rel(rel_path):
            continue
        if path.suffix in suffixes:
            results.append((rel_path, path))
    return results


def _iter_code_py_files(repo_root: Path) -> list[tuple[str, Path]]:
    targets = ("src", "tracks", "eval_readonly", "scripts")
    results: list[tuple[str, Path]] = []
    for root_dir in targets:
        base = repo_root / root_dir
        if not base.exists():
            continue
        for path in sorted(base.rglob("*.py")):
            if not path.is_file() or path.is_symlink():
                continue
            rel_path = path.relative_to(repo_root).as_posix()
            if _is_ignored_rel(rel_path):
                continue
            results.append((rel_path, path))
    return results


def _base_name(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _has_decorator(
    fn: ast.FunctionDef | ast.AsyncFunctionDef,
    names: frozenset[str],
) -> bool:
    for dec in fn.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        name = _base_name(target)
        if name in names:
            return True
    return False


def _collect_exception_classes(tree: ast.Module) -> set[str]:
    exc_classes: set[str] = {"BaseException", "Exception", "RsiBaseError"}
    class_defs = [node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)]
    changed = True
    while changed:
        changed = False
        for cls in class_defs:
            if cls.name in exc_classes:
                continue
            for base in cls.bases:
                bname = _base_name(base)
                if bname in exc_classes or (
                    bname is not None and bname.endswith(("Error", "Exception"))
                ):
                    exc_classes.add(cls.name)
                    changed = True
                    break
    return exc_classes


def _is_protocol_class(cls: ast.ClassDef) -> bool:
    return any(_base_name(base) == "Protocol" for base in cls.bases)


def _is_not_implemented_raise(node: ast.Raise) -> bool:
    if node.exc is None:
        return False
    exc = node.exc
    target = exc.func if isinstance(exc, ast.Call) else exc
    return _base_name(target) == "NotImplementedError"


def _extract_docstring_nodes(tree: ast.Module) -> list[tuple[int, str]]:
    docs: list[tuple[int, str]] = []
    containers: list[ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef] = [tree]
    for node in ast.walk(tree):
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            containers.append(node)
    for container in containers:
        if not container.body:
            continue
        first = container.body[0]
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            docs.append((first.lineno, first.value.value))
    return docs


def _strip_docstring_expr(body: list[ast.stmt]) -> list[ast.stmt]:
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        return body[1:]
    return body


def _check_stmt_stubs(
    stmts: list[ast.stmt],
    rel_path: str,
    exc_classes: set[str],
    findings: list[AuditFinding],
) -> None:
    for stmt in stmts:
        if isinstance(stmt, ast.Pass):
            findings.append(
                AuditFinding(
                    "R-AUDIT-1",
                    "error",
                    rel_path,
                    stmt.lineno,
                    "Disallowed `pass` stub inside concrete function",
                )
            )
        elif (
            isinstance(stmt, ast.Expr)
            and isinstance(stmt.value, ast.Constant)
            and stmt.value.value is Ellipsis
        ):
            findings.append(
                AuditFinding(
                    "R-AUDIT-1",
                    "error",
                    rel_path,
                    stmt.lineno,
                    "Disallowed `...` stub inside concrete function",
                )
            )
        elif isinstance(stmt, ast.Raise) and _is_not_implemented_raise(stmt):
            findings.append(
                AuditFinding(
                    "R-AUDIT-1",
                    "error",
                    rel_path,
                    stmt.lineno,
                    "Disallowed `raise NotImplementedError` inside concrete function",
                )
            )
        elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if not _has_decorator(stmt, frozenset({"overload", "abstractmethod"})):
                _check_stmt_stubs(
                    _strip_docstring_expr(stmt.body), rel_path, exc_classes, findings
                )
        elif isinstance(stmt, ast.ClassDef):
            if stmt.name not in exc_classes and not _is_protocol_class(stmt):
                _check_class_body_stubs(stmt, rel_path, exc_classes, findings)
        else:
            _check_nested_blocks(stmt, rel_path, exc_classes, findings)


def _check_nested_blocks(
    stmt: ast.stmt,
    rel_path: str,
    exc_classes: set[str],
    findings: list[AuditFinding],
) -> None:
    for field in ("body", "orelse", "finalbody"):
        child = getattr(stmt, field, None)
        if isinstance(child, list):
            _check_stmt_stubs(child, rel_path, exc_classes, findings)
    handlers = getattr(stmt, "handlers", None)
    if isinstance(handlers, list):
        for handler in handlers:
            if isinstance(handler, ast.ExceptHandler):
                _check_stmt_stubs(handler.body, rel_path, exc_classes, findings)
    cases = getattr(stmt, "cases", None)
    if isinstance(cases, list):
        for case in cases:
            if isinstance(case, ast.match_case):
                _check_stmt_stubs(case.body, rel_path, exc_classes, findings)


def _check_class_body_stubs(
    cls: ast.ClassDef,
    rel_path: str,
    exc_classes: set[str],
    findings: list[AuditFinding],
) -> None:
    for item in cls.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if not _has_decorator(item, frozenset({"overload", "abstractmethod"})):
                _check_stmt_stubs(
                    _strip_docstring_expr(item.body), rel_path, exc_classes, findings
                )
        elif (
            isinstance(item, ast.ClassDef)
            and item.name not in exc_classes
            and not _is_protocol_class(item)
        ):
            _check_class_body_stubs(item, rel_path, exc_classes, findings)


def _audit_r1_file(
    rel_path: str,
    source: str,
    tree: ast.Module,
    findings: list[AuditFinding],
) -> None:
    is_empty_init = rel_path.endswith("__init__.py") and source.strip() == ""
    if not is_empty_init:
        exc_classes = _collect_exception_classes(tree)
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if not _has_decorator(node, frozenset({"overload", "abstractmethod"})):
                    _check_stmt_stubs(
                        _strip_docstring_expr(node.body), rel_path, exc_classes, findings
                    )
            elif (
                isinstance(node, ast.ClassDef)
                and node.name not in exc_classes
                and not _is_protocol_class(node)
            ):
                _check_class_body_stubs(node, rel_path, exc_classes, findings)

    for doc_line, doc_text in _extract_docstring_nodes(tree):
        match = _BANNED_MARKERS_RE.search(doc_text)
        if match:
            findings.append(
                AuditFinding(
                    "R-AUDIT-1",
                    "error",
                    rel_path,
                    doc_line,
                    f"Banned uppercase marker {match.group(0)!r} in docstring",
                )
            )

    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except tokenize.TokenError as exc:
        findings.append(
            AuditFinding("R-AUDIT-1", "error", rel_path, None, f"Tokenize error: {exc}")
        )
        return

    for tok in tokens:
        if tok.type == tokenize.COMMENT:
            match = _BANNED_MARKERS_RE.search(tok.string)
            if match:
                findings.append(
                    AuditFinding(
                        "R-AUDIT-1",
                        "error",
                        rel_path,
                        tok.start[0],
                        f"Banned uppercase marker {match.group(0)!r} in comment",
                    )
                )


def _iter_fn_params(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.arg]:
    params: list[ast.arg] = list(fn.args.posonlyargs) + list(fn.args.args)
    if fn.args.vararg is not None:
        params.append(fn.args.vararg)
    params.extend(fn.args.kwonlyargs)
    if fn.args.kwarg is not None:
        params.append(fn.args.kwarg)
    return params


def _has_unused_arg_exemption(arg: ast.arg, fn_lineno: int, lines: list[str]) -> bool:
    start_idx = max(0, arg.lineno - 1)
    end_idx = min(len(lines), (arg.end_lineno or arg.lineno))
    for idx in range(start_idx, end_idx):
        if _AUDIT_IGNORE_ARG_RE.search(lines[idx]):
            return True
    return 1 <= fn_lineno <= len(lines) and bool(_AUDIT_IGNORE_ARG_RE.search(lines[fn_lineno - 1]))


def _collect_dummy_nodes(
    stmts: list[ast.stmt],
    param_names: set[str],
    exempt_names: set[str],
    rel_path: str,
    findings: list[AuditFinding],
    dummy_ids: set[int],
) -> None:
    for stmt in stmts:
        if (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
            and stmt.targets[0].id == "_"
            and isinstance(stmt.value, ast.Name)
            and stmt.value.id in param_names
        ):
            dummy_ids.add(id(stmt))
            if stmt.value.id not in exempt_names:
                findings.append(
                    AuditFinding(
                        "R-AUDIT-2",
                        "error",
                        rel_path,
                        stmt.lineno,
                        f"Dummy consumption `_ = {stmt.value.id}` for parameter",
                    )
                )
        elif (
            isinstance(stmt, ast.Expr)
            and isinstance(stmt.value, ast.Name)
            and stmt.value.id in param_names
        ):
            dummy_ids.add(id(stmt))
            if stmt.value.id not in exempt_names:
                findings.append(
                    AuditFinding(
                        "R-AUDIT-2",
                        "error",
                        rel_path,
                        stmt.lineno,
                        f"Dummy bare expression consumption `{stmt.value.id}`",
                    )
                )
        elif isinstance(stmt, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith)):
            for field in ("body", "orelse"):
                sub = getattr(stmt, field, None)
                if isinstance(sub, list):
                    _collect_dummy_nodes(
                        sub, param_names, exempt_names, rel_path, findings, dummy_ids
                    )
        elif isinstance(stmt, ast.Try):
            for field in ("body", "orelse", "finalbody"):
                sub = getattr(stmt, field, None)
                if isinstance(sub, list):
                    _collect_dummy_nodes(
                        sub, param_names, exempt_names, rel_path, findings, dummy_ids
                    )
            for handler in stmt.handlers:
                _collect_dummy_nodes(
                    handler.body, param_names, exempt_names, rel_path, findings, dummy_ids
                )
        elif isinstance(stmt, ast.Match):
            for case in stmt.cases:
                _collect_dummy_nodes(
                    case.body, param_names, exempt_names, rel_path, findings, dummy_ids
                )


def _collect_loaded_names(nodes: Sequence[ast.AST], dummy_ids: set[int]) -> set[str]:
    loaded: set[str] = set()
    stack: list[ast.AST] = list(nodes)
    while stack:
        cur = stack.pop()
        if id(cur) in dummy_ids:
            continue
        if isinstance(cur, ast.Name) and isinstance(cur.ctx, ast.Load):
            loaded.add(cur.id)
        for child in ast.iter_child_nodes(cur):
            stack.append(child)
    return loaded


def _audit_r2_function(
    fn: ast.FunctionDef | ast.AsyncFunctionDef,
    rel_path: str,
    lines: list[str],
    findings: list[AuditFinding],
) -> None:
    params = _iter_fn_params(fn)
    if not params:
        return

    param_names = {p.arg for p in params}
    exempt_names: set[str] = set()
    pos_names = [p.arg for p in fn.args.posonlyargs + fn.args.args]
    is_signal_handler = pos_names in (["signum", "frame"], ["sig", "frame"])

    for idx, p in enumerate(params):
        if (
            p.arg.startswith("_")
            or (idx == 0 and p.arg in {"self", "cls"})
            or fn.name in {"__exit__", "__aexit__"}
            or (is_signal_handler and p.arg == "frame")
            or _has_unused_arg_exemption(p, fn.lineno, lines)
        ):
            exempt_names.add(p.arg)

    dummy_ids: set[int] = set()
    _collect_dummy_nodes(fn.body, param_names, exempt_names, rel_path, findings, dummy_ids)
    loaded = _collect_loaded_names(fn.body, dummy_ids)

    for p in params:
        if p.arg in exempt_names:
            continue
        if p.arg not in loaded:
            findings.append(
                AuditFinding(
                    "R-AUDIT-2",
                    "error",
                    rel_path,
                    p.lineno,
                    f"Unread parameter `{p.arg}` in function `{fn.name}`",
                )
            )


def _audit_r2_file(
    rel_path: str,
    source: str,
    tree: ast.Module,
    findings: list[AuditFinding],
) -> None:
    lines = source.splitlines()

    def visit_block(stmts: list[ast.stmt], *, in_protocol: bool) -> None:
        for stmt in stmts:
            if isinstance(stmt, ast.ClassDef):
                visit_block(stmt.body, in_protocol=_is_protocol_class(stmt))
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                is_exempt_fn = in_protocol or _has_decorator(
                    stmt, frozenset({"overload", "abstractmethod"})
                )
                if not is_exempt_fn:
                    _audit_r2_function(stmt, rel_path, lines, findings)
                visit_block(stmt.body, in_protocol=False)
            elif hasattr(stmt, "body") and isinstance(stmt.body, list):
                visit_block(stmt.body, in_protocol=False)

    visit_block(tree.body, in_protocol=False)


def _eval_pure_const(node: ast.expr) -> tuple[bool, object]:
    if isinstance(node, ast.Constant):
        return True, node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        ok, val = _eval_pure_const(node.operand)
        return (ok, not bool(val)) if ok else (False, None)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        ok, val = _eval_pure_const(node.operand)
        if ok and isinstance(val, (int, float)) and not isinstance(val, bool):
            return True, (+val if isinstance(node.op, ast.UAdd) else -val)
        return False, None
    return False, None


def _is_tautological_assert(node: ast.Assert) -> bool:
    test = node.test
    ok, val = _eval_pure_const(test)
    if ok and bool(val) is True:
        return True
    if isinstance(test, ast.Compare):
        all_operands = [test.left, *test.comparators]
        if all(_eval_pure_const(op)[0] for op in all_operands):
            return True
        if (
            len(test.ops) == 1
            and isinstance(test.ops[0], (ast.Eq, ast.Is))
            and ast.dump(test.left) == ast.dump(test.comparators[0])
        ):
            return True
    return False


def _is_pytest_raises_call(node: ast.Call) -> bool:
    func = node.func
    if (
        isinstance(func, ast.Attribute)
        and isinstance(func.value, ast.Name)
        and func.value.id == "pytest"
        and func.attr in {"raises", "warns", "fail"}
    ):
        return True
    return isinstance(func, ast.Name) and func.id == "raises"


def _audit_r3_tests(repo_root: Path, findings: list[AuditFinding]) -> None:
    tests_dir = repo_root / "tests"
    if not tests_dir.exists():
        return
    for path in sorted(tests_dir.rglob("*.py")):
        if not path.is_file() or path.is_symlink():
            continue
        rel_path = path.relative_to(repo_root).as_posix()
        if _is_ignored_rel(rel_path):
            continue
        try:
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=rel_path)
        except (OSError, UnicodeDecodeError, SyntaxError) as exc:
            findings.append(
                AuditFinding("R-AUDIT-3", "error", rel_path, None, f"Parse error: {exc}")
            )
            continue

        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not node.name.startswith("test_"):
                continue

            has_assert_or_raises = False
            for child in ast.walk(node):
                if isinstance(child, ast.Assert):
                    has_assert_or_raises = True
                    if _is_tautological_assert(child):
                        findings.append(
                            AuditFinding(
                                "R-AUDIT-3",
                                "error",
                                rel_path,
                                child.lineno,
                                f"Tautological assertion in `{node.name}`",
                            )
                        )
                elif isinstance(child, ast.Call) and _is_pytest_raises_call(child):
                    has_assert_or_raises = True

            if not has_assert_or_raises:
                findings.append(
                    AuditFinding(
                        "R-AUDIT-3",
                        "error",
                        rel_path,
                        node.lineno,
                        f"Test function `{node.name}` lacks `assert` or `pytest.raises`",
                    )
                )


def _expand_braces(pattern: str) -> list[str]:
    open_idx = pattern.find("{")
    if open_idx == -1:
        return [pattern]
    depth = 0
    close_idx = -1
    comma_positions: list[int] = []
    for idx in range(open_idx, len(pattern)):
        ch = pattern[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                close_idx = idx
                break
        elif ch == "," and depth == 1:
            comma_positions.append(idx)

    if close_idx == -1 or not comma_positions:
        return [pattern]

    prefix = pattern[:open_idx]
    suffix = pattern[close_idx + 1 :]
    inner = pattern[open_idx + 1 : close_idx]
    parts: list[str] = []
    start = 0
    depth = 0
    for idx, ch in enumerate(inner):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(inner[start:idx])
            start = idx + 1
    parts.append(inner[start:])

    expanded: list[str] = []
    for part in parts:
        for tail in _expand_braces(suffix):
            expanded.extend(_expand_braces(prefix + part + tail))
    return expanded


def _clean_path_token(raw: str) -> str:
    tok = raw.strip()
    if tok.startswith("./"):
        tok = tok[2:]
    mount_idx = tok.find(":/")
    if mount_idx != -1:
        tok = tok[:mount_idx]
    hash_idx = tok.find("#")
    if hash_idx != -1:
        tok = tok[:hash_idx]
    tok = re.sub(r":\d+(?:-\d+)?$", "", tok)
    tok = tok.rstrip(":.,")
    if tok.startswith("./"):
        tok = tok[2:]
    return tok


def _tokenize_line_candidates(line: str, source_rel: str = "") -> list[str]:
    candidates: list[str] = []
    source_parent = str(PurePosixPath(source_rel).parent) if source_rel else "."

    for m in _MARKDOWN_LINK_RE.finditer(line):
        if m.group(0) == "[text](path)":
            continue
        target = (m.group(1) or m.group(2) or "").strip()
        if not target:
            continue
        target = target.split()[0]
        if target.startswith(("http://", "https://", "mailto:", "#", "<", "/")):
            continue
        cleaned = _clean_path_token(target)
        if cleaned:
            if (
                source_parent != "."
                and cleaned not in FILE_MILESTONE_REGISTRY
                and cleaned not in FRONTEND_PREFIX_MILESTONE_REGISTRY
                and cleaned not in _EXACT_ROOT_FILES
                and not cleaned.startswith(_KNOWN_TOP_DIRS)
            ):
                rel_candidate = f"{source_parent}/{cleaned}"
                if (
                    rel_candidate in FILE_MILESTONE_REGISTRY
                    or rel_candidate in FRONTEND_PREFIX_MILESTONE_REGISTRY
                ):
                    cleaned = rel_candidate
            candidates.append(cleaned)

    tokens: list[str] = []
    cur: list[str] = []
    brace_depth = 0
    angle_depth = 0

    for ch in line:
        is_non_ascii = ord(ch) > 127
        is_delim = ch in _STOP_DELIMITERS or is_non_ascii
        if ch == "," and brace_depth > 0:
            is_delim = False
        if ch in "{<":
            if ch == "{":
                brace_depth += 1
            else:
                angle_depth += 1
        elif ch == "}" and brace_depth > 0:
            brace_depth -= 1
        elif ch == ">" and angle_depth > 0:
            angle_depth -= 1

        if is_delim and brace_depth == 0 and angle_depth == 0:
            if cur:
                tokens.append("".join(cur))
                cur.clear()
        else:
            cur.append(ch)
    if cur:
        tokens.append("".join(cur))

    for raw_tok in tokens:
        if raw_tok.startswith(("http://", "https://", "mailto:", "refs/", "feat/", "/")):
            continue
        cleaned = _clean_path_token(raw_tok)
        if not cleaned:
            continue
        if cleaned.startswith(_KNOWN_TOP_DIRS) or cleaned in _EXACT_ROOT_FILES:
            candidates.append(cleaned)

    return candidates


def _is_whitelisted_runtime_path(subpath: str) -> bool:
    stripped = subpath.rstrip("/")
    if subpath in RUNTIME_AND_IGNORED_WHITELIST or stripped in RUNTIME_AND_IGNORED_WHITELIST:
        return True
    if f"{stripped}/" in RUNTIME_AND_IGNORED_WHITELIST:
        return True
    for entry in RUNTIME_AND_IGNORED_WHITELIST:
        if entry.endswith("/") and subpath.startswith(entry):
            return True
    return False


def _validate_extracted_subpath(
    subpath: str,
    stage_num: int,
    repo_root: Path,
    source_rel: str,
    lineno: int,
    findings: list[AuditFinding],
) -> None:
    if "*" in subpath or ("<" in subpath and ">" in subpath):
        return
    if _is_whitelisted_runtime_path(subpath):
        return
    stripped = subpath.rstrip("/")
    if stripped in _DERIVED_DIR_PREFIXES:
        return
    if subpath in FILE_MILESTONE_REGISTRY:
        target_ms = _milestone_num(FILE_MILESTONE_REGISTRY[subpath])
        if target_ms <= stage_num and not (repo_root / subpath).exists():
            findings.append(
                AuditFinding(
                    "R-AUDIT-4",
                    "error",
                    source_rel,
                    lineno,
                    f"Referenced path `{subpath}` required by ms{target_ms} does not exist",
                )
            )
        return
    if subpath in FRONTEND_PREFIX_MILESTONE_REGISTRY:
        target_ms = _milestone_num(FRONTEND_PREFIX_MILESTONE_REGISTRY[subpath])
        if target_ms <= stage_num and not (repo_root / subpath).exists():
            findings.append(
                AuditFinding(
                    "R-AUDIT-4",
                    "error",
                    source_rel,
                    lineno,
                    f"Referenced frontend path `{subpath}` (ms{target_ms}) does not exist",
                )
            )
        return
    for prefix, ms in FRONTEND_PREFIX_MILESTONE_REGISTRY.items():
        if prefix.endswith("/") and subpath.startswith(prefix):
            target_ms = _milestone_num(ms)
            if target_ms <= stage_num and not (repo_root / subpath).exists():
                findings.append(
                    AuditFinding(
                        "R-AUDIT-4",
                        "error",
                        source_rel,
                        lineno,
                        f"Referenced frontend path `{subpath}` (ms{target_ms}) does not exist",
                    )
                )
            return
    findings.append(
        AuditFinding(
            "R-AUDIT-4",
            "error",
            source_rel,
            lineno,
            f"Unregistered or hallucinated path `{subpath}`",
        )
    )


def _check_py_evolve_pairing(source: str) -> tuple[bool, int, str]:
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except tokenize.TokenError:
        return False, 0, "Invalid Python syntax for EVOLVE-BLOCK scan"
    in_block = False
    block_count = 0
    for tok in tokens:
        if tok.type != tokenize.COMMENT:
            continue
        text = tok.string.strip()
        if text == "# EVOLVE-BLOCK-START":
            if in_block:
                return False, block_count, "Nested `# EVOLVE-BLOCK-START` without END"
            in_block = True
        elif text == "# EVOLVE-BLOCK-END":
            if not in_block:
                return False, block_count, "Unmatched `# EVOLVE-BLOCK-END` without START"
            in_block = False
            block_count += 1
    if in_block:
        return False, block_count, "Unclosed `# EVOLVE-BLOCK-START` missing END"
    return True, block_count, ""


def _check_md_evolve_pairing(source: str) -> tuple[bool, int, str]:
    marker_re = re.compile(r"<!-- EVOLVE-BLOCK-(START|END) -->")
    in_block = False
    block_count = 0
    for match in marker_re.finditer(source):
        kind = match.group(1)
        if kind == "START":
            if in_block:
                return False, block_count, "Nested `<!-- EVOLVE-BLOCK-START -->` without END"
            in_block = True
        else:
            if not in_block:
                return False, block_count, "Unmatched `<!-- EVOLVE-BLOCK-END -->` without START"
            in_block = False
            block_count += 1
    if in_block:
        return False, block_count, "Unclosed `<!-- EVOLVE-BLOCK-START -->` missing END"
    return True, block_count, ""


def _extract_cli_subcommands(cli_path: Path) -> set[str]:
    subcommands: set[str] = set()
    try:
        tree = ast.parse(cli_path.read_text(encoding="utf-8"), filename=str(cli_path))
    except (OSError, UnicodeDecodeError, SyntaxError):
        return subcommands

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            subcommands.add(node.name)
            subcommands.add(node.name.replace("_", "-"))
            for dec in node.decorator_list:
                if (
                    isinstance(dec, ast.Call)
                    and dec.args
                    and isinstance(dec.args[0], ast.Constant)
                    and isinstance(dec.args[0].value, str)
                ):
                    subcommands.add(dec.args[0].value)
    return subcommands


def _count_headings_and_code_blocks(text: str) -> tuple[int, int]:
    headings = 0
    code_blocks = 0
    in_fence = False
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("```"):
            if not in_fence:
                code_blocks += 1
            in_fence = not in_fence
            continue
        if not in_fence and re.match(r"^#{1,6}\s+\S", line):
            headings += 1
    return headings, code_blocks


def _audit_r4_bilingual_readme(repo_root: Path, findings: list[AuditFinding]) -> None:
    zh_path = repo_root / "README.md"
    en_path = repo_root / "README.en.md"

    if not zh_path.exists():
        findings.append(
            AuditFinding("R-AUDIT-4", "error", "README.md", None, "Missing `README.md`")
        )
    if not en_path.exists():
        findings.append(
            AuditFinding("R-AUDIT-4", "error", "README.en.md", None, "Missing `README.en.md`")
        )
    if not zh_path.exists() or not en_path.exists():
        return

    zh_text = zh_path.read_text(encoding="utf-8")
    en_text = en_path.read_text(encoding="utf-8")

    for rel, text in (("README.md", zh_text), ("README.en.md", en_text)):
        top_lines = "\n".join(text.splitlines()[:10])
        if "README.md" not in top_lines or "README.en.md" not in top_lines:
            findings.append(
                AuditFinding(
                    "R-AUDIT-4",
                    "error",
                    rel,
                    1,
                    f"`{rel}` missing top bilingual cross-link",
                )
            )
        for svg in _REQUIRED_SVGS:
            if svg in text and not (repo_root / svg).exists():
                findings.append(
                    AuditFinding(
                        "R-AUDIT-4",
                        "error",
                        rel,
                        None,
                        f"Referenced SVG `{svg}` does not exist on disk",
                    )
                )
        marker = _BANNED_MARKERS_RE.search(text)
        if marker:
            findings.append(
                AuditFinding(
                    "R-AUDIT-4",
                    "error",
                    rel,
                    None,
                    f"`{rel}` contains banned uppercase marker {marker.group(0)!r}",
                )
            )

    zh_h, zh_c = _count_headings_and_code_blocks(zh_text)
    en_h, en_c = _count_headings_and_code_blocks(en_text)
    if zh_h != en_h:
        findings.append(
            AuditFinding(
                "R-AUDIT-4",
                "warning",
                "README.en.md",
                None,
                f"Heading count parity mismatch: README.md={zh_h} vs README.en.md={en_h}",
            )
        )
    if zh_c != en_c:
        findings.append(
            AuditFinding(
                "R-AUDIT-4",
                "warning",
                "README.en.md",
                None,
                f"Code block count parity mismatch: README.md={zh_c} vs README.en.md={en_c}",
            )
        )


def _audit_r4_bilingual_frontend_integration(
    repo_root: Path,
    findings: list[AuditFinding],
) -> None:
    zh_rel = "docs/FRONTEND_INTEGRATION.md"
    en_rel = "docs/FRONTEND_INTEGRATION.en.md"
    zh_path = repo_root / zh_rel
    en_path = repo_root / en_rel

    if not zh_path.exists():
        findings.append(AuditFinding("R-AUDIT-4", "error", zh_rel, None, f"Missing `{zh_rel}`"))
    if not en_path.exists():
        findings.append(AuditFinding("R-AUDIT-4", "error", en_rel, None, f"Missing `{en_rel}`"))
    if not zh_path.exists() or not en_path.exists():
        return

    zh_text = zh_path.read_text(encoding="utf-8")
    en_text = en_path.read_text(encoding="utf-8")

    for rel, text in ((zh_rel, zh_text), (en_rel, en_text)):
        top_lines = "\n".join(text.splitlines()[:10])
        if (
            "FRONTEND_INTEGRATION.md" not in top_lines
            or "FRONTEND_INTEGRATION.en.md" not in top_lines
        ):
            findings.append(
                AuditFinding(
                    "R-AUDIT-4",
                    "error",
                    rel,
                    1,
                    f"`{rel}` missing top bilingual cross-link",
                )
            )
        marker = _BANNED_MARKERS_RE.search(text)
        if marker:
            findings.append(
                AuditFinding(
                    "R-AUDIT-4",
                    "error",
                    rel,
                    None,
                    f"`{rel}` contains banned uppercase marker {marker.group(0)!r}",
                )
            )

    zh_h, zh_c = _count_headings_and_code_blocks(zh_text)
    en_h, en_c = _count_headings_and_code_blocks(en_text)
    if zh_h != en_h:
        findings.append(
            AuditFinding(
                "R-AUDIT-4",
                "warning",
                en_rel,
                None,
                f"Heading count parity mismatch: {zh_rel}={zh_h} vs {en_rel}={en_h}",
            )
        )
    if zh_c != en_c:
        findings.append(
            AuditFinding(
                "R-AUDIT-4",
                "warning",
                en_rel,
                None,
                f"Code block count parity mismatch: {zh_rel}={zh_c} vs {en_rel}={en_c}",
            )
        )


def _audit_r4(
    repo_root: Path,
    stage: str,
    full: bool,
    findings: list[AuditFinding],
) -> None:
    stage_num = _milestone_num(stage)

    # 1) Stage existence check
    for rel_path, ms in FILE_MILESTONE_REGISTRY.items():
        if _milestone_num(ms) <= stage_num and not (repo_root / rel_path).exists():
            findings.append(
                AuditFinding(
                    "R-AUDIT-4",
                    "error",
                    rel_path,
                    None,
                    f"Registered file `{rel_path}` (milestone {ms}) is missing for stage {stage}",
                )
            )
    for fe_entry, ms in FRONTEND_PREFIX_MILESTONE_REGISTRY.items():
        if _milestone_num(ms) <= stage_num and not (repo_root / fe_entry).exists():
            findings.append(
                AuditFinding(
                    "R-AUDIT-4",
                    "error",
                    fe_entry,
                    None,
                    f"Registered frontend path `{fe_entry}` (ms {ms}) missing for {stage}",
                )
            )

    # 2) Lexical path extraction in Markdown and configs/*.yaml
    md_files = _iter_repo_files(repo_root, (".md",))
    yaml_files: list[tuple[str, Path]] = []
    configs_dir = repo_root / "configs"
    if configs_dir.exists():
        for yp in sorted(configs_dir.glob("*.yaml")):
            if yp.is_file() and not yp.is_symlink():
                yaml_files.append((yp.relative_to(repo_root).as_posix(), yp))

    for rel_path, file_path in md_files + yaml_files:
        try:
            text = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for candidate in _tokenize_line_candidates(line, rel_path):
                for expanded in _expand_braces(candidate):
                    _validate_extracted_subpath(
                        expanded, stage_num, repo_root, rel_path, lineno, findings
                    )

    # 3) CLI subcommand verification at ms7+
    if stage_num >= 7:
        cli_path = repo_root / "src" / "cli.py"
        if cli_path.exists():
            cli_cmds = _extract_cli_subcommands(cli_path)
            for reg_cmd, reg_ms in CLI_SUBCOMMAND_MILESTONE_REGISTRY.items():
                if _milestone_num(reg_ms) <= stage_num and reg_cmd not in cli_cmds:
                    findings.append(
                        AuditFinding(
                            "R-AUDIT-4",
                            "error",
                            "src/cli.py",
                            None,
                            f"Registered CLI subcommand `rsi {reg_cmd}` (milestone {reg_ms}) "
                            "missing in `src/cli.py`",
                        )
                    )
            for rel_path, file_path in md_files:
                try:
                    text = file_path.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    continue
                for lineno, line in enumerate(text.splitlines(), 1):
                    for match in _RSI_SUBCMD_RE.finditer(line):
                        for subcmd in match.group(1).split("/"):
                            doc_reg_ms = CLI_SUBCOMMAND_MILESTONE_REGISTRY.get(subcmd)
                            if doc_reg_ms is not None and _milestone_num(doc_reg_ms) > stage_num:
                                continue
                            if subcmd not in cli_cmds:
                                findings.append(
                                    AuditFinding(
                                        "R-AUDIT-4",
                                        "error",
                                        rel_path,
                                        lineno,
                                        f"Documented CLI subcommand `rsi {subcmd}` "
                                        "not found in `src/cli.py`",
                                    )
                                )

    # 4) EVOLVE-BLOCK pairing across existing .py and .md files
    for rel_path, file_path in _iter_repo_files(repo_root, (".py",)):
        try:
            text = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if "EVOLVE-BLOCK-" in text:
            ok, _count, err = _check_py_evolve_pairing(text)
            if not ok:
                findings.append(AuditFinding("R-AUDIT-4", "error", rel_path, None, err))

    for rel_path, file_path in md_files:
        try:
            text = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if "<!-- EVOLVE-BLOCK-" in text:
            ok, _count, err = _check_md_evolve_pairing(text)
            if not ok:
                findings.append(AuditFinding("R-AUDIT-4", "error", rel_path, None, err))

    # Stage-aware schedule_*.yaml EVOLVE-BLOCK check
    for rel_path, file_path in yaml_files:
        if not PurePosixPath(rel_path).name.startswith("schedule_"):
            continue
        try:
            text = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for candidate in _tokenize_line_candidates(line):
                for target in _expand_braces(candidate):
                    target_ms = FILE_MILESTONE_REGISTRY.get(target)
                    if target_ms is None or _milestone_num(target_ms) > stage_num:
                        continue
                    target_file = repo_root / target
                    if not target_file.exists():
                        findings.append(
                            AuditFinding(
                                "R-AUDIT-4",
                                "error",
                                rel_path,
                                lineno,
                                f"Scheduled mutable target `{target}` missing at {stage}",
                            )
                        )
                        continue
                    t_text = target_file.read_text(encoding="utf-8")
                    if target.endswith(".py"):
                        ok, count, err = _check_py_evolve_pairing(t_text)
                    else:
                        ok, count, err = _check_md_evolve_pairing(t_text)
                    if not ok or count == 0:
                        msg = err or f"Scheduled target `{target}` lacks EVOLVE-BLOCK markers"
                        findings.append(AuditFinding("R-AUDIT-4", "error", rel_path, lineno, msg))

    # 5) Bilingual gates (README >= ms11, FRONTEND_INTEGRATION >= ms13)
    if full or stage_num >= 11:
        _audit_r4_bilingual_readme(repo_root, findings)
    if stage_num >= 13:
        _audit_r4_bilingual_frontend_integration(repo_root, findings)


def _extract_license_identifiers(raw_license: object) -> list[str]:
    if isinstance(raw_license, str):
        stripped = raw_license.strip()
        if not stripped:
            return []
        tokens = re.split(r"\s+(?:OR|AND|WITH)\s+|[()]", stripped)
        return [tok.strip() for tok in tokens if tok.strip()]
    if isinstance(raw_license, dict):
        lic_type = raw_license.get("type")
        if isinstance(lic_type, str) and lic_type.strip():
            return _extract_license_identifiers(lic_type)
        return []
    if isinstance(raw_license, list):
        out: list[str] = []
        for item in raw_license:
            out.extend(_extract_license_identifiers(item))
        return out
    return []


def _check_frontend_licenses(repo_root: Path, findings: list[AuditFinding]) -> None:
    pkg_json_path = repo_root / "frontend" / "package.json"
    direct_deps: set[str] = set()
    if pkg_json_path.is_file():
        try:
            pkg_data = json.loads(pkg_json_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            findings.append(
                AuditFinding(
                    "R-AUDIT-5",
                    "error",
                    "frontend/package.json",
                    None,
                    f"JSON error: {exc}",
                )
            )
            pkg_data = {}
        if isinstance(pkg_data, dict):
            lic = pkg_data.get("license")
            if isinstance(lic, str) and lic.strip():
                ids = _extract_license_identifiers(lic)
                if _COPYLEFT_RE.search(lic) or not any(
                    i in _DIRECT_DEP_ALLOWED_LICENSES for i in ids
                ):
                    findings.append(
                        AuditFinding(
                            "R-AUDIT-5",
                            "error",
                            "frontend/package.json",
                            None,
                            f"Frontend package.json license {lic!r} not in direct allowlist",
                        )
                    )
            for section in ("dependencies", "devDependencies"):
                sec_map = pkg_data.get(section)
                if isinstance(sec_map, dict):
                    for dep_name in sec_map:
                        direct_deps.add(str(dep_name))

    lock_path = repo_root / "frontend" / "package-lock.json"
    if not lock_path.is_file():
        return
    try:
        lock_data = json.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        findings.append(
            AuditFinding(
                "R-AUDIT-5",
                "error",
                "frontend/package-lock.json",
                None,
                f"JSON error: {exc}",
            )
        )
        return
    if not isinstance(lock_data, dict):
        return

    packages = lock_data.get("packages")
    if isinstance(packages, dict):
        for pkg_key, meta in packages.items():
            if not isinstance(meta, dict):
                continue
            raw_lic = meta.get("license")
            if raw_lic is None:
                continue
            lic_str = json.dumps(raw_lic) if not isinstance(raw_lic, str) else raw_lic
            if _COPYLEFT_RE.search(lic_str):
                findings.append(
                    AuditFinding(
                        "R-AUDIT-5",
                        "error",
                        "frontend/package-lock.json",
                        None,
                        f"Forbidden copyleft license {lic_str!r} on `{pkg_key}`",
                    )
                )
                continue
            ids = _extract_license_identifiers(raw_lic)
            if not ids:
                continue
            pkg_name = pkg_key.removeprefix("node_modules/")
            if pkg_key == "" or pkg_name in direct_deps:
                if not any(i in _DIRECT_DEP_ALLOWED_LICENSES for i in ids):
                    findings.append(
                        AuditFinding(
                            "R-AUDIT-5",
                            "error",
                            "frontend/package-lock.json",
                            None,
                            f"Direct frontend dependency `{pkg_key}` license {lic_str!r} "
                            "outside strict direct allowlist",
                        )
                    )
            elif not any(i in _FRONTEND_TRANSITIVE_ALLOWED_LICENSES for i in ids):
                findings.append(
                    AuditFinding(
                        "R-AUDIT-5",
                        "error",
                        "frontend/package-lock.json",
                        None,
                        f"Transitive frontend dep `{pkg_key}` disallowed license {lic_str!r}",
                    )
                )


def _audit_r5(
    repo_root: Path,
    parsed_py: list[tuple[str, ast.Module]],
    findings: list[AuditFinding],
) -> None:
    pyproject_path = repo_root / "pyproject.toml"
    if pyproject_path.exists():
        try:
            data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            findings.append(
                AuditFinding("R-AUDIT-5", "error", "pyproject.toml", None, f"TOML error: {exc}")
            )
            data = {}

        project = data.get("project", {})
        if isinstance(project, dict):
            lic = project.get("license")
            lic_str = lic.get("text", "") if isinstance(lic, dict) else str(lic or "")
            if lic_str and not _ALLOWED_LICENSE_RE.search(lic_str):
                findings.append(
                    AuditFinding(
                        "R-AUDIT-5",
                        "error",
                        "pyproject.toml",
                        None,
                        f"Project license must be MIT or Apache-2.0, got {lic_str!r}",
                    )
                )

            dep_lists: list[str] = []
            deps = project.get("dependencies", [])
            if isinstance(deps, list):
                dep_lists.extend(str(d) for d in deps)
            opt_deps = project.get("optional-dependencies", {})
            if isinstance(opt_deps, dict):
                for vals in opt_deps.values():
                    if isinstance(vals, list):
                        dep_lists.extend(str(d) for d in vals)
            dep_groups = data.get("dependency-groups", {})
            if isinstance(dep_groups, dict):
                for vals in dep_groups.values():
                    if isinstance(vals, list):
                        dep_lists.extend(str(d) for d in vals)

            for dep in dep_lists:
                dep_low = dep.lower()
                if "ultralytics" in dep_low or _COPYLEFT_RE.search(dep):
                    findings.append(
                        AuditFinding(
                            "R-AUDIT-5",
                            "error",
                            "pyproject.toml",
                            None,
                            f"Forbidden dependency in pyproject.toml: {dep!r}",
                        )
                    )

    for rel_path, tree in parsed_py:
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] == "ultralytics":
                        findings.append(
                            AuditFinding(
                                "R-AUDIT-5",
                                "error",
                                rel_path,
                                node.lineno,
                                "Forbidden `ultralytics` import",
                            )
                        )
            elif (
                isinstance(node, ast.ImportFrom)
                and node.module
                and node.module.split(".")[0] == "ultralytics"
            ):
                findings.append(
                    AuditFinding(
                        "R-AUDIT-5",
                        "error",
                        rel_path,
                        node.lineno,
                        "Forbidden `ultralytics` import",
                    )
                )

    _check_frontend_licenses(repo_root, findings)


def _resolve_import_modules(
    rel_path: str,
    node: ast.Import | ast.ImportFrom,
) -> list[tuple[str, int]]:
    if isinstance(node, ast.Import):
        return [(alias.name, 0) for alias in node.names]

    level = node.level
    if level == 0:
        if not node.module:
            return [("", 0)]
        resolved_mods = [(f"{node.module}.{alias.name}", 0) for alias in node.names]
        return resolved_mods if resolved_mods else [(node.module, 0)]

    parts = list(PurePosixPath(rel_path).parts[:-1])
    up = level - 1
    if up > len(parts):
        return [("<escaped_relative_root>", level)]
    base_parts = parts[: len(parts) - up] if up > 0 else parts
    if node.module:
        resolved = ".".join([*base_parts, *node.module.split(".")])
        return [(resolved, level)]
    out: list[tuple[str, int]] = []
    for alias in node.names:
        resolved = ".".join([*base_parts, alias.name]) if base_parts else alias.name
        out.append((resolved, level))
    return out


def _is_stdlib_top(top: str) -> bool:
    return top in sys.stdlib_module_names


def _audit_r6_file(
    rel_path: str,
    tree: ast.Module,
    findings: list[AuditFinding],
) -> None:
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        for mod, level in _resolve_import_modules(rel_path, node):
            top = mod.split(".")[0]
            if top in _BANNED_FRAMEWORKS or top.startswith("langchain_"):
                findings.append(
                    AuditFinding(
                        "R-AUDIT-6",
                        "error",
                        rel_path,
                        node.lineno,
                        f"Forbidden orchestration framework import `{mod}`",
                    )
                )
                continue

            if rel_path.startswith("src/contracts/"):
                if mod.startswith(("src.outer", "src.knowledge_engine", "src.orchestrator",
                                   "src.runtime", "src.cli", "src.api", "scripts", "tracks",
                                   "eval_readonly", "<escaped_relative_root>")):
                    findings.append(
                        AuditFinding(
                            "R-AUDIT-6",
                            "error",
                            rel_path,
                            node.lineno,
                            f"L0 `src/contracts/` forbidden upward import `{mod}`",
                        )
                    )
                elif (
                    not _is_stdlib_top(top)
                    and top not in _L0_ALLOWED_THIRD_PARTY
                    and not mod.startswith("src.contracts")
                ):
                    findings.append(
                        AuditFinding(
                            "R-AUDIT-6",
                            "error",
                            rel_path,
                            node.lineno,
                            f"L0 `src/contracts/` disallowed dependency `{mod}`",
                        )
                    )
            elif rel_path.startswith("eval_readonly/judges/"):
                if level > 1:
                    findings.append(
                        AuditFinding(
                            "R-AUDIT-6",
                            "error",
                            rel_path,
                            node.lineno,
                            f"L1 `eval_readonly/judges/` relative import level={level} > 1",
                        )
                    )
                elif not _is_stdlib_top(top) and not (
                    mod == "eval_readonly.judges" or mod.startswith("eval_readonly.judges.")
                ):
                    findings.append(
                        AuditFinding(
                            "R-AUDIT-6",
                            "error",
                            rel_path,
                            node.lineno,
                            f"L1 `eval_readonly/judges/` non-stdlib import `{mod}`",
                        )
                    )
            elif rel_path.startswith("src/api/"):
                if mod.startswith(("scripts", "tracks", "eval_readonly", "src.cli",
                                   "<escaped_relative_root>")):
                    findings.append(
                        AuditFinding(
                            "R-AUDIT-6",
                            "error",
                            rel_path,
                            node.lineno,
                            f"L4 `src/api/` forbidden import `{mod}`",
                        )
                    )
            elif rel_path.startswith("src/") and rel_path != "src/cli.py":
                subsys = PurePosixPath(rel_path).parts[1]
                if subsys in _L2_SUBSYSTEMS:
                    if mod.startswith(("scripts", "tracks", "eval_readonly", "src.cli", "src.api",
                                       "<escaped_relative_root>")):
                        findings.append(
                            AuditFinding(
                                "R-AUDIT-6",
                                "error",
                                rel_path,
                                node.lineno,
                                f"L2 `src/{subsys}/` forbidden import `{mod}`",
                            )
                        )
                    elif mod.startswith("src."):
                        target_sub = mod.split(".")[1]
                        if target_sub not in {"contracts", subsys}:
                            findings.append(
                                AuditFinding(
                                    "R-AUDIT-6",
                                    "error",
                                    rel_path,
                                    node.lineno,
                                    f"L2 cross-subsystem import `{mod}` "
                                    f"forbidden in `src/{subsys}/`",
                                )
                            )
            elif rel_path.startswith(("tracks/", "eval_readonly/baselines/")):
                if mod.startswith(("src", "scripts", "eval_readonly.judges",
                                   "<escaped_relative_root>")):
                    findings.append(
                        AuditFinding(
                            "R-AUDIT-6",
                            "error",
                            rel_path,
                            node.lineno,
                            f"L3 forbidden import `{mod}`",
                        )
                    )
            elif rel_path == "src/cli.py":
                if mod.startswith(("scripts", "tracks", "eval_readonly",
                                   "<escaped_relative_root>")):
                    findings.append(
                        AuditFinding(
                            "R-AUDIT-6",
                            "error",
                            rel_path,
                            node.lineno,
                            f"L4 `src/cli.py` forbidden import `{mod}`",
                        )
                    )
            elif rel_path.startswith("scripts/"):
                if mod.startswith(("tracks", "eval_readonly", "<escaped_relative_root>")):
                    findings.append(
                        AuditFinding(
                            "R-AUDIT-6",
                            "error",
                            rel_path,
                            node.lineno,
                            f"L4 `scripts/` forbidden import `{mod}`",
                        )
                    )
                if rel_path in _PURE_STDLIB_SCRIPTS and (
                    level > 0 or not _is_stdlib_top(top)
                ):
                    findings.append(
                        AuditFinding(
                            "R-AUDIT-6",
                            "error",
                            rel_path,
                            node.lineno,
                            f"`{rel_path}` must be 100% pure stdlib, found `{mod}`",
                        )
                    )


def _git_lines(repo_root: Path, *args: str) -> list[str]:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        return []
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def _parse_scope_deviation_log(deviation_log: Path | None) -> set[tuple[str, str]]:
    if deviation_log is None or not deviation_log.exists():
        return set()
    try:
        text = deviation_log.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return set()

    entries: set[tuple[str, str]] = set()
    in_section = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            in_section = stripped == "## Scope Deviation Log"
            continue
        if not in_section or not stripped.startswith("|"):
            continue
        cells = [cell.strip().strip("`").strip() for cell in stripped.strip("|").split("|")]
        if len(cells) < 3:
            continue
        ms, fpath, defect_id = cells[0], cells[1], cells[2]
        if ms.lower() == "milestone" or set(ms) <= {":", "-", " "}:
            continue
        if ms and fpath and defect_id:
            entries.add((ms, fpath))
    return entries


def _matches_prefix(rel_path: str, prefix: str) -> bool:
    if prefix.endswith("/"):
        return rel_path.startswith(prefix)
    return rel_path == prefix or rel_path.startswith(prefix + "/")


def _audit_r7(
    repo_root: Path,
    stage: str,
    base_ref: str | None,
    allowed_prefixes: Sequence[str],
    deviation_log: Path | None,
    findings: list[AuditFinding],
) -> None:
    if not (repo_root / ".git").exists():
        return

    changed: set[str] = set()
    if base_ref:
        verify = subprocess.run(
            ["git", "rev-parse", "--verify", base_ref],
            cwd=repo_root,
            capture_output=True,
            text=True,
        )
        if verify.returncode == 0:
            changed.update(_git_lines(repo_root, "diff", "--name-only", f"{base_ref}...HEAD"))
    changed.update(_git_lines(repo_root, "diff", "--cached", "--name-only"))
    changed.update(_git_lines(repo_root, "diff", "--name-only"))
    changed.update(_git_lines(repo_root, "ls-files", "--others", "--exclude-standard"))

    if not changed:
        return

    clean_prefixes = [p.strip() for p in allowed_prefixes if p.strip()]
    resolved_log = deviation_log
    if resolved_log is not None and not resolved_log.is_absolute():
        resolved_log = repo_root / resolved_log
    deviations = _parse_scope_deviation_log(resolved_log)

    for rel_path in sorted(changed):
        if any(_matches_prefix(rel_path, pref) for pref in clean_prefixes):
            continue
        if (stage, rel_path) in deviations:
            continue
        findings.append(
            AuditFinding(
                "R-AUDIT-7",
                "error",
                rel_path,
                None,
                f"Changed/untracked path `{rel_path}` outside allowed prefixes for `{stage}`",
            )
        )


def run_consistency_audit(
    repo_root: Path,
    stage: str,
    *,
    base_ref: str | None = "main",
    allowed_prefixes: Sequence[str] = (),
    deviation_log: Path | None = None,
    full: bool = False,
) -> AuditResult:
    _milestone_num(stage)
    findings: list[AuditFinding] = []
    parsed_py: list[tuple[str, ast.Module]] = []

    for rel_path, file_path in _iter_code_py_files(repo_root):
        try:
            source = file_path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=rel_path)
        except (OSError, UnicodeDecodeError, SyntaxError) as exc:
            findings.append(
                AuditFinding("R-AUDIT-1", "error", rel_path, None, f"Parse error: {exc}")
            )
            continue
        parsed_py.append((rel_path, tree))
        _audit_r1_file(rel_path, source, tree, findings)
        _audit_r2_file(rel_path, source, tree, findings)
        _audit_r6_file(rel_path, tree, findings)

    _audit_r3_tests(repo_root, findings)
    _audit_r4(repo_root, stage, full, findings)
    _audit_r5(repo_root, parsed_py, findings)
    _audit_r7(repo_root, stage, base_ref, allowed_prefixes, deviation_log, findings)

    error_count = sum(1 for f in findings if f.severity == "error")
    warning_count = sum(1 for f in findings if f.severity == "warning")
    return AuditResult(
        passed=(error_count == 0),
        stage=stage,
        findings=tuple(findings),
        error_count=error_count,
        warning_count=warning_count,
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Consistency & architecture auditor (R-AUDIT-1..7)"
    )
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--stage",
        required=True,
        choices=[f"ms{i}" for i in range(17)],
    )
    parser.add_argument("--base-ref", default="main")
    parser.add_argument("--allowed-prefixes", default="")
    parser.add_argument("--deviation-log", type=Path, default=None)
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)

    prefixes = tuple(p.strip() for p in args.allowed_prefixes.split(",") if p.strip())
    result = run_consistency_audit(
        args.repo_root,
        args.stage,
        base_ref=args.base_ref,
        allowed_prefixes=prefixes,
        deviation_log=args.deviation_log,
        full=bool(args.full),
    )

    if args.json:
        payload = {
            "passed": result.passed,
            "stage": result.stage,
            "error_count": result.error_count,
            "warning_count": result.warning_count,
            "findings": [asdict(f) for f in result.findings],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        status = "PASS" if result.passed else "FAIL"
        print(
            f"[{status}] stage={result.stage} "
            f"errors={result.error_count} warnings={result.warning_count}"
        )
        for finding in result.findings:
            loc = f":{finding.line}" if finding.line is not None else ""
            print(
                f"  [{finding.severity.upper()}] {finding.rule_id} "
                f"{finding.file_path}{loc}: {finding.message}"
            )

    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
