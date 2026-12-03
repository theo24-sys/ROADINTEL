"""NASA POWER daily point weather adapter for explicitly selected Kenya locations."""

from __future__ import annotations

import csv
import hashlib
import json
import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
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


NASA_POWER_DAILY_POINT_URL = (
    "https://power.larc.nasa.gov/api/temporal/daily/point"
)
NASA_POWER_PARAMETER_CODES = (
    "PRECTOTCORR",
    "T2M",
    "RH2M",
    "WS2M",
)
SCHEMA_VERSION = "roadintel-nasa-power-daily-weather-v1"
KENYA_BOUNDS = (-5.0, 33.5, 5.5, 42.5)
WEATHER_OUTPUT_COLUMNS = (
    "requested_latitude",
    "requested_longitude",
    "grid_latitude",
    "grid_longitude",
    "grid_elevation_m",
    "observation_date",
    "precipitation_mm_day",
    "temperature_2m_c",
    "relative_humidity_2m_percent",
    "wind_speed_2m_m_s",
    "run_id",
    "source_response_sha256",
)
REJECTED_COLUMNS = ("observation_date", "rejection_reason")
PARAMETER_OUTPUT_COLUMNS = {
    "PRECTOTCORR": "precipitation_mm_day",
    "T2M": "temperature_2m_c",
    "RH2M": "relative_humidity_2m_percent",
    "WS2M": "wind_speed_2m_m_s",
}


class NasaPowerApiError(ValueError):
    """Raised when a NASA POWER response cannot be safely interpreted."""


@dataclass(frozen=True)
class NasaPowerWeatherResult:
    run_id: str
    expected_record_count: int
    accepted_record_count: int
    rejected_record_count: int
    staging_directory: Path


def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _write_csv(
    path: Path,
    columns: tuple[str, ...],
    rows: list[dict[str, Any]],
) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _request_url(
    latitude: float,
    longitude: float,
    start_date: date,
    end_date: date,
) -> str:
    query = urlencode(
        {
            "parameters": ",".join(NASA_POWER_PARAMETER_CODES),
            "community": "AG",
            "longitude": format(longitude, ".6f").rstrip("0").rstrip("."),
            "latitude": format(latitude, ".6f").rstrip("0").rstrip("."),
            "start": start_date.strftime("%Y%m%d"),
            "end": end_date.strftime("%Y%m%d"),
            "time-standard": "UTC",
            "format": "JSON",
        }
    )
    return f"{NASA_POWER_DAILY_POINT_URL}?{query}"


def _response_metadata(response: HttpResponse) -> dict[str, Any]:
    return {
        "url": response.url,
        "http_status": response.status,
        "response_headers": response.headers,
        "retrieved_at_utc": response.retrieved_at_utc,
        "attempt_count": response.attempts,
        "attempt_history": response.attempt_history,
        "response_bytes": len(response.body),
    }


def _date_range(start_date: date, end_date: date) -> list[date]:
    return [
        start_date + timedelta(days=offset)
        for offset in range((end_date - start_date).days + 1)
    ]


