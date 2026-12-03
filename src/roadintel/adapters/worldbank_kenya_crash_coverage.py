"""Aggregate-only profiling for licensed World Bank Kenya crash CSVs."""

from __future__ import annotations

import csv
import json
import math
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from roadintel import __version__
from roadintel.adapters._common import normalize_acquisition_time, sha256_file


DATASET_IDENTIFIER = "KEN_2012-2023_RTC_v01_M"
DATASET_URL = "https://microdata.worldbank.org/index.php/catalog/6249"
DATASET_DOI = "10.48529/ZJMW-PJ61"
SCHEMA_VERSION = "roadintel-worldbank-kenya-crash-coverage-v2"
SOURCE_VARIANTS = ("manualcode", "algorithmcode")
SOURCE_COLUMNS = (
    "crash_id",
    "crash_datetime",
    "crash_date",
    "latitude",
    "longitude",
    "n_crash_reports",
    "contains_fatality_words",
    "contains_pedestrian_words",
    "contains_matatu_words",
    "contains_motorcycle_words",
)
YEAR_COUNT_COLUMNS = ("source_variant", "observation_year", "source_record_count")


class WorldBankCrashCsvError(ValueError):
    """Raised when a licensed source CSV does not match the verified layout."""


@dataclass(frozen=True)
class WorldBankCrashCoverageResult:
    run_id: str
    input_record_count: int
    accepted_record_count: int
    rejected_record_count: int
    staging_directory: Path


def _parse_source_datetime(value: str) -> datetime:
    normalized = value.strip()
    if "T" not in normalized and " " not in normalized:
        raise ValueError("timestamp has no time component")
    if normalized.endswith(("Z", "z")):
        normalized = normalized[:-1] + "+00:00"
    return datetime.fromisoformat(normalized)


def _parse_coordinate(latitude: str, longitude: str) -> tuple[float, float]:
    lat = float(latitude)
    lon = float(longitude)
    if not math.isfinite(lat) or not math.isfinite(lon):
        raise ValueError("coordinate is not finite")
    if not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError("coordinate is outside the WGS84 range")
    return lat, lon


def _is_blank_row(row: dict[str | None, Any]) -> bool:
    return all(
        not (value.strip() if isinstance(value, str) else value)
        for value in row.values()
        if not isinstance(value, list)
    ) and not row.get(None)


def _write_year_counts(
    path: Path,
    source_variant: str,
    counts_by_year: Counter[int],
) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=YEAR_COUNT_COLUMNS)
        writer.writeheader()
        for year in sorted(counts_by_year):
            writer.writerow(
                {
                    "source_variant": source_variant,
                    "observation_year": year,
                    "source_record_count": counts_by_year[year],
                }
            )


