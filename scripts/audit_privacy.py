from __future__ import annotations

import argparse
import datetime
import json
import math
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from typing import Literal

PrivacyMode = Literal["staged", "pre_push_stdin", "commit_range", "all"]


@dataclass(frozen=True, slots=True)
class PrivacyFinding:
    rule_id: str
    source: str
    line: int | None
    message: str


@dataclass(frozen=True, slots=True)
class PrivacyAuditResult:
    passed: bool
    mode: PrivacyMode
    findings: tuple[PrivacyFinding, ...]
    scanned_count: int


_MAX_FILE_BYTES = 2 * 1024 * 1024
_MAX_DATASET_JSONL_BYTES = 512 * 1024

_BANNED_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".sqlite",
        ".sqlite3",
        ".db",
        ".pt",
        ".pth",
        ".ckpt",
        ".onnx",
        ".engine",
        ".gguf",
        ".safetensors",
        ".bin",
        ".pem",
        ".key",
        ".pdf",
        ".png",
        ".jpg",
        ".jpeg",
        ".mp4",
    }
)

_IGNORED_PREFIXES: tuple[str, ...] = (
    ".git/",
    ".venv/",
    "workspace/",
    ".worktrees/",
    ".agents/handoff/",
    "frontend/node_modules/",
    "frontend/dist/",
    "frontend/coverage/",
    "frontend/playwright-report/",
    "frontend/test-results/",
    "frontend/.playwright/",
)

_IGNORED_EXACT: frozenset[str] = frozenset({"HANDOFF.md", ".env"})

_REGEX_DEF_MARKER = "# " + "privacy-audit: " + "regex-def"
_REGEX_DEF_ALLOWED_FILES: frozenset[str] = frozenset(
    {"scripts/audit_privacy.py", "src/contracts/redactor.py"}
)

_EMAIL_FORMAT_RE = re.compile(  # privacy-audit: regex-def
    r"^[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+$"
)
_EMAIL_EXTRACT_RE = re.compile(  # privacy-audit: regex-def
    r"(?<![A-Za-z0-9._%+-])([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})(?![A-Za-z0-9._%+-])"
)

_KEY_PREFIX_RE = re.compile(  # privacy-audit: regex-def
    r"\b(?:"
    r"sk-(?:proj-|svcacct-|admin-|ant-)?[A-Za-z0-9_-]{16,}"
    r"|(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}"
    r"|github_pat_[A-Za-z0-9_]{20,}"
    r"|(?:AKIA|ASIA)[0-9A-Z]{16}"
    r"|AIza[0-9A-Za-z_-]{20,}"
    r"|xox[baprs]-[0-9A-Za-z-]{10,}"
    r"|hf_[A-Za-z0-9]{20,}"
    r"|gsk_[A-Za-z0-9]{20,}"
    r"|rk_live_[A-Za-z0-9]{16,}"
    r")\b"
)
_PEM_HEADER_RE = re.compile(  # privacy-audit: regex-def
    r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"
)
_URL_CRED_RE = re.compile(  # privacy-audit: regex-def
    r"https?://[^/\s:@\"']+:[^/\s@\"']+@"
)
_CRED_ASSIGN_RE = re.compile(  # privacy-audit: regex-def
    r"(?i)(?:\b[A-Za-z0-9_.-]*(?:key|token|secret|password|passwd|pwd|auth|credential)"
    r"[A-Za-z0-9_.-]*\s*(?:=|:)\s*[\"']?|bearer\s+)([A-Za-z0-9+/=_$!@#%^&*-]{20,})"
)
_HEX_40_OR_64_RE = re.compile(  # privacy-audit: regex-def
    r"^(?:sha256:)?(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})$"
)

