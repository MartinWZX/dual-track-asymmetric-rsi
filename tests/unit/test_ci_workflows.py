"""Blind unit tests for MS16 5-job GitHub Actions CI workflow (R-CI-1..R-CI-6)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
CI_WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "ci.yml"

_LOOPBACK_PROTO_PORT_RE = re.compile(
    r"(?i)\b(?:https?|socks5h?|socks4a?)://(?:127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}\b"
)
_ALLOWED_ACTION_PREFIXES = ("actions/", "astral-sh/")
_PINNED_VERSION_TAG_RE = re.compile(r"@v\d+(?:\.\d+\.\d+)?$")
_REQUIRED_JOBS = {
    "backend-gates",
    "frontend-gates",
    "playwright-e2e",
    "deploy-smoke",
    "ci-gate-summary",
}


def _load_ci_workflow() -> tuple[str, dict[Any, Any]]:
    assert CI_WORKFLOW_PATH.is_file(), "Missing .github/workflows/ci.yml"
    raw = CI_WORKFLOW_PATH.read_text(encoding="utf-8")
    data = yaml.safe_load(raw)
    assert isinstance(data, dict), "ci.yml root must parse to a YAML mapping"
    return raw, data


def _extract_triggers(workflow: dict[Any, Any]) -> dict[str, Any]:
    # PyYAML 1.1 parses unquoted `on:` as boolean True unless quoted.
    triggers = workflow["on"] if "on" in workflow else workflow.get(True)
    assert isinstance(triggers, dict), "ci.yml must define mapping triggers under `on:`"
    return triggers


def _normalize_needs(raw_needs: Any) -> set[str]:
    if raw_needs is None:
        return set()
    if isinstance(raw_needs, str):
        return {raw_needs}
    if isinstance(raw_needs, list):
        return {str(item) for item in raw_needs}
    raise AssertionError(f"Unsupported needs structure: {raw_needs!r}")


def _job_run_commands(job: dict[str, Any]) -> str:
    steps = job.get("steps", [])
    assert isinstance(steps, list)
    chunks: list[str] = []
    for step in steps:
        if isinstance(step, dict) and isinstance(step.get("run"), str):
            chunks.append(step["run"])
    return "\n".join(chunks)


def test_ci_workflow_triggers_permissions_and_concurrency() -> None:
    _raw, wf = _load_ci_workflow()
    triggers = _extract_triggers(wf)

    assert "push" in triggers and isinstance(triggers["push"], dict)
    assert triggers["push"].get("branches") == ["main"]

    assert "pull_request" in triggers and isinstance(triggers["pull_request"], dict)
    assert triggers["pull_request"].get("branches") == ["main"]

    assert "workflow_dispatch" in triggers

    assert wf.get("permissions") == {"contents": "read"}

    concurrency = wf.get("concurrency")
    assert isinstance(concurrency, dict), "Top-level concurrency mapping is required"
    group = concurrency.get("group")
    assert isinstance(group, str) and bool(group.strip())
    assert concurrency.get("cancel-in-progress") is True


def test_ci_workflow_uses_only_official_pinned_actions() -> None:
    _raw, wf = _load_ci_workflow()
    jobs = wf.get("jobs", {})
    assert isinstance(jobs, dict) and jobs

    found_uses: list[str] = []
    for job_id, job in jobs.items():
        assert isinstance(job, dict), f"Job {job_id} must be a mapping"
        steps = job.get("steps", [])
        assert isinstance(steps, list) and steps, f"Job {job_id} must define steps"
        for step in steps:
            if not isinstance(step, dict):
                continue
            uses = step.get("uses")
            if uses is None:
                continue
            assert isinstance(uses, str)
            found_uses.append(uses)
            assert uses.startswith(_ALLOWED_ACTION_PREFIXES), (
                f"Disallowed third-party action {uses!r} in job {job_id}"
            )
            assert _PINNED_VERSION_TAG_RE.search(uses) is not None, (
                f"Action {uses!r} in job {job_id} must be pinned to an explicit @vN tag"
            )

    assert found_uses, "Expected at least one action `uses:` step"


def test_ci_workflow_five_jobs_and_dependency_dag() -> None:
    _raw, wf = _load_ci_workflow()
    jobs = wf.get("jobs", {})
    assert isinstance(jobs, dict)
    assert set(jobs.keys()) == _REQUIRED_JOBS

    for job_id, job in jobs.items():
        assert job.get("runs-on") == "ubuntu-latest", f"{job_id} must run on ubuntu-latest"

    assert _normalize_needs(jobs["backend-gates"].get("needs")) == set()
    assert _normalize_needs(jobs["frontend-gates"].get("needs")) == set()
    assert _normalize_needs(jobs["playwright-e2e"].get("needs")) == {
        "backend-gates",
        "frontend-gates",
    }
    assert _normalize_needs(jobs["deploy-smoke"].get("needs")) == {
        "backend-gates",
        "frontend-gates",
    }

    summary = jobs["ci-gate-summary"]
    assert _normalize_needs(summary.get("needs")) == {
        "backend-gates",
        "frontend-gates",
        "playwright-e2e",
        "deploy-smoke",
    }
    summary_if = str(summary.get("if", ""))
    assert "always()" in summary_if


def test_ci_backend_gates_steps_and_commands() -> None:
    _raw, wf = _load_ci_workflow()
    job = wf["jobs"]["backend-gates"]
    steps = job["steps"]

    checkout_steps = [
        s
        for s in steps
        if isinstance(s, dict) and str(s.get("uses", "")).startswith("actions/checkout@")
    ]
    assert len(checkout_steps) == 1
    assert checkout_steps[0].get("with", {}).get("fetch-depth") == 0

    uv_steps = [
        s
        for s in steps
        if isinstance(s, dict) and str(s.get("uses", "")).startswith("astral-sh/setup-uv@")
    ]
    assert len(uv_steps) == 1
    assert uv_steps[0]["uses"] == "astral-sh/setup-uv@v5"
    assert uv_steps[0].get("with", {}).get("enable-cache") is True

    run_text = _job_run_commands(job)
    required_fragments = (
        "uv sync --frozen",
        "github-actions[bot]@users.noreply.github.com",
        "uv run --frozen ruff check src tracks eval_readonly scripts tests",
        "uv run --frozen mypy --strict src tracks eval_readonly scripts",
        "uv run --frozen mypy tests",
        (
            "uv run --frozen python scripts/audit_consistency.py "
            "--stage ms16 --base-ref HEAD --deviation-log PROGRESS.md"
        ),
        "uv run --frozen python scripts/audit_privacy.py --all",
        "scripts/audit_privacy.py --commit-range",
        "uv run --frozen python scripts/verify_readonly_hash.py --verify",
        "uv run --frozen python scripts/export_openapi.py --check docs/openapi.json",
        "uv run --frozen python scripts/smoke_deploy_check.py --static-only",
        'uv run --frozen pytest -m "not hardware and not live_api and not live_cli"',
    )
    for fragment in required_fragments:
        assert fragment in run_text, (
            f"backend-gates missing required command fragment: {fragment!r}"
        )


def test_ci_frontend_gates_steps_and_commands() -> None:
    _raw, wf = _load_ci_workflow()
    job = wf["jobs"]["frontend-gates"]
    steps = job["steps"]

    node_steps = [
        s
        for s in steps
        if isinstance(s, dict) and str(s.get("uses", "")).startswith("actions/setup-node@")
    ]
    assert len(node_steps) == 1
    node_with = node_steps[0].get("with", {})
    assert str(node_with.get("node-version")) == "20"
    assert node_with.get("cache") == "npm"
    assert node_with.get("cache-dependency-path") == "frontend/package-lock.json"

    default_wd = job.get("defaults", {}).get("run", {}).get("working-directory")
    for step in steps:
        if isinstance(step, dict) and "run" in step:
            effective_wd = step.get("working-directory", default_wd)
            assert effective_wd == "frontend", (
                "frontend-gates run step must execute in `frontend` directory, "
                f"got {effective_wd!r}"
            )

    run_text = _job_run_commands(job)
    for fragment in (
        "npm ci",
        "npm run check:api",
        "npm run typecheck",
        "npm run lint",
        "npm run test -- --run",
        "npm run build",
    ):
        assert fragment in run_text, f"frontend-gates missing {fragment!r}"


def test_ci_playwright_deploy_smoke_and_summary_contracts() -> None:
    _raw, wf = _load_ci_workflow()

    pw_job = wf["jobs"]["playwright-e2e"]
    pw_steps = pw_job["steps"]
    pw_uses = [s.get("uses", "") for s in pw_steps if isinstance(s, dict) and "uses" in s]
    assert any(u.startswith("actions/checkout@") for u in pw_uses)
    assert any(u == "astral-sh/setup-uv@v5" for u in pw_uses)
    assert any(u.startswith("actions/setup-node@") for u in pw_uses)

    pw_run_text = _job_run_commands(pw_job)
    for fragment in (
        "uv sync --frozen",
        "npm ci",
        "npx playwright install --with-deps chromium",
        "npm run build",
        "uv run --frozen python scripts/run_e2e_stack.py",
    ):
        assert fragment in pw_run_text, f"playwright-e2e missing {fragment!r}"

    frontend_build_steps = [
        s
        for s in pw_steps
        if isinstance(s, dict)
        and isinstance(s.get("run"), str)
        and "npx playwright install --with-deps chromium" in s["run"]
    ]
    assert frontend_build_steps and frontend_build_steps[0].get("working-directory") == "frontend"

    e2e_exec_steps = [
        s
        for s in pw_steps
        if isinstance(s, dict)
        and isinstance(s.get("run"), str)
        and "scripts/run_e2e_stack.py" in s["run"]
    ]
    assert e2e_exec_steps and e2e_exec_steps[0].get("working-directory", ".") == "."

    upload_steps = [
        s
        for s in pw_steps
        if isinstance(s, dict) and str(s.get("uses", "")).startswith("actions/upload-artifact@")
    ]
    assert len(upload_steps) == 1
    up = upload_steps[0]
    assert up["uses"] == "actions/upload-artifact@v4"
    assert "failure()" in str(up.get("if", ""))
    assert up.get("with", {}).get("retention-days") == 3
    up_path = str(up.get("with", {}).get("path", ""))
    assert "frontend/playwright-report/" in up_path
    assert "frontend/test-results/" in up_path

    ds_job = wf["jobs"]["deploy-smoke"]
    ds_steps = ds_job["steps"]
    ds_run_text = _job_run_commands(ds_job)
    for fragment in (
        "uv sync --frozen",
        "docker compose -f docker-compose.yml -f docker-compose.gpu.yml config -q",
        "uv run --frozen python scripts/smoke_deploy_check.py --live",
        "docker compose down -v --remove-orphans || true",
    ):
        assert fragment in ds_run_text, f"deploy-smoke missing {fragment!r}"

    cleanup_steps = [
        s
        for s in ds_steps
        if isinstance(s, dict)
        and isinstance(s.get("run"), str)
        and "docker compose down -v --remove-orphans" in s["run"]
    ]
    assert cleanup_steps and "always()" in str(cleanup_steps[0].get("if", ""))

    summary_job = wf["jobs"]["ci-gate-summary"]
    summary_run = _job_run_commands(summary_job)
    for upstream in ("backend-gates", "frontend-gates", "playwright-e2e", "deploy-smoke"):
        assert f"needs.{upstream}.result" in summary_run
    assert "exit 1" in summary_run


def test_ci_workflow_zero_loopback_proto_port_urls() -> None:
    raw, _wf = _load_ci_workflow()
    matches = _LOOPBACK_PROTO_PORT_RE.findall(raw)
    assert not matches, f"Hardcoded loopback protocol+port URLs found in ci.yml: {matches}"
