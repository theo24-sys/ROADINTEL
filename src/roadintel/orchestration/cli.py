"""Command-line runner for Prefect-managed ROADINTEL flows."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from roadintel.adapters.openstreetmap_roads import BoundingBox
from roadintel.orchestration.flows import (
    nasa_power_weather_flow,
    osm_roads_flow,
    serve_worldbank_indicator_schedule,
    worldbank_crash_coverage_flow,
    worldbank_indicator_flow,
)


def _iso_date(value: str) -> str:
    from datetime import date

    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as error:
        raise argparse.ArgumentTypeError("date must use YYYY-MM-DD format") from error


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="roadintel-flow")
    subparsers = parser.add_subparsers(dest="command", required=True)

    indicator = subparsers.add_parser(
        "worldbank-indicator",
        help="fetch and load the national indicator",
    )
    indicator.add_argument("--output-dir", type=Path, default=Path("data"))

    osm = subparsers.add_parser(
        "osm-roads",
        help="fetch and load OSM roads for one explicit bbox",
    )
    osm.add_argument(
        "--bbox",
        type=BoundingBox.parse,
        required=True,
        metavar="SOUTH,WEST,NORTH,EAST",
    )
    osm.add_argument("--provider", choices=("overpass", "osm-api"), default="osm-api")
    osm.add_argument("--output-dir", type=Path, default=Path("data"))

    coverage = subparsers.add_parser(
        "worldbank-crash-coverage",
        help="aggregate and load one licensed source variant, without event rows",
    )
    coverage.add_argument("input", type=Path)
    coverage.add_argument("--variant", choices=("manualcode", "algorithmcode"), required=True)
    coverage.add_argument("--output-dir", type=Path, default=Path("data"))

    weather = subparsers.add_parser(
        "nasa-power-weather",
        help="fetch separate weather context; does not load it to PostgreSQL",
    )
    weather.add_argument("--latitude", type=float, required=True)
    weather.add_argument("--longitude", type=float, required=True)
    weather.add_argument("--start-date", type=_iso_date, required=True)
    weather.add_argument("--end-date", type=_iso_date, required=True)
    weather.add_argument("--output-dir", type=Path, default=Path("data"))

    subparsers.add_parser(
        "serve-worldbank-indicator",
        help="register and serve the monthly public-indicator schedule",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.command == "worldbank-indicator":
        result = worldbank_indicator_flow(str(args.output_dir))
    elif args.command == "osm-roads":
        result = osm_roads_flow(
            ",".join(str(value) for value in args.bbox.as_list()),
            str(args.output_dir),
            args.provider,
        )
    elif args.command == "worldbank-crash-coverage":
        result = worldbank_crash_coverage_flow(
            str(args.input),
            args.variant,
            str(args.output_dir),
        )
    elif args.command == "nasa-power-weather":
        result = nasa_power_weather_flow(
            args.latitude,
            args.longitude,
            args.start_date,
            args.end_date,
            str(args.output_dir),
        )
    elif args.command == "serve-worldbank-indicator":
        serve_worldbank_indicator_schedule()
        return 0
    else:
        raise RuntimeError(f"Unsupported flow command: {args.command}")

    if isinstance(result, dict):
        print(json.dumps(result, indent=2))
    else:
        print(json.dumps({"result": result}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
