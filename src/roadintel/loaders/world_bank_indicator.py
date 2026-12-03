"""Transactional PostgreSQL loader for verified World Bank indicator runs."""

from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable

from roadintel.adapters.world_bank_indicator import (
    COUNTRY_ISO3,
    INDICATOR_CODE,
    SCHEMA_VERSION,
)
from roadintel.adapters.provenance import (
    RESPONSE_BUNDLE_HASH_ALGORITHM,
    response_bundle_sha256,
)


UPSERT_SQL = """
INSERT INTO stg_world_bank_national_indicator (
    run_id,
    country_iso3,
    country_iso2,
    country_name,
    indicator_code,
    indicator_name,
    observation_year,
    indicator_value,
    value_is_missing,
    unit,
    observation_status,
    decimal_places,
    api_source_id,
    api_source_name,
    source_note,
    source_organization,
    api_last_updated,
    acquired_at,
    source_response_sha256,
    raw_observation
) VALUES (
    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
)
ON CONFLICT (run_id, indicator_code, country_iso3, observation_year)
DO UPDATE SET
    country_iso2 = EXCLUDED.country_iso2,
    country_name = EXCLUDED.country_name,
    indicator_name = EXCLUDED.indicator_name,
    indicator_value = EXCLUDED.indicator_value,
    value_is_missing = EXCLUDED.value_is_missing,
    unit = EXCLUDED.unit,
    observation_status = EXCLUDED.observation_status,
    decimal_places = EXCLUDED.decimal_places,
    api_source_id = EXCLUDED.api_source_id,
    api_source_name = EXCLUDED.api_source_name,
    source_note = EXCLUDED.source_note,
    source_organization = EXCLUDED.source_organization,
    api_last_updated = EXCLUDED.api_last_updated,
    acquired_at = EXCLUDED.acquired_at,
    source_response_sha256 = EXCLUDED.source_response_sha256,
    raw_observation = EXCLUDED.raw_observation
"""


class IndicatorLoadError(ValueError):
    """Raised when an indicator run is incomplete or invalid for loading."""


class PostgresLoadError(RuntimeError):
    """Raised when PostgreSQL rejects a staging load."""


@dataclass(frozen=True)
class IndicatorLoadResult:
    run_id: str
    rows_upserted: int


def _read_manifest(manifest_path: Path) -> dict[str, Any]:
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise IndicatorLoadError(f"Unable to read manifest: {manifest_path}") from error
    if not isinstance(manifest, dict):
        raise IndicatorLoadError("Manifest must contain a JSON object")
    if (
        manifest.get("data_domain") != "national_indicator"
        or manifest.get("dataset_identifier") != INDICATOR_CODE
        or manifest.get("schema_version") != SCHEMA_VERSION
    ):
        raise IndicatorLoadError("Manifest is not a ROADINTEL World Bank indicator run")
    if (
        manifest.get("acquisition_status") != "complete"
        or manifest.get("is_complete") is not True
    ):
        raise IndicatorLoadError("Refusing to load an incomplete acquisition")
    if manifest.get("bundle_hash_algorithm") != RESPONSE_BUNDLE_HASH_ALGORITHM:
        raise IndicatorLoadError("Manifest uses an unsupported response-bundle hash")
    page_count = manifest.get("page_count")
    expected_count = manifest.get("expected_record_count")
    downloaded_count = manifest.get("downloaded_record_count")
    input_count = manifest.get("input_record_count")
    accepted_count = manifest.get("accepted_record_count")
    rejected_count = manifest.get("rejected_record_count")
    if (
        not isinstance(page_count, int)
        or page_count < 1
        or expected_count != downloaded_count
        or downloaded_count != input_count
        or not isinstance(input_count, int)
        or not isinstance(accepted_count, int)
        or not isinstance(rejected_count, int)
        or input_count < 0
        or accepted_count < 0
        or rejected_count < 0
        or accepted_count + rejected_count != input_count
    ):
        raise IndicatorLoadError("Manifest does not describe a complete record set")
    responses = manifest.get("http_responses")
    if (
        not isinstance(responses, list)
        or len(responses) != page_count + 1
        or any(
            not isinstance(response, dict)
            or response.get("http_status") != 200
            or not isinstance(response.get("attempt_count"), int)
            or response["attempt_count"] < 1
            for response in responses
        )
    ):
        raise IndicatorLoadError("Manifest has missing or unsuccessful HTTP responses")
    return manifest


