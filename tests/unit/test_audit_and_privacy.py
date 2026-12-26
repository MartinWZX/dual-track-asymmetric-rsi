"""Unit tests for scripts/audit_privacy.py (R-PRIV-1 .. R-PRIV-5)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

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