_WIN_DRIVE_RE = re.compile(  # privacy-audit: regex-def
    r"(?<![A-Za-z0-9_+.-])[A-Za-z]:(?:\\|/(?!/))"
)
_UNC_PATH_RE = re.compile(  # privacy-audit: regex-def
    r"(?<!\\)(?:\\\\){1,2}[A-Za-z0-9_.-]+\\{1,2}(?!\\)[A-Za-z0-9_.$-]+"
)
_UNIX_HOST_PATH_RE = re.compile(  # privacy-audit: regex-def
    r"(?<![A-Za-z0-9_.-])/(?:Users|Volumes|home|root|mnt)/([^\s/\"'`<>]+|<[^>]+>)"
)
_RFC1918_RE = re.compile(  # privacy-audit: regex-def
    r"(?<![0-9.])(?:10\.(?:25[0-5]|2[0-4]\d|[01]?\d?\d)"
    r"|172\.(?:1[6-9]|2\d|3[01])"
    r"|192\.168)\.(?:25[0-5]|2[0-4]\d|[01]?\d?\d)\.(?:25[0-5]|2[0-4]\d|[01]?\d?\d)(?![0-9.])"
)
_LOOPBACK_PROXY_RE = re.compile(  # privacy-audit: regex-def
    r"(?i)\b(?:https?|socks5h?|socks4a?)://(?:127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}\b"
)
_CN_MOBILE_RE = re.compile(  # privacy-audit: regex-def
    r"(?<![0-9A-Za-z_])1[3-9][0-9]{9}(?![0-9A-Za-z_])"
)
_CN_ID_18_RE = re.compile(  # privacy-audit: regex-def
    r"(?<![0-9A-Za-z_])([1-9][0-9]{5}(?:19|20)[0-9]{2}"
    r"(?:0[1-9]|1[0-2])(?:0[1-9]|[12][0-9]|3[01])[0-9]{3}[0-9Xx])(?![0-9A-Za-z_])"
)
_WXID_RE = re.compile(r"\bwxid_[A-Za-z0-9_-]{4,}\b")  # privacy-audit: regex-def
_WECHAT_CTX_RE = re.compile(  # privacy-audit: regex-def
    r"(?i)(?:\bwechat\b|\bweixin\b|微信号|微信)\s*(?:=|:|：)\s*[\"']?([A-Za-z][A-Za-z0-9_-]{5,19})\b"
)
_UV_LOCK_URL_RE = re.compile(  # privacy-audit: regex-def
    r"(?:url|registry)\s*=\s*\"(https?://[^\"]+)\""
)
_REGEX_CALL_RE = re.compile(r"\bre\.compile\s*\(")  # privacy-audit: regex-def
_RAW_PATTERN_RE = re.compile(r"(?:^|=|\(|\[|,)\s*r[\"']")  # privacy-audit: regex-def


def is_allowed_email(email: str) -> bool:
    normalized = email.strip().lower()
    if not normalized or not _EMAIL_FORMAT_RE.match(normalized):
        return False
    _local, domain = normalized.split("@", 1)
    if domain in {"users.noreply.github.com", "example.com"}:
        return True
    if domain.endswith(".invalid") and len(domain) > len(".invalid"):
        prefix = domain[: -len(".invalid")]
        return bool(prefix) and not prefix.startswith(".") and ".." not in prefix
    return False


def _shannon_entropy(value: str) -> float:
    if not value:
        return 0.0
    counts = Counter(value)
    length = len(value)
    return -sum((cnt / length) * math.log2(cnt / length) for cnt in counts.values())


def _is_valid_cn_id_18(candidate: str) -> bool:
    if len(candidate) != 18:
        return False
    birth = candidate[6:14]
    try:
        datetime.date(int(birth[:4]), int(birth[4:6]), int(birth[6:8]))
    except ValueError:
        return False
    weights = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
    check_codes = "10X98765432"
    total = sum(int(ch) * w for ch, w in zip(candidate[:17], weights, strict=True))
    return check_codes[total % 11] == candidate[17].upper()


