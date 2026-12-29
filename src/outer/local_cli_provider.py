"""M1 local authenticated AI agent CLI provider with strict cwd/tool/privacy isolation."""

from __future__ import annotations

import contextlib
import datetime
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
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
    ("readonly_dataset_path", re.compile(r"(?i)eval_readonly[/\\]datasets[/\\]")),
    ("image_binary_uri", re.compile(r"(?i)data:image/[a-z0-9.+-]+;base64,")),
)

_SENSITIVE_ENV_KEY_RE = re.compile(
    r"(?i)(?:^|_)(?:API_KEY|APIKEY|SECRET|TOKEN|PASSWORD|PASSWD|PWD|CREDENTIAL|PRIVATE_KEY)"
    r"|(?:^AWS_|^OPENAI_|^ANTHROPIC_|^HF_|^HUGGING_FACE_|^GITHUB_|^GH_|^RSI_API_TOKEN$)"
)

_FALLBACK_WRAPPER_FIELDS: tuple[str, ...] = (
    "structured_output",
    "response",
    "result",
    "content",
    "text",
    "output",
)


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
        if in_tok is None:
            in_tok = _as_nonneg_int(raw_usage.get("input"))
        out_tok = _as_nonneg_int(raw_usage.get("output_tokens"))
        if out_tok is None:
            out_tok = _as_nonneg_int(raw_usage.get("completion_tokens"))
        if out_tok is None:
            out_tok = _as_nonneg_int(raw_usage.get("output"))
        if in_tok is not None and out_tok is not None:
            cache_read_raw = raw_usage.get("cache_read_input_tokens")
            if cache_read_raw is None:
                cache_read_raw = raw_usage.get("cache_read_tokens")
            if cache_read_raw is None:
                cache_read_raw = raw_usage.get("cached_input_tokens")
            if cache_read_raw is None:
                cache_read_raw = raw_usage.get("cacheRead", 0)
            cache_read = _as_nonneg_int(cache_read_raw)
            cache_write_raw = raw_usage.get("cache_creation_input_tokens")
            if cache_write_raw is None:
                cache_write_raw = raw_usage.get("cacheWrite", 0)
            cache_write = _as_nonneg_int(cache_write_raw)
            usage_obj = CanonicalTokenUsage(
                uncached_input_tokens=in_tok,
                cache_read_tokens=cache_read if cache_read is not None else 0,
                cache_write_tokens=cache_write if cache_write is not None else 0,
                output_tokens=out_tok,
            )
    raw_cost = outer_json.get("cost_usd", outer_json.get("total_cost_usd"))
    if raw_cost is None and isinstance(raw_usage, Mapping):
        nested_cost = raw_usage.get("cost")
        if isinstance(nested_cost, Mapping):
            raw_cost = nested_cost.get("total")
    cost_val: float | None = None
    if (
        isinstance(raw_cost, (int, float))
        and not isinstance(raw_cost, bool)
        and math.isfinite(float(raw_cost))
        and float(raw_cost) >= 0
    ):
        cost_val = float(raw_cost)
    return usage_obj, cost_val


def _extract_content_blocks_text(content: object) -> str | None:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, Mapping) and block.get("type") in {"text", "output_text"}:
                txt = block.get("text")
                if isinstance(txt, str):
                    parts.append(txt)
            elif isinstance(block, str):
                parts.append(block)
        if parts:
            return "\n".join(parts)
    return None


def _extract_assistant_text_from_event(event: Mapping[str, object]) -> str | None:
    ev_type = event.get("type")
    # Codex JSONL: {"type": "item.completed", "item": {"type": "agent_message", "text": "..."}}
    if ev_type == "item.completed":
        item = event.get("item")
        if isinstance(item, Mapping) and item.get("type") in {"agent_message", "message"}:
            direct = item.get("text")
            if isinstance(direct, str):
                return direct
            return _extract_content_blocks_text(item.get("content"))

    # Pi JSONL: message_end / turn_end with {"message": {"role": "assistant", "content": [...]}}
    if ev_type in {"message_end", "turn_end"}:
        msg = event.get("message")
        if isinstance(msg, Mapping) and msg.get("role") == "assistant":
            return _extract_content_blocks_text(msg.get("content"))

    # Pi JSONL: agent_end with {"messages": [...]}
    if ev_type == "agent_end":
        messages = event.get("messages")
        if isinstance(messages, list):
            for msg in reversed(messages):
                if isinstance(msg, Mapping) and msg.get("role") == "assistant":
                    txt = _extract_content_blocks_text(msg.get("content"))
                    if txt is not None:
                        return txt
    return None


