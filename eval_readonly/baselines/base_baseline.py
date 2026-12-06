"""Shared two-phase CLI contract and anti-shadowing base class for frozen baselines (L3)."""

from __future__ import annotations

import argparse
import sys
from abc import ABC, abstractmethod
from collections.abc import Sequence
from pathlib import Path


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Two-phase baseline runner CLI")
    parser.add_argument("--phase", choices=("train", "infer"), required=True)
    parser.add_argument("--expected-root", type=Path, required=True)
    parser.add_argument("--artifact-out", type=Path, default=None)
    parser.add_argument("--artifact-in", type=Path, default=None)
    parser.add_argument("--train-data", type=Path, default=None)
    parser.add_argument("--slices", type=Path, default=None)
    parser.add_argument("--inputs", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--mock", action="store_true")
    return parser


def _assert_expected_root(module_file: Path, expected_root: Path) -> None:
    resolved_expected = expected_root.resolve()
    resolved_file = module_file.resolve()
    if not resolved_file.is_relative_to(resolved_expected):
        raise PermissionError(
            f"Anti-shadowing check failed: {resolved_file} is outside {resolved_expected}"
        )


class BaseBaselineRunner(ABC):
    """Abstract two-phase train/infer runner with directory artifacts and root verification."""

    @abstractmethod
    def train(
        self,
        *,
        artifact_out: Path,
        train_data: Path | None = None,
        slices_path: Path | None = None,
        mock: bool = False,
    ) -> None:
        """Train or configure baseline state into directory artifact_out."""
        raise NotImplementedError

    @abstractmethod
    def infer(
        self,
        *,
        artifact_in: Path,
        inputs_path: Path,
        output_path: Path,
        mock: bool = False,
    ) -> None:
        """Run inference from artifact_in over inputs_path and write predictions JSONL."""
        raise NotImplementedError

    def verify_expected_root(self, expected_root: Path) -> None:
        """Assert both base class and concrete subclass modules live inside expected_root."""
        _assert_expected_root(Path(__file__), expected_root)
        sub_mod = sys.modules.get(self.__class__.__module__)
        sub_file = getattr(sub_mod, "__file__", None) if sub_mod is not None else None
        if sub_file is not None:
            _assert_expected_root(Path(str(sub_file)), expected_root)

    def main(self, argv: Sequence[str] | None = None) -> int:
        """Parse two-phase CLI flags, verify expected-root, and dispatch train or infer."""
        parser = _build_parser()
        args = parser.parse_args(list(argv) if argv is not None else None)
        self.verify_expected_root(args.expected_root)

        if args.phase == "train":
            if args.artifact_out is None:
                parser.error("--artifact-out is required for --phase train")
            self.train(
                artifact_out=args.artifact_out,
                train_data=args.train_data,
                slices_path=args.slices,
                mock=bool(args.mock),
            )
            return 0

        if args.artifact_in is None or args.inputs is None or args.output is None:
            parser.error("--artifact-in, --inputs, and --output are required for --phase infer")
        self.infer(
            artifact_in=args.artifact_in,
            inputs_path=args.inputs,
            output_path=args.output,
            mock=bool(args.mock),
        )
        return 0


def _cli_main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    _assert_expected_root(Path(__file__), args.expected_root)
    sys.stderr.write(
        "BaseBaselineRunner is abstract; invoke a concrete subclass runner module.\n"
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(_cli_main())
