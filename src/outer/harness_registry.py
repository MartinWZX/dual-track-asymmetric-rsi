"""M2 per-track harness_repo mirror management and ref-pinned read-only loading."""

from __future__ import annotations

import shutil
import subprocess
import threading
from collections.abc import Mapping
from pathlib import Path, PurePosixPath

from src.contracts.exceptions import ReadOnlyViolationError
from src.contracts.schemas.common import TrackId
from src.contracts.schemas.meta_review import HarnessRevisionProposal

_DEFAULT_HARNESS_DIRS: dict[TrackId, str] = {
    TrackId.TRACK_A: "harnesses/track_a_llm",
    TrackId.TRACK_B: "harnesses/track_b_vision",
}

_BOT_GIT_NAME: str = "rsi-bot"
_BOT_GIT_EMAIL: str = "rsi-bot@users.noreply.github.com"
_GIT_TIMEOUT_SEC: float = 60.0
_REPO_LOCKS_GUARD = threading.Lock()
_REPO_LOCKS: dict[Path, threading.RLock] = {}


def _get_repo_lock(repo_dir: Path) -> threading.RLock:
    key = repo_dir.resolve()
    with _REPO_LOCKS_GUARD:
        lock = _REPO_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _REPO_LOCKS[key] = lock
        return lock


def _validate_safe_ref(ref: str, field_name: str = "ref") -> str:
    stripped = ref.strip()
    if not stripped or stripped.startswith("-") or "\x00" in stripped:
        raise ReadOnlyViolationError(f"Unsafe harness {field_name}: {ref!r}")
    return stripped


def _run_git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=check,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=_GIT_TIMEOUT_SEC,
    )


def _git_stdout(cwd: Path, *args: str) -> str:
    return _run_git(cwd, *args, check=True).stdout.strip()