def _verify_raw_bundle(manifest: dict[str, Any]) -> None:
    artifacts = manifest.get("raw_artifacts")
    page_count = manifest["page_count"]
    if not isinstance(artifacts, list) or len(artifacts) != page_count + 1:
        raise IndicatorLoadError("Manifest has no raw response artifacts")

    raw_payloads: list[tuple[str, bytes]] = []
    for artifact in artifacts:
        if not isinstance(artifact, dict):
            raise IndicatorLoadError("Manifest contains an invalid raw artifact entry")
        filename = artifact.get("filename")
        raw_path = artifact.get("path")
        if not isinstance(filename, str) or not isinstance(raw_path, str):
            raise IndicatorLoadError("Raw artifact filename or path is missing")
        path = Path(raw_path)
        try:
            body = path.read_bytes()
        except OSError as error:
            raise IndicatorLoadError(f"Raw response artifact is unavailable: {path}") from error
        expected_size = artifact.get("size_bytes")
        expected_hash = artifact.get("sha256")
        if expected_size != len(body):
            raise IndicatorLoadError(
                f"Raw response artifact size mismatch: {filename}"
            )
        if not isinstance(expected_hash, str):
            raise IndicatorLoadError(f"Raw response artifact metadata is invalid: {filename}")
        if hashlib.sha256(body).hexdigest() != expected_hash:
            raise IndicatorLoadError(f"Raw response artifact hash mismatch: {filename}")
        raw_payloads.append((filename, body))

    actual_bundle_hash = response_bundle_sha256(raw_payloads)
    if actual_bundle_hash != manifest.get("source_response_sha256"):
        raise IndicatorLoadError("Raw response bundle hash does not match the manifest")


def _parse_boolean(value: str, column: str) -> bool:
    if value == "True":
        return True
    if value == "False":
        return False
    raise IndicatorLoadError(f"Invalid boolean value in {column}")


