"""Thin L4 CLI exporting the Pareto frontier dashboard using M18 ledger SSOT."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from src.contracts.redactor import redact_exception_message
from src.runtime.ledger import SqliteLedger, format_pareto_dashboard


def main(argv: Sequence[str] | None = None) -> int:
    """Load SQLite ledger and emit formatted Pareto frontier dashboard."""
    parser = argparse.ArgumentParser(description="Export Pareto frontier dashboard from SQLite")
    parser.add_argument(
        "--ledger-db",
        type=Path,
        default=Path("workspace/ledger.sqlite"),
        help="Path to SQLite ledger database",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional output Markdown file path (defaults to stdout)",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        ledger = SqliteLedger(args.ledger_db)
        dashboard = format_pareto_dashboard(ledger)
        if args.output is not None:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(dashboard, encoding="utf-8", newline="\n")
        else:
            sys.stdout.write(dashboard)
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"Export failed: {redact_exception_message(exc)}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