def _extract_usage_from_jsonl_events(
    events: list[dict[str, object]],
) -> dict[str, object] | None:
    # Prefer terminal Codex turn.completed or Pi assistant message usage
    for event in reversed(events):
        ev_type = event.get("type")
        ev_usage = event.get("usage")
        if ev_type == "turn.completed" and isinstance(ev_usage, Mapping):
            return {"usage": dict(ev_usage)}
        msg = event.get("message")
        if isinstance(msg, Mapping) and msg.get("role") == "assistant":
            usage = msg.get("usage")
            if isinstance(usage, Mapping):
                out: dict[str, object] = {"usage": dict(usage)}
                nested_cost = usage.get("cost")
                if isinstance(nested_cost, Mapping) and nested_cost.get("total") is not None:
                    out["cost_usd"] = nested_cost.get("total")
                return out
        ev_messages = event.get("messages")
        if ev_type == "agent_end" and isinstance(ev_messages, list):
            for item in reversed(ev_messages):
                if isinstance(item, Mapping) and item.get("role") == "assistant":
                    usage = item.get("usage")
                    if isinstance(usage, Mapping):
                        out_end: dict[str, object] = {"usage": dict(usage)}
                        nested_cost = usage.get("cost")
                        if (
                            isinstance(nested_cost, Mapping)
                            and nested_cost.get("total") is not None
                        ):
                            out_end["cost_usd"] = nested_cost.get("total")
                        return out_end
    for event in reversed(events):
        if isinstance(event.get("usage"), Mapping):
            return event
    return None


