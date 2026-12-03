"""Command-line entry point for ROADINTEL."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from roadintel.pipeline import run_pipeline


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="roadintel")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="ingest and validate a crash CSV")
    run_parser.add_argument("input", type=Path, help="path to the source CSV")
    run_parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data"),
        help="root directory for raw and processed outputs (default: data)",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        result = run_pipeline(args.input, args.output_dir)
    except (OSError, ValueError) as error:
        print(f"ROADINTEL error: {error}", file=sys.stderr)
        return 1

    print(f"Run ID: {result.run_id}")
    print(
        f"Rows: {result.input_rows} input, {result.curated_rows} curated, "
        f"{result.quarantined_rows} quarantined"
    )
    print(f"Outputs: {result.output_directory}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
