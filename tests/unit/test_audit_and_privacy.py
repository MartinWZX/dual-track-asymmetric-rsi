from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from scripts.audit_consistency import (
    CLI_SUBCOMMAND_MILESTONE_REGISTRY,
    FILE_MILESTONE_REGISTRY,
    FRONTEND_PREFIX_MILESTONE_REGISTRY,
    RUNTIME_AND_IGNORED_WHITELIST,
    AuditFinding,
    AuditResult,
    run_consistency_audit,
)
from scripts.audit_consistency import (
    main as consistency_main,
)
from scripts.audit_privacy import (
    PrivacyAuditResult,
    PrivacyFinding,
    is_allowed_email,
    run_privacy_audit,
)
from scripts.audit_privacy import (
    main as privacy_main,
)

_WHITELISTED_EMAIL = "tester@example.com"


def _git(
    repo: Path,
    *args: str,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        env=merged_env,
        capture_output=True,
        text=True,
        check=True,
    )


def _milestone_num(ms: str) -> int:
    return int(ms.removeprefix("ms"))


def _minimal_content_for(rel_path: str, stage: str) -> str:
    if rel_path.endswith("__init__.py"):
        return ""
    if rel_path == "pyproject.toml":
        return (
            '[project]\n'
            'name = "demo"\n'
            'version = "0.1.0"\n'
            'license = { text = "MIT" }\n'
            'dependencies = ["pydantic>=2.7"]\n\n'
            '[project.optional-dependencies]\n'
            'gpu = ["torch>=2.2"]\n'
        )
    if rel_path == "PROGRESS.md":
        return (
            "# Progress\n\n"
            "## Scope Deviation Log\n\n"
            "| milestone | file_path | defect_id | reason |\n"
            "| :--- | :--- | :--- | :--- |\n"
        )
    if rel_path == "src/cli.py":
        cmds = (
            "def verify() -> int:\n"
            "    return 0\n\n"
            "def ingest() -> int:\n"
            "    return 0\n\n"
            "def baseline() -> int:\n"
            "    return 0\n\n"
            "def run() -> int:\n"
            "    return 0\n\n"
            "def report() -> int:\n"
            "    return 0\n"
        )
        if _milestone_num(stage) >= 12:
            cmds += (
                "\ndef serve() -> int:\n"
                "    return 0\n\n"
                "def export_openapi() -> int:\n"
                "    return 0\n"
            )
        return cmds
    if rel_path in {"docs/FRONTEND_INTEGRATION.md", "docs/FRONTEND_INTEGRATION.en.md"}:
        return (
            "[简体中文](./FRONTEND_INTEGRATION.md) | [English](./FRONTEND_INTEGRATION.en.md)\n\n"
            "# Frontend Integration\n\n"
            "```bash\necho ok\n```\n"
        )
    if rel_path in {"README.md", "README.en.md"}:
        modules_line = " ".join(f"M{i}" for i in range(1, 19))
        return (
            "[简体中文](./README.md) | [English](./README.en.md)\n\n"
            "# Title\n\n"
            f"Modules: {modules_line}\n\n"
            "![arch](docs/assets/architecture_overview.svg)\n"
            "![loops](docs/assets/four_loops_workflow.svg)\n"
            "![perm](docs/assets/permission_boundaries.svg)\n\n"
            "```bash\n"
            "echo ok\n"
            "```\n"
        )
    if rel_path.endswith(".py"):
        return "CONST_VALUE = 1\n"
    if rel_path.endswith(".yaml"):
        return "version: 1\n"
    if rel_path.endswith(".json"):
        return "{}\n"
    if rel_path.endswith(".jsonl"):
        return '{"sample_id": "s1"}\n'
    if rel_path.endswith(".svg"):
        return '<svg xmlns="http://www.w3.org/2000/svg"></svg>\n'
    if rel_path.endswith(".md"):
        if rel_path == "docs/MILESTONE_PLAYBOOK.md" and _milestone_num(stage) >= 7:
            return "# Playbook\n\nRun `rsi verify/ingest/baseline/run/report`.\n"
        return "# Clean Document\n"
    if rel_path == ".gitignore":
        return ".env\n__pycache__/\n.venv/\nworkspace/\nHANDOFF.md\n.agents/handoff/\n"
    return "ok\n"


def _init_stage_repo(
    root: Path,
    stage: str = "ms0",
    *,
    init_git: bool = True,
) -> Path:
    target_num = _milestone_num(stage)
    for rel_path, ms in FILE_MILESTONE_REGISTRY.items():
        if _milestone_num(ms) <= target_num:
            file_path = root / rel_path
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_text(_minimal_content_for(rel_path, stage), encoding="utf-8")

    for fe_entry, fe_ms in FRONTEND_PREFIX_MILESTONE_REGISTRY.items():
        if _milestone_num(fe_ms) <= target_num:
            if fe_entry.endswith("/"):
                (root / fe_entry).mkdir(parents=True, exist_ok=True)
            else:
                fe_path = root / fe_entry
                fe_path.parent.mkdir(parents=True, exist_ok=True)
                if fe_entry == "frontend/package-lock.json":
                    fe_path.write_text('{"lockfileVersion": 3, "packages": {}}\n', encoding="utf-8")
                else:
                    fe_path.write_text("{}\n", encoding="utf-8")

    if init_git:
        _git(root, "init", "-b", "main")
        _git(root, "config", "user.name", "Test Bot")
        _git(root, "config", "user.email", _WHITELISTED_EMAIL)
        _git(root, "add", ".")
        _git(root, "commit", "-m", "initial clean baseline")
    return root


def _init_privacy_repo(root: Path) -> Path:
    (root / ".gitignore").write_text(
        ".env\n.venv/\nworkspace/\nHANDOFF.md\n.agents/handoff/\n",
        encoding="utf-8",
    )
    (root / "clean.py").write_text("VALUE = 42\n", encoding="utf-8")
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.name", "Test Bot")
    _git(root, "config", "user.email", _WHITELISTED_EMAIL)
    _git(root, "add", ".")
    _git(root, "commit", "-m", "init clean repo")
    return root


def _make_cn_id_18(prefix17: str) -> str:
    weights = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2]
    check_codes = ["1", "0", "X", "9", "8", "7", "6", "5", "4", "3", "2"]
    total = sum(int(ch) * w for ch, w in zip(prefix17, weights, strict=True))
    return prefix17 + check_codes[total % 11]


def _all_prefixes() -> Sequence[str]:
    return (
        "src/",
        "tracks/",
        "eval_readonly/",
        "scripts/",
        "tests/",
        "configs/",
        "docs/",
        "harnesses/",
        "knowledge/",
        "frontend/",
        "deploy/",
        ".agents/",
        ".githooks/",
        ".github/",
        "LICENSE",
        "Dockerfile.sandbox",
        "THIRD_PARTY_NOTICES.md",
        ".dockerignore",
        "docker-compose.yml",
        "docker-compose.gpu.yml",
        "README.md",
        "README.en.md",
        "pyproject.toml",
        "PROGRESS.md",
    )


