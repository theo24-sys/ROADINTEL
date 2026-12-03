"""World Bank Indicators API adapter for Kenya's road mortality indicator."""

from __future__ import annotations

import csv
import hashlib
import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from roadintel import __version__
from roadintel.adapters.http import HttpResponse, request_bytes
from roadintel.adapters.provenance import (
    RESPONSE_BUNDLE_HASH_ALGORITHM,
    response_bundle_descriptors,
    response_bundle_sha256,
)


API_ROOT = "https://api.worldbank.org/v2"
COUNTRY_ISO3 = "KEN"
INDICATOR_CODE = "SH.STA.TRAF.P5"
INDICATOR_METADATA_URL = f"{API_ROOT}/indicator/{INDICATOR_CODE}?format=json"
OBSERVATIONS_URL = (
    f"{API_ROOT}/country/{COUNTRY_ISO3}/indicator/{INDICATOR_CODE}"
)
SCHEMA_VERSION = "roadintel-world-bank-indicator-staging-v1"
PAGE_SIZE = 1000
STAGING_COLUMNS = (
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
)


class WorldBankApiError(ValueError):
    """Raised when the World Bank API returns an unexpected response."""


@dataclass(frozen=True)
class WorldBankIndicatorResult:
    run_id: str
    input_record_count: int
    accepted_record_count: int
    rejected_record_count: int
    staging_directory: Path


def _request_json(
    url: str,
    timeout: float,
    max_retries: int,
) -> tuple[HttpResponse, Any]:
    response = request_bytes(
        url,
        timeout=timeout,
        max_retries=max_retries,
        headers={
            "Accept": "application/json",
            "User-Agent": f"ROADINTEL/{__version__}",
        },
    )
    try:
        payload = json.loads(response.body)
    except json.JSONDecodeError as error:
        raise WorldBankApiError(f"World Bank API returned invalid JSON: {url}") from error
    return response, payload


def _unpack_response(payload: Any, url: str) -> tuple[dict[str, Any], list[Any]]:
    if (
        not isinstance(payload, list)
        or len(payload) != 2
        or not isinstance(payload[0], dict)
        or not isinstance(payload[1], list)
    ):
        raise WorldBankApiError(f"World Bank API returned an unexpected response: {url}")
    return payload[0], payload[1]


def _valid_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _normalize_observation(
    record: Any,
    indicator_metadata: dict[str, Any],
    api_last_updated: str | None,
    acquired_at_utc: str,
    run_id: str,
    response_hash: str,
) -> tuple[dict[str, Any] | None, list[str], tuple[str, str, int] | None]:
    if not isinstance(record, dict):
        return None, ["observation must be a JSON object"], None

    errors: list[str] = []
    indicator = record.get("indicator")
    if not isinstance(indicator, dict) or indicator.get("id") != INDICATOR_CODE:
        errors.append("indicator code does not match the requested indicator")

    country = record.get("country")
    if not isinstance(country, dict):
        country = {}
    country_iso3 = record.get("countryiso3code")
    if country_iso3 != COUNTRY_ISO3:
        errors.append("country ISO3 code does not match the requested country")

    country_iso2 = country.get("id")
    country_name = country.get("value")
    if not _valid_text(country_iso2):
        errors.append("country ISO2 code is missing")
    if not _valid_text(country_name):
        errors.append("country name is missing")

    date_value = record.get("date")
    if (
        not isinstance(date_value, str)
        or len(date_value) != 4
        or not date_value.isdigit()
    ):
        errors.append("date must be a four-digit annual observation year")
        observation_year = None
    else:
        observation_year = int(date_value)
        if not 1900 <= observation_year <= 2100:
            errors.append("observation year is outside the staging range 1900-2100")

    if "value" not in record:
        errors.append("value field is missing")
    value = record.get("value")
    if value is not None and not _is_finite_number(value):
        errors.append("value must be a finite number or null")

    unit = record.get("unit")
    if unit is not None and not isinstance(unit, str):
        errors.append("unit must be a string or null")
    observation_status = record.get("obs_status")
    if observation_status is not None and not isinstance(observation_status, str):
        errors.append("obs_status must be a string or null")
    decimal_places = record.get("decimal")
    if decimal_places is not None and (
        isinstance(decimal_places, bool) or not isinstance(decimal_places, int)
    ):
        errors.append("decimal must be an integer or null")

    identity = None
    if observation_year is not None and country_iso3 == COUNTRY_ISO3:
        identity = (INDICATOR_CODE, country_iso3, observation_year)

    if errors:
        return None, errors, identity

    source = indicator_metadata.get("source")
    if not isinstance(source, dict):
        source = {}
    return (
        {
            "country_iso3": country_iso3,
            "country_iso2": country_iso2,
            "country_name": country_name,
            "indicator_code": INDICATOR_CODE,
            "indicator_name": indicator_metadata["name"],
            "observation_year": observation_year,
            "value": value,
            "value_is_missing": value is None,
            "unit": unit,
            "observation_status": observation_status,
            "decimal_places": decimal_places,
            "api_source_id": source.get("id"),
            "api_source_name": source.get("value"),
            "source_note": indicator_metadata.get("sourceNote"),
            "source_organization": indicator_metadata.get("sourceOrganization"),
            "api_last_updated": api_last_updated,
            "acquired_at_utc": acquired_at_utc,
            "run_id": run_id,
            "source_response_sha256": response_hash,
            "raw_observation": json.dumps(record, ensure_ascii=False, sort_keys=True),
        },
        [],
        identity,
    )


