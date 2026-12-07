"""M19 deterministic offline OpenAPI 3.1 schema export and drift check helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.api.app import create_app
from src.api.config import ApiConfig


def build_openapi_schema(repo_root: Path | None = None) -> dict[str, Any]:
    """Generate the canonical OpenAPI 3.1 schema offline without starting lifespan or sockets."""
    root = (repo_root if repo_root is not None else Path.cwd()).resolve()
    cfg = ApiConfig(repo_root=root, enable_docs=False)
    app = create_app(cfg)
    return app.openapi()


def export_openapi_json(repo_root: Path | None = None) -> str:
    """Serialize the OpenAPI 3.1 schema with sort_keys=True and LF trailing newline."""
    schema = build_openapi_schema(repo_root=repo_root)
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def write_openapi_file(output_path: Path, *, repo_root: Path | None = None) -> Path:
    """Write deterministic OpenAPI JSON with LF endings to output_path."""
    payload = export_openapi_json(repo_root=repo_root)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(payload, encoding="utf-8", newline="\n")
    return output_path


def check_openapi_file(output_path: Path, *, repo_root: Path | None = None) -> bool:
    """Return True iff output_path exists and matches exported OpenAPI bytes exactly."""
    if not output_path.is_file() or output_path.is_symlink():
        return False
    expected = export_openapi_json(repo_root=repo_root).encode("utf-8")
    return output_path.read_bytes() == expected


__all__ = [
    "build_openapi_schema",
    "check_openapi_file",
    "export_openapi_json",
    "write_openapi_file",
]