def _is_ignored_repo_path(rel_path: str) -> bool:
    if rel_path in _IGNORED_EXACT:
        return True
    return rel_path.startswith(_IGNORED_PREFIXES)


def _is_dotenv_violation(rel_path: str) -> bool:
    name = PurePosixPath(rel_path).name
    if name == ".env":
        return True
    return name.startswith(".env.") and name != ".env.example"


def _check_file_metadata(
    rel_path: str,
    size_bytes: int | None,
    *,
    is_symlink: bool,
    findings: list[PrivacyFinding],
) -> None:
    if _is_dotenv_violation(rel_path):
        findings.append(
            PrivacyFinding(
                "R-PRIV-1",
                rel_path,
                None,
                f"Forbidden environment file `{rel_path}` (only `.env.example` is allowed)",
            )
        )
    if is_symlink:
        findings.append(
            PrivacyFinding(
                "R-PRIV-4",
                rel_path,
                None,
                f"Symlinks are forbidden (`{rel_path}`)",
            )
        )
    suffix = PurePosixPath(rel_path).suffix.lower()
    if suffix in _BANNED_EXTENSIONS:
        findings.append(
            PrivacyFinding(
                "R-PRIV-4",
                rel_path,
                None,
                f"Banned file extension `{suffix}` in `{rel_path}`",
            )
        )
    if size_bytes is not None:
        is_ds_jsonl = rel_path.startswith("eval_readonly/datasets/") and rel_path.endswith(".jsonl")
        cap = _MAX_DATASET_JSONL_BYTES if is_ds_jsonl else _MAX_FILE_BYTES
        exceeded = (
            size_bytes >= cap
            if rel_path == "frontend/package-lock.json"
            else size_bytes > cap
        )
        if exceeded:
            findings.append(
                PrivacyFinding(
                    "R-PRIV-4",
                    rel_path,
                    None,
                    f"File `{rel_path}` size {size_bytes} bytes exceeds cap {cap} bytes",
                )
            )


def _is_valid_regex_def_line(rel_path: str, line_text: str) -> tuple[bool, str]:
    if rel_path not in _REGEX_DEF_ALLOWED_FILES:
        return False, f"`{_REGEX_DEF_MARKER}` is forbidden in `{rel_path}`"
    code_part = line_text.split(_REGEX_DEF_MARKER, 1)[0]
    if _REGEX_CALL_RE.search(code_part):
        return True, ""
    if _RAW_PATTERN_RE.search(code_part) and any(
        ch in code_part for ch in ("\\", "[", "(", "^", "$", "?", "+", "*")
    ):
        return True, ""
    return False, f"`{_REGEX_DEF_MARKER}` is only allowed on regex definition lines"