def _write_csv(path: Path, columns: tuple[str, ...], rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _http_response_metadata(response: HttpResponse) -> dict[str, Any]:
    return {
        "url": response.url,
        "http_status": response.status,
        "response_headers": response.headers,
        "retrieved_at_utc": response.retrieved_at_utc,
        "attempt_count": response.attempts,
        "attempt_history": response.attempt_history,
        "response_bytes": len(response.body),
    }


def fetch_kenya_road_mortality_indicator(
    output_root: Path,
    timeout: float = 30.0,
    max_retries: int = 3,
) -> WorldBankIndicatorResult:
    """Fetch and stage annual Kenya observations without treating them as crash events."""
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be a finite number greater than zero")
    output_root = output_root.expanduser().resolve()
    acquisition_time = datetime.now(timezone.utc)
    acquired_at_utc = acquisition_time.isoformat()

    metadata_response, metadata_payload = _request_json(
        INDICATOR_METADATA_URL,
        timeout,
        max_retries,
    )
    _, metadata_records = _unpack_response(metadata_payload, INDICATOR_METADATA_URL)
    indicator_metadata = next(
        (
            item
            for item in metadata_records
            if isinstance(item, dict) and item.get("id") == INDICATOR_CODE
        ),
        None,
    )
    if not isinstance(indicator_metadata, dict) or not _valid_text(
        indicator_metadata.get("name")
    ):
        raise WorldBankApiError("Indicator metadata did not contain the requested indicator")

    artifacts: list[tuple[str, HttpResponse]] = [
        ("indicator_metadata.json", metadata_response)
    ]
    input_records: list[Any] = []
    page = 1
    expected_pages: int | None = None
    expected_total: int | None = None
    api_last_updated: str | None = None
    observation_urls: list[str] = []
    response_metadata: list[dict[str, Any]] = [
        _http_response_metadata(metadata_response)
    ]
    while expected_pages is None or page <= expected_pages:
        query = urlencode({"format": "json", "per_page": PAGE_SIZE, "page": page})
        url = f"{OBSERVATIONS_URL}?{query}"
        observation_urls.append(url)
        response, payload = _request_json(url, timeout, max_retries)
        pagination, records = _unpack_response(payload, url)
        try:
            response_page = int(pagination["page"])
            response_pages = int(pagination["pages"])
        except (KeyError, TypeError, ValueError) as error:
            raise WorldBankApiError("World Bank API pagination metadata is invalid") from error
        if response_page != page or response_pages < 1:
            raise WorldBankApiError("World Bank API returned inconsistent pagination metadata")
        try:
            page_total = int(pagination["total"])
        except (KeyError, TypeError, ValueError) as error:
            raise WorldBankApiError(
                "World Bank API total-record metadata is invalid"
            ) from error
        if expected_pages is None:
            expected_pages = response_pages
            expected_total = page_total
            if expected_total < 0:
                raise WorldBankApiError("World Bank API total-record count is negative")
            last_updated = pagination.get("lastupdated")
            api_last_updated = last_updated if isinstance(last_updated, str) else None
        elif (
            response_pages != expected_pages
            or page_total != expected_total
            or pagination.get("lastupdated") != api_last_updated
        ):
            raise WorldBankApiError(
                "World Bank API metadata changed during paginated retrieval"
            )
        artifacts.append((f"observations_page_{page:03d}.json", response))
        response_metadata.append(_http_response_metadata(response))
        input_records.extend(records)
        page += 1
    if expected_total != len(input_records):
        raise WorldBankApiError(
            "World Bank API record count does not match pagination metadata"
        )

    body_artifacts = [(filename, response.body) for filename, response in artifacts]
    descriptors = response_bundle_descriptors(body_artifacts)
    response_hash = response_bundle_sha256(body_artifacts)
    run_id = (
        f"{acquisition_time.strftime('%Y%m%dT%H%M%S%fZ')}_{response_hash[:12]}"
    )
    raw_directory = output_root / "raw" / "worldbank_indicators" / run_id
    staging_directory = output_root / "staging" / "worldbank_indicators" / run_id
    if raw_directory.exists() or staging_directory.exists():
        raise FileExistsError(f"Output already exists for run {run_id}")
    raw_directory.mkdir(parents=True, exist_ok=False)
    staging_directory.mkdir(parents=True, exist_ok=False)

    raw_artifacts: list[dict[str, Any]] = []
    for (filename, response), descriptor in zip(artifacts, descriptors):
        raw_path = raw_directory / filename
        raw_path.write_bytes(response.body)
        raw_artifacts.append(
            {
                **descriptor,
                "path": str(raw_path),
                "http_status": response.status,
                "response_headers": response.headers,
                "retrieved_at_utc": response.retrieved_at_utc,
                "attempt_count": response.attempts,
            }
        )

    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    seen_observations: set[tuple[str, str, int]] = set()
    for record_number, record in enumerate(input_records, start=1):
        normalized, errors, identity = _normalize_observation(
            record,
            indicator_metadata,
            api_last_updated,
            acquired_at_utc,
            run_id,
            response_hash,
        )
        if normalized is not None and identity is not None:
            if identity in seen_observations:
                errors = ["duplicate indicator/country/year observation"]
            else:
                seen_observations.add(identity)
                accepted.append(normalized)
        if errors:
            rejected.append(
                {
                    "record_number": record_number,
                    "rejection_reason": "; ".join(errors),
                    "raw_record": json.dumps(record, ensure_ascii=False, sort_keys=True),
                }
            )

    staging_path = staging_directory / "records.csv"
    rejected_path = staging_directory / "rejected.csv"
    _write_csv(staging_path, STAGING_COLUMNS, accepted)
    _write_csv(
        rejected_path,
        ("record_number", "rejection_reason", "raw_record"),
        rejected,
    )

    manifest = {
        "run_id": run_id,
        "run_timestamp_utc": acquired_at_utc,
        "acquisition_timestamp_utc": acquired_at_utc,
        "data_domain": "national_indicator",
        "source_name": "World Bank Indicators API",
        "dataset_identifier": INDICATOR_CODE,
        "dataset_version": api_last_updated,
        "country_iso3": COUNTRY_ISO3,
        "indicator_name": indicator_metadata["name"],
        "source_note": indicator_metadata.get("sourceNote"),
        "source_organization": indicator_metadata.get("sourceOrganization"),
        "api_source_id": indicator_metadata.get("source", {}).get("id")
        if isinstance(indicator_metadata.get("source"), dict)
        else None,
        "api_source_name": indicator_metadata.get("source", {}).get("value")
        if isinstance(indicator_metadata.get("source"), dict)
        else None,
        "source_urls": [INDICATOR_METADATA_URL, *observation_urls],
        "source_response_sha256": response_hash,
        "bundle_hash_algorithm": RESPONSE_BUNDLE_HASH_ALGORITHM,
        "acquisition_status": "complete",
        "is_complete": True,
        "expected_record_count": expected_total,
        "downloaded_record_count": len(input_records),
        "http_responses": response_metadata,
        "raw_artifacts": raw_artifacts,
        "schema_version": SCHEMA_VERSION,
        "pipeline_version": __version__,
        "page_count": expected_pages,
        "input_record_count": len(input_records),
        "accepted_record_count": len(accepted),
        "rejected_record_count": len(rejected),
        "staging_output": str(staging_path),
        "rejected_output": str(rejected_path),
    }
    manifest_path = staging_directory / "manifest.json"
    with manifest_path.open("w", encoding="utf-8", newline="\n") as manifest_file:
        json.dump(manifest, manifest_file, indent=2)
        manifest_file.write("\n")

    return WorldBankIndicatorResult(
        run_id=run_id,
        input_record_count=len(input_records),
        accepted_record_count=len(accepted),
        rejected_record_count=len(rejected),
        staging_directory=staging_directory,
    )
