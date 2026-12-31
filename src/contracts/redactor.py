"""Pure-stdlib secret, credential, host-path, and PII redaction utilities."""

from __future__ import annotations

import datetime
import re
from collections.abc import Mapping
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

REDACTED_PLACEHOLDER: str = "[REDACTED]"

_SENSITIVE_KEY_NAMES: frozenset[str] = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "x-api-key",
        "x-auth-token",
        "api_key",
        "apikey",
        "token",
        "access_token",
        "refresh_token",
        "secret",
        "client_secret",
        "password",
        "passwd",
        "pwd",
        "credential",
    }
)

_SENSITIVE_KEY_SUFFIX_RE = re.compile(  # privacy-audit: regex-def
    r"(?i)(?:^|[._-])(?:api[_-]?key|apikey|access[_-]?token|refresh[_-]?token|"
    r"auth[_-]?token|bearer[_-]?token|id[_-]?token|token|client[_-]?secret|"
    r"secret[_-]?key|secret|password|passwd|pwd|credential|private[_-]?key|authorization)$"
)

_KEY_PREFIX_RE = re.compile(  # privacy-audit: regex-def
    r"\b(?:"  # privacy-audit: regex-def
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
_PEM_BLOCK_RE = re.compile(  # privacy-audit: regex-def
    r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"
    r"[\s\S]*?"
    r"-----END (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"
)
_PEM_LINE_RE = re.compile(  # privacy-audit: regex-def
    r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----(?:\r?\n[A-Za-z0-9+/=]{16,})*"
)
_BEARER_RE = re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._+/=-]{8,}")  # privacy-audit: regex-def
_CRED_ASSIGN_RE = re.compile(  # privacy-audit: regex-def
    r"(?i)(\b[A-Za-z0-9_.-]*(?:api[_-]?key|apikey|access[_-]?token|refresh[_-]?token|"
    r"auth[_-]?token|bearer[_-]?token|token|client[_-]?secret|secret[_-]?key|secret|"
    r"password|passwd|pwd|auth|credential)[\"']?\s*(?:=|:)\s*[\"']?)"
    r"([A-Za-z0-9+/=_$!@#%^&*-]{12,})([\"']?)"
)
_URL_CRED_RE = re.compile(  # privacy-audit: regex-def
    r"(?i)((?:https?|ftps?|postgresql|postgres|mysql|redis|rediss|mongodb(?:\+srv)?|"
    r"amqps?|socks[45][ah]?)://)([^/\s:@\"']+(?::[^/\s@\"']*)?)@"
)
_URL_QUERY_SECRET_RE = re.compile(  # privacy-audit: regex-def
    r"(?i)([?&](?:api_key|apikey|key|token|access_token|refresh_token|"
    r"secret|client_secret|password|passwd|pwd|auth|credential)=)([^&#\s]+)"
)
_WIN_DRIVE_RE = re.compile(  # privacy-audit: regex-def
    r"(?<![A-Za-z0-9_+.-])[A-Za-z]:(?:\\|/(?!/))[^\s\"'`<>]*"
)
_UNC_PATH_RE = re.compile(  # privacy-audit: regex-def
    r"(?<!\\)(?:\\\\){1,2}[A-Za-z0-9_.-]+\\{1,2}(?!\\)[^\s\"'`<>]+"
)
_UNIX_HOST_PATH_RE = re.compile(  # privacy-audit: regex-def
    r"(?<![A-Za-z0-9_.-])/(?:Users|Volumes|home|root|mnt)/[^\s\"'`<>]+"
)
_RFC1918_RE = re.compile(  # privacy-audit: regex-def
    r"(?<![0-9.])(?:10\.(?:25[0-5]|2[0-4]\d|[01]?\d?\d)"
    r"|172\.(?:1[6-9]|2\d|3[01])"
    r"|192\.168)\.(?:25[0-5]|2[0-4]\d|[01]?\d?\d)\.(?:25[0-5]|2[0-4]\d|[01]?\d?\d)(?![0-9.])"
)
_LOOPBACK_PROXY_RE = re.compile(  # privacy-audit: regex-def
    r"(?i)\b(?:https?|socks5h?|socks4a?)://(?:127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}\b"
)
_EMAIL_RE = re.compile(  # privacy-audit: regex-def
    r"(?<![A-Za-z0-9._%+-])([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})(?![A-Za-z0-9._%+-])"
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
    r"(?i)(\bwechat\b|\bweixin\b|微信号|微信)\s*(?:=|:|：)\s*([A-Za-z][A-Za-z0-9_-]{5,19})\b"
)
_HEX_40_OR_64_RE = re.compile(  # privacy-audit: regex-def
    r"^(?:sha256:)?(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})$"
)


