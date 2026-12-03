"""Privacy-minimized coverage adapter for the archived HDX Kenya workbook."""

from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.datetime import from_excel
from openpyxl.utils.exceptions import InvalidFileException

from roadintel import __version__


DATASET_IDENTIFIER = "8288bf4a-1ec3-454d-a201-3b7e4c623063"
DATASET_URL = "https://data.humdata.org/dataset/kenya-road-accidents-database"
RESOURCE_URL = (
    "https://data.humdata.org/dataset/8288bf4a-1ec3-454d-a201-3b7e4c623063/"
    "resource/bcd9ef77-cf9f-4dc0-b3f8-75ad238fb433/download/"
    "kenya-accidents-database.xlsx"
)
SCHEMA_VERSION = "roadintel-hdx-kenya-accident-coverage-v1"
OUTPUT_COLUMNS = (
    "observation_year",
    "source_record_count",
    "run_id",
    "source_file_sha256",
)
REJECTION_COLUMNS = ("sheet_name", "row_number", "rejection_reason")


class HdxWorkbookError(ValueError):
    """Raised when the HDX workbook cannot be interpreted safely."""


@dataclass(frozen=True)
class HdxAccidentResult:
    run_id: str
    input_record_count: int
    accepted_record_count: int
    rejected_record_count: int
    ignored_blank_row_count: int
    staging_directory: Path


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source_file:
        for chunk in iter(lambda: source_file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _parse_source_date(value: Any, workbook_epoch: datetime) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            parsed = from_excel(value, workbook_epoch)
        except (OverflowError, TypeError, ValueError):
            return None
        if isinstance(parsed, datetime):
            return parsed.date()
        if isinstance(parsed, date):
            return parsed
        return None
    if isinstance(value, str):
        try:
            return datetime.strptime(value.strip(), "%d/%m/%Y").date()
        except ValueError:
            return None
    return None


def _header_column(header: tuple[Any, ...], expected: str) -> int | None:
    matches = [
        index
        for index, value in enumerate(header)
        if isinstance(value, str) and value.strip().casefold() == expected
    ]
    if len(matches) > 1:
        raise HdxWorkbookError(f"Workbook contains multiple {expected!r} columns")
    return matches[0] if matches else None


def _write_csv(
    path: Path,
    columns: tuple[str, ...],
    rows: list[dict[str, Any]],
) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _normalize_acquisition_time(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    if normalized.endswith(("Z", "z")):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as error:
        raise ValueError(
            "acquisition timestamp must be a valid ISO-8601 datetime"
        ) from error
    if parsed.tzinfo is None:
        raise ValueError("acquisition timestamp must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat()


def stage_hdx_kenya_accidents(
    input_path: Path,
    output_root: Path,
    acquisition_timestamp_utc: str | None = None,
) -> HdxAccidentResult:
    """Summarize source rows by year without retaining identifying workbook fields."""
    input_path = input_path.expanduser().resolve()
    output_root = output_root.expanduser().resolve()
    if not input_path.is_file():
        raise FileNotFoundError(f"Input workbook does not exist: {input_path}")
    if input_path.suffix.casefold() != ".xlsx":
        raise HdxWorkbookError("The verified HDX source format is an .xlsx workbook")

    acquisition_time = _normalize_acquisition_time(acquisition_timestamp_utc)
    ingested_at = datetime.now(timezone.utc)
    source_hash = _sha256_file(input_path)
    run_id = f"{ingested_at.strftime('%Y%m%dT%H%M%S%fZ')}_{source_hash[:12]}"

    try:
        workbook = load_workbook(
            input_path,
            read_only=True,
            data_only=True,
            keep_links=False,
        )
    except (InvalidFileException, BadZipFile, OSError, KeyError) as error:
        raise HdxWorkbookError("Unable to read the input as an .xlsx workbook") from error

    counts_by_year: Counter[int] = Counter()
    rejected: list[dict[str, Any]] = []
    input_count = 0
    accepted_count = 0
    ignored_blank_rows = 0
    data_sheet_count = 0
    try:
        for sheet in workbook.worksheets:
            header_row = next(
                sheet.iter_rows(min_row=1, max_row=1, values_only=True),
                None,
            )
            if header_row is None or not any(value is not None for value in header_row):
                continue
            county_column = _header_column(header_row, "county")
            date_column = _header_column(header_row, "date dd/mm/yyyy")
            if county_column is None or date_column is None:
                raise HdxWorkbookError(
                    f"Worksheet {sheet.title!r} is missing the verified COUNTY "
                    "or Date DD/MM/YYYY header"
                )
            data_sheet_count += 1

            county_values = sheet.iter_rows(
                min_row=2,
                min_col=county_column + 1,
                max_col=county_column + 1,
                values_only=True,
            )
            date_values = sheet.iter_rows(
                min_row=2,
                min_col=date_column + 1,
                max_col=date_column + 1,
                values_only=True,
            )
            for row_number, (county_row, date_row) in enumerate(
                zip(county_values, date_values),
                start=2,
            ):
                county_value = county_row[0]
                date_value = date_row[0]
                county = county_value.strip() if isinstance(county_value, str) else ""
                if not county and date_value is None:
                    ignored_blank_rows += 1
                    continue

                input_count += 1
                errors: list[str] = []
                if not county:
                    errors.append("COUNTY is missing")
                parsed_date = _parse_source_date(date_value, workbook.epoch)
                if parsed_date is None:
                    errors.append("Date DD/MM/YYYY is missing or invalid")

                if errors:
                    rejected.append(
                        {
                            "sheet_name": sheet.title,
                            "row_number": row_number,
                            "rejection_reason": "; ".join(errors),
                        }
                    )
                    continue

                counts_by_year[parsed_date.year] += 1
                accepted_count += 1
    finally:
        workbook.close()

    if data_sheet_count == 0:
        raise HdxWorkbookError(
            "Workbook has no worksheet with the verified county and date columns"
        )

    staging_directory = output_root / "staging" / "hdx_kenya_accidents" / run_id
    if staging_directory.exists():
        raise FileExistsError(f"Output already exists for run {run_id}")
    staging_directory.mkdir(parents=True, exist_ok=False)

    year_rows = [
        {
            "observation_year": year,
            "source_record_count": counts_by_year[year],
            "run_id": run_id,
            "source_file_sha256": source_hash,
        }
        for year in sorted(counts_by_year)
    ]
    year_output = staging_directory / "year_counts.csv"
    rejected_output = staging_directory / "rejected.csv"
    _write_csv(year_output, OUTPUT_COLUMNS, year_rows)
    _write_csv(rejected_output, REJECTION_COLUMNS, rejected)

    manifest = {
        "run_id": run_id,
        "run_timestamp_utc": ingested_at.isoformat(),
        "ingested_at_utc": ingested_at.isoformat(),
        "acquisition_timestamp_utc": acquisition_time,
        "data_domain": "crash_source_coverage",
        "source_name": "Humanitarian Data Exchange (HDX)",
        "dataset_identifier": DATASET_IDENTIFIER,
        "dataset_version": None,
        "source_urls": [DATASET_URL, RESOURCE_URL],
        "license": "CC BY (as listed in HDX metadata)",
        "attribution": (
            "Kenya National Transport and Safety Authority (NTSA), via HDX; "
            "see the linked dataset record"
        ),
        "source_file_name": input_path.name,
        "source_file_sha256": source_hash,
        "source_file_format": "xlsx",
        "source_file_retained": False,
        "source_file_retention_reason": (
            "The workbook contains victim names and free-text incident details; "
            "only privacy-minimized annual source-row counts are retained."
        ),
        "source_identifier_status": (
            "not verified; the undocumented NO. column is not used as an identifier"
        ),
        "record_count_semantics": (
            "Counts of accepted workbook rows, not crash events, victims, or fatalities."
        ),
        "schema_version": SCHEMA_VERSION,
        "pipeline_version": __version__,
        "acquisition_status": "complete",
        "is_complete": True,
        "data_sheet_count": data_sheet_count,
        "input_record_count": input_count,
        "accepted_record_count": accepted_count,
        "rejected_record_count": len(rejected),
        "ignored_blank_row_count": ignored_blank_rows,
        "staging_output": str(year_output),
        "rejected_output": str(rejected_output),
    }
    with (staging_directory / "manifest.json").open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as manifest_file:
        json.dump(manifest, manifest_file, indent=2)
        manifest_file.write("\n")

    return HdxAccidentResult(
        run_id=run_id,
        input_record_count=input_count,
        accepted_record_count=accepted_count,
        rejected_record_count=len(rejected),
        ignored_blank_row_count=ignored_blank_rows,
        staging_directory=staging_directory,
    )
