"""M1 local authenticated AI agent CLI provider with strict cwd/tool/privacy isolation."""

from __future__ import annotations

import contextlib
import datetime
import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Mapping
from pathlib import Path

from src.contracts.exceptions import BudgetExceededError, CloudEgressPrivacyError, RsiBaseError
from src.contracts.interfaces.s6_runtime import CostStoreProtocol
from src.contracts.process_utils import terminate_process_tree
from src.contracts.redactor import contains_sensitive_data, redact_exception_message, redact_text
from src.contracts.schemas.common import ApiCostRecord, CanonicalTokenUsage
from src.contracts.schemas.config import (
    LocalCliAgentSpec,
    ModelPricing,
    PricingConfig,
    SystemConfig,
)

_RAW_TRUTH_OR_SAMPLE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "raw_ground_truth",
        re.compile(
            r"(?i)\b(?:ground_truth|truth_path|expected_answer|raw_sample|sample_text|sample_id)\b"
        ),
    ),
    ("truth_jsonl", re.compile(r"(?i)_truth\.jsonl")),
    ("readonly_dataset_path", re.compile(r"eval_readonly/datasets/")),
    ("image_binary_uri", re.compile(r"(?i)data:image/[a-z0-9.+-]+;base64,")),
)

_FALLBACK_WRAPPER_FIELDS: tuple[str, ...] = ("response", "result", "content", "text", "output")


def _utc_today() -> str:
    return datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d")


def _as_nonneg_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value >= 0 else None


def _strip_json_fences(raw_text: str) -> str:
    stripped = raw_text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 2 and lines[-1].strip() == "```":
            return "\n".join(lines[1:-1]).strip()
    return stripped


def _extract_balanced_json_dict(text: str) -> dict[str, object] | None:
    """Extract the first valid JSON object from raw or fenced text."""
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


def _extract_cli_usage(
    outer_json: Mapping[str, object] | None,
) -> tuple[CanonicalTokenUsage | None, float | None]:
    if outer_json is None:
        return None, None
    raw_usage = outer_json.get("usage")
    usage_obj: CanonicalTokenUsage | None = None
    if isinstance(raw_usage, Mapping):
        in_tok = _as_nonneg_int(raw_usage.get("input_tokens"))
        if in_tok is None:
            in_tok = _as_nonneg_int(raw_usage.get("prompt_tokens"))
        out_tok = _as_nonneg_int(raw_usage.get("output_tokens"))
        if out_tok is None:
            out_tok = _as_nonneg_int(raw_usage.get("completion_tokens"))
        if in_tok is not None and out_tok is not None:
            cache_read_raw = raw_usage.get("cache_read_input_tokens")
            if cache_read_raw is None:
                cache_read_raw = raw_usage.get("cache_read_tokens", 0)
            cache_read = _as_nonneg_int(cache_read_raw)
            cache_write = _as_nonneg_int(raw_usage.get("cache_creation_input_tokens", 0))
            usage_obj = CanonicalTokenUsage(
                uncached_input_tokens=in_tok,
                cache_read_tokens=cache_read if cache_read is not None else 0,
                cache_write_tokens=cache_write if cache_write is not None else 0,
                output_tokens=out_tok,
            )
    raw_cost = outer_json.get("cost_usd", outer_json.get("total_cost_usd"))
    cost_val: float | None = None
    if (
        isinstance(raw_cost, (int, float))
        and not isinstance(raw_cost, bool)
        and float(raw_cost) >= 0
    ):
        cost_val = float(raw_cost)
    return usage_obj, cost_val


def _validate_outbound_prompt(label: str, text: str) -> None:
    if "\x00" in text:
        raise CloudEgressPrivacyError(f"Blocked outbound {label}: binary NUL byte detected")
    hits = contains_sensitive_data(text)
    if hits:
        raise CloudEgressPrivacyError(
            f"Blocked outbound {label} to local_cli: restricted categories {hits}"
        )
    for category, pattern in _RAW_TRUTH_OR_SAMPLE_PATTERNS:
        if pattern.search(text):
            raise CloudEgressPrivacyError(
                f"Blocked outbound {label} to local_cli: detected restricted {category}"
            )