# ---------------------------------------------------------------------------
# Consistency Auditor Tests (R-AUDIT-1 .. R-AUDIT-7)
# ---------------------------------------------------------------------------


def test_registry_exact_151_baseline_and_ms16_milestone_counts() -> None:
    expected_counts = {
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
    actual_counts: dict[str, int] = {}
    for ms in FILE_MILESTONE_REGISTRY.values():
        actual_counts[ms] = actual_counts.get(ms, 0) + 1
    assert actual_counts == expected_counts
    baseline_ms0_ms11 = sum(v for k, v in actual_counts.items() if _milestone_num(k) <= 11)
    assert baseline_ms0_ms11 == 151
    assert len(FILE_MILESTONE_REGISTRY) == 195
    assert FILE_MILESTONE_REGISTRY[".github/workflows/ci.yml"] == "ms11"
    assert FILE_MILESTONE_REGISTRY["THIRD_PARTY_NOTICES.md"] == "ms12"
    assert FILE_MILESTONE_REGISTRY["tests/unit/test_ci_workflows.py"] == "ms16"
    assert FILE_MILESTONE_REGISTRY["start.sh"] == "ms16"
    assert CLI_SUBCOMMAND_MILESTONE_REGISTRY == {
        "verify": "ms7",
        "ingest": "ms7",
        "baseline": "ms7",
        "run": "ms7",
        "report": "ms7",
        "serve": "ms12",
        "export-openapi": "ms12",
    }
    assert FRONTEND_PREFIX_MILESTONE_REGISTRY["frontend/src/"] == "ms13"
    assert FRONTEND_PREFIX_MILESTONE_REGISTRY["frontend/e2e/"] == "ms14"
    assert isinstance(RUNTIME_AND_IGNORED_WHITELIST, frozenset)
    for item in ("HANDOFF.md", ".env", "workspace/", "ledger.sqlite", "predictions.jsonl"):
        assert item in RUNTIME_AND_IGNORED_WHITELIST


def test_r_audit_1_rejects_concrete_stubs_and_allows_exempts(tmp_path: Path) -> None:
    repo = _init_stage_repo(tmp_path, "ms0")

    (repo / "src" / "stubs.py").write_text(
        "def f_pass() -> int:\n"
        "    pass\n\n"
        "def f_ellipsis() -> int:\n"
        "    ...\n\n"
        "def f_nie() -> int:\n"
        '    raise NotImplementedError("missing")\n',
        encoding="utf-8",
    )
    bad = run_consistency_audit(
        repo,
        "ms0",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert isinstance(bad, AuditResult)
    assert not bad.passed
    r1 = [f for f in bad.findings if f.rule_id == "R-AUDIT-1"]
    assert len(r1) >= 3
    assert all(isinstance(f, AuditFinding) and f.severity == "error" for f in r1)

    (repo / "src" / "stubs.py").unlink()
    (repo / "src" / "pkg").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "src" / "exempts.py").write_text(
        "from abc import ABC, abstractmethod\n"
        "from typing import Protocol, overload\n\n"
        "class CustomError(Exception):\n"
        "    pass\n\n"
        "class DirectBase(BaseException):\n"
        "    pass\n\n"
        "class Proto(Protocol):\n"
        "    def run(self) -> int: ...\n\n"
        "class AbstractBase(ABC):\n"
        "    @abstractmethod\n"
        "    def compute(self) -> int: ...\n\n"
        "@overload\n"
        "def parse(x: int) -> int: ...\n"
        "@overload\n"
        "def parse(x: str) -> str: ...\n"
        "def parse(x: int | str) -> int | str:\n"
        "    return x\n",
        encoding="utf-8",
    )
    good = run_consistency_audit(
        repo,
        "ms0",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert good.passed
    assert not [f for f in good.findings if f.rule_id == "R-AUDIT-1"]


def test_r_audit_1_banned_comment_and_docstring_markers_case_sensitive(tmp_path: Path) -> None:
    repo = _init_stage_repo(tmp_path, "ms0")
    markers = ("TO" + "DO", "FIX" + "ME", "TB" + "D", "PLACE" + "HOLDER")

    for idx, marker in enumerate(markers):
        target = repo / "src" / f"bad_marker_{idx}.py"
        target.write_text(
            f'"""Module {marker} docstring."""\n\n'
            "def work() -> int:\n"
            f"    # {marker}: finish later\n"
            "    return 1\n",
            encoding="utf-8",
        )
        res = run_consistency_audit(
            repo,
            "ms0",
            base_ref="main",
            allowed_prefixes=_all_prefixes(),
        )
        assert not res.passed
        assert any(
            f.rule_id == "R-AUDIT-1" and f"bad_marker_{idx}.py" in f.file_path
            for f in res.findings
        )
        target.unlink()

    lower_ph = "placeholder"
    upper_ph = "PLACE" + "HOLDER"
    (repo / "src" / "allowed_strings.py").write_text(
        f'"""This docstring mentions a {lower_ph}."""\n\n'
        "def build_msg() -> str:\n"
        f"    # lowercase {lower_ph} is descriptive\n"
        f'    msg = "ordinary literal with {upper_ph} and {lower_ph}"\n'
        "    return msg\n",
        encoding="utf-8",
    )
    clean_res = run_consistency_audit(
        repo,
        "ms0",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert clean_res.passed
    assert not [f for f in clean_res.findings if f.rule_id == "R-AUDIT-1"]


def test_r_audit_2_unread_params_dummy_consumptions_and_exemptions(tmp_path: Path) -> None:
    repo = _init_stage_repo(tmp_path, "ms0")

    (repo / "src" / "bad_params.py").write_text(
        "def unread(a: int, b: int) -> int:\n"
        "    return a\n\n"
        "def dummy_assign(a: int, b: int) -> int:\n"
        "    _ = b\n"
        "    return a\n\n"
        "def bare_expr(a: int, b: int) -> int:\n"
        "    b\n"
        "    return a\n",
        encoding="utf-8",
    )
    bad = run_consistency_audit(
        repo,
        "ms0",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert not bad.passed
    r2_findings = [f for f in bad.findings if f.rule_id == "R-AUDIT-2"]
    assert len(r2_findings) >= 3

    (repo / "src" / "bad_params.py").unlink()
    (repo / "src" / "good_params.py").write_text(
        "class Ctx:\n"
        "    def method(self, _unused: int) -> int:\n"
        "        return 1\n\n"
        "    @classmethod\n"
        "    def make(cls) -> int:\n"
        "        return 2\n\n"
        "    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:\n"
        "        return None\n\n"
        "def callback(\n"
        "    used: int,\n"
        "    ignored: int,  # audit: ignore[unused-arg] reason=required interface parameter\n"
        ") -> int:\n"
        "    return used\n",
        encoding="utf-8",
    )
    good = run_consistency_audit(
        repo,
        "ms0",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert good.passed
    assert not [f for f in good.findings if f.rule_id == "R-AUDIT-2"]


def test_r_audit_3_missing_assert_and_tautologies(tmp_path: Path) -> None:
    repo = _init_stage_repo(tmp_path, "ms0")

    (repo / "tests" / "unit" / "test_bad_one.py").write_text(
        "def test_no_assert() -> None:\n"
        "    x = 2 + 2\n"
        "    _ = x\n",
        encoding="utf-8",
    )
    res_missing = run_consistency_audit(
        repo,
        "ms0",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert not res_missing.passed
    assert any(f.rule_id == "R-AUDIT-3" for f in res_missing.findings)
    (repo / "tests" / "unit" / "test_bad_one.py").unlink()

    (repo / "tests" / "unit" / "test_tautology.py").write_text(
        "def test_tautology_true() -> None:\n"
        "    assert True\n\n"
        "def test_tautology_eq() -> None:\n"
        "    assert 1 == 1\n",
        encoding="utf-8",
    )
    res_taut = run_consistency_audit(
        repo,
        "ms0",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert not res_taut.passed
    assert len([f for f in res_taut.findings if f.rule_id == "R-AUDIT-3"]) >= 2
    (repo / "tests" / "unit" / "test_tautology.py").unlink()

    (repo / "tests" / "unit" / "test_valid_cases.py").write_text(
        "import pytest\n\n"
        "def test_real_assert() -> None:\n"
        "    val = int('7')\n"
        "    assert val == 7\n\n"
        "def test_raises_case() -> None:\n"
        "    with pytest.raises(ValueError):\n"
        "        int('bad')\n",
        encoding="utf-8",
    )
    res_ok = run_consistency_audit(
        repo,
        "ms0",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert res_ok.passed
    assert not [f for f in res_ok.findings if f.rule_id == "R-AUDIT-3"]


def test_r_audit_4_lexical_paths_braces_and_stage_existence(tmp_path: Path) -> None:
    repo = _init_stage_repo(tmp_path, "ms0")

    doc = repo / "docs" / "MILESTONE_PLAYBOOK.md"
    doc.write_text(
        "# Playbook\n\n"
        "请查看docs/SPEC_MODULES.md、以及`./scripts/audit_privacy.py`，还有"
        '"AGENTS.md:10"和AGENTS.md:1-5以及docs/SPEC_MODULES.md#section-1。\n'
        "Hooks: .githooks/{pre-commit,pre-push} and mount "
        "tracks/track_a_llm/runner.py:/workspace/runner.py:ro。\n"
        "External: example-org/sample-repo refs/heads/main feat/milestone-0 "
        "HANDOFF.md workspace/ ledger.sqlite src/cli.py\n",
        encoding="utf-8",
    )
    ok = run_consistency_audit(
        repo,
        "ms0",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert ok.passed

    # Hallucinated path in doc
    doc.write_text("# Playbook\n\nSee src/nonexistent_module.py for details.\n", encoding="utf-8")
    bad_path = run_consistency_audit(
        repo,
        "ms0",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert not bad_path.passed
    assert any(f.rule_id == "R-AUDIT-4" for f in bad_path.findings)

    # Hallucinated brace expansion
    doc.write_text("# Playbook\n\nHooks: .githooks/{pre-commit,ghost_hook}\n", encoding="utf-8")
    bad_brace = run_consistency_audit(
        repo,
        "ms0",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert not bad_brace.passed
    assert any(f.rule_id == "R-AUDIT-4" for f in bad_brace.findings)

    # Missing file whose milestone <= stage
    doc.write_text("# Playbook\n", encoding="utf-8")
    (repo / ".env.example").unlink()
    missing_ms0 = run_consistency_audit(
        repo,
        "ms0",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert not missing_ms0.passed
    assert any(f.rule_id == "R-AUDIT-4" for f in missing_ms0.findings)


def test_r_audit_4_evolve_block_pairing_and_schedule_stage_awareness(tmp_path: Path) -> None:
    repo = _init_stage_repo(tmp_path, "ms1")

    # Unclosed EVOLVE-BLOCK in .py
    (repo / "src" / "evolve_bad.py").write_text(
        "# EVOLVE-BLOCK-START\nx = 1\n",
        encoding="utf-8",
    )
    res_py = run_consistency_audit(
        repo,
        "ms1",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert not res_py.passed
    assert any(f.rule_id == "R-AUDIT-4" for f in res_py.findings)
    (repo / "src" / "evolve_bad.py").unlink()

    # Unclosed EVOLVE-BLOCK in .md
    (repo / "docs" / "evolve_bad.md").write_text(
        "<!-- EVOLVE-BLOCK-START -->\nprompt\n",
        encoding="utf-8",
    )
    res_md = run_consistency_audit(
        repo,
        "ms1",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert not res_md.passed
    assert any(f.rule_id == "R-AUDIT-4" for f in res_md.findings)
    (repo / "docs" / "evolve_bad.md").unlink()

    # Schedule file referencing ms7 target: skipped at ms1 and ms2, enforced at ms7 and ms10
    (repo / "configs" / "schedule_track_a.yaml").write_text(
        "mutable_targets:\n  - tracks/track_a_llm/local_harness.py\n",
        encoding="utf-8",
    )
    res_ms1 = run_consistency_audit(
        repo,
        "ms1",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert res_ms1.passed

    # Also test ms2 (skips ms7 target) and ms7/ms10 (enforces ms7 target)
    repo_ms2 = _init_stage_repo(tmp_path / "r2", "ms2")
    (repo_ms2 / "configs" / "schedule_track_a.yaml").write_text(
        "mutable_targets:\n  - tracks/track_a_llm/local_harness.py\n",
        encoding="utf-8",
    )
    assert run_consistency_audit(
        repo_ms2,
        "ms2",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    ).passed

    repo_ms7 = _init_stage_repo(tmp_path / "r7", "ms7")
    (repo_ms7 / "configs" / "schedule_track_a.yaml").write_text(
        "mutable_targets:\n  - tracks/track_a_llm/local_harness.py\n",
        encoding="utf-8",
    )
    # local_harness.py exists but lacks EVOLVE-BLOCK markers -> fails at ms7
    res_ms7 = run_consistency_audit(
        repo_ms7,
        "ms7",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert not res_ms7.passed
    assert any(f.rule_id == "R-AUDIT-4" for f in res_ms7.findings)

    # Adding paired markers passes at ms7 and ms10
    (repo_ms7 / "tracks" / "track_a_llm" / "local_harness.py").write_text(
        "# EVOLVE-BLOCK-START\nALPHA = 1\n# EVOLVE-BLOCK-END\n",
        encoding="utf-8",
    )
    res_ms7_ok = run_consistency_audit(
        repo_ms7,
        "ms7",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert res_ms7_ok.passed


def test_r_audit_4_cli_subcommand_verification_at_ms7_and_ms10(tmp_path: Path) -> None:
    repo = _init_stage_repo(tmp_path, "ms7")
    ok_res = run_consistency_audit(
        repo,
        "ms7",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert ok_res.passed

    # Remove `report` subcommand from src/cli.py while doc still cites slash shorthand
    (repo / "src" / "cli.py").write_text(
        "def verify() -> int:\n"
        "    return 0\n\n"
        "def ingest() -> int:\n"
        "    return 0\n\n"
        "def baseline() -> int:\n"
        "    return 0\n\n"
        "def run() -> int:\n"
        "    return 0\n",
        encoding="utf-8",
    )
    bad_ms7 = run_consistency_audit(
        repo,
        "ms7",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert not bad_ms7.passed
    assert any(f.rule_id == "R-AUDIT-4" for f in bad_ms7.findings)

    # Verify ms10 >= ms7 (not treated as ms1 lexicographically)
    repo_ms10 = _init_stage_repo(tmp_path / "r10", "ms10")
    (repo_ms10 / "src" / "cli.py").write_text(
        "def verify() -> int:\n    return 0\n",
        encoding="utf-8",
    )
    bad_ms10 = run_consistency_audit(
        repo_ms10,
        "ms10",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert not bad_ms10.passed
    assert any(f.rule_id == "R-AUDIT-4" for f in bad_ms10.findings)


def test_r_audit_4_bilingual_readme_gate_and_layout_warning(tmp_path: Path) -> None:
    repo = _init_stage_repo(tmp_path, "ms11")
    clean = run_consistency_audit(
        repo,
        "ms11",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert clean.passed
    assert clean.warning_count == 0

    # Differing heading count or code-block count emits warning while keeping passed=True
    en_readme = repo / "README.en.md"
    orig_en = en_readme.read_text(encoding="utf-8")
    en_readme.write_text(
        orig_en + "\n## Extra Section\n",
        encoding="utf-8",
    )
    warn_res = run_consistency_audit(
        repo,
        "ms11",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert warn_res.passed
    assert warn_res.warning_count >= 1
    assert any(f.rule_id == "R-AUDIT-4" and f.severity == "warning" for f in warn_res.findings)

    en_readme.write_text(
        orig_en + "\n```bash\necho two\n```\n",
        encoding="utf-8",
    )
    warn_code_res = run_consistency_audit(
        repo,
        "ms11",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert warn_code_res.passed
    assert warn_code_res.warning_count >= 1
    assert any(f.rule_id == "R-AUDIT-4" and f.severity == "warning" for f in warn_code_res.findings)

    # Missing module M18 or uppercase marker causes hard error
    marker_todo = "TO" + "DO"
    en_readme.write_text(
        "[简体中文](./README.md) | [English](./README.en.md)\n\n"
        f"# Title\n\n{marker_todo}\n"
        "![arch](docs/assets/architecture_overview.svg)\n"
        "![loops](docs/assets/four_loops_workflow.svg)\n"
        "![perm](docs/assets/permission_boundaries.svg)\n"
        "```bash\necho ok\n```\n",
        encoding="utf-8",
    )
    err_res = run_consistency_audit(
        repo,
        "ms11",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert not err_res.passed
    assert err_res.error_count >= 1


def test_r_audit_5_blocks_ultralytics_gpl_and_requires_mit_apache(tmp_path: Path) -> None:
    repo = _init_stage_repo(tmp_path, "ms2")

    # Block ultralytics in gpu optional group
    pyproject = repo / "pyproject.toml"
    orig_toml = pyproject.read_text(encoding="utf-8")
    pyproject.write_text(
        orig_toml.replace('"torch>=2.2"', '"torch>=2.2", "ultralytics>=8.0"'),
        encoding="utf-8",
    )
    bad_toml = run_consistency_audit(
        repo,
        "ms2",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert not bad_toml.passed
    assert any(f.rule_id == "R-AUDIT-5" for f in bad_toml.findings)
    pyproject.write_text(orig_toml, encoding="utf-8")

    # Block ultralytics AST import
    (repo / "src" / "bad_ultralytics.py").write_text(
        "import ultralytics\n\n"
        "def run() -> str:\n"
        "    return str(ultralytics)\n",
        encoding="utf-8",
    )
    bad_import = run_consistency_audit(
        repo,
        "ms2",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert not bad_import.passed
    assert any(f.rule_id == "R-AUDIT-5" for f in bad_import.findings)
    (repo / "src" / "bad_ultralytics.py").unlink()

    # Block non-MIT/Apache-2.0 project license in pyproject.toml
    pyproject.write_text(
        orig_toml.replace('license = { text = "MIT" }', 'license = { text = "GPL-3.0" }'),
        encoding="utf-8",
    )
    bad_lic = run_consistency_audit(
        repo,
        "ms2",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert not bad_lic.passed
    assert any(f.rule_id == "R-AUDIT-5" for f in bad_lic.findings)


def test_r_audit_6_five_layer_imports_and_pure_stdlib(tmp_path: Path) -> None:
    repo = _init_stage_repo(tmp_path, "ms7")

    cases = [
        ("src/contracts/bad_l0.py", "from src.runtime import ledger\nX = ledger\n"),
        ("eval_readonly/judges/bad_l1_pkg.py", "import pydantic\nX = pydantic\n"),
        (
            "eval_readonly/judges/bad_l1_rel.py",
            "from ..baselines import base_baseline\nX = base_baseline\n",
        ),
        ("src/outer/bad_l2.py", "from src.runtime import ledger\nX = ledger\n"),
        (
            "tracks/track_b_vision/bad_l3.py",
            "from src.contracts import exceptions\nX = exceptions\n",
        ),
        (
            "tracks/track_a_llm/bad_l3_j.py",
            "from eval_readonly.judges import pareto_scorer\nX = pareto_scorer\n",
        ),
        ("src/cli.py", "from tracks.track_a_llm import runner\nX = runner\n"),
        (
            "scripts/verify_readonly_hash.py",
            "from eval_readonly.judges import pareto_scorer\nX = pareto_scorer\n",
        ),
        ("scripts/audit_privacy.py", "import yaml\nX = yaml\n"),
        ("src/outer/bad_framework.py", "import langchain\nX = langchain\n"),
    ]

    for rel, code in cases:
        target = repo / rel
        prev = target.read_text(encoding="utf-8") if target.exists() else None
        target.write_text(code, encoding="utf-8")
        res = run_consistency_audit(
            repo,
            "ms7",
            base_ref="main",
            allowed_prefixes=_all_prefixes(),
        )
        assert not res.passed, f"Expected R-AUDIT-6 failure for {rel}"
        assert any(f.rule_id == "R-AUDIT-6" for f in res.findings), f"Missing R-AUDIT-6 for {rel}"
        if prev is not None:
            target.write_text(prev, encoding="utf-8")
        else:
            target.unlink()

    # Allowed relative level=1 inside eval_readonly/judges/
    (repo / "eval_readonly" / "judges" / "good_rel.py").write_text(
        "from . import pareto_scorer\nX = pareto_scorer\n",
        encoding="utf-8",
    )
    ok_res = run_consistency_audit(
        repo,
        "ms7",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert ok_res.passed


def test_r_audit_7_scope_deviation_log_enforces_stage_and_defect_id(tmp_path: Path) -> None:
    repo = _init_stage_repo(tmp_path, "ms1")
    _git(repo, "checkout", "-b", "feat/milestone-1")

    # Modify a file outside allowed_prefixes (e.g. scripts/audit_consistency.py)
    (repo / "scripts" / "audit_consistency.py").write_text("VALUE = 2\n", encoding="utf-8")

    # 1) No deviation log -> fail
    no_log = run_consistency_audit(
        repo,
        "ms1",
        base_ref="main",
        allowed_prefixes=("configs/", "src/contracts/", "PROGRESS.md"),
        deviation_log=repo / "PROGRESS.md",
    )
    assert not no_log.passed
    assert any(f.rule_id == "R-AUDIT-7" for f in no_log.findings)

    # 2) Stale entry from ms0 -> still fail
    progress = repo / "PROGRESS.md"
    progress.write_text(
        "# Progress\n\n"
        "## Scope Deviation Log\n\n"
        "| milestone | file_path | defect_id | reason |\n"
        "| :--- | :--- | :--- | :--- |\n"
        "| `ms0` | `scripts/audit_consistency.py` | `DEF-001` | stale entry |\n",
        encoding="utf-8",
    )
    stale = run_consistency_audit(
        repo,
        "ms1",
        base_ref="main",
        allowed_prefixes=("configs/", "src/contracts/", "PROGRESS.md"),
        deviation_log=progress,
    )
    assert not stale.passed
    assert any(f.rule_id == "R-AUDIT-7" for f in stale.findings)

    # 3) Empty defect_id -> still fail
    progress.write_text(
        "# Progress\n\n"
        "## Scope Deviation Log\n\n"
        "| milestone | file_path | defect_id | reason |\n"
        "| :--- | :--- | :--- | :--- |\n"
        "| `ms1` | `scripts/audit_consistency.py` | `` | missing defect |\n",
        encoding="utf-8",
    )
    empty_def = run_consistency_audit(
        repo,
        "ms1",
        base_ref="main",
        allowed_prefixes=("configs/", "src/contracts/", "PROGRESS.md"),
        deviation_log=progress,
    )
    assert not empty_def.passed

    # 4) Valid ms1 deviation log entry -> pass
    progress.write_text(
        "# Progress\n\n"
        "## Scope Deviation Log\n\n"
        "| milestone | file_path | defect_id | reason |\n"
        "| :--- | :--- | :--- | :--- |\n"
        "| `ms1` | `scripts/audit_consistency.py` | `DEF-101` | approved fix |\n",
        encoding="utf-8",
    )
    valid = run_consistency_audit(
        repo,
        "ms1",
        base_ref="main",
        allowed_prefixes=("configs/", "src/contracts/", "PROGRESS.md"),
        deviation_log=progress,
    )
    assert valid.passed


def test_consistency_cli_main_and_json_output(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_stage_repo(tmp_path, "ms0")
    rc_ok = consistency_main(
        [
            "--repo-root",
            str(repo),
            "--stage",
            "ms0",
            "--base-ref",
            "main",
            "--json",
        ]
    )
    assert rc_ok == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["passed"] is True
    assert payload["stage"] == "ms0"
    assert payload["error_count"] == 0

    (repo / "src" / "bad.py").write_text("def f() -> None:\n    pass\n", encoding="utf-8")
    rc_fail = consistency_main(
        [
            "--repo-root",
            str(repo),
            "--stage",
            "ms0",
            "--base-ref",
            "main",
            "--allowed-prefixes",
            "src/",
            "--json",
        ]
    )
    assert rc_fail == 1
    fail_payload = json.loads(capsys.readouterr().out)
    assert fail_payload["passed"] is False
    assert fail_payload["error_count"] >= 1


# ---------------------------------------------------------------------------
# Privacy Auditor Tests (R-PRIV-1 .. R-PRIV-5)
# ---------------------------------------------------------------------------


def test_is_allowed_email_whitelist() -> None:
    allowed = (
        "12345+alice" + "@" + "users.noreply.github.com",
        "bot" + "@" + "ci.invalid",
        "dev" + "@" + "example.com",
    )
    rejected = (
        "alice" + "@" + "gmail.com",
        "bob" + "@" + "company.org",
        "spoof" + "@" + "users.noreply.github.com.attacker.org",
        "",
        "not-an-email",
    )
    for email in allowed:
        assert is_allowed_email(email), f"Expected allowed: {email}"
    for email in rejected:
        assert not is_allowed_email(email), f"Expected rejected: {email}"


def test_r_priv_1_secrets_pem_high_entropy_hex_exempt_and_dotenv(tmp_path: Path) -> None:
    repo = _init_privacy_repo(tmp_path)

    # Exempt SHA1/SHA256 hex digests and .env.example
    (repo / "hashes.txt").write_text(
        f'commit_sha = "{"a" * 40}"\n'
        f'sha256_digest = "{"0123456789abcdef" * 4}"\n',
        encoding="utf-8",
    )
    (repo / ".env.example").write_text("OPENAI_API_KEY=your-key-here\n", encoding="utf-8")
    clean = run_privacy_audit(repo, "all")
    assert isinstance(clean, PrivacyAuditResult)
    assert clean.passed

    # Dynamic API keys, PEM header, and high-entropy assignment
    high_ent = "xK9$mP2qR7vZ" + "4nW8jB5tY1cL6hF3"
    assign_key = "api_" + "secret"
    secret_vectors = [
        "key = '" + "sk" + "-proj-" + "AbCdEfGhIjKlMnOpQrStUvWx1234'\n",
        "tok = '" + "gh" + "p_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8'\n",
        "pem = '" + "-----BEGIN " + "RSA PRIVATE KEY" + "-----'\n",
        f'{assign_key} = "{high_ent}"\n',
    ]
    for idx, content in enumerate(secret_vectors):
        f_path = repo / f"leak_{idx}.py"
        f_path.write_text(content, encoding="utf-8")
        res = run_privacy_audit(repo, "all")
        assert not res.passed
        assert any(isinstance(f, PrivacyFinding) and f.rule_id == "R-PRIV-1" for f in res.findings)
        f_path.unlink()

    # Non-exempt .env.local must be blocked
    (repo / ".env.local").write_text("EMPTY=1\n", encoding="utf-8")
    env_res = run_privacy_audit(repo, "all")
    assert not env_res.passed
    assert any(f.rule_id == "R-PRIV-1" for f in env_res.findings)


def test_r_priv_2_host_paths_shebangs_mounts_and_url_safety(tmp_path: Path) -> None:
    repo = _init_privacy_repo(tmp_path)

    # Allowed URLs, placeholders, shebangs, and container mount points
    (repo / "safe_paths.py").write_text(
        "#!/usr/bin/env python3\n"
        'URL_HTTPS = "https://example.com/v1/chat"\n'
        'URL_SQLITE = "sqlite:///var/tmp/local.db"\n'
        'PLACEHOLDER = "/home/' + '<user>/workspace"\n'
        'MOUNTS = ("/workspace", "/train_data", "/slices", "/inputs", "/outputs", "/artifact")\n',
        encoding="utf-8",
    )
    ok = run_privacy_audit(repo, "all")
    assert ok.passed

    bad_paths = [
        'P = "' + "C:" + "\\\\Users\\\\alice\\\\repo" + '"\n',
        'P = "' + "D:" + "/projects/secret" + '"\n',
        'P = "' + "\\\\" + "\\\\fileserver\\\\share" + '"\n',
        'P = "' + "/Users/" + "alice/Documents" + '"\n',
        'P = "' + "/Volumes/" + "ExternalDisk/data" + '"\n',
        'P = "' + "/home/" + "alice/secret" + '"\n',
        'P = "' + "/root/" + ".ssh/config" + '"\n',
        'P = "' + "/mnt/" + "c/Users/alice" + '"\n',
    ]
    for idx, content in enumerate(bad_paths):
        p = repo / f"path_{idx}.py"
        p.write_text(content, encoding="utf-8")
        res = run_privacy_audit(repo, "all")
        assert not res.passed, f"Expected R-PRIV-2 for vector {idx}"
        assert any(f.rule_id == "R-PRIV-2" for f in res.findings)
        p.unlink()


def test_r_priv_2_ips_loopback_proxy_cn_ids_and_wechat(tmp_path: Path) -> None:
    repo = _init_privacy_repo(tmp_path)

    # Allowed: bare loopback IP in prose, invalid checksum 18-digit number, snake_case wx identifier
    invalid_id = _make_cn_id_18("110105" + "19900101" + "001")
    flipped_last = "0" if invalid_id[-1] != "0" else "1"
    bad_checksum_id = invalid_id[:-1] + flipped_last

    (repo / "safe_notes.py").write_text(
        f'PROSE = "Bind only to {"127.0" + ".0.1"} in local documentation."\n'
        f'NOT_ID = "{bad_checksum_id}"\n'
        "my_wx_handler_config = 1\n"
        'DOC_STR = "WeChat integration architecture notes"\n',
        encoding="utf-8",
    )
    assert run_privacy_audit(repo, "all").passed

    bad_vectors = [
        'IP1 = "' + "192" + ".168.1.42" + '"\n',
        'IP2 = "' + "10" + ".24.0.8" + '"\n',
        'IP3 = "' + "172" + ".16.8.1" + '"\n',
        'PROXY = "' + "http://" + "127.0" + ".0.1:7890" + '"\n',
        'CN_ID = "' + invalid_id + '"\n',
        'MOBILE = "' + "138" + "12345678" + '"\n',
        'WX1 = "' + "wxid" + "_abcd1234" + '"\n',
        'WX2 = "' + "wechat" + ": alice_wx99" + '"\n',
        'EMAIL = "' + "alice" + "@" + "gmail.com" + '"\n',
    ]
    for idx, content in enumerate(bad_vectors):
        p = repo / f"pii_{idx}.py"
        p.write_text(content, encoding="utf-8")
        res = run_privacy_audit(repo, "all")
        assert not res.passed, f"Expected R-PRIV-2 for PII vector {idx}"
        assert any(f.rule_id == "R-PRIV-2" for f in res.findings)
        p.unlink()


def test_r_priv_2_uv_lock_rules(tmp_path: Path) -> None:
    repo = _init_privacy_repo(tmp_path)
    sha = "a1b2c3d4" * 8
    (repo / "uv.lock").write_text(
        "version = 1\n\n"
        "[[package]]\n"
        'name = "pydantic"\n'
        'source = { registry = "https://pypi.org/simple" }\n'
        f'sdist = {{ url = "https://files.pythonhosted.org/packages/a.tar.gz", '
        f'hash = "sha256:{sha}" }}\n',
        encoding="utf-8",
    )
    assert run_privacy_audit(repo, "all").passed

    # Third-party mirror URL in uv.lock -> fail
    (repo / "uv.lock").write_text(
        'source = { registry = "https://mirror.example.org/simple" }\n',
        encoding="utf-8",
    )
    bad_mirror = run_privacy_audit(repo, "all")
    assert not bad_mirror.passed
    assert any(f.rule_id == "R-PRIV-2" for f in bad_mirror.findings)


def test_r_priv_3_git_config_and_commit_trailer_emails(tmp_path: Path) -> None:
    repo = _init_privacy_repo(tmp_path)

    bad_email = "alice" + "@" + "gmail.com"
    _git(repo, "config", "user.email", bad_email)
    bad_cfg = run_privacy_audit(repo, "all")
    assert not bad_cfg.passed
    assert any(f.rule_id == "R-PRIV-3" for f in bad_cfg.findings)

    # Restore valid config email and add commit with Co-Authored-By non-whitelisted trailer
    _git(repo, "config", "user.email", _WHITELISTED_EMAIL)
    (repo / "note.txt").write_text("hello\n", encoding="utf-8")
    _git(repo, "add", "note.txt")
    _git(
        repo,
        "commit",
        "-m",
        f"feat: add note\n\nCo-Authored-By: Helper <{bad_email}>\n",
    )
    bad_commit = run_privacy_audit(repo, "commit_range", commit_range="HEAD~1..HEAD")
    assert not bad_commit.passed
    assert any(f.rule_id == "R-PRIV-3" for f in bad_commit.findings)


def test_r_priv_4_symlinks_banned_extensions_and_size_caps(tmp_path: Path) -> None:
    repo = _init_privacy_repo(tmp_path)

    # Allowed svg and small jsonl
    (repo / "docs" / "assets").mkdir(parents=True)
    (repo / "docs" / "assets" / "diag.svg").write_text("<svg></svg>\n", encoding="utf-8")
    (repo / "eval_readonly" / "datasets").mkdir(parents=True)
    (repo / "eval_readonly" / "datasets" / "ok.jsonl").write_text('{"id": 1}\n', encoding="utf-8")
    assert run_privacy_audit(repo, "all").passed

    # Banned extension (.pt)
    pt_file = repo / "weights.pt"
    pt_file.write_bytes(b"123")
    res_ext = run_privacy_audit(repo, "all")
    assert not res_ext.passed
    assert any(f.rule_id == "R-PRIV-4" for f in res_ext.findings)
    pt_file.unlink()

    # Symlink
    link_path = repo / "link.py"
    link_path.symlink_to(repo / "clean.py")
    res_sym = run_privacy_audit(repo, "all")
    assert not res_sym.passed
    assert any(f.rule_id == "R-PRIV-4" for f in res_sym.findings)
    link_path.unlink()

    # Dataset jsonl > 512KB
    big_jsonl = repo / "eval_readonly" / "datasets" / "big.jsonl"
    big_jsonl.write_bytes(b'{"a":1}\n' * 75000)
    res_ds = run_privacy_audit(repo, "all")
    assert not res_ds.passed
    assert any(f.rule_id == "R-PRIV-4" for f in res_ds.findings)
    big_jsonl.unlink()

    # Tracked/untracked regular file > 2MB
    big_txt = repo / "huge.txt"
    big_txt.write_bytes(b"x" * (2 * 1024 * 1024 + 64))
    res_big = run_privacy_audit(repo, "all")
    assert not res_big.passed
    assert any(f.rule_id == "R-PRIV-4" for f in res_big.findings)


def test_r_priv_5_regex_def_exemption_scope(tmp_path: Path) -> None:
    repo = _init_privacy_repo(tmp_path)
    (repo / "scripts").mkdir()
    (repo / "src" / "contracts").mkdir(parents=True)
    regex_marker = "# privacy-audit: " + "regex-def"

    # Allowed on regex line in scripts/audit_privacy.py and src/contracts/redactor.py
    (repo / "scripts" / "audit_privacy.py").write_text(
        f'import re\nPAT = re.compile(r"abc")  {regex_marker}\n',
        encoding="utf-8",
    )
    (repo / "src" / "contracts" / "redactor.py").write_text(
        f'import re\nPAT = re.compile(r"xyz")  {regex_marker}\n',
        encoding="utf-8",
    )
    assert run_privacy_audit(repo, "all").passed

    # Forbidden on non-regex line in audit_privacy.py
    (repo / "scripts" / "audit_privacy.py").write_text(
        f"X = 1  {regex_marker}\n",
        encoding="utf-8",
    )
    bad_line = run_privacy_audit(repo, "all")
    assert not bad_line.passed
    assert any(f.rule_id == "R-PRIV-5" for f in bad_line.findings)
    (repo / "scripts" / "audit_privacy.py").unlink()

    # Forbidden in any other file
    (repo / "scripts" / "other.py").write_text(
        f'import re\nPAT = re.compile(r"abc")  {regex_marker}\n',
        encoding="utf-8",
    )
    bad_file = run_privacy_audit(repo, "all")
    assert not bad_file.passed
    assert any(f.rule_id == "R-PRIV-5" for f in bad_file.findings)


def test_privacy_modes_staged_pre_push_stdin_and_ignored_skip(tmp_path: Path) -> None:
    repo = _init_privacy_repo(tmp_path)

    # Ignored files (.env, HANDOFF.md, .agents/handoff/, workspace/) must NEVER be scanned in `all`
    (repo / ".env").write_text("SECRET=" + "sk" + "-proj-" + "AbCdEf1234567890\n", encoding="utf-8")
    (repo / "HANDOFF.md").write_text("host=" + "/home/" + "alice/secret\n", encoding="utf-8")
    (repo / ".agents" / "handoff").mkdir(parents=True)
    (repo / ".agents" / "handoff" / "note.md").write_text(
        "ip=" + "192" + ".168.0.1\n",
        encoding="utf-8",
    )
    (repo / "workspace").mkdir()
    (repo / "workspace" / "tmp.txt").write_text("ip=" + "10" + ".0.0.1\n", encoding="utf-8")
    assert run_privacy_audit(repo, "all").passed

    # staged mode ignores unstaged leak, catches staged leak
    (repo / "unstaged.py").write_text("X = '" + "192" + ".168.1.9'\n", encoding="utf-8")
    assert run_privacy_audit(repo, "staged").passed
    (repo / "staged_ok.py").write_text("Y = 1\n", encoding="utf-8")
    _git(repo, "add", "staged_ok.py")
    assert run_privacy_audit(repo, "staged").passed
    (repo / "staged_bad.py").write_text("Z = '" + "192" + ".168.1.9'\n", encoding="utf-8")
    _git(repo, "add", "staged_bad.py")
    staged_res = run_privacy_audit(repo, "staged")
    assert not staged_res.passed
    assert any(f.rule_id == "R-PRIV-2" for f in staged_res.findings)

    # Reset working tree for pre_push_stdin tests
    _git(repo, "reset", "--hard", "HEAD")
    _git(repo, "clean", "-fd")

    base_sha = _git(repo, "rev-parse", "HEAD").stdout.strip()

    # 1) Delete remote ref -> passes immediately
    del_res = run_privacy_audit(
        repo,
        "pre_push_stdin",
        stdin_lines=[f"refs/heads/old {'0' * 40} refs/heads/old {base_sha}"],
    )
    assert del_res.passed

    # 2) Clean commit + annotated tag with bad tagger email -> R-PRIV-3
    (repo / "clean2.py").write_text("A = 2\n", encoding="utf-8")
    _git(repo, "add", "clean2.py")
    _git(repo, "commit", "-m", "clean2")
    head_sha = _git(repo, "rev-parse", "HEAD").stdout.strip()

    bad_tagger = "tagger" + "@" + "gmail.com"
    _git(
        repo,
        "tag",
        "-a",
        "v0.1-bad",
        head_sha,
        "-m",
        "release",
        env={"GIT_COMMITTER_EMAIL": bad_tagger, "GIT_AUTHOR_EMAIL": bad_tagger},
    )
    tag_sha = _git(repo, "rev-parse", "v0.1-bad").stdout.strip()
    tag_res = run_privacy_audit(
        repo,
        "pre_push_stdin",
        stdin_lines=[f"refs/tags/v0.1-bad {tag_sha} refs/tags/v0.1-bad {'0' * 40}"],
    )
    assert not tag_res.passed
    assert any(f.rule_id == "R-PRIV-3" for f in tag_res.findings)

    # 3) First-time branch push (remote_sha == 0*40) with leaked IP in new commit
    _git(repo, "checkout", "-b", "feat/new-branch")
    (repo / "branch_leak.py").write_text('HOST = "' + "10" + ".1.2.3" + '"\n', encoding="utf-8")
    _git(repo, "add", "branch_leak.py")
    _git(repo, "commit", "-m", "branch leak")
    branch_sha = _git(repo, "rev-parse", "HEAD").stdout.strip()

    branch_ref = "refs/heads/feat/new-branch"
    first_push = run_privacy_audit(
        repo,
        "pre_push_stdin",
        stdin_lines=[f"{branch_ref} {branch_sha} {branch_ref} {'0' * 40}"],
    )
    assert not first_push.passed
    assert any(f.rule_id == "R-PRIV-2" for f in first_push.findings)

    # 4) Commit range push catching the same leak
    range_push = run_privacy_audit(
        repo,
        "pre_push_stdin",
        stdin_lines=[f"{branch_ref} {branch_sha} {branch_ref} {head_sha}"],
    )
    assert not range_push.passed
    assert any(f.rule_id == "R-PRIV-2" for f in range_push.findings)


def test_privacy_cli_main_and_json_output(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_privacy_repo(tmp_path)
    rc_ok = privacy_main(["--repo-root", str(repo), "--all", "--json"])
    assert rc_ok == 0
    ok_payload = json.loads(capsys.readouterr().out)
    assert ok_payload["passed"] is True
    assert ok_payload["mode"] == "all"
    assert ok_payload["scanned_count"] >= 1

    (repo / "bad.py").write_text('IP = "' + "192" + ".168.10.20" + '"\n', encoding="utf-8")
    rc_fail = privacy_main(["--repo-root", str(repo), "--all", "--json"])
    assert rc_fail == 1
    fail_payload = json.loads(capsys.readouterr().out)
    assert fail_payload["passed"] is False
    assert len(fail_payload["findings"]) >= 1


def test_ms12_gate_upgrades_api_layer_frontend_and_package_lock(tmp_path: Path) -> None:
    # 1) R-AUDIT-4 ignores HTTP routes starting with /, validates frontend/ prefixes,
    #    stage-gates serve/export-openapi to ms12, and checks FRONTEND_INTEGRATION parity at ms13+
    repo = _init_stage_repo(tmp_path / "r12", "ms12")
    (repo / "docs" / "API_SPEC.md").write_text(
        "# API Spec\n\n"
        "Health route: [Health](/api/v1/health)\n"
        "Future UI: `frontend/src/App.tsx` and `deploy/nginx.conf`\n"
        "CLI: `rsi serve` and `rsi export-openapi`\n",
        encoding="utf-8",
    )
    ok_ms12 = run_consistency_audit(
        repo,
        "ms12",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert ok_ms12.passed, f"Unexpected findings at ms12: {ok_ms12.findings}"

    # Unregistered frontend/ file fails R-AUDIT-4
    (repo / "docs" / "API_SPEC.md").write_text(
        "# API Spec\n\nBad path `frontend/rogue.ts`\n",
        encoding="utf-8",
    )
    bad_fe = run_consistency_audit(
        repo,
        "ms12",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert not bad_fe.passed
    assert any(f.rule_id == "R-AUDIT-4" for f in bad_fe.findings)
    (repo / "docs" / "API_SPEC.md").write_text("# API Spec\n", encoding="utf-8")

    # 2) R-AUDIT-6: src/api/ is L4 composition root; L0-L3 cannot import src.api;
    #    scripts/run_e2e_stack.py and scripts/smoke_deploy_check.py must be pure stdlib
    (repo / "src" / "api" / "app.py").write_text(
        "from src.contracts.schemas.common import TrackId\n"
        "from src.runtime.ledger import SqliteLedger\n"
        "X = (TrackId, SqliteLedger)\n",
        encoding="utf-8",
    )
    ok_api = run_consistency_audit(
        repo,
        "ms12",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert ok_api.passed

    for rel, code in (
        ("src/api/bad_tracks.py", "from tracks.track_a_llm import runner\nX = runner\n"),
        ("src/api/bad_cli.py", "from src import cli\nX = cli\n"),
        ("src/contracts/bad_api.py", "from src.api import app\nX = app\n"),
        ("src/outer/bad_api.py", "from src.api import app\nX = app\n"),
    ):
        target = repo / rel
        target.write_text(code, encoding="utf-8")
        res = run_consistency_audit(
            repo,
            "ms12",
            base_ref="main",
            allowed_prefixes=_all_prefixes(),
        )
        assert not res.passed, f"Expected R-AUDIT-6 failure for {rel}"
        assert any(f.rule_id == "R-AUDIT-6" for f in res.findings)
        target.unlink()

    # 3) R-AUDIT-4 bilingual FRONTEND_INTEGRATION parity + R-AUDIT-5 package-lock.json
    repo15 = _init_stage_repo(tmp_path / "r15", "ms15")
    (repo15 / "scripts" / "run_e2e_stack.py").write_text(
        "import yaml\nX = yaml\n", encoding="utf-8"
    )
    bad_e2e_stdlib = run_consistency_audit(
        repo15,
        "ms15",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert not bad_e2e_stdlib.passed
    assert any(f.rule_id == "R-AUDIT-6" for f in bad_e2e_stdlib.findings)
    (repo15 / "scripts" / "run_e2e_stack.py").write_text(
        "import json\nX = json\n", encoding="utf-8"
    )

    (repo15 / "scripts" / "smoke_deploy_check.py").write_text(
        "import httpx\nX = httpx\n", encoding="utf-8"
    )
    bad_smoke_stdlib = run_consistency_audit(
        repo15,
        "ms15",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert not bad_smoke_stdlib.passed
    assert any(f.rule_id == "R-AUDIT-6" for f in bad_smoke_stdlib.findings)
    (repo15 / "scripts" / "smoke_deploy_check.py").write_text(
        "import urllib.request\nX = urllib.request\n", encoding="utf-8"
    )

    (repo15 / "frontend" / "package.json").write_text(
        json.dumps(
            {
                "name": "rsi-console",
                "license": "MIT",
                "dependencies": {"react": "^19.0.0"},
            }
        ),
        encoding="utf-8",
    )
    (repo15 / "frontend" / "package-lock.json").write_text(
        json.dumps(
            {
                "lockfileVersion": 3,
                "packages": {
                    "": {"license": "MIT"},
                    "node_modules/react": {
                        "version": "19.0.0",
                        "resolved": "https://registry.npmjs.org/react/-/react-19.0.0.tgz",
                        "integrity": "sha512-" + "sk" + "-proj-notasecretIntegrityHash==",
                        "license": "MIT",
                    },
                    "node_modules/build-tool": {
                        "version": "1.0.0",
                        "resolved": "https://registry.npmjs.org/build-tool/-/build-tool-1.0.0.tgz",
                        "integrity": "sha512-abc==",
                        "license": "MPL-2.0",
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    ok_fe = run_consistency_audit(
        repo15,
        "ms15",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert ok_fe.passed

    # Copyleft in package-lock.json fails R-AUDIT-5
    (repo15 / "frontend" / "package-lock.json").write_text(
        json.dumps(
            {
                "lockfileVersion": 3,
                "packages": {
                    "node_modules/badpkg": {
                        "version": "1.0.0",
                        "resolved": "https://registry.npmjs.org/badpkg/-/badpkg-1.0.0.tgz",
                        "license": "GPL-3.0-only",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    bad_gpl = run_consistency_audit(
        repo15,
        "ms15",
        base_ref="main",
        allowed_prefixes=_all_prefixes(),
    )
    assert not bad_gpl.passed
    assert any(f.rule_id == "R-AUDIT-5" for f in bad_gpl.findings)

    # 4) Privacy audit for frontend/package-lock.json
    priv_dir = tmp_path / "priv_pkg"
    priv_dir.mkdir(parents=True, exist_ok=True)
    priv_repo = _init_privacy_repo(priv_dir)
    (priv_repo / "frontend").mkdir(parents=True)
    lock_path = priv_repo / "frontend" / "package-lock.json"
    # Valid lockfile: integrity SRI skipped even if high entropy, resolved on registry.npmjs.org
    lock_path.write_text(
        json.dumps(
            {
                "lockfileVersion": 3,
                "packages": {
                    "node_modules/react": {
                        "version": "19.0.0",
                        "resolved": "https://registry.npmjs.org/react/-/react-19.0.0.tgz",
                        "integrity": "sha512-xK9$mP2qR7vZ4nW8jB5tY1cL6hF3==",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    assert run_privacy_audit(priv_repo, "all").passed

    # Bad resolved URL
    lock_path.write_text(
        json.dumps(
            {
                "lockfileVersion": 3,
                "packages": {
                    "node_modules/react": {
                        "resolved": "https://evil.example.com/react.tgz",
                        "integrity": "sha512-abc==",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    bad_res = run_privacy_audit(priv_repo, "all")
    assert not bad_res.passed
    assert any(f.rule_id == "R-PRIV-2" for f in bad_res.findings)

    # Host path in remaining field
    lock_path.write_text(
        json.dumps(
            {
                "lockfileVersion": 3,
                "packages": {
                    "node_modules/local": {
                        "resolved": "",
                        "note": "/home/" + "alice/secret",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    bad_host = run_privacy_audit(priv_repo, "all")
    assert not bad_host.passed
    assert any(f.rule_id == "R-PRIV-2" for f in bad_host.findings)
