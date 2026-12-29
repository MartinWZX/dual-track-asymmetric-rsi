"""M1 native REST API router with token normalization, dual-budget pre-flight, and redaction."""

from __future__ import annotations

import contextlib
import datetime
import hashlib
import ipaddress
import json
import os
import re
import threading
import time
from collections.abc import Mapping
from urllib.parse import urlsplit

import httpx

from src.contracts.exceptions import BudgetExceededError, CloudEgressPrivacyError, RsiBaseError
from src.contracts.interfaces.s1_outer import ProviderProtocol
from src.contracts.interfaces.s6_runtime import CostStoreProtocol
from src.contracts.redactor import contains_sensitive_data, redact_exception_message, redact_text
from src.contracts.schemas.common import ApiCostRecord, CanonicalTokenUsage
from src.contracts.schemas.config import ModelPricing, PricingConfig, SystemConfig
from src.outer.local_cli_provider import LocalCliProvider

_DEFAULT_BASE_URLS: dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
}

_API_EGRESS_FORBIDDEN_RE = re.compile(
    r"(?i)(?:\b(?:ground_truth|truth_path|expected_answer|raw_sample|sample_text|sample_id)\b"
    r"|_truth\.jsonl|eval_readonly[/\\]datasets[/\\]|data:image/[a-z0-9.+-]+;base64,)"
)


class _NonClosingTransport(httpx.BaseTransport):
    """Wrapper preventing per-attempt httpx.Client teardown from closing caller transport."""

    def __init__(self, inner: httpx.BaseTransport) -> None:
        self._inner = inner

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        return self._inner.handle_request(request)

    def close(self) -> None:
        return None


def _utc_today() -> str:
    return datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d")


def _as_nonneg_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value >= 0 else None


def _compute_cost_usd(pricing: ModelPricing, usage: CanonicalTokenUsage) -> float:
    return (
        usage.uncached_input_tokens * pricing.input_usd_per_1m_tokens
        + usage.cache_read_tokens * pricing.cache_read_usd_per_1m_tokens
        + usage.cache_write_tokens * pricing.cache_write_usd_per_1m_tokens
        + usage.output_tokens * pricing.output_usd_per_1m_tokens
    ) / 1_000_000.0


def _strip_json_fences(raw_text: str) -> str:
    stripped = raw_text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 2 and lines[-1].strip() == "```":
            return "\n".join(lines[1:-1]).strip()
    return stripped


def _extract_balanced_json_dict(text: str) -> dict[str, object] | None:
    """Extract the first valid JSON object from raw, fenced, or prose-wrapped text."""
    cleaned = _strip_json_fences(text)
    with contextlib.suppress(ValueError):
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return {str(k): v for k, v in parsed.items()}

    decoder = json.JSONDecoder()
    for idx, ch in enumerate(cleaned):
        if ch != "{":
            continue
        try:
            obj, _end = decoder.raw_decode(cleaned, idx)
        except ValueError:
            continue
        if isinstance(obj, dict):
            return {str(k): v for k, v in obj.items()}
    return None


def _retry_backoff_sec(attempt: int, retry_after_header: str | None = None) -> float:
    base = min(5.0, 0.5 * float(2**attempt))
    if retry_after_header:
        try:
            parsed = float(retry_after_header.strip())
            if parsed >= 0.0:
                return min(5.0, parsed)
        except ValueError:
            return base
    return base


def _extract_usage(provider: str, payload: Mapping[str, object]) -> CanonicalTokenUsage | None:
    raw_usage = payload.get("usage")
    if not isinstance(raw_usage, Mapping):
        return None

    if provider == "openai":
        prompt_tokens = _as_nonneg_int(raw_usage.get("prompt_tokens"))
        completion_tokens = _as_nonneg_int(raw_usage.get("completion_tokens"))
        if prompt_tokens is None or completion_tokens is None:
            return None
        details = raw_usage.get("prompt_tokens_details")
        cached_raw: object = 0
        if isinstance(details, Mapping):
            cached_raw = details.get("cached_tokens", 0)
        cached_tokens = _as_nonneg_int(cached_raw)
        if cached_tokens is None:
            cached_tokens = 0
        uncached_input = max(0, prompt_tokens - cached_tokens)
        return CanonicalTokenUsage(
            uncached_input_tokens=uncached_input,
            cache_read_tokens=cached_tokens,
            cache_write_tokens=0,
            output_tokens=completion_tokens,
        )

    if provider == "anthropic":
        input_tokens = _as_nonneg_int(raw_usage.get("input_tokens"))
        output_tokens = _as_nonneg_int(raw_usage.get("output_tokens"))
        if input_tokens is None or output_tokens is None:
            return None
        cache_read = _as_nonneg_int(raw_usage.get("cache_read_input_tokens", 0))
        cache_write = _as_nonneg_int(raw_usage.get("cache_creation_input_tokens", 0))
        return CanonicalTokenUsage(
            uncached_input_tokens=input_tokens,
            cache_read_tokens=cache_read if cache_read is not None else 0,
            cache_write_tokens=cache_write if cache_write is not None else 0,
            output_tokens=output_tokens,
        )

    return None