def _scan_line(
    rel_path: str,
    lineno: int,
    line_text: str,
    findings: list[PrivacyFinding],
) -> None:
    if _REGEX_DEF_MARKER in line_text and not (
        rel_path.endswith(".md") and f"`{_REGEX_DEF_MARKER}`" in line_text
    ):
        ok, err_msg = _is_valid_regex_def_line(rel_path, line_text)
        if not ok:
            findings.append(PrivacyFinding("R-PRIV-5", rel_path, lineno, err_msg))
        else:
            return

    is_uv_lock = PurePosixPath(rel_path).name == "uv.lock"
    is_manifest = PurePosixPath(rel_path).name == "integrity_manifest.sha256"

    if _KEY_PREFIX_RE.search(line_text):
        findings.append(
            PrivacyFinding("R-PRIV-1", rel_path, lineno, "Detected API key/token prefix")
        )
    if _PEM_HEADER_RE.search(line_text):
        findings.append(
            PrivacyFinding("R-PRIV-1", rel_path, lineno, "Detected PEM private key header")
        )
    if _URL_CRED_RE.search(line_text):
        findings.append(
            PrivacyFinding("R-PRIV-1", rel_path, lineno, "Detected embedded credentials in URL")
        )

    if not is_uv_lock and not is_manifest:
        for match in _CRED_ASSIGN_RE.finditer(line_text):
            val = match.group(1)
            if _HEX_40_OR_64_RE.match(val):
                continue
            if val.startswith("<") and val.endswith(">"):
                continue
            classes = sum(
                [
                    any(c.islower() for c in val),
                    any(c.isupper() for c in val),
                    any(c.isdigit() for c in val),
                    any(not c.isalnum() for c in val),
                ]
            )
            if classes >= 2 and _shannon_entropy(val) >= 3.5:
                findings.append(
                    PrivacyFinding(
                        "R-PRIV-1",
                        rel_path,
                        lineno,
                        "High-entropy secret detected in credential assignment/auth context",
                    )
                )

    if is_uv_lock:
        for url_match in _UV_LOCK_URL_RE.finditer(line_text):
            url = url_match.group(1)
            host_match = re.match(r"^https?://([^/:]+)", url)
            host = host_match.group(1).lower() if host_match else ""
            if host not in {"pypi.org", "files.pythonhosted.org"}:
                findings.append(
                    PrivacyFinding(
                        "R-PRIV-2",
                        rel_path,
                        lineno,
                        f"Non-PyPI registry/url host `{host}` in uv.lock",
                    )
                )

    if _WIN_DRIVE_RE.search(line_text) or _UNC_PATH_RE.search(line_text):
        findings.append(
            PrivacyFinding("R-PRIV-2", rel_path, lineno, "Detected Windows/UNC host path")
        )

    for path_match in _UNIX_HOST_PATH_RE.finditer(line_text):
        seg = path_match.group(1)
        if seg.startswith("<") and seg.endswith(">"):
            continue
        findings.append(
            PrivacyFinding(
                "R-PRIV-2",
                rel_path,
                lineno,
                f"Detected host absolute path `{path_match.group(0)}`",
            )
        )

    if _RFC1918_RE.search(line_text):
        findings.append(
            PrivacyFinding("R-PRIV-2", rel_path, lineno, "Detected RFC 1918 private IPv4 address")
        )
    if _LOOPBACK_PROXY_RE.search(line_text):
        findings.append(
            PrivacyFinding("R-PRIV-2", rel_path, lineno, "Detected loopback proxy URL")
        )
    if _CN_MOBILE_RE.search(line_text):
        findings.append(
            PrivacyFinding("R-PRIV-2", rel_path, lineno, "Detected mainland China mobile number")
        )
    for id_match in _CN_ID_18_RE.finditer(line_text):
        if _is_valid_cn_id_18(id_match.group(1)):
            findings.append(
                PrivacyFinding(
                    "R-PRIV-2", rel_path, lineno, "Detected valid 18-digit mainland China ID"
                )
            )
    if _WXID_RE.search(line_text) or _WECHAT_CTX_RE.search(line_text):
        findings.append(
            PrivacyFinding("R-PRIV-2", rel_path, lineno, "Detected WeChat account identifier")
        )

    for email_match in _EMAIL_EXTRACT_RE.finditer(line_text):
        email = email_match.group(1)
        if not is_allowed_email(email):
            findings.append(
                PrivacyFinding(
                    "R-PRIV-2",
                    rel_path,
                    lineno,
                    f"Non-whitelisted email `{email}` in file content",
                )
            )


