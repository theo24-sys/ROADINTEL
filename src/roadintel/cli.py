"""Command-line entry point for ROADINTEL."""

from __future__ import annotations

import argparse
import os
import sys
from datetime import date
from pathlib import Path

from roadintel.adapters.hdx_kenya_accidents import stage_hdx_kenya_accidents
from roadintel.adapters.nasa_power_weather import fetch_nasa_power_daily_weather
from roadintel.adapters.openstreetmap_roads import (
    BoundingBox,
    fetch_osm_roads,
)
from roadintel.adapters.world_bank_indicator import (
    fetch_kenya_road_mortality_indicator,
)
from roadintel.adapters.worldbank_kenya_crash_coverage import (
    SOURCE_VARIANTS,
    summarize_worldbank_kenya_crashes,
)
from roadintel.loaders.world_bank_indicator import (
    PostgresLoadError,
    load_indicator_manifest,
)
from roadintel.loaders.openstreetmap_roads import load_osm_manifest
from roadintel.loaders.worldbank_kenya_crash_coverage import (
    load_crash_coverage_manifest,
)
from roadintel.pipeline import run_pipeline


def _parse_iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("date must use YYYY-MM-DD format") from error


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
    indicator_parser.add_argument(
        "--retries",
        type=int,
        default=3,
        help="maximum retries for transient HTTP failures (default: 3)",
    )

    load_parser = subparsers.add_parser(
        "load-worldbank-indicator",
        help="transactionally load a complete indicator run into PostgreSQL",
    )
    load_parser.add_argument(
        "manifest",
        type=Path,
        help="path to the indicator run manifest",
    )

    crash_coverage_load_parser = subparsers.add_parser(
        "load-worldbank-kenya-crash-coverage",
        help="transactionally load annual aggregate counts into PostgreSQL",
    )
    crash_coverage_load_parser.add_argument(
        "manifest",
        type=Path,
        help="path to an aggregate-only crash-coverage manifest",
    )

    hdx_parser = subparsers.add_parser(
        "hdx-kenya-accidents",
        help="create privacy-minimized annual row counts from the HDX workbook",
    )
    hdx_parser.add_argument("input", type=Path, help="path to the HDX .xlsx workbook")
    hdx_parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data"),
        help="root directory for staging outputs (default: data)",
    )
    hdx_parser.add_argument(
        "--acquired-at-utc",
        help="optional ISO-8601 acquisition timestamp with timezone",
    )

    crash_coverage_parser = subparsers.add_parser(
        "worldbank-kenya-crash-coverage",
        help="create aggregate-only coverage from licensed World Bank crash CSVs",
    )
    crash_coverage_parser.add_argument(
        "input",
        type=Path,
        help="path to a locally stored licensed source CSV",
    )
    crash_coverage_parser.add_argument(
        "--variant",
        choices=SOURCE_VARIANTS,
        required=True,
        help="source file variant; each file is processed independently",
    )
    crash_coverage_parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data"),
        help="root directory for aggregate staging outputs (default: data)",
    )
    crash_coverage_parser.add_argument(
        "--acquired-at-utc",
        help="optional ISO-8601 acquisition timestamp with timezone",
    )

    osm_parser = subparsers.add_parser(
        "openstreetmap-roads",
        help="fetch OSM highway ways for an explicit bounded Kenya area",
    )
    osm_parser.add_argument(
        "--bbox",
        type=BoundingBox.parse,
        required=True,
        metavar="SOUTH,WEST,NORTH,EAST",
        help="WGS84 coordinates contained within the configured Kenya bounds",
    )
    osm_parser.add_argument(
        "--provider",
        choices=("overpass", "osm-api"),
        default="overpass",
        help="source endpoint and response format (default: overpass)",
    )
    osm_parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data"),
        help="root directory for raw and staging outputs (default: data)",
    )
    osm_parser.add_argument(
        "--timeout",
        type=float,
        default=60.0,
        help="HTTP timeout in seconds (default: 60)",
    )
    osm_parser.add_argument(
        "--retries",
        type=int,
        default=2,
        help="maximum retries for transient HTTP failures (default: 2)",
    )

    load_osm_parser = subparsers.add_parser(
        "load-osm-roads",
        help="transactionally load a verified OSM road run into PostGIS",
    )
    load_osm_parser.add_argument(
        "manifest",
        type=Path,
        help="path to the OSM road run manifest",
    )

    weather_parser = subparsers.add_parser(
        "nasa-power-weather",
        help="fetch NASA POWER weather for an explicit point in the broad Kenya bounds",
    )
    weather_parser.add_argument("--latitude", type=float, required=True)
    weather_parser.add_argument("--longitude", type=float, required=True)
    weather_parser.add_argument(
        "--start-date",
        type=_parse_iso_date,
        required=True,
        help="first daily observation date (YYYY-MM-DD)",
    )
    weather_parser.add_argument(
        "--end-date",
        type=_parse_iso_date,
        required=True,
        help="last daily observation date (YYYY-MM-DD)",
    )
    weather_parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data"),
        help="root directory for raw and staging outputs (default: data)",
    )
    weather_parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="HTTP timeout in seconds (default: 30)",
    )
    weather_parser.add_argument(
        "--retries",
        type=int,
        default=3,
        help="maximum retries for transient HTTP failures (default: 3)",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        if args.command == "run":
            result = run_pipeline(args.input, args.output_dir)
        elif args.command == "worldbank-indicator":
            result = fetch_kenya_road_mortality_indicator(
                args.output_dir,
                timeout=args.timeout,
                max_retries=args.retries,
            )
        elif args.command == "load-worldbank-indicator":
            connection_string = os.environ.get("ROADINTEL_DATABASE_URL")
            if not connection_string:
                raise ValueError(
                    "Set ROADINTEL_DATABASE_URL to your PostgreSQL connection string"
                )
            result = load_indicator_manifest(args.manifest, connection_string)
        elif args.command == "load-worldbank-kenya-crash-coverage":
            connection_string = os.environ.get("ROADINTEL_DATABASE_URL")
            if not connection_string:
                raise ValueError(
                    "Set ROADINTEL_DATABASE_URL to your PostgreSQL connection string"
                )
            result = load_crash_coverage_manifest(
                args.manifest,
                connection_string,
            )
        elif args.command == "openstreetmap-roads":
            result = fetch_osm_roads(
                args.bbox,
                args.output_dir,
                timeout=args.timeout,
                max_retries=args.retries,
                provider=args.provider,
            )
        elif args.command == "load-osm-roads":
            connection_string = os.environ.get("ROADINTEL_DATABASE_URL")
            if not connection_string:
                raise ValueError(
                    "Set ROADINTEL_DATABASE_URL to your PostgreSQL connection string"
                )
            result = load_osm_manifest(args.manifest, connection_string)
        elif args.command == "nasa-power-weather":
            result = fetch_nasa_power_daily_weather(
                args.latitude,
                args.longitude,
                args.start_date,
                args.end_date,
                args.output_dir,
                timeout=args.timeout,
                max_retries=args.retries,
            )
        elif args.command == "worldbank-kenya-crash-coverage":
            result = summarize_worldbank_kenya_crashes(
                args.input,
                args.output_dir,
                args.variant,
                acquisition_timestamp_utc=args.acquired_at_utc,
            )
        else:
            result = stage_hdx_kenya_accidents(
                args.input,
                args.output_dir,
                acquisition_timestamp_utc=args.acquired_at_utc,
            )
    except (OSError, ValueError, PostgresLoadError) as error:
        print(f"ROADINTEL error: {error}", file=sys.stderr)
        return 1

    print(f"Run ID: {result.run_id}")
    if args.command == "run":
        print(
            f"Rows: {result.input_rows} input, {result.curated_rows} curated, "
            f"{result.quarantined_rows} quarantined"
        )
        print(f"Outputs: {result.output_directory}")
    elif args.command == "worldbank-indicator":
        print(
            f"Observations: {result.input_record_count} input, "
            f"{result.accepted_record_count} accepted, "
            f"{result.rejected_record_count} rejected"
        )
        print(f"Staging outputs: {result.staging_directory}")
    elif args.command == "load-worldbank-indicator":
        print(f"Rows upserted: {result.rows_upserted}")
    elif args.command == "load-worldbank-kenya-crash-coverage":
        print(f"Aggregate rows upserted: {result.rows_upserted}")
    elif args.command == "load-osm-roads":
        print(f"Rows upserted: {result.rows_upserted}")
    elif args.command == "openstreetmap-roads":
        print(
            f"Records: {result.input_record_count} input, "
            f"{result.accepted_record_count} accepted, "
            f"{result.rejected_record_count} rejected"
        )
        print(f"Staging outputs: {result.staging_directory}")
    elif args.command == "nasa-power-weather":
        print(
            f"Daily observations: {result.expected_record_count} expected, "
            f"{result.accepted_record_count} accepted, "
            f"{result.rejected_record_count} rejected"
        )
        print(f"Staging outputs: {result.staging_directory}")
    elif args.command == "worldbank-kenya-crash-coverage":
        print(
            f"Source rows: {result.input_record_count} input, "
            f"{result.accepted_record_count} accepted, "
            f"{result.rejected_record_count} rejected"
        )
        print(f"Aggregate outputs: {result.staging_directory}")
    else:
        print(
            f"Workbook rows: {result.input_record_count} input, "
            f"{result.accepted_record_count} accepted, "
            f"{result.rejected_record_count} rejected, "
            f"{result.ignored_blank_row_count} blank rows ignored"
        )
        print(f"Staging outputs: {result.staging_directory}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