def _is_whitelisted_email(email: str) -> bool:
    normalized = email.strip().lower()
    if "@" not in normalized:
        return False
    _local, domain = normalized.split("@", 1)
    if domain in {"users.noreply.github.com", "example.com"}:
        return True
    if domain.endswith(".invalid") and len(domain) > len(".invalid"):
        prefix = domain[: -len(".invalid")]
        return bool(prefix) and not prefix.startswith(".") and ".." not in prefix
    return False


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


def redact_url(url: str) -> str:
    """Redact embedded credentials and sensitive query parameters from a URL string."""
    stripped = _URL_CRED_RE.sub(rf"\1{REDACTED_PLACEHOLDER}@", url)
    stripped = _URL_QUERY_SECRET_RE.sub(rf"\1{REDACTED_PLACEHOLDER}", stripped)
    try:
        parsed = urlsplit(stripped)
    except ValueError:
        return stripped
    if not parsed.scheme and not parsed.netloc:
        return stripped
    netloc = parsed.netloc
    if "@" in netloc:
        _userinfo, host_part = netloc.rsplit("@", 1)
        netloc = f"{REDACTED_PLACEHOLDER}@{host_part}"
    if parsed.query:
        query_pairs = parse_qsl(parsed.query, keep_blank_values=True)
        clean_pairs = [
            (k, REDACTED_PLACEHOLDER if _is_sensitive_key_name(k) or k.lower() == "key"
             else redact_text(v))
            for k, v in query_pairs
        ]
        query = urlencode(clean_pairs)
    else:
        query = ""
    return urlunsplit((parsed.scheme, netloc, parsed.path, query, parsed.fragment))


def redact_text(text: str) -> str:
    """Redact secrets, credentials, host paths, private/proxy endpoints, and PII from text."""
    out = _PEM_BLOCK_RE.sub(REDACTED_PLACEHOLDER, text)
    out = _PEM_LINE_RE.sub(REDACTED_PLACEHOLDER, out)
    out = _URL_CRED_RE.sub(rf"\1{REDACTED_PLACEHOLDER}@", out)
    out = _URL_QUERY_SECRET_RE.sub(rf"\1{REDACTED_PLACEHOLDER}", out)
    out = _KEY_PREFIX_RE.sub(REDACTED_PLACEHOLDER, out)
    out = _BEARER_RE.sub(rf"\1{REDACTED_PLACEHOLDER}", out)

    def _replace_cred(match: re.Match[str]) -> str:
        val = match.group(2)
        if _HEX_40_OR_64_RE.match(val):
            return match.group(0)
        return f"{match.group(1)}{REDACTED_PLACEHOLDER}{match.group(3)}"

    out = _CRED_ASSIGN_RE.sub(_replace_cred, out)
    out = _WIN_DRIVE_RE.sub(REDACTED_PLACEHOLDER, out)
    out = _UNC_PATH_RE.sub(REDACTED_PLACEHOLDER, out)

    out = _UNIX_HOST_PATH_RE.sub(REDACTED_PLACEHOLDER, out)
    out = _LOOPBACK_PROXY_RE.sub(REDACTED_PLACEHOLDER, out)
    out = _RFC1918_RE.sub(REDACTED_PLACEHOLDER, out)
    out = _CN_MOBILE_RE.sub(REDACTED_PLACEHOLDER, out)
    out = _CN_ID_18_RE.sub(
        lambda m: REDACTED_PLACEHOLDER if _is_valid_cn_id_18(m.group(1)) else m.group(0),
        out,
    )
    out = _WXID_RE.sub(REDACTED_PLACEHOLDER, out)
    out = _WECHAT_CTX_RE.sub(rf"\1: {REDACTED_PLACEHOLDER}", out)
    out = _EMAIL_RE.sub(
        lambda m: m.group(0) if _is_whitelisted_email(m.group(1)) else REDACTED_PLACEHOLDER,
        out,
    )
    return out