def _scan_package_lock_node(
    rel_path: str,
    node: object,
    *,
    in_pkg_entry: bool,
    findings: list[PrivacyFinding],
) -> None:
    if isinstance(node, dict):
        for raw_key, val in node.items():
            key = str(raw_key)
            if in_pkg_entry and key == "integrity":
                continue
            if in_pkg_entry and key == "resolved":
                if isinstance(val, str):
                    if val and not val.startswith("https://registry.npmjs.org/"):
                        findings.append(
                            PrivacyFinding(
                                "R-PRIV-2",
                                rel_path,
                                None,
                                f"Disallowed resolved URL `{val}` in `{rel_path}` "
                                "(must start with https://registry.npmjs.org/)",
                            )
                        )
                elif val is not None:
                    findings.append(
                        PrivacyFinding(
                            "R-PRIV-2",
                            rel_path,
                            None,
                            f"Invalid non-string resolved field in `{rel_path}`",
                        )
                    )
                continue
            if key in {"packages", "dependencies"} and isinstance(val, dict):
                _scan_line(rel_path, 1, key, findings)
                for dep_key, dep_val in val.items():
                    _scan_line(rel_path, 1, str(dep_key), findings)
                    _scan_package_lock_node(
                        rel_path,
                        dep_val,
                        in_pkg_entry=isinstance(dep_val, dict),
                        findings=findings,
                    )
                continue
            if isinstance(val, str):
                _scan_line(rel_path, 1, f"{key}: {val}", findings)
            elif isinstance(val, (dict, list)):
                _scan_line(rel_path, 1, key, findings)
                _scan_package_lock_node(rel_path, val, in_pkg_entry=False, findings=findings)
            else:
                _scan_line(rel_path, 1, key, findings)
    elif isinstance(node, list):
        for item in node:
            _scan_package_lock_node(rel_path, item, in_pkg_entry=False, findings=findings)
    elif isinstance(node, str):
        _scan_line(rel_path, 1, node, findings)


def _scan_package_lock_json(
    rel_path: str,
    text: str,
    findings: list[PrivacyFinding],
) -> None:
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        findings.append(
            PrivacyFinding(
                "R-PRIV-4",
                rel_path,
                None,
                f"Invalid JSON in `{rel_path}`: {exc}",
            )
        )
        return
    if not isinstance(parsed, dict):
        findings.append(
            PrivacyFinding(
                "R-PRIV-4",
                rel_path,
                None,
                f"Top-level JSON in `{rel_path}` must be an object",
            )
        )
        return
    _scan_package_lock_node(rel_path, parsed, in_pkg_entry=False, findings=findings)


