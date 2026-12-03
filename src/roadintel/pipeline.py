"""CSV ingestion, validation, and local output for the ROADINTEL MVP."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from roadintel import __version__


REQUIRED_COLUMNS = ("source_id", "crash_datetime", "latitude", "longitude")
OPTIONAL_COLUMNS = ("severity", "county", "road_name", "source")
OUTPUT_COLUMNS = (
    "source_id",
    "crash_datetime",
    "latitude",
    "longitude",
    "severity",
    "county",
    "road_name",
    "source",
)
KENYA_BOUNDS = {
    "latitude_min": -5.0,
    "latitude_max": 5.5,
    "longitude_min": 33.5,
    "longitude_max": 42.5,
}
CANONICAL_SCHEMA_VERSION = "roadintel-canonical-v1"


@dataclass(frozen=True)
class PipelineResult:
    run_id: str
    input_rows: int
    curated_rows: int
    quarantined_rows: int
    output_directory: Path


@dataclass(frozen=True)
class SourceProvenance:
    source_name: str
    dataset_identifier: str | None = None
    dataset_version: str | None = None
    source_url: str | None = None


class InputSchemaError(ValueError):
    """Raised when an input CSV does not contain the required headers."""


def _parse_timestamp(value: str) -> str:
    normalized = value.strip()
    if normalized.endswith(("Z", "z")):
        normalized = normalized[:-1] + "+00:00"
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc)
    return parsed.isoformat()


def _normalize_row(
    row: dict[str, str | None],
    seen_source_ids: set[str],
) -> tuple[dict[str, str] | None, list[str], str]:
    errors: list[str] = []
    source_id = (row.get("source_id") or "").strip()
    if not source_id:
        errors.append("source_id is required")
    elif source_id in seen_source_ids:
        errors.append("duplicate source_id in input file")
    else:
        seen_source_ids.add(source_id)

    timestamp = (row.get("crash_datetime") or "").strip()
    normalized_timestamp = ""
    if not timestamp:
        errors.append("crash_datetime is required")
    else:
        try:
            normalized_timestamp = _parse_timestamp(timestamp)
        except ValueError:
            errors.append("crash_datetime must be a valid ISO-8601 timestamp")

    coordinates: dict[str, float] = {}
    for column in ("latitude", "longitude"):
        value = (row.get(column) or "").strip()
        if not value:
            errors.append(f"{column} is required")
            continue
        try:
            coordinate = float(value)
        except ValueError:
            errors.append(f"{column} must be numeric")
            continue
        if not math.isfinite(coordinate):
            errors.append(f"{column} must be finite")
            continue
        coordinates[column] = coordinate

    if "latitude" in coordinates and not (
        KENYA_BOUNDS["latitude_min"]
        <= coordinates["latitude"]
        <= KENYA_BOUNDS["latitude_max"]
    ):
        errors.append("latitude is outside the configured Kenya bounds")
    if "longitude" in coordinates and not (
        KENYA_BOUNDS["longitude_min"]
        <= coordinates["longitude"]
        <= KENYA_BOUNDS["longitude_max"]
    ):
        errors.append("longitude is outside the configured Kenya bounds")

    if errors:
        return None, errors, source_id

    normalized = {
        "source_id": source_id,
        "crash_datetime": normalized_timestamp,
        "latitude": format(coordinates["latitude"], ".8f").rstrip("0").rstrip("."),
        "longitude": format(coordinates["longitude"], ".8f").rstrip("0").rstrip("."),
    }
    for column in OPTIONAL_COLUMNS:
        value = (row.get(column) or "").strip()
        normalized[column] = value or ("unspecified" if column == "source" else "")
    return normalized, [], source_id


def _write_csv(path: Path, fieldnames: tuple[str, ...], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def run_pipeline(
    input_path: Path,
    output_root: Path,
    provenance: SourceProvenance | None = None,
) -> PipelineResult:
    """Snapshot and process a source CSV into curated and quarantine outputs."""
    input_path = input_path.expanduser().resolve()
    output_root = output_root.expanduser().resolve()
    provenance = provenance or SourceProvenance(source_name="local_csv")
    if not input_path.is_file():
        raise FileNotFoundError(f"Input CSV does not exist: {input_path}")

    input_bytes = input_path.read_bytes()
    input_hash = hashlib.sha256(input_bytes).hexdigest()
    run_time = datetime.now(timezone.utc)
    run_id = f"{run_time.strftime('%Y%m%dT%H%M%S%fZ')}_{input_hash[:12]}"
    raw_directory = output_root / "raw" / run_id
    run_directory = output_root / "processed" / run_id
    if raw_directory.exists() or run_directory.exists():
        raise FileExistsError(f"Output already exists for run {run_id}")

    decoded_input = input_bytes.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(decoded_input, newline=""))
    headers = reader.fieldnames or []
    missing_columns = [column for column in REQUIRED_COLUMNS if column not in headers]
    if missing_columns:
        raise InputSchemaError(
            "Input CSV is missing required columns: " + ", ".join(missing_columns)
        )
    input_rows = list(reader)

    raw_directory.mkdir(parents=True, exist_ok=False)
    (raw_directory / "input.csv").write_bytes(input_bytes)

    curated: list[dict[str, str]] = []
    quarantined: list[dict[str, str]] = []
    seen_source_ids: set[str] = set()
    for row_number, row in enumerate(input_rows, start=2):
        normalized, errors, source_id = _normalize_row(row, seen_source_ids)
        if normalized is not None:
            curated.append(normalized)
        else:
            quarantined.append(
                {
                    "row_number": str(row_number),
                    "source_id": source_id,
                    "errors": "; ".join(errors),
                    "raw_record": json.dumps(row, ensure_ascii=False, sort_keys=True),
                }
            )

    run_directory.mkdir(parents=True, exist_ok=False)
    _write_csv(run_directory / "curated.csv", OUTPUT_COLUMNS, curated)
    _write_csv(
        run_directory / "quarantine.csv",
        ("row_number", "source_id", "errors", "raw_record"),
        quarantined,
    )
    manifest = {
        "run_id": run_id,
        "run_timestamp_utc": run_time.isoformat(),
        "acquisition_timestamp_utc": run_time.isoformat(),
        "source_name": provenance.source_name,
        "dataset_identifier": provenance.dataset_identifier,
        "dataset_version": provenance.dataset_version,
        "source_url": provenance.source_url,
        "source_file_sha256": input_hash,
        "schema_version": CANONICAL_SCHEMA_VERSION,
        "pipeline_version": __version__,
        "source_file_name": input_path.name,
        "input_sha256": input_hash,
        "input_rows": len(input_rows),
        "curated_rows": len(curated),
        "quarantined_rows": len(quarantined),
        "accepted_record_count": len(curated),
        "rejected_record_count": len(quarantined),
        "raw_snapshot": str(raw_directory / "input.csv"),
        "curated_output": str(run_directory / "curated.csv"),
        "quarantine_output": str(run_directory / "quarantine.csv"),
    }
    manifest_path = run_directory / "manifest.json"
    with manifest_path.open("w", encoding="utf-8", newline="\n") as manifest_file:
        json.dump(manifest, manifest_file, indent=2)
        manifest_file.write("\n")

    return PipelineResult(
        run_id=run_id,
        input_rows=len(input_rows),
        curated_rows=len(curated),
        quarantined_rows=len(quarantined),
        output_directory=run_directory,
    )