def _parse_rows(manifest: dict[str, Any]) -> list[tuple[Any, ...]]:
    output_path = manifest.get("staging_output")
    if not isinstance(output_path, str):
        raise IndicatorLoadError("Manifest does not identify a staging CSV")
    rows: list[tuple[Any, ...]] = []
    seen: set[tuple[str, str, int]] = set()
    try:
        with Path(output_path).open(encoding="utf-8-sig", newline="") as input_file:
            reader = csv.DictReader(input_file)
            required_columns = {
                "country_iso3",
                "country_iso2",
                "country_name",
                "indicator_code",
                "indicator_name",
                "observation_year",
                "value",
                "value_is_missing",
                "unit",
                "observation_status",
                "decimal_places",
                "api_source_id",
                "api_source_name",
                "source_note",
                "source_organization",
                "api_last_updated",
                "acquired_at_utc",
                "run_id",
                "source_response_sha256",
                "raw_observation",
            }
            if not reader.fieldnames or not required_columns.issubset(reader.fieldnames):
                raise IndicatorLoadError("Staging CSV does not match its schema")

            for record in reader:
                try:
                    year = int(record["observation_year"])
                    raw_observation = json.loads(record["raw_observation"])
                    if not isinstance(raw_observation, dict):
                        raise IndicatorLoadError(
                            "Raw observation must be a JSON object"
                        )
                    value_is_missing = _parse_boolean(
                        record["value_is_missing"],
                        "value_is_missing",
                    )
                    source_value = raw_observation.get("value")
                    if value_is_missing != (source_value is None):
                        raise IndicatorLoadError(
                            "Null-value flag disagrees with raw observation"
                        )
                    value = None
                    if not value_is_missing:
                        value = Decimal(record["value"])
                        if not value.is_finite() or Decimal(str(source_value)) != value:
                            raise IndicatorLoadError(
                                "Staged value disagrees with raw observation"
                            )
                    acquired_at = datetime.fromisoformat(record["acquired_at_utc"])
                    if acquired_at.utcoffset() is None:
                        raise IndicatorLoadError(
                            "Acquisition timestamp must include a timezone"
                        )
                    api_last_updated = record["api_last_updated"] or None
                    if api_last_updated is not None:
                        api_last_updated = datetime.strptime(
                            api_last_updated,
                            "%Y-%m-%d",
                        ).date()
                    decimal_places = (
                        int(record["decimal_places"])
                        if record["decimal_places"]
                        else None
                    )
                    api_source_id = record["api_source_id"] or None
                    if api_source_id is not None:
                        api_source_id = str(api_source_id)
                    key = (record["indicator_code"], record["country_iso3"], year)
                    if key in seen:
                        raise IndicatorLoadError(
                            "Staging CSV contains a duplicate indicator-country-year"
                        )
                    seen.add(key)
                    if (
                        record["run_id"] != manifest.get("run_id")
                        or record["source_response_sha256"]
                        != manifest.get("source_response_sha256")
                        or record["indicator_code"] != INDICATOR_CODE
                        or record["country_iso3"] != COUNTRY_ISO3
                        or year < 1900
                        or year > 2100
                    ):
                        raise IndicatorLoadError(
                            "Staging row does not match the manifest's run or domain"
                        )
                    raw_indicator = raw_observation.get("indicator")
                    if (
                        raw_observation.get("countryiso3code") != COUNTRY_ISO3
                        or not isinstance(raw_indicator, dict)
                        or raw_indicator.get("id") != INDICATOR_CODE
                        or raw_observation.get("date") != str(year)
                    ):
                        raise IndicatorLoadError(
                            "Staging row does not match its raw source observation"
                        )
                except (KeyError, TypeError, ValueError, InvalidOperation) as error:
                    if isinstance(error, IndicatorLoadError):
                        raise
                    raise IndicatorLoadError(
                        "Staging CSV contains an invalid observation"
                    ) from error

                rows.append(
                    (
                        record["run_id"],
                        record["country_iso3"],
                        record["country_iso2"] or None,
                        record["country_name"],
                        record["indicator_code"],
                        record["indicator_name"],
                        year,
                        value,
                        value_is_missing,
                        raw_observation.get("unit"),
                        raw_observation.get("obs_status"),
                        decimal_places,
                        api_source_id,
                        record["api_source_name"] or None,
                        record["source_note"] or None,
                        record["source_organization"] or None,
                        api_last_updated,
                        acquired_at,
                        record["source_response_sha256"],
                        raw_observation,
                    )
                )
    except OSError as error:
        raise IndicatorLoadError(f"Unable to read staging CSV: {output_path}") from error

    expected_count = manifest.get("accepted_record_count")
    if not isinstance(expected_count, int) or expected_count != len(rows):
        raise IndicatorLoadError("Staging row count does not match the manifest")
    rejected_path = manifest.get("rejected_output")
    if not isinstance(rejected_path, str):
        raise IndicatorLoadError("Manifest does not identify a rejected-record CSV")
    try:
        with Path(rejected_path).open(encoding="utf-8-sig", newline="") as rejected_file:
            rejected_count = sum(1 for _ in csv.DictReader(rejected_file))
    except OSError as error:
        raise IndicatorLoadError(
            f"Unable to read rejected-record CSV: {rejected_path}"
        ) from error
    expected_rejected = manifest.get("rejected_record_count")
    expected_input = manifest.get("input_record_count")
    if (
        not isinstance(expected_rejected, int)
        or expected_rejected != rejected_count
        or not isinstance(expected_input, int)
        or expected_input != len(rows) + rejected_count
    ):
        raise IndicatorLoadError("Input and rejected counts do not match the manifest")
    return rows


def load_indicator_manifest(
    manifest_path: Path,
    connection_string: str,
    connect: Callable[[str], Any] | None = None,
) -> IndicatorLoadResult:
    if not connection_string.strip():
        raise ValueError("A PostgreSQL connection string is required")
    manifest = _read_manifest(manifest_path)
    _verify_raw_bundle(manifest)
    rows = _parse_rows(manifest)

    try:
        import psycopg
        from psycopg.types.json import Jsonb
    except ImportError as error:
        raise PostgresLoadError(
            "PostgreSQL support is missing; install the project dependencies"
        ) from error
    if connect is None:
        connect = psycopg.connect

    try:
        with connect(connection_string) as connection:
            with connection.cursor() as cursor:
                parameters = [
                    (*row[:-1], Jsonb(row[-1]))
                    for row in rows
                ]
                if parameters:
                    cursor.executemany(UPSERT_SQL, parameters)
    except psycopg.Error as error:
        raise PostgresLoadError(
            "PostgreSQL indicator upsert failed; the transaction was rolled back"
        ) from error

    return IndicatorLoadResult(
        run_id=str(manifest["run_id"]),
        rows_upserted=len(rows),
    )
