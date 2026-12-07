"""L4 OpenAPI 3.1 export and drift-check CLI helper reusing src.api.openapi_export."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from src.api.openapi_export import check_openapi_file, write_openapi_file


def main(argv: Sequence[str] | None = None) -> int:
    """Export docs/openapi.json deterministically or check for OpenAPI schema drift."""
    parser = argparse.ArgumentParser(description="Export or verify FastAPI OpenAPI 3.1 schema")
    parser.add_argument(
        "target",
        nargs="?",
        type=Path,
        default=None,
        help="Optional positional OpenAPI JSON path (alternative to --output)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Target OpenAPI JSON output path (default: docs/openapi.json)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit 0 iff output file matches deterministic OpenAPI schema byte-for-byte",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Repository root directory (default: current working directory)",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.target is not None and args.output is not None and args.target != args.output:
        parser.error("Conflicting positional target and --output paths provided")

    selected = (
        args.target
        if args.target is not None
        else (args.output if args.output is not None else Path("docs/openapi.json"))
    )
    root = (args.repo_root if args.repo_root is not None else Path.cwd()).resolve()
    out_path = selected if selected.is_absolute() else (root / selected)

    if args.check:
        if check_openapi_file(out_path, repo_root=root):
            sys.stdout.write(f"OpenAPI schema matches {out_path.name}\n")
            return 0
        sys.stderr.write(f"OpenAPI schema drift detected at {out_path.name}\n")
        return 1

    write_openapi_file(out_path, repo_root=root)
    sys.stdout.write(f"Wrote OpenAPI schema to {out_path}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
