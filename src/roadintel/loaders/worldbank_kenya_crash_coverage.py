"""Transactional loader for aggregate-only licensed World Bank coverage runs."""

from __future__ import annotations

import csv
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from roadintel.adapters.worldbank_kenya_crash_coverage import (
    DATASET_IDENTIFIER,
    SCHEMA_VERSION,
    SOURCE_VARIANTS,
    SOURCE_COLUMNS,
    YEAR_COUNT_COLUMNS,
)
from roadintel.loaders.world_bank_indicator import PostgresLoadError


UPSERT_SQL = """
INSERT INTO stg_worldbank_kenya_crash_coverage (
    run_id,
    source_variant,
    observation_year,
    source_record_count,
    source_file_name,
    source_file_sha256,
    ingested_at,
    acquired_at
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (run_id, source_variant, observation_year)
DO UPDATE SET
    source_record_count = EXCLUDED.source_record_count,
    source_file_name = EXCLUDED.source_file_name,
    source_file_sha256 = EXCLUDED.source_file_sha256,
    ingested_at = EXCLUDED.ingested_at,
    acquired_at = EXCLUDED.acquired_at
"""

SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class CrashCoverageLoadError(ValueError):
    """Raised when an aggregate coverage run is incomplete or invalid."""


class CrashCoveragePostgresLoadError(PostgresLoadError):
    """Raised when PostgreSQL rejects an aggregate coverage load."""


@dataclass(frozen=True)
class CrashCoverageLoadResult:
    run_id: str
    rows_upserted: int


def _read_manifest(manifest_path: Path) -> dict[str, Any]:
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise CrashCoverageLoadError(
            f"Unable to read manifest: {manifest_path}"
        ) from error
    if not isinstance(manifest, dict):
        raise CrashCoverageLoadError("Manifest must contain a JSON object")
    if (
        manifest.get("data_domain") != "licensed_crash_source_coverage"
        or manifest.get("dataset_identifier") != DATASET_IDENTIFIER
        or manifest.get("schema_version") != SCHEMA_VERSION
        or manifest.get("schema_columns") != list(SOURCE_COLUMNS)
    ):
        raise CrashCoverageLoadError(
            "Manifest is not a supported World Bank crash-coverage run"
        )
    if (
        manifest.get("acquisition_status") != "complete"
        or manifest.get("source_file_copied_to_output") is not False
        or manifest.get("source_row_level_data_written") is not False
        or manifest.get("source_identifiers_written") is not False
    ):
        raise CrashCoverageLoadError(
            "Refusing an incomplete run or one that includes row-level data"
        )

    source_variant = manifest.get("source_variant")
    if not isinstance(source_variant, str) or source_variant not in SOURCE_VARIANTS:
        raise CrashCoverageLoadError("Manifest has an unsupported source variant")
    if manifest.get("source_file_format") != "csv":
        raise CrashCoverageLoadError("Manifest source format must be CSV")
    source_file_name = manifest.get("source_file_name")
    if not isinstance(source_file_name, str) or not source_file_name.strip():
        raise CrashCoverageLoadError("Manifest source file name is missing")
    source_file_hash = manifest.get("source_file_sha256")
    if not isinstance(source_file_hash, str) or not SHA256_PATTERN.fullmatch(
        source_file_hash
    ):
        raise CrashCoverageLoadError("Manifest source file hash is invalid")

    counts: dict[str, int] = {}
    for field in (
        "input_record_count",
        "accepted_record_count",
        "rejected_record_count",
        "ignored_blank_row_count",
    ):
        value = manifest.get(field)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise CrashCoverageLoadError(f"Manifest {field} is invalid")
        counts[field] = value
    if (
        counts["accepted_record_count"] + counts["rejected_record_count"]
        != counts["input_record_count"]
        or counts["accepted_record_count"] == 0
    ):
        raise CrashCoverageLoadError(
            "Manifest counts do not describe an accepted aggregate run"
        )

    output_file = manifest.get("output_file")
    if output_file != "year_counts.csv":
        raise CrashCoverageLoadError("Manifest output file is invalid")
    output_size = manifest.get("output_file_size_bytes")
    output_hash = manifest.get("output_file_sha256")
    if (
        not isinstance(output_size, int)
        or isinstance(output_size, bool)
        or output_size < 0
        or not isinstance(output_hash, str)
        or not SHA256_PATTERN.fullmatch(output_hash)
    ):
        raise CrashCoverageLoadError("Manifest aggregate-file integrity metadata is invalid")

    if manifest.get("validation_status") not in ("passed", "completed_with_rejections"):
        raise CrashCoverageLoadError("Manifest validation status is invalid")
    return manifest