class LocalCliProvider:
    """Invoke an authenticated local AI agent CLI inside an isolated empty directory."""

    def __init__(
        self,
        system_config: SystemConfig,
        pricing_config: PricingConfig,
        cost_store: CostStoreProtocol,
        *,
        agent_name: str | None = None,
        cli_bin_override: str | None = None,
        env_vars: Mapping[str, str] | None = None,
    ) -> None:
        self._system_config = system_config
        self._pricing_config = pricing_config
        self._cost_store = cost_store
        self._agent_name = agent_name
        self._cli_bin_override = cli_bin_override
        self._env_vars = dict(env_vars or {})
        self._run_cli_calls: int = 0

    def get_run_cli_calls(self) -> int:
        """Return total local CLI calls attempted during this provider lifetime."""
        return self._run_cli_calls

    def _resolve_agent_spec(self, model: str) -> LocalCliAgentSpec:
        candidate: str | None = self._agent_name
        if not candidate and model.startswith("local-cli/"):
            suffix = model.split("/", 1)[1].strip()
            if suffix and suffix != "default":
                candidate = suffix
        if not candidate:
            candidate = self._env_vars.get("RSI_LOCAL_CLI_AGENT") or os.environ.get(
                "RSI_LOCAL_CLI_AGENT"
            )
        if not candidate:
            candidate = "agy" if "agy" in self._system_config.local_cli_agents else ""
        if not candidate or candidate not in self._system_config.local_cli_agents:
            available = sorted(self._system_config.local_cli_agents.keys())
            raise RsiBaseError(
                f"Local CLI agent {candidate!r} not configured; available presets: {available}"
            )
        return self._system_config.local_cli_agents[candidate]

    def _resolve_executable(self, spec: LocalCliAgentSpec) -> str:
        override = (
            self._cli_bin_override
            or self._env_vars.get("RSI_LOCAL_CLI_BIN")
            or os.environ.get("RSI_LOCAL_CLI_BIN")
        )
        target = override if override else spec.executable
        resolved = shutil.which(target)
        if resolved is None:
            target_path = Path(target)
            if target_path.is_file() and os.access(target_path, os.X_OK):
                resolved = str(target_path)
        if resolved is None:
            raise RsiBaseError(
                redact_text(
                    f"Local CLI executable {target!r} for agent {spec.name!r} not found on PATH"
                )
            )
        return resolved

    def _build_child_env(self) -> dict[str, str]:
        env = dict(os.environ)
        for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "RSI_API_TOKEN"):
            env.pop(key, None)
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        return env

    def _record_attempt(
        self,
        *,
        model: str,
        pricing: ModelPricing,
        prompt_bytes: bytes,
        stdout_bytes: bytes,
        outer_json: Mapping[str, object] | None,
        call_kind: str,
    ) -> None:
        usage, explicit_cost = _extract_cli_usage(outer_json)
        usage_estimated = usage is None
        if usage is None:
            usage = CanonicalTokenUsage(
                uncached_input_tokens=max(1, (len(prompt_bytes) + 1) // 2),
                cache_read_tokens=0,
                cache_write_tokens=0,
                output_tokens=(len(stdout_bytes) + 1) // 2,
            )
        computed_cost = (
            usage.uncached_input_tokens * pricing.input_usd_per_1m_tokens
            + usage.cache_read_tokens * pricing.cache_read_usd_per_1m_tokens
            + usage.cache_write_tokens * pricing.cache_write_usd_per_1m_tokens
            + usage.output_tokens * pricing.output_usd_per_1m_tokens
        ) / 1_000_000.0
        cost_usd = explicit_cost if explicit_cost is not None else computed_cost
        self._cost_store.record_api_cost(
            ApiCostRecord(
                model=model,
                provider="local_cli",
                utc_date=_utc_today(),
                usage=usage,
                cost_usd=cost_usd,
                usage_estimated=usage_estimated,
                call_kind=call_kind,
            )
        )

    def _parse_response(
        self,
        spec: LocalCliAgentSpec,
        stdout_text: str,
    ) -> tuple[dict[str, object] | None, dict[str, object] | None]:
        outer_json: dict[str, object] | None = None
        if spec.output_format == "json":
            outer_json = _extract_balanced_json_dict(stdout_text)
            if outer_json is None:
                return None, None
            field_candidates: list[str] = []
            if spec.json_content_field:
                field_candidates.append(spec.json_content_field)
            for fallback in _FALLBACK_WRAPPER_FIELDS:
                if fallback not in field_candidates:
                    field_candidates.append(fallback)
            for field in field_candidates:
                raw_val = outer_json.get(field)
                if isinstance(raw_val, dict):
                    return outer_json, {str(k): v for k, v in raw_val.items()}
                if isinstance(raw_val, str):
                    inner = _extract_balanced_json_dict(raw_val)
                    if inner is not None:
                        return outer_json, inner
            return outer_json, outer_json
        return None, _extract_balanced_json_dict(stdout_text)

    def complete_json(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_output_tokens: int | None = None,
        call_kind: str = "planner",
    ) -> dict[str, object]:
        """Execute one isolated local CLI completion and return a parsed JSON object."""
        pricing = self._pricing_config.get_model_pricing(model)
        max_calls = self._system_config.max_cli_calls_per_run
        if max_calls is not None and self._run_cli_calls >= max_calls:
            raise BudgetExceededError(
                f"Local CLI call cap reached: calls={self._run_cli_calls} >= limit={max_calls}"
            )
        if max_output_tokens is not None and max_output_tokens <= 0:
            raise RsiBaseError("max_output_tokens must be positive")

        _validate_outbound_prompt("system_prompt", system_prompt)
        _validate_outbound_prompt("user_prompt", user_prompt)

        spec = self._resolve_agent_spec(model)
        resolved_bin = self._resolve_executable(spec)

        combined_prompt = (
            f"{system_prompt.strip()}\n\n"
            f"{user_prompt.strip()}\n\n"
            "Respond strictly with a single valid JSON object."
        )
        if max_output_tokens is not None:
            combined_prompt = (
                f"{combined_prompt}\n(Keep output concise within {max_output_tokens} tokens.)"
            )
        prompt_bytes = combined_prompt.encode("utf-8")

        cmd: list[str] = [resolved_bin, *spec.disable_tools_args, *spec.args]
        stdin_payload: str | None = combined_prompt
        if spec.prompt_mode == "arg":
            cmd.append(combined_prompt)
            stdin_payload = None

        timeout_sec = min(spec.timeout_sec, self._system_config.api_timeout_sec)
        child_env = self._build_child_env()
        self._run_cli_calls += 1

        stdout_text = ""
        stderr_text = ""
        returncode = -1
        with tempfile.TemporaryDirectory(prefix="rsi_local_cli_") as empty_cwd:
            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=empty_cwd,
                    env=child_env,
                    stdin=subprocess.PIPE if stdin_payload is not None else subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    start_new_session=(os.name == "posix"),
                )
            except OSError as exc:
                self._record_attempt(
                    model=model,
                    pricing=pricing,
                    prompt_bytes=prompt_bytes,
                    stdout_bytes=b"",
                    outer_json=None,
                    call_kind=call_kind,
                )
                raise RsiBaseError(
                    f"Failed to spawn local CLI {spec.name!r}: {redact_exception_message(exc)}"
                ) from exc

            try:
                stdout_text, stderr_text = proc.communicate(
                    input=stdin_payload,
                    timeout=timeout_sec,
                )
                returncode = proc.returncode if proc.returncode is not None else -1
            except subprocess.TimeoutExpired as exc:
                terminate_process_tree(proc)
                try:
                    rem_out, rem_err = proc.communicate(timeout=1.0)
                    stdout_text = rem_out or ""
                    stderr_text = rem_err or ""
                except (OSError, subprocess.TimeoutExpired):
                    stdout_text = ""
                    stderr_text = ""
                self._record_attempt(
                    model=model,
                    pricing=pricing,
                    prompt_bytes=prompt_bytes,
                    stdout_bytes=stdout_text.encode("utf-8", errors="replace"),
                    outer_json=None,
                    call_kind=call_kind,
                )
                raise RsiBaseError(
                    f"Local CLI agent {spec.name!r} timed out after {timeout_sec:.2f}s"
                ) from exc

        stdout_bytes = stdout_text.encode("utf-8", errors="replace")
        outer_json, parsed = self._parse_response(spec, stdout_text)
        self._record_attempt(
            model=model,
            pricing=pricing,
            prompt_bytes=prompt_bytes,
            stdout_bytes=stdout_bytes,
            outer_json=outer_json,
            call_kind=call_kind,
        )

        if returncode != 0:
            safe_err = redact_text(stderr_text.strip() or stdout_text.strip())
            raise RsiBaseError(
                f"Local CLI agent {spec.name!r} exited with code {returncode}: {safe_err}"
            )
        if parsed is None:
            safe_out = redact_text(stdout_text.strip()[:400])
            raise RsiBaseError(
                f"Local CLI agent {spec.name!r} returned non-JSON output: {safe_out}"
            )
        return parsed


__all__ = ["LocalCliProvider"]