def _git_run(repo_root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _git_run_bytes(repo_root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", *args],
        cwd=repo_root,
        capture_output=True,
    )


def _scan_unified_diff_added_lines(diff_text: str, findings: list[PrivacyFinding]) -> None:
    current_file = ""
    current_line = 0
    for raw_line in diff_text.splitlines():
        if raw_line.startswith("diff --git "):
            current_file = ""
            continue
        if raw_line.startswith("+++ "):
            target = raw_line[4:].strip()
            if target == "/dev/null":
                current_file = ""
            elif target.startswith("b/"):
                current_file = target[2:]
            else:
                current_file = target
            continue
        if raw_line.startswith("@@ "):
            hunk_match = re.search(r"\+(\d+)(?:,\d+)?", raw_line)
            current_line = int(hunk_match.group(1)) if hunk_match else 1
            continue
        if not current_file or _is_ignored_repo_path(current_file):
            continue
        if current_file == "frontend/package-lock.json":
            continue
        if raw_line.startswith("+") and not raw_line.startswith("+++"):
            _scan_line(current_file, current_line, raw_line[1:], findings)
            current_line += 1
        elif not raw_line.startswith("-") and not raw_line.startswith("\\"):
            current_line += 1


def _scan_commit(repo_root: Path, commit_sha: str, findings: list[PrivacyFinding]) -> int:
    scanned = 0
    show_proc = _git_run(
        repo_root,
        "show",
        "--format=fuller",
        "-m",
        "--first-parent",
        "-p",
        "-U0",
        "--no-color",
        commit_sha,
    )
    if show_proc.returncode == 0:
        header_lines: list[str] = []
        diff_lines: list[str] = []
        in_diff = False
        for line in show_proc.stdout.splitlines():
            if not in_diff and line.startswith("diff --git "):
                in_diff = True
            if in_diff:
                diff_lines.append(line)
            else:
                header_lines.append(line)

        for idx, hline in enumerate(header_lines, 1):
            for email_match in _EMAIL_EXTRACT_RE.finditer(hline):
                email = email_match.group(1)
                if not is_allowed_email(email):
                    findings.append(
                        PrivacyFinding(
                            "R-PRIV-3",
                            f"commit:{commit_sha[:12]}",
                            idx,
                            f"Non-whitelisted email `{email}` in commit metadata/trailers",
                        )
                    )
        _scan_unified_diff_added_lines("\n".join(diff_lines), findings)

    tree_proc = _git_run(repo_root, "ls-tree", "-r", "-l", commit_sha)
    if tree_proc.returncode == 0:
        for entry in tree_proc.stdout.splitlines():
            if "\t" not in entry:
                continue
            meta, rel_path = entry.split("\t", 1)
            if _is_ignored_repo_path(rel_path):
                continue
            parts = meta.split()
            if len(parts) < 4:
                continue
            mode = parts[0]
            size_str = parts[3]
            size_bytes = int(size_str) if size_str.isdigit() else None
            scanned += 1
            _check_file_metadata(
                rel_path,
                size_bytes,
                is_symlink=(mode == "120000"),
                findings=findings,
            )
            if rel_path == "frontend/package-lock.json" and mode != "120000":
                blob_proc = _git_run(repo_root, "show", f"{commit_sha}:{rel_path}")
                if blob_proc.returncode == 0:
                    _scan_package_lock_json(rel_path, blob_proc.stdout, findings)
    return scanned


def _audit_mode_all(repo_root: Path, findings: list[PrivacyFinding]) -> int:
    cfg_proc = _git_run(repo_root, "config", "user.email")
    if cfg_proc.returncode == 0:
        user_email = cfg_proc.stdout.strip()
        if user_email and not is_allowed_email(user_email):
            findings.append(
                PrivacyFinding(
                    "R-PRIV-3",
                    "git:config:user.email",
                    None,
                    f"Non-whitelisted git config user.email `{user_email}`",
                )
            )

    symlink_paths: set[str] = set()
    stage_proc = _git_run(repo_root, "ls-files", "-s")
    if stage_proc.returncode == 0:
        for line in stage_proc.stdout.splitlines():
            if "\t" not in line:
                continue
            meta, rel_path = line.split("\t", 1)
            if meta.startswith("120000 "):
                symlink_paths.add(rel_path)

    paths: set[str] = set()
    for git_args in (
        ("ls-files", "-z"),
        ("ls-files", "--others", "--exclude-standard", "-z"),
    ):
        proc = _git_run_bytes(repo_root, *git_args)
        if proc.returncode == 0:
            for raw_item in proc.stdout.split(b"\x00"):
                if raw_item:
                    paths.add(raw_item.decode("utf-8", errors="replace"))

    scanned = 0
    for rel_path in sorted(paths):
        if _is_ignored_repo_path(rel_path):
            continue
        full_path = repo_root / rel_path
        is_sym = rel_path in symlink_paths or full_path.is_symlink()
        if not full_path.exists() and not is_sym:
            continue
        scanned += 1
        size_bytes = None if is_sym else full_path.stat().st_size
        _check_file_metadata(rel_path, size_bytes, is_symlink=is_sym, findings=findings)
        if is_sym or not full_path.is_file():
            continue
        try:
            raw_bytes = full_path.read_bytes()
        except OSError:
            continue
        if b"\x00" in raw_bytes:
            continue
        text = raw_bytes.decode("utf-8", errors="replace")
        if rel_path == "frontend/package-lock.json":
            _scan_package_lock_json(rel_path, text, findings)
            continue
        for lineno, line_text in enumerate(text.splitlines(), 1):
            _scan_line(rel_path, lineno, line_text, findings)

    return scanned


def _audit_mode_staged(repo_root: Path, findings: list[PrivacyFinding]) -> int:
    scanned = 0
    index_modes: dict[str, str] = {}
    ls_proc = _git_run(repo_root, "ls-files", "-s")
    if ls_proc.returncode == 0:
        for line in ls_proc.stdout.splitlines():
            if "\t" not in line:
                continue
            meta, rel_path = line.split("\t", 1)
            parts = meta.split()
            if parts:
                index_modes[rel_path] = parts[0]

    ns_proc = _git_run_bytes(repo_root, "diff", "--cached", "--name-status", "-z")
    if ns_proc.returncode == 0:
        tokens = ns_proc.stdout.split(b"\x00")
        idx = 0
        while idx < len(tokens):
            status_b = tokens[idx]
            idx += 1
            if not status_b:
                continue
            status = status_b.decode("utf-8", errors="replace")
            if status.startswith(("R", "C")) and idx + 1 < len(tokens):
                _old_path = tokens[idx]
                rel_path = tokens[idx + 1].decode("utf-8", errors="replace")
                idx += 2
            elif idx < len(tokens):
                rel_path = tokens[idx].decode("utf-8", errors="replace")
                idx += 1
            else:
                break

            if status.startswith("D") or _is_ignored_repo_path(rel_path):
                continue

            scanned += 1
            mode = index_modes.get(rel_path, "")
            is_sym = mode == "120000"
            size_proc = _git_run(repo_root, "cat-file", "-s", f":{rel_path}")
            size_bytes = (
                int(size_proc.stdout.strip())
                if size_proc.returncode == 0 and size_proc.stdout.strip().isdigit()
                else None
            )
            _check_file_metadata(rel_path, size_bytes, is_symlink=is_sym, findings=findings)
            if rel_path == "frontend/package-lock.json" and not is_sym:
                blob_proc = _git_run(repo_root, "show", f":{rel_path}")
                if blob_proc.returncode == 0:
                    _scan_package_lock_json(rel_path, blob_proc.stdout, findings)

    diff_proc = _git_run(repo_root, "diff", "--cached", "-U0", "--no-color")
    if diff_proc.returncode == 0:
        _scan_unified_diff_added_lines(diff_proc.stdout, findings)

    return scanned


def _dereference_tag_or_commit(
    repo_root: Path,
    local_sha: str,
    findings: list[PrivacyFinding],
) -> str | None:
    cur_sha = local_sha
    for _depth in range(8):
        type_proc = _git_run(repo_root, "cat-file", "-t", cur_sha)
        if type_proc.returncode != 0:
            return None
        obj_type = type_proc.stdout.strip()
        if obj_type == "commit":
            return cur_sha
        if obj_type != "tag":
            return None
        cat_proc = _git_run(repo_root, "cat-file", "-p", cur_sha)
        if cat_proc.returncode != 0:
            return None
        next_obj: str | None = None
        for lineno, line in enumerate(cat_proc.stdout.splitlines(), 1):
            if line == "":
                break
            if line.startswith("object "):
                next_obj = line.split(" ", 1)[1].strip()
            elif line.startswith("tagger "):
                for email_match in _EMAIL_EXTRACT_RE.finditer(line):
                    email = email_match.group(1)
                    if not is_allowed_email(email):
                        findings.append(
                            PrivacyFinding(
                                "R-PRIV-3",
                                f"tag:{cur_sha[:12]}",
                                lineno,
                                f"Non-whitelisted tagger email `{email}`",
                            )
                        )
        if next_obj is None:
            return None
        cur_sha = next_obj
    return None


def _audit_mode_pre_push(
    repo_root: Path,
    stdin_lines: Sequence[str] | None,
    findings: list[PrivacyFinding],
) -> int:
    lines = list(stdin_lines) if stdin_lines is not None else sys.stdin.read().splitlines()
    zero_sha = "0" * 40
    commits_seen: set[str] = set()
    scanned = 0

    for raw in lines:
        parts = raw.strip().split()
        if len(parts) != 4:
            continue
        _local_ref, local_sha, _remote_ref, remote_sha = parts
        if local_sha == zero_sha:
            continue

        commit_sha = _dereference_tag_or_commit(repo_root, local_sha, findings)
        if commit_sha is None:
            continue

        if remote_sha == zero_sha:
            rev_proc = _git_run(repo_root, "rev-list", commit_sha, "--not", "--remotes")
        else:
            rev_proc = _git_run(repo_root, "rev-list", f"{remote_sha}..{commit_sha}")

        if rev_proc.returncode != 0:
            continue
        for sha in rev_proc.stdout.splitlines():
            sha = sha.strip()
            if sha and sha not in commits_seen:
                commits_seen.add(sha)
                scanned += _scan_commit(repo_root, sha, findings)

    return scanned


def _audit_mode_commit_range(
    repo_root: Path,
    commit_range: str | None,
    findings: list[PrivacyFinding],
) -> int:
    if not commit_range:
        raise ValueError("`commit_range` is required when mode == 'commit_range'")
    rev_proc = _git_run(repo_root, "rev-list", commit_range)
    if rev_proc.returncode != 0:
        findings.append(
            PrivacyFinding(
                "R-PRIV-3",
                f"git:rev-list:{commit_range}",
                None,
                f"Failed to enumerate commit range `{commit_range}`: {rev_proc.stderr.strip()}",
            )
        )
        return 0

    scanned = 0
    for sha in rev_proc.stdout.splitlines():
        sha = sha.strip()
        if sha:
            scanned += _scan_commit(repo_root, sha, findings)
    return scanned


def run_privacy_audit(
    repo_root: Path,
    mode: PrivacyMode,
    *,
    commit_range: str | None = None,
    stdin_lines: Sequence[str] | None = None,
) -> PrivacyAuditResult:
    findings: list[PrivacyFinding] = []
    if mode == "all":
        scanned_count = _audit_mode_all(repo_root, findings)
    elif mode == "staged":
        scanned_count = _audit_mode_staged(repo_root, findings)
    elif mode == "pre_push_stdin":
        scanned_count = _audit_mode_pre_push(repo_root, stdin_lines, findings)
    elif mode == "commit_range":
        scanned_count = _audit_mode_commit_range(repo_root, commit_range, findings)
    else:
        raise ValueError(f"Unsupported privacy mode: {mode!r}")

    return PrivacyAuditResult(
        passed=(len(findings) == 0),
        mode=mode,
        findings=tuple(findings),
        scanned_count=scanned_count,
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Privacy & security auditor (R-PRIV-1..5)")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("--staged", action="store_true")
    mode_group.add_argument("--pre-push-stdin", action="store_true")
    mode_group.add_argument("--commit-range", default=None)
    mode_group.add_argument("--all", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)

    mode: PrivacyMode = "all"
    if args.staged:
        mode = "staged"
    elif args.pre_push_stdin:
        mode = "pre_push_stdin"
    elif args.commit_range is not None:
        mode = "commit_range"

    result = run_privacy_audit(
        args.repo_root,
        mode,
        commit_range=args.commit_range,
    )

    if args.json:
        payload = {
            "passed": result.passed,
            "mode": result.mode,
            "scanned_count": result.scanned_count,
            "findings": [asdict(f) for f in result.findings],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        status = "PASS" if result.passed else "FAIL"
        print(
            f"[{status}] mode={result.mode} "
            f"scanned={result.scanned_count} findings={len(result.findings)}"
        )
        for finding in result.findings:
            loc = f":{finding.line}" if finding.line is not None else ""
            print(f"  [ERROR] {finding.rule_id} {finding.source}{loc}: {finding.message}")

    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