def _redact_value(value: object) -> object:
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, Mapping):
        return redact_mapping(value)
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    if isinstance(value, tuple):
        return [_redact_value(item) for item in value]
    if isinstance(value, set):
        items = [_redact_value(item) for item in value]
        try:
            return set(items)
        except TypeError:
            return items
    if isinstance(value, frozenset):
        items = [_redact_value(item) for item in value]
        try:
            return frozenset(items)
        except TypeError:
            return items
    return value


def _is_sensitive_key_name(key: str) -> bool:
    low = key.strip().lower()
    if low in _SENSITIVE_KEY_NAMES:
        return True
    return bool(_SENSITIVE_KEY_SUFFIX_RE.search(low))


def redact_mapping(mapping: Mapping[str, object]) -> dict[str, object]:
    """Recursively redact sensitive keys and string values in a mapping."""
    result: dict[str, object] = {}
    for key, val in mapping.items():
        key_str = str(key)
        if _is_sensitive_key_name(key_str):
            result[key_str] = REDACTED_PLACEHOLDER
        else:
            result[key_str] = _redact_value(val)
    return result


def redact_exception_message(exc: BaseException) -> str:
    """Format and redact an exception's string message for safe logging/re-raising."""
    return redact_text(str(exc))


def contains_sensitive_data(text: str) -> list[str]:
    """Return sorted categories of restricted secrets, paths, or PII found in text."""
    categories: set[str] = set()
    if _KEY_PREFIX_RE.search(text):
        categories.add("api_key")
    if _PEM_LINE_RE.search(text):
        categories.add("pem_key")
    if any(
        not m.group(0).endswith(REDACTED_PLACEHOLDER)
        for m in _BEARER_RE.finditer(text)
    ):
        categories.add("bearer_token")
    if any(
        m.group(2) != REDACTED_PLACEHOLDER and not _HEX_40_OR_64_RE.match(m.group(2))
        for m in _CRED_ASSIGN_RE.finditer(text)
    ):
        categories.add("credential_assignment")
    if any(
        m.group(2) not in {REDACTED_PLACEHOLDER, "%5BREDACTED%5D"}
        for m in _URL_CRED_RE.finditer(text)
    ):
        categories.add("url_credentials")
    if any(
        m.group(2) not in {REDACTED_PLACEHOLDER, "%5BREDACTED%5D"}
        for m in _URL_QUERY_SECRET_RE.finditer(text)
    ):
        categories.add("url_query_secret")
    if _WIN_DRIVE_RE.search(text) or _UNC_PATH_RE.search(text) or _UNIX_HOST_PATH_RE.search(text):
        categories.add("host_path")
    if _RFC1918_RE.search(text):
        categories.add("private_ip")
    if _LOOPBACK_PROXY_RE.search(text):
        categories.add("loopback_proxy")
    if _CN_MOBILE_RE.search(text):
        categories.add("cn_mobile")
    if any(_is_valid_cn_id_18(m.group(1)) for m in _CN_ID_18_RE.finditer(text)):
        categories.add("cn_id")
    if _WXID_RE.search(text) or _WECHAT_CTX_RE.search(text):
        categories.add("wechat_id")
    if any(not _is_whitelisted_email(m.group(1)) for m in _EMAIL_RE.finditer(text)):
        categories.add("non_whitelisted_email")
    return sorted(categories)


__all__ = [
    "REDACTED_PLACEHOLDER",
    "contains_sensitive_data",
    "redact_exception_message",
    "redact_mapping",
    "redact_text",
    "redact_url",
]