def summarize_worldbank_kenya_crashes(
    input_path: Path,
    output_root: Path,
    source_variant: str,
    acquisition_timestamp_utc: str | None = None,
) -> WorldBankCrashCoverageResult:
    """Write annual source-row counts and aggregate validation metadata only."""
    input_path = input_path.expanduser().resolve()
    output_root = output_root.expanduser().resolve()
    if not input_path.is_file():
        raise FileNotFoundError(f"Input CSV does not exist: {input_path}")
    if input_path.suffix.casefold() != ".csv":
        raise WorldBankCrashCsvError("The verified source format is a CSV file")
    if source_variant not in SOURCE_VARIANTS:
        raise ValueError(f"source_variant must be one of {SOURCE_VARIANTS}")

    acquisition_time = normalize_acquisition_time(acquisition_timestamp_utc)
    ingested_at = datetime.now(timezone.utc)
    source_hash = sha256_file(input_path)
    run_id = f"{ingested_at.strftime('%Y%m%dT%H%M%S%fZ')}_{source_hash[:12]}"

    counts_by_year: Counter[int] = Counter()
    rejection_reason_counts: Counter[str] = Counter()
    seen_source_ids: set[str] = set()
    input_count = 0
    accepted_count = 0
    rejected_count = 0
    ignored_blank_rows = 0

    try:
        with input_path.open("r", encoding="utf-8-sig", newline="") as source_file:
            reader = csv.DictReader(source_file)
            if tuple(reader.fieldnames or ()) != SOURCE_COLUMNS:
                raise WorldBankCrashCsvError(
                    "CSV headers do not match the verified World Bank source schema"
                )

            for row in reader:
                if _is_blank_row(row):
                    ignored_blank_rows += 1
                    continue
                input_count += 1
                errors: list[str] = []
                source_id = (row.get("crash_id") or "").strip()
                if not source_id:
                    errors.append("missing_crash_id")
                elif source_id in seen_source_ids:
                    errors.append("duplicate_crash_id")
                else:
                    seen_source_ids.add(source_id)

                crash_date: date | None = None
                crash_date_value = (row.get("crash_date") or "").strip()
                if not crash_date_value:
                    errors.append("missing_crash_date")
                else:
                    try:
                        crash_date = date.fromisoformat(crash_date_value)
                    except ValueError:
                        errors.append("invalid_crash_date")

                crash_datetime: datetime | None = None
                crash_datetime_value = (row.get("crash_datetime") or "").strip()
                if not crash_datetime_value:
                    errors.append("missing_crash_datetime")
                else:
                    try:
                        crash_datetime = _parse_source_datetime(
                            crash_datetime_value
                        )
                    except ValueError:
                        errors.append("invalid_crash_datetime")

                if (
                    crash_date is not None
                    and crash_datetime is not None
                    and crash_date != crash_datetime.date()
                ):
                    errors.append("date_fields_disagree")

                latitude = (row.get("latitude") or "").strip()
                longitude = (row.get("longitude") or "").strip()
                if not latitude or not longitude:
                    errors.append("missing_coordinate")
                else:
                    try:
                        _parse_coordinate(latitude, longitude)
                    except ValueError:
                        errors.append("invalid_coordinate")

                extra_columns = row.get(None)
                if extra_columns:
                    errors.append("unexpected_extra_columns")

                if errors:
                    rejected_count += 1
                    rejection_reason_counts.update(errors)
                    continue

                if crash_date is None:
                    raise RuntimeError("validated source row has no crash date")
                accepted_count += 1
                counts_by_year[crash_date.year] += 1
    except csv.Error as error:
        raise WorldBankCrashCsvError("Unable to parse the source CSV") from error

    if accepted_count + rejected_count != input_count:
        raise RuntimeError("source row counts do not reconcile")

    staging_directory = (
        output_root / "staging" / "worldbank_kenya_crash_coverage" / run_id
    )
    if staging_directory.exists():
        raise FileExistsError(f"Output already exists for run {run_id}")
    staging_directory.mkdir(parents=True, exist_ok=False)

    year_output = staging_directory / "year_counts.csv"
    _write_year_counts(year_output, source_variant, counts_by_year)
    manifest = {
        "run_id": run_id,
        "run_timestamp_utc": ingested_at.isoformat(),
        "ingested_at_utc": ingested_at.isoformat(),
        "acquisition_timestamp_utc": acquisition_time,
        "data_domain": "licensed_crash_source_coverage",
        "source_name": "World Bank Microdata Library",
        "dataset_identifier": DATASET_IDENTIFIER,
        "dataset_doi": DATASET_DOI,
        "source_urls": [DATASET_URL],
        "source_variant": source_variant,
        "source_file_name": input_path.name,
        "source_file_sha256": source_hash,
        "source_file_format": "csv",
        "source_file_copied_to_output": False,
        "source_row_level_data_written": False,
        "source_identifiers_written": False,
        "source_identifier_validation": (
            "non-empty identifiers checked for duplicates in memory only"
        ),
        "record_count_semantics": (
            "Counts of valid source CSV rows by crash_date year; not verified "
            "crash, victim, fatality, or unique-incident counts."
        ),
        "schema_columns": list(SOURCE_COLUMNS),
        "schema_version": SCHEMA_VERSION,
        "pipeline_version": __version__,
        "acquisition_status": "complete",
        "validation_status": (
            "passed" if rejected_count == 0 else "completed_with_rejections"
        ),
        "input_record_count": input_count,
        "accepted_record_count": accepted_count,
        "rejected_record_count": rejected_count,
        "ignored_blank_row_count": ignored_blank_rows,
        "rejection_reason_counts": dict(sorted(rejection_reason_counts.items())),
        "output_file": year_output.name,
        "license_notice": (
            "Licensed Microdata Library access; use only within the approved "
            "research scope. This output contains aggregates only and does not "
            "grant redistribution rights to the source data."
        ),
        "aggregation_policy": (
            "Yearly source-row counts only. No row-level output or joins to "
            "other datasets; only the aggregate output may be loaded separately."
        ),
        "output_file_size_bytes": year_output.stat().st_size,
        "output_file_sha256": sha256_file(year_output),
        "attribution": (
            "Milusheva, S. (2024). Road Traffic Crashes 2012-2023 [Dataset]. "
            "World Bank, Development Data Group. https://doi.org/10.48529/ZJMW-PJ61"
        ),
    }
    with (staging_directory / "manifest.json").open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as manifest_file:
        json.dump(manifest, manifest_file, indent=2)
        manifest_file.write("\n")

    return WorldBankCrashCoverageResult(
        run_id=run_id,
        input_record_count=input_count,
        accepted_record_count=accepted_count,
        rejected_record_count=rejected_count,
        staging_directory=staging_directory,
    )