def _extract_content_text(provider: str, payload: Mapping[str, object]) -> str | None:
    if provider == "openai":
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            return None
        first = choices[0]
        if not isinstance(first, Mapping):
            return None
        message = first.get("message")
        if not isinstance(message, Mapping):
            return None
        content = message.get("content")
        return content if isinstance(content, str) else None

    if provider == "anthropic":
        blocks = payload.get("content")
        if not isinstance(blocks, list) or not blocks:
            return None
        text_parts: list[str] = []
        for block in blocks:
            if isinstance(block, Mapping) and block.get("type") == "text":
                text_val = block.get("text")
                if isinstance(text_val, str):
                    text_parts.append(text_val)
        return "".join(text_parts) if text_parts else None

    return None


def _extract_evolve_inner(source_text: str, target_file: str) -> str:
    if target_file.endswith(".md"):
        match = re.search(
            r"<!-- EVOLVE-BLOCK-START -->\n?(.*?)\n?<!-- EVOLVE-BLOCK-END -->",
            source_text,
            flags=re.DOTALL,
        )
        if match is not None:
            return match.group(1)
        return source_text.strip()
    match = re.search(
        r"^# EVOLVE-BLOCK-START\n(.*?)\n# EVOLVE-BLOCK-END",
        source_text,
        flags=re.DOTALL | re.MULTILINE,
    )
    if match is not None:
        return match.group(1)
    return source_text.strip()


def _build_deterministic_mock_json(
    model: str,
    system_prompt: str,
    user_prompt: str,
    call_kind: str,
) -> dict[str, object]:
    digest = hashlib.sha256(
        f"{model}\n{call_kind}\n{system_prompt}\n{user_prompt}".encode()
    ).hexdigest()[:16]

    if call_kind == "planner":
        try:
            ctx = json.loads(user_prompt)
        except ValueError:
            ctx = None
        if isinstance(ctx, dict) and all(
            k in ctx
            for k in (
                "track_id",
                "benchmark_id",
                "axis_id",
                "parent_commit",
                "allowed_files",
                "file_contents",
            )
        ):
            allowed = ctx["allowed_files"]
            file_contents = ctx["file_contents"]
            if isinstance(allowed, list) and allowed and isinstance(file_contents, Mapping):
                target_file = str(allowed[0])
                for candidate in allowed:
                    cand_str = str(candidate)
                    if cand_str in file_contents:
                        target_file = cand_str
                        break
                raw_source = str(file_contents.get(target_file, ""))
                inner_block = _extract_evolve_inner(raw_source, target_file)
                mutated_block = inner_block
                low_target = target_file.lower()
                if low_target.endswith(".md"):
                    cleaned_lines = [
                        ln
                        for ln in inner_block.splitlines()
                        if not ln.strip().startswith("<!-- mock-proposal:")
                    ]
                    cleaned_lines.append(f"<!-- mock-proposal: {digest[:8]} -->")
                    mutated_block = "\n".join(cleaned_lines)
                elif low_target.endswith((".py", ".yaml", ".yml")):
                    cleaned_lines = [
                        ln
                        for ln in inner_block.splitlines()
                        if not ln.strip().startswith("# mock-proposal:")
                    ]
                    cleaned_lines.append(f"# mock-proposal: {digest[:8]}")
                    mutated_block = "\n".join(cleaned_lines)
                triplets = ctx.get("retrieved_triplets")
                cited: list[str] = []
                if isinstance(triplets, list):
                    for item in triplets[:2]:
                        if isinstance(item, Mapping) and "triplet_id" in item:
                            cited.append(str(item["triplet_id"]))
                return {
                    "hypothesis_id": f"hyp-mock-{digest[:8]}",
                    "track_id": str(ctx["track_id"]),
                    "benchmark_id": str(ctx["benchmark_id"]),
                    "axis_id": str(ctx["axis_id"]),
                    "parent_commit": str(ctx["parent_commit"]),
                    "summary": f"Deterministic mock proposal for {target_file}",
                    "expected_primary_delta": 0.05,
                    "expected_fps_delta": 0.0,
                    "expected_vram_delta_mb": 0.0,
                    "edit": {
                        "target_file": target_file,
                        "evolve_block_content": mutated_block,
                        "rationale": f"Deterministic mock refinement ({model}, {digest[:8]})",
                    },
                    "cited_triplet_ids": cited,
                }

    return {
        "status": "ok",
        "provider": "mock",
        "model": model,
        "call_kind": call_kind,
        "digest": digest,
    }