def _normalize_response(
    payload: Any,
    requested_latitude: float,
    requested_longitude: float,
    start_date: date,
    end_date: date,
    run_id: str,
    bundle_sha256: str,
) -> tuple[list[dict[str, Any]], list[dict[str, str]], dict[str, Any]]:
    if not isinstance(payload, dict):
        raise NasaPowerApiError("NASA POWER response must be a JSON object")
    header = payload.get("header")
    geometry = payload.get("geometry")
    properties = payload.get("properties")
    if not isinstance(header, dict) or not isinstance(properties, dict):
        raise NasaPowerApiError("NASA POWER response is missing header or properties")
    if header.get("start") != start_date.strftime("%Y%m%d") or header.get(
        "end"
    ) != end_date.strftime("%Y%m%d"):
        raise NasaPowerApiError("NASA POWER response does not cover the requested dates")
    if header.get("time_standard") != "UTC":
        raise NasaPowerApiError("NASA POWER response is not in the requested UTC standard")
    if not isinstance(geometry, dict) or geometry.get("type") != "Point":
        raise NasaPowerApiError("NASA POWER response has no point geometry")
    grid_coordinates = geometry.get("coordinates")
    if (
        not isinstance(grid_coordinates, list)
        or len(grid_coordinates) < 2
        or not _is_finite_number(grid_coordinates[0])
        or not _is_finite_number(grid_coordinates[1])
        or not -180 <= grid_coordinates[0] <= 180
        or not -90 <= grid_coordinates[1] <= 90
    ):
        raise NasaPowerApiError("NASA POWER response grid coordinates are invalid")
    grid_elevation = (
        grid_coordinates[2]
        if len(grid_coordinates) > 2 and _is_finite_number(grid_coordinates[2])
        else None
    )
    fill_value = header.get("fill_value")
    if not _is_finite_number(fill_value):
        raise NasaPowerApiError("NASA POWER response fill value is missing or invalid")

    parameters = payload.get("parameters")
    parameter_data = properties.get("parameter")
    if not isinstance(parameters, dict) or not isinstance(parameter_data, dict):
        raise NasaPowerApiError("NASA POWER response has no parameter data")
    metadata: dict[str, dict[str, str]] = {}
    date_values: dict[str, dict[str, Any]] = {}
    expected_keys = {item.strftime("%Y%m%d") for item in _date_range(start_date, end_date)}
    for code in NASA_POWER_PARAMETER_CODES:
        details = parameters.get(code)
        values = parameter_data.get(code)
        if (
            not isinstance(details, dict)
            or not isinstance(details.get("units"), str)
            or not details["units"].strip()
            or not isinstance(details.get("longname"), str)
            or not details["longname"].strip()
            or not isinstance(values, dict)
            or set(values) != expected_keys
        ):
            raise NasaPowerApiError(
                f"NASA POWER parameter {code} has invalid metadata or incomplete dates"
            )
        metadata[code] = {
            "units": details["units"],
            "longname": details["longname"],
        }
        date_values[code] = values

    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []
    for observation_date in _date_range(start_date, end_date):
        date_key = observation_date.strftime("%Y%m%d")
        mapped: dict[str, float | None] = {}
        errors: list[str] = []
        for code, output_column in PARAMETER_OUTPUT_COLUMNS.items():
            value = date_values[code][date_key]
            if value is None:
                mapped[output_column] = None
            elif not _is_finite_number(value):
                errors.append(f"{code} is not a finite numeric value or null")
            elif float(value) == float(fill_value):
                mapped[output_column] = None
            else:
                mapped[output_column] = float(value)
        if errors:
            rejected.append(
                {
                    "observation_date": observation_date.isoformat(),
                    "rejection_reason": "; ".join(errors),
                }
            )
            continue
        accepted.append(
            {
                "requested_latitude": requested_latitude,
                "requested_longitude": requested_longitude,
                "grid_latitude": float(grid_coordinates[1]),
                "grid_longitude": float(grid_coordinates[0]),
                "grid_elevation_m": grid_elevation,
                "observation_date": observation_date.isoformat(),
                **mapped,
                "run_id": run_id,
                "source_response_sha256": bundle_sha256,
            }
        )
    response_messages = payload.get("messages", [])
    if not isinstance(response_messages, list) or not all(
        isinstance(message, str) for message in response_messages
    ):
        raise NasaPowerApiError("NASA POWER response messages are invalid")
    api = header.get("api")
    api_version = api.get("version") if isinstance(api, dict) else None
    if api_version is not None and not isinstance(api_version, str):
        raise NasaPowerApiError("NASA POWER API version is invalid")
    sources = header.get("sources", [])
    if not isinstance(sources, list) or not all(
        isinstance(source, str) for source in sources
    ):
        raise NasaPowerApiError("NASA POWER response sources are invalid")
    return accepted, rejected, {
        "api_version": api_version,
        "fill_value": fill_value,
        "parameter_metadata": metadata,
        "messages": response_messages,
        "sources": sources,
        "grid_elevation_m": grid_elevation,
        "grid_latitude": float(grid_coordinates[1]),
        "grid_longitude": float(grid_coordinates[0]),
    }