def _aware_timestamp(value: Any, field_name: str, *, optional: bool = False):
    if value is None and optional:
        return None
    if not isinstance(value, str):
        raise CrashCoverageLoadError(f"{field_name} must be an ISO-8601 datetime")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise CrashCoverageLoadError(
            f"{field_name} must be an ISO-8601 datetime"
        ) from error
    if parsed.utcoffset() is None:
        raise CrashCoverageLoadError(f"{field_name} must include a timezone")
    return parsed


def _parse_aggregate_rows(
    manifest_path: Path,
    manifest: dict[str, Any],
) -> list[tuple[Any, ...]]:
    output_path = manifest_path.parent / manifest["output_file"]
    try:
        body = output_path.read_bytes()
    except OSError as error:
        raise CrashCoverageLoadError(
            f"Aggregate CSV is unavailable: {output_path}"
        ) from error
    if len(body) != manifest["output_file_size_bytes"]:
        raise CrashCoverageLoadError("Aggregate CSV size does not match the manifest")
    if hashlib.sha256(body).hexdigest() != manifest["output_file_sha256"]:
        raise CrashCoverageLoadError("Aggregate CSV hash does not match the manifest")

    source_variant = manifest["source_variant"]
    source_file_name = manifest["source_file_name"]
    source_file_hash = manifest["source_file_sha256"]
    ingested_at = _aware_timestamp(manifest.get("ingested_at_utc"), "ingested_at_utc")
    acquired_at = _aware_timestamp(
        manifest.get("acquisition_timestamp_utc"),
        "acquisition_timestamp_utc",
        optional=True,
    )
    run_id = manifest.get("run_id")
    if not isinstance(run_id, str) or not run_id.strip():
        raise CrashCoverageLoadError("Manifest run ID is missing")

    rows: list[tuple[Any, ...]] = []
    seen_years: set[int] = set()
    try:
        with output_path.open(encoding="utf-8-sig", newline="") as aggregate_file:
            reader = csv.DictReader(aggregate_file)
            if tuple(reader.fieldnames or ()) != YEAR_COUNT_COLUMNS:
                raise CrashCoverageLoadError("Aggregate CSV does not match its schema")
            for record in reader:
                year = int(record["observation_year"])
                count = int(record["source_record_count"])
                if (
                    record.get(None)
                    or record["source_variant"] != source_variant
                    or not 1900 <= year <= 2100
                    or count <= 0
                    or year in seen_years
                ):
                    raise CrashCoverageLoadError(
                        "Aggregate CSV contains an invalid or duplicate year row"
                    )
                seen_years.add(year)
                rows.append(
                    (
                        run_id,
                        source_variant,
                        year,
                        count,
                        source_file_name,
                        source_file_hash,
                        ingested_at,
                        acquired_at,
                    )
                )
    except OSError as error:
        raise CrashCoverageLoadError(
            f"Unable to read aggregate CSV: {output_path}"
        ) from error
    except (KeyError, TypeError, ValueError, csv.Error) as error:
        if isinstance(error, CrashCoverageLoadError):
            raise
        raise CrashCoverageLoadError(
            "Aggregate CSV contains an invalid value"
        ) from error

    if sum(row[3] for row in rows) != manifest["accepted_record_count"]:
        raise CrashCoverageLoadError(
            "Yearly source-row counts do not sum to the manifest accepted count"
        )
    return rows


def load_crash_coverage_manifest(
    manifest_path: Path,
    connection_string: str,
    connect: Callable[[str], Any] | None = None,
) -> CrashCoverageLoadResult:
    """Verify an aggregate-only run before transactionally upserting its annual counts."""
    if not connection_string.strip():
        raise ValueError("A PostgreSQL connection string is required")
    manifest_path = manifest_path.expanduser().resolve()
    manifest = _read_manifest(manifest_path)
    rows = _parse_aggregate_rows(manifest_path, manifest)

    try:
        import psycopg
    except ImportError as error:
        raise CrashCoveragePostgresLoadError(
            "PostgreSQL support is missing; install the project dependencies"
        ) from error
    if connect is None:
        connect = psycopg.connect

    try:
        with connect(connection_string) as connection:
            with connection.cursor() as cursor:
                if rows:
                    cursor.executemany(UPSERT_SQL, rows)
    except psycopg.Error as error:
        raise CrashCoveragePostgresLoadError(
            "PostgreSQL aggregate coverage upsert failed; the transaction was rolled back"
        ) from error

    return CrashCoverageLoadResult(
        run_id=str(manifest["run_id"]),
        rows_upserted=len(rows),
    )
