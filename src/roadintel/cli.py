"""Command-line entry point for ROADINTEL."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from roadintel.adapters.world_bank_indicator import (
    fetch_kenya_road_mortality_indicator,
)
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

    indicator_parser = subparsers.add_parser(
        "worldbank-indicator",
        help="fetch the Kenya road-mortality national indicator",
    )
    indicator_parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data"),
        help="root directory for raw and staging outputs (default: data)",
    )
    indicator_parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="HTTP timeout in seconds (default: 30)",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        if args.command == "run":
            result = run_pipeline(args.input, args.output_dir)
        else:
            result = fetch_kenya_road_mortality_indicator(
                args.output_dir,
                timeout=args.timeout,
            )
    except (OSError, ValueError) as error:
        print(f"ROADINTEL error: {error}", file=sys.stderr)
        return 1

    print(f"Run ID: {result.run_id}")
    if args.command == "run":
        print(
            f"Rows: {result.input_rows} input, {result.curated_rows} curated, "
            f"{result.quarantined_rows} quarantined"
        )
        print(f"Outputs: {result.output_directory}")
    else:
        print(
            f"Observations: {result.input_record_count} input, "
            f"{result.accepted_record_count} accepted, "
            f"{result.rejected_record_count} rejected"
        )
        print(f"Staging outputs: {result.staging_directory}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