def fetch_nasa_power_daily_weather(
    latitude: float,
    longitude: float,
    start_date: date,
    end_date: date,
    output_root: Path,
    timeout: float = 30.0,
    max_retries: int = 3,
) -> NasaPowerWeatherResult:
    """Fetch daily weather at an explicit point within configured Kenya bounds."""
    if (
        not _is_finite_number(latitude)
        or not _is_finite_number(longitude)
        or not KENYA_BOUNDS[0] <= latitude <= KENYA_BOUNDS[2]
        or not KENYA_BOUNDS[1] <= longitude <= KENYA_BOUNDS[3]
    ):
        raise ValueError(
            "latitude and longitude must be finite and within the configured broad Kenya bounds"
        )
    if (
        not isinstance(start_date, date)
        or isinstance(start_date, datetime)
        or not isinstance(end_date, date)
        or isinstance(end_date, datetime)
        or end_date < start_date
    ):
        raise ValueError("end_date must be on or after start_date")
    if start_date < date(1981, 1, 1):
        raise ValueError("NASA POWER daily data begins no earlier than 1981-01-01")
    if end_date > datetime.now(timezone.utc).date():
        raise ValueError("end_date cannot be in the future")
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be a finite number greater than zero")

    latitude = round(float(latitude), 6)
    longitude = round(float(longitude), 6)
    url = _request_url(latitude, longitude, start_date, end_date)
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
        raise NasaPowerApiError("NASA POWER returned invalid JSON") from error

    artifacts = [
        ("nasa_power_request.txt", url.encode("ascii")),
        ("nasa_power_response.json", response.body),
    ]
    descriptors = response_bundle_descriptors(artifacts)
    bundle_sha256 = response_bundle_sha256(artifacts)
    acquisition_time = datetime.now(timezone.utc)
    run_id = f"{acquisition_time.strftime('%Y%m%dT%H%M%S%fZ')}_{bundle_sha256[:12]}"
    accepted, rejected, response_metadata = _normalize_response(
        payload,
        latitude,
        longitude,
        start_date,
        end_date,
        run_id,
        bundle_sha256,
    )

    output_root = output_root.expanduser().resolve()
    raw_directory = output_root / "raw" / "nasa_power_weather" / run_id
    staging_directory = output_root / "staging" / "nasa_power_weather" / run_id
    if raw_directory.exists() or staging_directory.exists():
        raise FileExistsError(f"Output already exists for run {run_id}")
    raw_directory.mkdir(parents=True, exist_ok=False)
    staging_directory.mkdir(parents=True, exist_ok=False)
    raw_artifacts: list[dict[str, Any]] = []
    for (filename, body), descriptor in zip(artifacts, descriptors):
        raw_path = raw_directory / filename
        raw_path.write_bytes(body)
        raw_artifacts.append(
            {
                **descriptor,
                "path": str(raw_path),
                "artifact_type": "request" if filename.endswith(".txt") else "response",
            }
        )

    records_path = staging_directory / "records.csv"
    rejected_path = staging_directory / "rejected.csv"
    _write_csv(records_path, WEATHER_OUTPUT_COLUMNS, accepted)
    _write_csv(rejected_path, REJECTED_COLUMNS, rejected)
    manifest = {
        "run_id": run_id,
        "run_timestamp_utc": acquisition_time.isoformat(),
        "acquisition_timestamp_utc": response.retrieved_at_utc,
        "data_domain": "environmental_context",
        "source_name": "NASA Prediction of Worldwide Energy Resources (POWER)",
        "dataset_identifier": "NASA POWER Daily API",
        "dataset_version": response_metadata["api_version"],
        "data_sources": response_metadata["sources"],
        "source_urls": [url],
        "source_attribution": "NASA Langley Research Center (LaRC) POWER Project",
        "license": "See NASA POWER data use and attribution guidance",
        "data_use_url": "https://power.larc.nasa.gov/docs/",
        "requested_latitude": latitude,
        "requested_longitude": longitude,
        "grid_latitude": response_metadata["grid_latitude"],
        "grid_longitude": response_metadata["grid_longitude"],
        "grid_elevation_m": response_metadata["grid_elevation_m"],
        "coordinate_reference": "WGS84 (EPSG:4326)",
        "community": "AG",
        "time_standard": "UTC",
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "requested_parameter_codes": list(NASA_POWER_PARAMETER_CODES),
        "parameter_metadata": response_metadata["parameter_metadata"],
        "fill_value": response_metadata["fill_value"],
        "api_messages": response_metadata["messages"],
        "source_response_sha256": bundle_sha256,
        "bundle_hash_algorithm": RESPONSE_BUNDLE_HASH_ALGORITHM,
        "raw_artifacts": raw_artifacts,
        "http_responses": [_response_metadata(response)],
        "acquisition_status": "complete",
        "is_complete": True,
        "schema_version": SCHEMA_VERSION,
        "pipeline_version": __version__,
        "expected_record_count": (end_date - start_date).days + 1,
        "downloaded_record_count": (end_date - start_date).days + 1,
        "accepted_record_count": len(accepted),
        "rejected_record_count": len(rejected),
        "staging_output": str(records_path),
        "rejected_output": str(rejected_path),
    }
    with (staging_directory / "manifest.json").open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as manifest_file:
        json.dump(manifest, manifest_file, indent=2)
        manifest_file.write("\n")

    return NasaPowerWeatherResult(
        run_id=run_id,
        expected_record_count=(end_date - start_date).days + 1,
        accepted_record_count=len(accepted),
        rejected_record_count=len(rejected),
        staging_directory=staging_directory,
    )
