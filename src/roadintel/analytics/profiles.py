"""Read-only, source-specific profiles from the dbt marts."""

from __future__ import annotations

import os
import re
from typing import Any

from roadintel.adapters.worldbank_kenya_crash_coverage import SOURCE_VARIANTS


_SCHEMA_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


def marts_schema() -> str:
    schema = os.environ.get("ROADINTEL_MARTS_SCHEMA", "public_roadintel_marts")
    if not _SCHEMA_NAME.fullmatch(schema):
        raise ValueError(
            "ROADINTEL_MARTS_SCHEMA must be a PostgreSQL identifier"
        )
    return schema


def _relation(model_name: str) -> str:
    return f'"{marts_schema()}"."{model_name}"'


def _fetch_rows(
    connection: Any,
    query: str,
    parameters: tuple[Any, ...] = (),
) -> list[dict[str, Any]]:
    return [dict(row) for row in connection.execute(query, parameters).fetchall()]


def latest_indicator_observations(connection: Any) -> list[dict[str, Any]]:
    relation = _relation("national_road_mortality_yearly")
    return _fetch_rows(
        connection,
        f"""
        SELECT
            observation_year,
            indicator_value,
            value_is_missing,
            unit,
            api_last_updated
        FROM {relation}
        WHERE run_id = (
            SELECT run_id
            FROM {relation}
            ORDER BY acquired_at DESC NULLS LAST, observation_year DESC, run_id DESC
            LIMIT 1
        )
        ORDER BY observation_year
        """,
    )


def latest_indicator_run_summary(connection: Any) -> dict[str, Any] | None:
    relation = _relation("national_road_mortality_yearly")
    rows = _fetch_rows(
        connection,
        f"""
        SELECT
            run_id,
            MAX(acquired_at) AS loaded_at,
            COUNT(*) AS observation_count,
            COUNT(*) FILTER (WHERE indicator_value IS NOT NULL) AS observed_count,
            COUNT(*) FILTER (WHERE value_is_missing) AS missing_count,
            MIN(observation_year) AS first_year,
            MAX(observation_year) AS last_year,
            COUNT(*) FILTER (
                WHERE value_is_missing <> (indicator_value IS NULL)
                   OR observation_year NOT BETWEEN 1900 AND 2100
            ) AS quality_issue_count
        FROM {relation}
        WHERE run_id = (
            SELECT run_id
            FROM {relation}
            ORDER BY acquired_at DESC NULLS LAST, observation_year DESC, run_id DESC
            LIMIT 1
        )
        GROUP BY run_id
        """,
    )
    return rows[0] if rows else None


def available_crash_coverage_variants(connection: Any) -> list[str]:
    relation = _relation("crash_source_coverage_yearly")
    rows = _fetch_rows(
        connection,
        f"""
        SELECT DISTINCT source_variant
        FROM {relation}
        ORDER BY source_variant
        """,
    )
    return [str(row["source_variant"]) for row in rows]


def latest_crash_coverage(
    connection: Any,
    source_variant: str,
) -> list[dict[str, Any]]:
    if source_variant not in SOURCE_VARIANTS:
        raise ValueError(f"source_variant must be one of {SOURCE_VARIANTS}")

    relation = _relation("crash_source_coverage_yearly")
    return _fetch_rows(
        connection,
        f"""
        SELECT
            source_variant,
            observation_year,
            source_record_count
        FROM {relation}
        WHERE source_variant = %s
          AND run_id = (
              SELECT run_id
              FROM {relation}
              WHERE source_variant = %s
              ORDER BY acquired_at DESC NULLS LAST, ingested_at DESC, run_id DESC
              LIMIT 1
          )
        ORDER BY observation_year
        """,
        (source_variant, source_variant),
    )


def latest_crash_coverage_summary(
    connection: Any,
    source_variant: str,
) -> dict[str, Any] | None:
    if source_variant not in SOURCE_VARIANTS:
        raise ValueError(f"source_variant must be one of {SOURCE_VARIANTS}")

    relation = _relation("crash_source_coverage_yearly")
    rows = _fetch_rows(
        connection,
        f"""
        SELECT
            run_id,
            source_variant,
            COALESCE(MAX(acquired_at), MAX(ingested_at)) AS loaded_at,
            COUNT(*) AS annual_row_count,
            SUM(source_record_count) AS accepted_source_row_count,
            MIN(observation_year) AS first_year,
            MAX(observation_year) AS last_year,
            COUNT(*) FILTER (
                WHERE source_record_count <= 0
                   OR observation_year NOT BETWEEN 1900 AND 2100
            ) AS quality_issue_count
        FROM {relation}
        WHERE source_variant = %s
          AND run_id = (
              SELECT run_id
              FROM {relation}
              WHERE source_variant = %s
              ORDER BY acquired_at DESC NULLS LAST, ingested_at DESC, run_id DESC
              LIMIT 1
          )
        GROUP BY run_id, source_variant
        """,
        (source_variant, source_variant),
    )
    return rows[0] if rows else None


def osm_inventory_runs(connection: Any) -> list[dict[str, Any]]:
    relation = _relation("osm_road_segments")
    return _fetch_rows(
        connection,
        f"""
        SELECT
            run_id,
            MAX(retrieved_at) AS retrieved_at,
            MIN(bbox_south) AS bbox_south,
            MIN(bbox_west) AS bbox_west,
            MAX(bbox_north) AS bbox_north,
            MAX(bbox_east) AS bbox_east,
            COUNT(*) AS way_count
        FROM {relation}
        GROUP BY run_id
        ORDER BY MAX(retrieved_at) DESC, run_id DESC
        """,
    )


def osm_highway_distribution(
    connection: Any,
    run_id: str,
) -> list[dict[str, Any]]:
    relation = _relation("osm_road_segments")
    return _fetch_rows(
        connection,
        f"""
        SELECT highway, COUNT(*) AS way_count
        FROM {relation}
        WHERE run_id = %s
        GROUP BY highway
        ORDER BY way_count DESC, highway
        """,
        (run_id,),
    )


def osm_run_quality_summary(
    connection: Any,
    run_id: str,
) -> dict[str, Any] | None:
    relation = _relation("osm_road_segments")
    rows = _fetch_rows(
        connection,
        f"""
        SELECT
            run_id,
            MAX(retrieved_at) AS loaded_at,
            COUNT(*) AS way_count,
            COUNT(*) FILTER (
                WHERE geometry IS NULL
                   OR ST_SRID(geometry) <> 4326
                   OR ST_GeometryType(geometry) <> 'ST_LineString'
                   OR NOT ST_IsValid(geometry)
            ) AS geometry_issue_count,
            COUNT(*) FILTER (
                WHERE highway IS NULL OR BTRIM(highway) = ''
            ) AS highway_issue_count,
            COUNT(*) FILTER (
                WHERE attribution IS DISTINCT FROM '© OpenStreetMap contributors'
            ) AS attribution_issue_count
        FROM {relation}
        WHERE run_id = %s
        GROUP BY run_id
        """,
        (run_id,),
    )
    return rows[0] if rows else None


def osm_road_paths(
    connection: Any,
    run_id: str,
) -> list[dict[str, Any]]:
    relation = _relation("osm_road_segments")
    return _fetch_rows(
        connection,
        f"""
        SELECT
            osm_way_id,
            highway,
            ST_AsGeoJSON(geometry)::jsonb -> 'coordinates' AS coordinates
        FROM {relation}
        WHERE run_id = %s
        ORDER BY osm_way_id
        """,
        (run_id,),
    )
