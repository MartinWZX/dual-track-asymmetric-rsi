"""M10 conflict-free per-benchmark track_repo island ratchet (R-M10-RATCHET)."""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

from src.contracts.schemas.common import TrackId

_DEFAULT_TRACK_DIRS: dict[TrackId, str] = {
    TrackId.TRACK_A: "tracks/track_a_llm",
    TrackId.TRACK_B: "tracks/track_b_vision",
}

_BOT_GIT_NAME: str = "rsi-bot"
_BOT_GIT_EMAIL: str = "rsi-bot@users.noreply.github.com"


def _run_git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=check,
        capture_output=True,
        text=True,
    )


def _git_stdout(cwd: Path, *args: str) -> str:
    return _run_git(cwd, *args, check=True).stdout.strip()


class IslandRatchet:
    """Per-track mirror sub-Git repository and conflict-free island worktree ratchet."""

    def __init__(
        self,
        workspace_root: Path,
        source_repo_root: Path,
        track_dirs: Mapping[TrackId, str] | None = None,
    ) -> None:
        self._workspace_root = workspace_root
        self._source_repo_root = source_repo_root
        self._track_dirs: dict[TrackId, str] = dict(_DEFAULT_TRACK_DIRS)
        if track_dirs is not None:
            self._track_dirs.update(track_dirs)

    def _track_root(self, track_id: TrackId) -> Path:
        return self._workspace_root / track_id.value

    def _track_repo(self, track_id: TrackId) -> Path:
        return self._track_root(track_id) / "track_repo"

    def _islands_dir(self, track_id: TrackId) -> Path:
        return self._track_root(track_id) / "islands"

    def _ensure_bot_identity(self, repo_dir: Path) -> None:
        _run_git(repo_dir, "config", "user.name", _BOT_GIT_NAME)
        _run_git(repo_dir, "config", "user.email", _BOT_GIT_EMAIL)

    def _mirror_track_files(self, track_id: TrackId, track_repo: Path) -> None:
        src_tracks_init = self._source_repo_root / "tracks" / "__init__.py"
        if src_tracks_init.is_file() and not src_tracks_init.is_symlink():
            dst_init = track_repo / "tracks" / "__init__.py"
            dst_init.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_tracks_init, dst_init)

        rel_track_dir = self._track_dirs[track_id]
        src_track_dir = self._source_repo_root / rel_track_dir
        if not src_track_dir.is_dir():
            raise FileNotFoundError(f"Source track directory missing: {src_track_dir}")

        for src_path in sorted(src_track_dir.rglob("*")):
            if src_path.is_dir() or src_path.is_symlink():
                continue
            rel = src_path.relative_to(self._source_repo_root)
            if "__pycache__" in rel.parts or src_path.suffix == ".pyc":
                continue
            dst_path = track_repo / rel
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_path, dst_path)

    def _ref_exists(self, track_repo: Path, full_ref: str) -> bool:
        proc = _run_git(track_repo, "show-ref", "--verify", "--quiet", full_ref, check=False)
        return proc.returncode == 0

    def init_or_open(self, track_id: TrackId, benchmark_ids: Sequence[str]) -> str:
        """Initialize or open track_repo on bootstrap and ensure frontier refs exist."""
        track_repo = self._track_repo(track_id)
        islands_dir = self._islands_dir(track_id)
        islands_dir.mkdir(parents=True, exist_ok=True)

        if not (track_repo / ".git").exists():
            track_repo.mkdir(parents=True, exist_ok=True)
            _run_git(track_repo, "init")
            _run_git(track_repo, "checkout", "-B", "bootstrap")
            self._ensure_bot_identity(track_repo)
            self._mirror_track_files(track_id, track_repo)
            _run_git(track_repo, "add", "-A")
            _run_git(track_repo, "commit", "-m", f"bootstrap {track_id.value} mirror")
        else:
            self._ensure_bot_identity(track_repo)
            head_branch = _git_stdout(track_repo, "rev-parse", "--abbrev-ref", "HEAD")
            if head_branch != "bootstrap":
                _run_git(track_repo, "checkout", "bootstrap")

        bootstrap_sha = _git_stdout(track_repo, "rev-parse", "bootstrap")
        for benchmark_id in benchmark_ids:
            frontier_ref = f"refs/heads/frontier-{benchmark_id}"
            if not self._ref_exists(track_repo, frontier_ref):
                _run_git(track_repo, "update-ref", frontier_ref, bootstrap_sha)
        return bootstrap_sha

    def get_frontier_commit(self, track_id: TrackId, benchmark_id: str) -> str:
        """Return current detached frontier commit SHA for benchmark_id."""
        track_repo = self._track_repo(track_id)
        return _git_stdout(track_repo, "rev-parse", f"refs/heads/frontier-{benchmark_id}")

    def advance_frontier(self, track_id: TrackId, benchmark_id: str, commit_hash: str) -> None:
        """Atomically advance refs/heads/frontier-<benchmark_id> without moving bootstrap."""
        track_repo = self._track_repo(track_id)
        verified_sha = _git_stdout(track_repo, "rev-parse", "--verify", f"{commit_hash}^{{commit}}")
        _run_git(track_repo, "update-ref", f"refs/heads/frontier-{benchmark_id}", verified_sha)

    def prepare_island(
        self,
        track_id: TrackId,
        benchmark_id: str,
        island_id: str,
        target_commit: str,
    ) -> Path:
        """Create or reset a detached island worktree under islands/."""
        track_repo = self._track_repo(track_id)
        islands_dir = self._islands_dir(track_id)
        islands_dir.mkdir(parents=True, exist_ok=True)
        island_dir = islands_dir / f"island-{benchmark_id}-{island_id}"
        verified_sha = _git_stdout(
            track_repo, "rev-parse", "--verify", f"{target_commit}^{{commit}}"
        )

        if (island_dir / ".git").exists():
            _run_git(island_dir, "reset", "--hard", verified_sha)
            _run_git(island_dir, "clean", "-fd")
        else:
            if island_dir.exists():
                shutil.rmtree(island_dir)
            _run_git(track_repo, "worktree", "prune")
            _run_git(track_repo, "worktree", "add", "--detach", str(island_dir), verified_sha)
        return island_dir

    def prepare_ab_worktrees(
        self,
        track_id: TrackId,
        rev_id: int,
        anchor_commit: str,
    ) -> tuple[Path, Path]:
        """Create or reset paired ab-base-r<rev_id> and ab-cand-r<rev_id> worktrees."""
        track_repo = self._track_repo(track_id)
        islands_dir = self._islands_dir(track_id)
        islands_dir.mkdir(parents=True, exist_ok=True)
        verified_sha = _git_stdout(
            track_repo, "rev-parse", "--verify", f"{anchor_commit}^{{commit}}"
        )

        arm_paths: list[Path] = []
        for arm_name in (f"ab-base-r{rev_id}", f"ab-cand-r{rev_id}"):
            wt_dir = islands_dir / arm_name
            if (wt_dir / ".git").exists():
                _run_git(wt_dir, "reset", "--hard", verified_sha)
                _run_git(wt_dir, "clean", "-fd")
            else:
                if wt_dir.exists():
                    shutil.rmtree(wt_dir)
                _run_git(track_repo, "worktree", "prune")
                _run_git(
                    track_repo,
                    "worktree",
                    "add",
                    "-B",
                    arm_name,
                    str(wt_dir),
                    verified_sha,
                )
            arm_paths.append(wt_dir)
        return arm_paths[0], arm_paths[1]

    def cleanup_ab_worktrees(self, track_id: TrackId, rev_id: int) -> None:
        """Idempotently remove paired A/B worktrees and delete their branches."""
        track_repo = self._track_repo(track_id)
        islands_dir = self._islands_dir(track_id)
        if not (track_repo / ".git").exists():
            return

        for arm_name in (f"ab-base-r{rev_id}", f"ab-cand-r{rev_id}"):
            wt_dir = islands_dir / arm_name
            if wt_dir.exists():
                proc = _run_git(
                    track_repo, "worktree", "remove", "--force", str(wt_dir), check=False
                )
                if proc.returncode != 0 and wt_dir.exists():
                    shutil.rmtree(wt_dir, ignore_errors=True)
            _run_git(track_repo, "worktree", "prune")
            if self._ref_exists(track_repo, f"refs/heads/{arm_name}"):
                _run_git(track_repo, "branch", "-D", arm_name)

    def reconcile_islands(
        self,
        track_id: TrackId,
        benchmark_id: str,
        island_targets: dict[str, str],
    ) -> None:
        """Reset and clean active island worktrees to target commits on startup heal."""
        track_repo = self._track_repo(track_id)
        islands_dir = self._islands_dir(track_id)
        if not (track_repo / ".git").exists():
            return
        _run_git(track_repo, "worktree", "prune")

        for island_id, target_sha in island_targets.items():
            verified_sha = _git_stdout(
                track_repo, "rev-parse", "--verify", f"{target_sha}^{{commit}}"
            )
            if island_id.startswith(("ab-base-r", "ab-cand-r")):
                wt_dir = islands_dir / island_id
                if (wt_dir / ".git").exists():
                    _run_git(wt_dir, "reset", "--hard", verified_sha)
                    _run_git(wt_dir, "clean", "-fd")
            else:
                self.prepare_island(track_id, benchmark_id, island_id, verified_sha)


__all__ = ["IslandRatchet"]