class HarnessRegistry:
    """Manages per-track isolated harness_repo sub-Git mirrors (R-M2-HARNESS)."""

    def __init__(
        self,
        workspace_root: Path,
        source_repo_root: Path,
        harness_dirs: Mapping[TrackId, str] | None = None,
    ) -> None:
        self._workspace_root = workspace_root
        self._source_repo_root = source_repo_root
        self._harness_dirs: dict[TrackId, str] = dict(_DEFAULT_HARNESS_DIRS)
        if harness_dirs is not None:
            self._harness_dirs.update(harness_dirs)

    def _harness_repo(self, track_id: TrackId) -> Path:
        return self._workspace_root / track_id.value / "harness_repo"

    def _ensure_bot_identity(self, repo_dir: Path) -> None:
        cur_name = _run_git(repo_dir, "config", "--local", "--get", "user.name", check=False)
        if cur_name.returncode != 0 or cur_name.stdout.strip() != _BOT_GIT_NAME:
            _run_git(repo_dir, "config", "user.name", _BOT_GIT_NAME)
        cur_email = _run_git(repo_dir, "config", "--local", "--get", "user.email", check=False)
        if cur_email.returncode != 0 or cur_email.stdout.strip() != _BOT_GIT_EMAIL:
            _run_git(repo_dir, "config", "user.email", _BOT_GIT_EMAIL)

    def _ref_exists(self, repo_dir: Path, full_ref: str) -> bool:
        proc = _run_git(repo_dir, "show-ref", "--verify", "--quiet", full_ref, check=False)
        return proc.returncode == 0

    def _mirror_tree(self, source_subdir: Path, repo_dir: Path) -> None:
        if not source_subdir.is_dir():
            return
        for src_path in sorted(source_subdir.rglob("*")):
            if src_path.is_dir() or src_path.is_symlink():
                continue
            rel = src_path.relative_to(self._source_repo_root)
            dst_path = repo_dir / rel
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_path, dst_path)

    def _mirror_harness_files(self, track_id: TrackId, repo_dir: Path) -> None:
        shared_dir = self._source_repo_root / "harnesses" / "shared"
        track_harness_rel = self._harness_dirs[track_id]
        track_harness_dir = self._source_repo_root / track_harness_rel
        if not shared_dir.is_dir() and not track_harness_dir.is_dir():
            raise FileNotFoundError(
                f"Neither {shared_dir} nor {track_harness_dir} exists in source_repo_root"
            )
        self._mirror_tree(shared_dir, repo_dir)
        self._mirror_tree(track_harness_dir, repo_dir)

    def _validate_harness_rel_path(self, track_id: TrackId, rel_path: str) -> PurePosixPath:
        if "\x00" in rel_path or rel_path.endswith("/"):
            raise ReadOnlyViolationError(f"Unsafe harness path {rel_path!r}")
        posix = PurePosixPath(rel_path)
        if posix.is_absolute() or ".." in posix.parts or "." in posix.parts or "\\" in rel_path:
            raise ReadOnlyViolationError(f"Unsafe harness path {rel_path!r}")
        normalized = posix.as_posix()
        allowed_prefixes = ("harnesses/shared/", f"{self._harness_dirs[track_id].rstrip('/')}/")
        if not normalized.startswith(allowed_prefixes):
            raise ReadOnlyViolationError(
                f"Harness path {rel_path!r} outside allowed prefixes {allowed_prefixes}"
            )
        return posix

    def init_or_open(self, track_id: TrackId) -> str:
        """Initialize or open harness_repo on refs/heads/active and return its commit SHA."""
        repo_dir = self._harness_repo(track_id)
        with _get_repo_lock(repo_dir):
            has_valid_head = (
                (repo_dir / ".git").exists()
                and _run_git(repo_dir, "rev-parse", "--verify", "HEAD", check=False).returncode
                == 0
            )
            if not has_valid_head:
                if repo_dir.exists() and not has_valid_head:
                    shutil.rmtree(repo_dir, ignore_errors=True)
                repo_dir.mkdir(parents=True, exist_ok=True)
                _run_git(repo_dir, "init")
                _run_git(repo_dir, "checkout", "-B", "active")
                self._ensure_bot_identity(repo_dir)
                self._mirror_harness_files(track_id, repo_dir)
                _run_git(repo_dir, "add", "-A")
                _run_git(
                    repo_dir, "commit", "--allow-empty", "-m", f"init {track_id.value} harness"
                )
            else:
                self._ensure_bot_identity(repo_dir)
                if not self._ref_exists(repo_dir, "refs/heads/active"):
                    head_sha = _git_stdout(repo_dir, "rev-parse", "HEAD")
                    _run_git(repo_dir, "update-ref", "refs/heads/active", head_sha)
            return _git_stdout(repo_dir, "rev-parse", "refs/heads/active")

    def commit_candidate_revision(
        self,
        track_id: TrackId,
        rev_id: int,
        proposal: HarnessRevisionProposal,
    ) -> str:
        """Commit candidate harness updates to refs/heads/cand-r<rev_id> without moving active."""
        if proposal.track_id != track_id:
            raise ReadOnlyViolationError(
                f"Proposal track_id {proposal.track_id.value!r} != {track_id.value!r}"
            )
        repo_dir = self._harness_repo(track_id)
        with _get_repo_lock(repo_dir):
            if not (repo_dir / ".git").exists():
                self.init_or_open(track_id)

            validated_updates: list[tuple[PurePosixPath, str]] = [
                (self._validate_harness_rel_path(track_id, rel), content)
                for rel, content in sorted(proposal.file_updates.items())
            ]

            active_sha = _git_stdout(repo_dir, "rev-parse", "refs/heads/active")
            _run_git(repo_dir, "checkout", "--detach", active_sha)
            try:
                updated_rel_strs: list[str] = []
                repo_resolved = repo_dir.resolve()
                for posix_rel, content in validated_updates:
                    target = repo_dir / posix_rel.as_posix()
                    curr = repo_dir
                    for part in posix_rel.parts:
                        curr = curr / part
                        if curr.is_symlink():
                            raise ReadOnlyViolationError(
                                f"Symlink forbidden in harness target path: {posix_rel}"
                            )
                    resolved_target = target.resolve()
                    if not resolved_target.is_relative_to(repo_resolved):
                        raise ReadOnlyViolationError(
                            f"Resolved harness target escaped repo: {posix_rel}"
                        )
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(content, encoding="utf-8", newline="\n")
                    updated_rel_strs.append(posix_rel.as_posix())

                _run_git(repo_dir, "add", "--", *updated_rel_strs)
                _run_git(
                    repo_dir,
                    "commit",
                    "--allow-empty",
                    "-m",
                    f"cand-r{rev_id}: {proposal.rationale}",
                )
                cand_sha = _git_stdout(repo_dir, "rev-parse", "HEAD")
                _run_git(repo_dir, "update-ref", f"refs/heads/cand-r{rev_id}", cand_sha)
                return cand_sha
            finally:
                _run_git(repo_dir, "reset", "--hard", check=False)
                _run_git(repo_dir, "clean", "-fd", check=False)
                _run_git(repo_dir, "checkout", "active", check=False)

    def load_harness(self, track_id: TrackId, ref: str) -> dict[str, str]:
        """Load all harness files pinned at ref via git show."""
        safe_ref = _validate_safe_ref(ref, "ref")
        repo_dir = self._harness_repo(track_id)
        with _get_repo_lock(repo_dir):
            resolved_ref = safe_ref
            if not safe_ref.startswith("refs/") and self._ref_exists(
                repo_dir, f"refs/heads/{safe_ref}"
            ):
                resolved_ref = f"refs/heads/{safe_ref}"

            names_raw = _run_git(
                repo_dir,
                "-c",
                "core.quotepath=false",
                "ls-tree",
                "-r",
                "-z",
                "--name-only",
                resolved_ref,
            ).stdout
            files: dict[str, str] = {}
            for rel_path in names_raw.split("\x00"):
                if not rel_path:
                    continue
                proc = _run_git(repo_dir, "show", f"{resolved_ref}:{rel_path}")
                files[rel_path] = proc.stdout
            return files

    def sync_active_and_cleanup(
        self,
        track_id: TrackId,
        active_commit: str,
        rev_id: int,
    ) -> None:
        """Align refs/heads/active to active_commit and remove refs/heads/cand-r<rev_id>."""
        safe_commit = _validate_safe_ref(active_commit, "active_commit")
        repo_dir = self._harness_repo(track_id)
        with _get_repo_lock(repo_dir):
            _run_git(repo_dir, "checkout", "-B", "active", safe_commit)
            _run_git(repo_dir, "reset", "--hard", safe_commit)
            cand_ref = f"refs/heads/cand-r{rev_id}"
            if self._ref_exists(repo_dir, cand_ref):
                _run_git(repo_dir, "update-ref", "-d", cand_ref)

    def reconcile_active_ref(self, track_id: TrackId, active_commit: str) -> None:
        """Startup self-heal: align refs/heads/active and delete all orphan cand-r* refs."""
        safe_commit = _validate_safe_ref(active_commit, "active_commit")
        repo_dir = self._harness_repo(track_id)
        with _get_repo_lock(repo_dir):
            if not (repo_dir / ".git").exists():
                self.init_or_open(track_id)
            _run_git(repo_dir, "checkout", "-B", "active", safe_commit)
            _run_git(repo_dir, "reset", "--hard", safe_commit)
            refs_out = _git_stdout(
                repo_dir, "for-each-ref", "--format=%(refname)", "refs/heads/cand-r*"
            )
            for ref_name in refs_out.splitlines():
                trimmed = ref_name.strip()
                if trimmed:
                    _run_git(repo_dir, "update-ref", "-d", trimmed)


__all__ = ["HarnessRegistry"]