def _parse_jsonl_events(stdout_text: str) -> list[dict[str, object]]:
    events: list[dict[str, object]] = []
    for raw_line in stdout_text.splitlines():
        line = raw_line.strip()
        if not line or not line.startswith("{"):
            continue
        with contextlib.suppress(ValueError):
            obj = json.loads(line)
            if isinstance(obj, dict):
                events.append({str(k): v for k, v in obj.items()})
    return events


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
        self._call_lock = threading.Lock()
        self._run_cli_calls: int = 0

    def get_run_cli_calls(self) -> int:
        """Return total local CLI calls attempted during this provider lifetime."""
        with self._call_lock:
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
        env: dict[str, str] = {}
        for key, val in os.environ.items():
            if _SENSITIVE_ENV_KEY_RE.search(key):
                continue
            env[key] = val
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
        output_file_text: str | None = None,
    ) -> tuple[dict[str, object] | None, dict[str, object] | None]:
        outer_json: dict[str, object] | None = None
        if spec.output_format == "jsonl":
            events = _parse_jsonl_events(stdout_text)
            usage_env = _extract_usage_from_jsonl_events(events)
            if output_file_text:
                from_file = _extract_balanced_json_dict(output_file_text)
                if from_file is not None:
                    return usage_env, from_file
            for event in reversed(events):
                assistant_text = _extract_assistant_text_from_event(event)
                if assistant_text is not None:
                    parsed_inner = _extract_balanced_json_dict(assistant_text)
                    if parsed_inner is not None:
                        return usage_env, parsed_inner
                structured = event.get("structured_output")
                if isinstance(structured, dict):
                    return usage_env, {str(k): v for k, v in structured.items()}
                field_candidates: list[str] = []
                if spec.json_content_field:
                    field_candidates.append(spec.json_content_field)
                for fallback in _FALLBACK_WRAPPER_FIELDS:
                    if fallback not in field_candidates:
                        field_candidates.append(fallback)
                for field in field_candidates:
                    raw_val = event.get(field)
                    if isinstance(raw_val, dict):
                        return usage_env, {str(k): v for k, v in raw_val.items()}
                    if isinstance(raw_val, str):
                        inner = _extract_balanced_json_dict(raw_val)
                        if inner is not None:
                            return usage_env, inner
            return usage_env, _extract_balanced_json_dict(stdout_text)

        if spec.output_format == "json":
            outer_json = _extract_balanced_json_dict(stdout_text)
            if output_file_text:
                from_file = _extract_balanced_json_dict(output_file_text)
                if from_file is not None:
                    return outer_json, from_file
            if outer_json is None:
                return None, None
            structured = outer_json.get("structured_output")
            if isinstance(structured, dict):
                return outer_json, {str(k): v for k, v in structured.items()}
            field_candidates = []
            if spec.json_content_field:
                field_candidates.append(spec.json_content_field)
            for fallback in _FALLBACK_WRAPPER_FIELDS:
                if fallback not in field_candidates:
                    field_candidates.append(fallback)
            for field in field_candidates:
                if field in outer_json:
                    raw_val = outer_json.get(field)
                    if isinstance(raw_val, dict):
                        return outer_json, {str(k): v for k, v in raw_val.items()}
                    if isinstance(raw_val, str):
                        inner = _extract_balanced_json_dict(raw_val)
                        if inner is not None:
                            return outer_json, inner
                        if field == spec.json_content_field:
                            return outer_json, None
            return outer_json, outer_json
        if output_file_text:
            from_file = _extract_balanced_json_dict(output_file_text)
            if from_file is not None:
                return None, from_file
        return None, _extract_balanced_json_dict(stdout_text)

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
        """Execute one isolated local CLI completion with optional native JSON schema."""
        pricing = self._pricing_config.get_model_pricing(model)
        max_calls = self._system_config.max_cli_calls_per_run
        if max_output_tokens is not None and max_output_tokens <= 0:
            raise RsiBaseError("max_output_tokens must be positive")

        _validate_outbound_prompt("system_prompt", system_prompt)
        _validate_outbound_prompt("user_prompt", user_prompt)
        schema_json_str: str | None = None
        if json_schema is not None:
            schema_json_str = json.dumps(json_schema, separators=(",", ":"), sort_keys=True)
            _validate_outbound_prompt("json_schema", schema_json_str)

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

        timeout_sec = spec.timeout_sec
        if timeout_sec is None:
            raw_env_timeout = (
                self._env_vars.get("RSI_LOCAL_CLI_TIMEOUT_SEC")
                or os.environ.get("RSI_LOCAL_CLI_TIMEOUT_SEC", "")
            ).strip()
            if raw_env_timeout:
                try:
                    parsed_timeout = float(raw_env_timeout)
                except ValueError as exc:
                    raise RsiBaseError(
                        f"Invalid RSI_LOCAL_CLI_TIMEOUT_SEC: {raw_env_timeout!r}"
                    ) from exc
                if not math.isfinite(parsed_timeout) or parsed_timeout <= 0:
                    raise RsiBaseError("RSI_LOCAL_CLI_TIMEOUT_SEC must be a positive finite float")
                timeout_sec = parsed_timeout
        child_env = self._build_child_env()
        max_retries = max(0, self._system_config.max_schema_retries)

        for attempt in range(max_retries + 1):
            with self._call_lock:
                if max_calls is not None and self._run_cli_calls >= max_calls:
                    raise BudgetExceededError(
                        f"Local CLI call cap reached: calls={self._run_cli_calls} "
                        f">= limit={max_calls}"
                    )
                self._run_cli_calls += 1

            stdout_text = ""
            stderr_text = ""
            output_file_text: str | None = None
            returncode = -1
            with tempfile.TemporaryDirectory(prefix="rsi_local_cli_") as empty_cwd:
                schema_args: list[str] = []
                if schema_json_str is not None and spec.json_schema_flag:
                    if spec.json_schema_mode == "file":
                        schema_file = Path(empty_cwd) / "output_schema.json"
                        schema_file.write_text(schema_json_str, encoding="utf-8", newline="\n")
                        schema_args = [spec.json_schema_flag, str(schema_file)]
                    else:
                        schema_args = [spec.json_schema_flag, schema_json_str]

                output_file_path: Path | None = None
                output_file_args: list[str] = []
                if spec.output_file_flag:
                    output_file_path = Path(empty_cwd) / "last_message.json"
                    output_file_args = [spec.output_file_flag, str(output_file_path)]

                cmd: list[str] = [
                    resolved_bin,
                    *spec.subcommand,
                    *spec.disable_tools_args,
                    *schema_args,
                    *output_file_args,
                    *spec.args,
                ]
                stdin_payload: str | None = combined_prompt
                if spec.prompt_mode == "arg":
                    if combined_prompt.startswith("-"):
                        cmd.append("--")
                    cmd.append(combined_prompt)
                    stdin_payload = None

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
                    limit_label = f"{timeout_sec:.2f}s" if timeout_sec is not None else "limit"
                    raise RsiBaseError(
                        f"Local CLI agent {spec.name!r} timed out after {limit_label}"
                    ) from exc
                except BaseException:
                    terminate_process_tree(proc)
                    raise

                if output_file_path is not None and output_file_path.is_file():
                    output_file_text = output_file_path.read_text(
                        encoding="utf-8", errors="replace"
                    )

            stdout_bytes = stdout_text.encode("utf-8", errors="replace")
            outer_json, parsed = self._parse_response(
                spec,
                stdout_text,
                output_file_text=output_file_text,
            )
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
            if parsed is not None:
                return parsed
            if attempt >= max_retries:
                safe_out = redact_text(stdout_text.strip()[:400])
                raise RsiBaseError(
                    f"Local CLI agent {spec.name!r} returned non-JSON output: {safe_out}"
                )

        raise RsiBaseError(f"Local CLI agent {spec.name!r} exhausted schema retries")


__all__ = ["LocalCliProvider"]