class ApiRouter:
    """Native REST gateway enforcing pre-flight dual budgets, billing, and secret redaction."""

    def __init__(
        self,
        system_config: SystemConfig,
        pricing_config: PricingConfig,
        cost_store: CostStoreProtocol,
        api_keys: Mapping[str, str] | None = None,
        transport: httpx.BaseTransport | None = None,
        base_urls: Mapping[str, str] | None = None,
        local_cli_provider: ProviderProtocol | None = None,
        env_vars: Mapping[str, str] | None = None,
        cli_agent: str | None = None,
    ) -> None:
        self._system_config = system_config
        self._pricing_config = pricing_config
        self._cost_store = cost_store
        self._api_keys: dict[str, str] = {
            k.lower(): v for k, v in (api_keys or {}).items()
        }
        self._env_vars: dict[str, str] = dict(env_vars or {})
        self._transport = transport
        self._base_urls: dict[str, str] = dict(_DEFAULT_BASE_URLS)
        env_base_url = self._env_vars.get("RSI_API_BASE_URL") or os.environ.get(
            "RSI_API_BASE_URL", ""
        )
        if env_base_url:
            cleaned_env_url = env_base_url.rstrip("/")
            self._base_urls["openai"] = cleaned_env_url
            self._base_urls["anthropic"] = cleaned_env_url
        if base_urls is not None:
            for k, v in base_urls.items():
                self._base_urls[k.lower()] = v.rstrip("/")
        self._local_cli_provider: ProviderProtocol = (
            local_cli_provider
            if local_cli_provider is not None
            else LocalCliProvider(
                system_config=system_config,
                pricing_config=pricing_config,
                cost_store=cost_store,
                agent_name=cli_agent,
                env_vars=self._env_vars,
            )
        )
        self._budget_lock = threading.Lock()
        self._run_spent_usd: float = 0.0

    def get_run_spent_usd(self) -> float:
        """Return cumulative USD spent during this ApiRouter instance lifetime."""
        with self._budget_lock:
            return self._run_spent_usd

    def get_run_cli_calls(self) -> int:
        """Return cumulative local CLI calls executed via the local_cli provider."""
        getter = getattr(self._local_cli_provider, "get_run_cli_calls", None)
        if callable(getter):
            val = getter()
            if isinstance(val, int):
                return val
        return 0

    def _resolve_api_key(self, provider: str) -> str:
        key = self._api_keys.get(provider)
        if not key:
            env_name = "OPENAI_API_KEY" if provider == "openai" else "ANTHROPIC_API_KEY"
            key = self._env_vars.get(env_name) or os.environ.get(env_name, "")
        if not key:
            raise RsiBaseError(f"Missing API key for provider {provider!r}")
        return key

    def _build_request(
        self,
        *,
        provider: str,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_output_tokens: int,
    ) -> tuple[str, dict[str, str], bytes]:
        if provider not in self._base_urls:
            raise RsiBaseError(f"Unsupported HTTP provider {provider!r}")
        base_url = self._base_urls[provider]
        parsed = urlsplit(base_url)
        hostname = (parsed.hostname or "").strip().lower()
        is_private_or_local = hostname in {"localhost", "localhost.localdomain"}
        if hostname and not is_private_or_local:
            with contextlib.suppress(ValueError):
                ip = ipaddress.ip_address(hostname)
                is_private_or_local = (
                    ip.is_private
                    or ip.is_loopback
                    or ip.is_link_local
                    or ip.is_unspecified
                    or ip.is_reserved
                )
        if (
            parsed.scheme != "https"
            or not parsed.netloc
            or not hostname
            or is_private_or_local
            or parsed.username is not None
            or parsed.password is not None
            or bool(parsed.query)
            or bool(parsed.fragment)
        ):
            raise CloudEgressPrivacyError(
                f"Blocked unsafe base_url for provider {provider!r}: "
                "must be https:// public host without userinfo, query, or fragment"
            )
        api_key = self._resolve_api_key(provider)
        if provider == "openai":
            url = f"{base_url}/chat/completions"
            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            }
            body: dict[str, object] = {
                "model": model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "max_tokens": max_output_tokens,
                "response_format": {"type": "json_object"},
            }
        elif provider == "anthropic":
            url = f"{base_url}/messages"
            headers = {
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            }
            body = {
                "model": model,
                "system": [
                    {
                        "type": "text",
                        "text": system_prompt,
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
                "messages": [{"role": "user", "content": user_prompt}],
                "max_tokens": max_output_tokens,
            }
        else:
            raise RsiBaseError(f"Unsupported HTTP provider {provider!r}")

        req_bytes = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return url, headers, req_bytes

    def _check_preflight_budget(
        self,
        pricing: ModelPricing,
        req_bytes: bytes,
        max_output_tokens: int,
        utc_date: str,
    ) -> None:
        est_input_tokens = max(1, (len(req_bytes) + 1) // 2)
        upper_est_usd = (
            est_input_tokens * pricing.input_usd_per_1m_tokens
            + max_output_tokens * pricing.output_usd_per_1m_tokens
        ) / 1_000_000.0

        with self._budget_lock:
            daily_spent = self._cost_store.get_daily_cost(utc_date)
            if daily_spent + upper_est_usd > self._system_config.daily_budget_usd:
                raise BudgetExceededError(
                    f"Daily budget exceeded: spent={daily_spent:.6f} + "
                    f"est={upper_est_usd:.6f} > limit={self._system_config.daily_budget_usd:.6f}"
                )
            if (
                self._system_config.run_budget_usd is not None
                and self._run_spent_usd + upper_est_usd > self._system_config.run_budget_usd
            ):
                raise BudgetExceededError(
                    f"Run budget exceeded: spent={self._run_spent_usd:.6f} + "
                    f"est={upper_est_usd:.6f} > limit={self._system_config.run_budget_usd:.6f}"
                )

    def _record_billable_200(
        self,
        *,
        model: str,
        pricing: ModelPricing,
        req_bytes: bytes,
        resp_bytes: bytes,
        outer_json: Mapping[str, object] | None,
        utc_date: str,
        call_kind: str,
    ) -> None:
        usage = _extract_usage(pricing.provider, outer_json) if outer_json is not None else None
        if usage is None:
            est_in = max(1, (len(req_bytes) + 1) // 2)
            est_out = (len(resp_bytes) + 1) // 2
            usage = CanonicalTokenUsage(
                uncached_input_tokens=est_in,
                cache_read_tokens=0,
                cache_write_tokens=0,
                output_tokens=est_out,
            )
            usage_estimated = True
        else:
            usage_estimated = False

        cost_usd = _compute_cost_usd(pricing, usage)
        record = ApiCostRecord(
            model=model,
            provider=pricing.provider,
            utc_date=utc_date,
            usage=usage,
            cost_usd=cost_usd,
            usage_estimated=usage_estimated,
            call_kind=call_kind,
        )
        with self._budget_lock:
            self._cost_store.record_api_cost(record)
            self._run_spent_usd += cost_usd

    def _complete_mock(
        self,
        *,
        model: str,
        pricing: ModelPricing,
        system_prompt: str,
        user_prompt: str,
        max_output_tokens: int,
        call_kind: str,
    ) -> dict[str, object]:
        req_bytes = json.dumps(
            {"model": model, "system": system_prompt, "user": user_prompt},
            ensure_ascii=False,
        ).encode("utf-8")
        utc_date = _utc_today()
        self._check_preflight_budget(pricing, req_bytes, max_output_tokens, utc_date)

        result = _build_deterministic_mock_json(model, system_prompt, user_prompt, call_kind)
        resp_bytes = json.dumps(result, sort_keys=True, ensure_ascii=False).encode("utf-8")
        usage = CanonicalTokenUsage(
            uncached_input_tokens=max(1, (len(req_bytes) + 1) // 2),
            cache_read_tokens=0,
            cache_write_tokens=0,
            output_tokens=max(1, (len(resp_bytes) + 1) // 2),
        )
        cost_usd = _compute_cost_usd(pricing, usage)
        record = ApiCostRecord(
            model=model,
            provider="mock",
            utc_date=utc_date,
            usage=usage,
            cost_usd=cost_usd,
            usage_estimated=True,
            call_kind=call_kind,
        )
        with self._budget_lock:
            self._cost_store.record_api_cost(record)
            self._run_spent_usd += cost_usd
        return result

    def _send_http_attempt(
        self,
        *,
        url: str,
        headers: Mapping[str, str],
        req_bytes: bytes,
    ) -> httpx.Response:
        if self._transport is not None:
            client_ctx = httpx.Client(
                timeout=self._system_config.api_timeout_sec,
                transport=_NonClosingTransport(self._transport),
            )
        else:
            client_ctx = httpx.Client(timeout=self._system_config.api_timeout_sec)
        with client_ctx as client:
            return client.post(url, headers=dict(headers), content=req_bytes)

    def complete_json(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_output_tokens: int | None = None,
        call_kind: str = "planner",
        json_schema: Mapping[str, object] | None = None,
    ) -> dict[str, object]:
        """Dispatch a JSON completion with dual-budget pre-flight, billing, and retries."""
        pricing = self._pricing_config.get_model_pricing(model)
        effective_max_out = (
            max_output_tokens
            if max_output_tokens is not None
            else self._system_config.default_max_output_tokens
        )
        if effective_max_out <= 0:
            raise RsiBaseError("max_output_tokens must be positive")
        if pricing.provider == "mock":
            return self._complete_mock(
                model=model,
                pricing=pricing,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                max_output_tokens=effective_max_out,
                call_kind=call_kind,
            )
        if pricing.provider == "local_cli":
            return self._local_cli_provider.complete_json(
                model=model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                max_output_tokens=effective_max_out,
                call_kind=call_kind,
                json_schema=json_schema,
            )

        for label, prompt_text in (("system_prompt", system_prompt), ("user_prompt", user_prompt)):
            if "\x00" in prompt_text:
                raise CloudEgressPrivacyError(f"Binary NUL byte forbidden in {label}")
            hits = contains_sensitive_data(prompt_text)
            if hits:
                raise CloudEgressPrivacyError(
                    f"Blocked sensitive data in {label} before HTTP egress: {hits}"
                )
            if _API_EGRESS_FORBIDDEN_RE.search(prompt_text):
                raise CloudEgressPrivacyError(
                    f"Blocked forbidden raw truth/sample reference in {label} before HTTP egress"
                )

        url, headers, req_bytes = self._build_request(
            provider=pricing.provider,
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_output_tokens=effective_max_out,
        )

        max_schema = self._system_config.max_schema_retries
        max_http = self._system_config.max_http_retries

        for schema_attempt in range(max_schema + 1):
            response: httpx.Response | None = None
            for http_attempt in range(max_http + 1):
                utc_date = _utc_today()
                self._check_preflight_budget(pricing, req_bytes, effective_max_out, utc_date)
                try:
                    resp = self._send_http_attempt(url=url, headers=headers, req_bytes=req_bytes)
                except httpx.HTTPError as exc:
                    if http_attempt < max_http:
                        if self._transport is None:
                            time.sleep(_retry_backoff_sec(http_attempt))
                        continue
                    redacted = redact_exception_message(exc)
                    raise RsiBaseError(
                        f"HTTP request failed for {pricing.provider}: {redacted}"
                    ) from exc

                if resp.status_code == 200:
                    response = resp
                    break
                if resp.status_code == 429 or 500 <= resp.status_code < 600:
                    if http_attempt < max_http:
                        if self._transport is None:
                            time.sleep(
                                _retry_backoff_sec(
                                    http_attempt,
                                    resp.headers.get("retry-after"),
                                )
                            )
                        continue
                    raise RsiBaseError(
                        redact_text(
                            f"HTTP {resp.status_code} from {pricing.provider}: {resp.text}"
                        )
                    )
                raise RsiBaseError(
                    redact_text(f"HTTP {resp.status_code} from {pricing.provider}: {resp.text}")
                )

            if response is None:
                raise RsiBaseError(f"No HTTP 200 response received from {pricing.provider}")

            resp_bytes = response.content
            outer_json: dict[str, object] | None = None
            try:
                decoded = response.json()
                if isinstance(decoded, dict):
                    outer_json = {str(k): v for k, v in decoded.items()}
            except ValueError:
                outer_json = None

            self._record_billable_200(
                model=model,
                pricing=pricing,
                req_bytes=req_bytes,
                resp_bytes=resp_bytes,
                outer_json=outer_json,
                utc_date=_utc_today(),
                call_kind=call_kind,
            )

            parsed_content: dict[str, object] | None = None
            if outer_json is not None:
                raw_content = _extract_content_text(pricing.provider, outer_json)
                if raw_content is not None:
                    parsed_content = _extract_balanced_json_dict(raw_content)

            if parsed_content is not None:
                return parsed_content

            if schema_attempt >= max_schema:
                raise RsiBaseError(
                    f"Malformed or non-object JSON payload from {pricing.provider} "
                    f"after {max_schema + 1} schema attempts"
                )

        raise RsiBaseError(f"Exhausted retries for model {model!r}")


__all__ = ["ApiRouter"]
