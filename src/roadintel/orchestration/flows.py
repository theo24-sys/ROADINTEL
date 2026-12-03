"""Independent Prefect flows for ROADINTEL source pipelines."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Any

from prefect import flow, task
from prefect.client.schemas.schedules import CronSchedule

from roadintel.adapters.http import RetryableHttpRequestError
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
from roadintel.loaders.openstreetmap_roads import load_osm_manifest
from roadintel.loaders.world_bank_indicator import (
    PostgresLoadError,
    load_indicator_manifest,
)
from roadintel.loaders.worldbank_kenya_crash_coverage import (
    load_crash_coverage_manifest,
)


def _retry_http_failure(task: Any, task_run: Any, state: Any) -> bool:
    try:
        state.result()
    except RetryableHttpRequestError:
        return True
    except Exception:
        return False
    return False


def _retry_database_failure(task: Any, task_run: Any, state: Any) -> bool:
    try:
        state.result()
    except PostgresLoadError:
        return True
    except Exception:
        return False
    return False


def _database_url() -> str:
    connection_string = os.environ.get("ROADINTEL_DATABASE_URL")
    if not connection_string:
        raise ValueError(
            "Set ROADINTEL_DATABASE_URL before running a database-backed flow"
        )
    return connection_string


@task(
    name="fetch-worldbank-indicator",
    retries=2,
    retry_delay_seconds=30,
    retry_condition_fn=_retry_http_failure,
    persist_result=False,
)
def fetch_worldbank_indicator_task(output_root: str) -> str:
    result = fetch_kenya_road_mortality_indicator(Path(output_root))
    return str(result.staging_directory / "manifest.json")


@task(
    name="load-worldbank-indicator",
    retries=2,
    retry_delay_seconds=20,
    retry_condition_fn=_retry_database_failure,
    persist_result=False,
)
def load_worldbank_indicator_task(manifest_path: str) -> dict[str, Any]:
    result = load_indicator_manifest(Path(manifest_path), _database_url())
    return {"run_id": result.run_id, "rows_upserted": result.rows_upserted}


@flow(name="worldbank-indicator-ingestion", persist_result=False)
def worldbank_indicator_flow(output_root: str = "data") -> dict[str, Any]:
    manifest_path = fetch_worldbank_indicator_task(output_root)
    return load_worldbank_indicator_task(manifest_path)


@task(
    name="fetch-osm-roads",
    retries=2,
    retry_delay_seconds=30,
    retry_condition_fn=_retry_http_failure,
    persist_result=False,
)
def fetch_osm_roads_task(
    bbox: str,
    output_root: str,
    provider: str = "osm-api",
) -> str:
    result = fetch_osm_roads(
        BoundingBox.parse(bbox),
        Path(output_root),
        provider=provider,
    )
    return str(result.staging_directory / "manifest.json")


@task(
    name="load-osm-roads",
    retries=2,
    retry_delay_seconds=20,
    retry_condition_fn=_retry_database_failure,
    persist_result=False,
)
def load_osm_roads_task(manifest_path: str) -> dict[str, Any]:
    result = load_osm_manifest(Path(manifest_path), _database_url())
    return {"run_id": result.run_id, "rows_upserted": result.rows_upserted}


@flow(name="osm-road-ingestion", persist_result=False)
def osm_roads_flow(
    bbox: str,
    output_root: str = "data",
    provider: str = "osm-api",
) -> dict[str, Any]:
    manifest_path = fetch_osm_roads_task(bbox, output_root, provider)
    return load_osm_roads_task(manifest_path)


@task(persist_result=False)
def aggregate_worldbank_crash_coverage_task(
    input_path: str,
    source_variant: str,
    output_root: str,
) -> str:
    if source_variant not in SOURCE_VARIANTS:
        raise ValueError(f"source_variant must be one of {SOURCE_VARIANTS}")
    result = summarize_worldbank_kenya_crashes(
        Path(input_path),
        Path(output_root),
        source_variant,
    )
    return str(result.staging_directory / "manifest.json")


@task(
    name="load-worldbank-crash-coverage-aggregates",
    retries=2,
    retry_delay_seconds=20,
    retry_condition_fn=_retry_database_failure,
    persist_result=False,
)
def load_worldbank_crash_coverage_task(manifest_path: str) -> dict[str, Any]:
    result = load_crash_coverage_manifest(Path(manifest_path), _database_url())
    return {"run_id": result.run_id, "aggregate_rows_upserted": result.rows_upserted}


@flow(name="worldbank-crash-coverage-aggregate-only", persist_result=False)
def worldbank_crash_coverage_flow(
    input_path: str,
    source_variant: str,
    output_root: str = "data",
) -> dict[str, Any]:
    manifest_path = aggregate_worldbank_crash_coverage_task(
        input_path,
        source_variant,
        output_root,
    )
    return load_worldbank_crash_coverage_task(manifest_path)


@task(
    name="fetch-nasa-power-weather",
    retries=2,
    retry_delay_seconds=30,
    retry_condition_fn=_retry_http_failure,
    persist_result=False,
)
def fetch_nasa_power_weather_task(
    latitude: float,
    longitude: float,
    start_date: str,
    end_date: str,
    output_root: str,
) -> dict[str, Any]:
    result = fetch_nasa_power_daily_weather(
        latitude,
        longitude,
        date.fromisoformat(start_date),
        date.fromisoformat(end_date),
        Path(output_root),
    )
    return {
        "run_id": result.run_id,
        "expected_record_count": result.expected_record_count,
        "accepted_record_count": result.accepted_record_count,
        "staging_directory": str(result.staging_directory),
    }


@flow(name="nasa-power-weather-ingestion", persist_result=False)
def nasa_power_weather_flow(
    latitude: float,
    longitude: float,
    start_date: str,
    end_date: str,
    output_root: str = "data",
) -> dict[str, Any]:
    return fetch_nasa_power_weather_task(
        latitude,
        longitude,
        start_date,
        end_date,
        output_root,
    )


def serve_worldbank_indicator_schedule() -> None:
    worldbank_indicator_flow.serve(
        name="worldbank-indicator-monthly",
        schedule=CronSchedule(cron="0 6 1 * *", timezone="Africa/Nairobi"),
        parameters={"output_root": "data"},
    )
