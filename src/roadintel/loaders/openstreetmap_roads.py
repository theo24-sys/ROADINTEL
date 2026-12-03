"""Verified transactional PostgreSQL/PostGIS loader for OSM road extracts."""

from __future__ import annotations

import csv
import hashlib
import json
import math
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from roadintel.adapters.openstreetmap_roads import (
    BoundingBox,
    OVERPASS_URL,
    SCHEMA_VERSION,
    STAGING_COLUMNS,
    osm_api_map_query,
    parse_osm_api_map_response,
)
from roadintel.adapters.provenance import (
    RESPONSE_BUNDLE_HASH_ALGORITHM,
    response_bundle_sha256,
)
from roadintel.loaders.world_bank_indicator import PostgresLoadError


UPSERT_SQL = """
INSERT INTO stg_osm_road_segment (
    run_id,
    osm_way_id,
    highway,
    geometry,
    tags,
    osm_data_timestamp,
    bbox_south,
    bbox_west,
    bbox_north,
    bbox_east,
    retrieved_at,
    source_response_sha256,
    license,
    attribution,
    raw_element
) VALUES (
    %s, %s, %s, ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326), %s,
    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
)
ON CONFLICT (run_id, osm_way_id)
DO UPDATE SET
    highway = EXCLUDED.highway,
    geometry = EXCLUDED.geometry,
    tags = EXCLUDED.tags,
    osm_data_timestamp = EXCLUDED.osm_data_timestamp,
    bbox_south = EXCLUDED.bbox_south,
    bbox_west = EXCLUDED.bbox_west,
    bbox_north = EXCLUDED.bbox_north,
    bbox_east = EXCLUDED.bbox_east,
    retrieved_at = EXCLUDED.retrieved_at,
    source_response_sha256 = EXCLUDED.source_response_sha256,
    license = EXCLUDED.license,
    attribution = EXCLUDED.attribution,
    raw_element = EXCLUDED.raw_element
"""

EXPECTED_ARTIFACTS = {
    "overpass_json": ("overpass_query.ql", "overpass_response.json"),
    "osm_api_xml": ("osm_api_request.url", "osm_api_response.osm"),
}
EXPECTED_SOURCE_NAMES = {
    "overpass_json": "OpenStreetMap via Overpass API",
    "osm_api_xml": "OpenStreetMap API map endpoint",
}
EXPECTED_DATASET_IDENTIFIER = "OSM highway ways"


class OpenStreetMapLoadError(ValueError):
    """Raised when an OSM acquisition is incomplete, altered, or malformed."""


class OpenStreetMapPostgresLoadError(PostgresLoadError):
    """Raised when PostgreSQL rejects an OSM staging load."""


@dataclass(frozen=True)
class OpenStreetMapLoadResult:
    run_id: str
    rows_upserted: int


def _read_manifest(manifest_path: Path) -> dict[str, Any]:
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise OpenStreetMapLoadError(
            f"Unable to read manifest: {manifest_path}"
        ) from error
    if not isinstance(manifest, dict):
        raise OpenStreetMapLoadError("Manifest must contain a JSON object")
    if (
        manifest.get("data_domain") != "geospatial_context"
        or manifest.get("dataset_identifier") != EXPECTED_DATASET_IDENTIFIER
        or manifest.get("schema_version") != SCHEMA_VERSION
    ):
        raise OpenStreetMapLoadError("Manifest is not a ROADINTEL OSM road run")
    source_format = manifest.get("source_format")
    if (
        not isinstance(source_format, str)
        or source_format not in EXPECTED_ARTIFACTS
        or manifest.get("source_name") != EXPECTED_SOURCE_NAMES[source_format]
    ):
        raise OpenStreetMapLoadError("Manifest has an unsupported OSM source format")
    if (
        manifest.get("acquisition_status") != "complete"
        or manifest.get("is_complete") is not True
    ):
        raise OpenStreetMapLoadError("Refusing to load an incomplete acquisition")
    if manifest.get("license") != "ODbL-1.0":
        raise OpenStreetMapLoadError("Manifest does not declare the OSM ODbL license")
    if manifest.get("attribution") != "© OpenStreetMap contributors":
        raise OpenStreetMapLoadError("Manifest has missing or invalid OSM attribution")
    if manifest.get("bundle_hash_algorithm") != RESPONSE_BUNDLE_HASH_ALGORITHM:
        raise OpenStreetMapLoadError("Manifest uses an unsupported response-bundle hash")

    input_count = manifest.get("input_record_count")
    accepted_count = manifest.get("accepted_record_count")
    rejected_count = manifest.get("rejected_record_count")
    if (
        not isinstance(input_count, int)
        or isinstance(input_count, bool)
        or not isinstance(accepted_count, int)
        or isinstance(accepted_count, bool)
        or not isinstance(rejected_count, int)
        or isinstance(rejected_count, bool)
        or input_count < 0
        or accepted_count < 0
        or rejected_count < 0
        or accepted_count + rejected_count != input_count
        or manifest.get("expected_record_count") != input_count
        or manifest.get("downloaded_record_count") != input_count
    ):
        raise OpenStreetMapLoadError("Manifest does not describe a complete record set")

    responses = manifest.get("http_responses")
    if (
        not isinstance(responses, list)
        or len(responses) != 1
        or not isinstance(responses[0], dict)
        or responses[0].get("http_status") != 200
    ):
        raise OpenStreetMapLoadError("Manifest has a missing or unsuccessful HTTP response")
    return manifest


def _read_raw_bundle(manifest: dict[str, Any]) -> tuple[list[bytes], list[Any]]:
    source_format = manifest["source_format"]
    expected_artifacts = EXPECTED_ARTIFACTS[source_format]
    artifacts = manifest.get("raw_artifacts")
    if not isinstance(artifacts, list) or len(artifacts) != len(expected_artifacts):
        raise OpenStreetMapLoadError("Manifest does not contain the query and response")

    raw_payloads: list[tuple[str, bytes]] = []
    bodies: list[bytes] = []
    for artifact, expected_name in zip(artifacts, expected_artifacts):
        if not isinstance(artifact, dict):
            raise OpenStreetMapLoadError("Manifest contains an invalid raw artifact entry")
        filename = artifact.get("filename")
        raw_path = artifact.get("path")
        if (
            filename != expected_name
            or not isinstance(raw_path, str)
            or artifact.get("artifact_type")
            != ("request" if expected_name.endswith((".ql", ".url")) else "response")
        ):
            raise OpenStreetMapLoadError("Manifest raw artifact order or type is invalid")
        path = Path(raw_path)
        try:
            body = path.read_bytes()
        except OSError as error:
            raise OpenStreetMapLoadError(
                f"Raw OSM artifact is unavailable: {path}"
            ) from error
        if artifact.get("size_bytes") != len(body):
            raise OpenStreetMapLoadError(f"Raw OSM artifact size mismatch: {filename}")
        if artifact.get("sha256") != hashlib.sha256(body).hexdigest():
            raise OpenStreetMapLoadError(f"Raw OSM artifact hash mismatch: {filename}")
        raw_payloads.append((filename, body))
        bodies.append(body)

    if response_bundle_sha256(raw_payloads) != manifest.get("source_response_sha256"):
        raise OpenStreetMapLoadError("Raw OSM bundle hash does not match the manifest")
    try:
        query = bodies[0].decode("utf-8")
    except UnicodeDecodeError as error:
        raise OpenStreetMapLoadError("Raw OSM query or response is invalid") from error
    if query != manifest.get("query"):
        raise OpenStreetMapLoadError("Manifest query does not match its raw query artifact")
    if source_format == "overpass_json":
        if manifest.get("source_urls") != [OVERPASS_URL]:
            raise OpenStreetMapLoadError("Manifest Overpass source URL is invalid")
        try:
            response = json.loads(bodies[1])
        except json.JSONDecodeError as error:
            raise OpenStreetMapLoadError("Raw Overpass response is invalid JSON") from error
        if not isinstance(response, dict) or not isinstance(response.get("elements"), list):
            raise OpenStreetMapLoadError("Raw Overpass response has no elements array")
        if response.get("remark"):
            raise OpenStreetMapLoadError("Raw Overpass response reports an incomplete query")
        input_elements = response["elements"]
        osm3s = response.get("osm3s")
        source_timestamp = (
            osm3s.get("timestamp_osm_base") if isinstance(osm3s, dict) else None
        )
        if source_timestamp != manifest.get("osm_data_timestamp"):
            raise OpenStreetMapLoadError(
                "OSM source timestamp differs from the raw response"
            )
    else:
        bbox_values = manifest.get("bbox_south_west_north_east")
        if not isinstance(bbox_values, list) or len(bbox_values) != 4:
            raise OpenStreetMapLoadError("Manifest bbox is invalid")
        try:
            bbox = BoundingBox(*bbox_values)
        except (TypeError, ValueError) as error:
            raise OpenStreetMapLoadError("Manifest bbox is invalid") from error
        expected_query = osm_api_map_query(bbox)
        if query != expected_query or manifest.get("source_urls") != [expected_query]:
            raise OpenStreetMapLoadError("OSM API request does not match the manifest bbox")
        if manifest.get("osm_data_timestamp") is not None:
            raise OpenStreetMapLoadError("OSM API map run must not claim a data timestamp")
        try:
            input_elements = parse_osm_api_map_response(bodies[1])
        except ValueError as error:
            raise OpenStreetMapLoadError("Raw OSM API map response is invalid") from error
    if len(input_elements) != manifest.get("input_record_count"):
        raise OpenStreetMapLoadError("Raw OSM element count differs from the manifest")
    return bodies, input_elements


def _aware_timestamp(value: str, field_name: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as error:
        raise OpenStreetMapLoadError(f"{field_name} must be an ISO-8601 datetime") from error
    if parsed.utcoffset() is None:
        raise OpenStreetMapLoadError(f"{field_name} must include a timezone")
    return parsed


def _same_json(left: Any, right: Any) -> bool:
    return json.dumps(left, ensure_ascii=False, sort_keys=True) == json.dumps(
        right,
        ensure_ascii=False,
        sort_keys=True,
    )


def _parse_accepted_rows(
    manifest: dict[str, Any],
    input_elements: list[Any],
) -> list[tuple[Any, ...]]:
    output_path = manifest.get("staging_output")
    rejected_path = manifest.get("rejected_output")
    if not isinstance(output_path, str) or not isinstance(rejected_path, str):
        raise OpenStreetMapLoadError("Manifest does not identify both staging files")

    bbox_values = manifest.get("bbox_south_west_north_east")
    if not isinstance(bbox_values, list) or len(bbox_values) != 4:
        raise OpenStreetMapLoadError("Manifest bbox is invalid")
    try:
        bbox = BoundingBox(*bbox_values)
    except (TypeError, ValueError) as error:
        raise OpenStreetMapLoadError("Manifest bbox is invalid") from error
    expected_bbox = bbox.as_list()
    run_id = manifest.get("run_id")
    response_hash = manifest.get("source_response_sha256")
    if (
        not isinstance(run_id, str)
        or not run_id
        or not isinstance(response_hash, str)
        or len(response_hash) != 64
        or any(character not in "0123456789abcdef" for character in response_hash)
    ):
        raise OpenStreetMapLoadError("Manifest run ID or response hash is invalid")
    acquired_at = manifest.get("acquisition_timestamp_utc")
    if not isinstance(acquired_at, str):
        raise OpenStreetMapLoadError("Manifest acquisition time is missing")
    acquired_at_value = _aware_timestamp(acquired_at, "acquisition_timestamp_utc")
    data_timestamp = manifest.get("osm_data_timestamp")
    if data_timestamp is not None:
        if not isinstance(data_timestamp, str):
            raise OpenStreetMapLoadError("Manifest OSM data timestamp is invalid")
        data_timestamp_value = _aware_timestamp(data_timestamp, "osm_data_timestamp")
    else:
        data_timestamp_value = None

    rows: list[tuple[Any, ...]] = []
    staged_elements: Counter[str] = Counter()
    seen_way_ids: set[int] = set()
    try:
        with Path(output_path).open(encoding="utf-8-sig", newline="") as staging_file:
            reader = csv.DictReader(staging_file)
            if tuple(reader.fieldnames or ()) != STAGING_COLUMNS:
                raise OpenStreetMapLoadError("OSM staging CSV does not match its schema")

            for record in reader:
                try:
                    way_id = int(record["osm_way_id"])
                    tags = json.loads(record["tags_json"])
                    geometry = json.loads(record["geometry_geojson"])
                    raw_element = json.loads(record["raw_element"])
                    raw_geometry = raw_element.get("geometry")
                    if (
                        isinstance(way_id, bool)
                        or way_id <= 0
                        or way_id in seen_way_ids
                        or not isinstance(raw_element, dict)
                        or raw_element.get("type") != "way"
                        or raw_element.get("id") != way_id
                    ):
                        raise OpenStreetMapLoadError(
                            "Staging row contains an invalid or duplicate OSM way ID"
                        )
                    seen_way_ids.add(way_id)
                    if (
                        not isinstance(tags, dict)
                        or not all(
                            isinstance(key, str) and isinstance(value, str)
                            for key, value in tags.items()
                        )
                        or tags != raw_element.get("tags")
                        or record["highway"] != tags.get("highway")
                        or not record["highway"].strip()
                    ):
                        raise OpenStreetMapLoadError(
                            "Staging tags or highway value disagree with the raw way"
                        )
                    if not isinstance(raw_geometry, list) or len(raw_geometry) < 2:
                        raise OpenStreetMapLoadError(
                            "Raw OSM way geometry must contain at least two points"
                        )
                    expected_coordinates: list[list[float]] = []
                    for point in raw_geometry:
                        if not isinstance(point, dict):
                            raise OpenStreetMapLoadError(
                                "Raw OSM way contains a malformed geometry point"
                            )
                        latitude = point.get("lat")
                        longitude = point.get("lon")
                        if (
                            isinstance(latitude, bool)
                            or isinstance(longitude, bool)
                            or not isinstance(latitude, (int, float))
                            or not isinstance(longitude, (int, float))
                            or not math.isfinite(latitude)
                            or not math.isfinite(longitude)
                            or not -90 <= latitude <= 90
                            or not -180 <= longitude <= 180
                        ):
                            raise OpenStreetMapLoadError(
                                "Raw OSM way contains an invalid WGS84 coordinate"
                            )
                        expected_coordinates.append([float(longitude), float(latitude)])
                    if not _same_json(
                        geometry,
                        {"type": "LineString", "coordinates": expected_coordinates},
                    ):
                        raise OpenStreetMapLoadError(
                            "Staged geometry disagrees with the raw OSM way"
                        )

                    row_bbox = [
                        float(record["bbox_south"]),
                        float(record["bbox_west"]),
                        float(record["bbox_north"]),
                        float(record["bbox_east"]),
                    ]
                    if row_bbox != expected_bbox:
                        raise OpenStreetMapLoadError(
                            "Staging row bbox disagrees with its manifest"
                        )
                    retrieved_at = _aware_timestamp(
                        record["retrieved_at_utc"],
                        "retrieved_at_utc",
                    )
                    if retrieved_at != acquired_at_value:
                        raise OpenStreetMapLoadError(
                            "Staging row acquisition time disagrees with its manifest"
                        )
                    if (
                        record["run_id"] != run_id
                        or record["source_response_sha256"] != response_hash
                    ):
                        raise OpenStreetMapLoadError(
                            "Staging row run or response hash disagrees with its manifest"
                        )
                except (KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
                    if isinstance(error, OpenStreetMapLoadError):
                        raise
                    raise OpenStreetMapLoadError(
                        "OSM staging CSV contains an invalid way"
                    ) from error

                staged_elements[
                    json.dumps(raw_element, ensure_ascii=False, sort_keys=True)
                ] += 1
                rows.append(
                    (
                        run_id,
                        way_id,
                        record["highway"],
                        json.dumps(geometry, ensure_ascii=True, separators=(",", ":")),
                        tags,
                        data_timestamp_value,
                        *expected_bbox,
                        retrieved_at,
                        response_hash,
                        manifest["license"],
                        manifest["attribution"],
                        raw_element,
                    )
                )
    except OSError as error:
        raise OpenStreetMapLoadError(
            f"Unable to read OSM staging CSV: {output_path}"
        ) from error

    rejected_elements: Counter[str] = Counter()
    try:
        with Path(rejected_path).open(encoding="utf-8-sig", newline="") as rejected_file:
            reader = csv.DictReader(rejected_file)
            if tuple(reader.fieldnames or ()) != (
                "record_number",
                "rejection_reason",
                "raw_element",
            ):
                raise OpenStreetMapLoadError("OSM rejected CSV does not match its schema")
            for record in reader:
                try:
                    record_number = int(record["record_number"])
                    rejected_element = json.loads(record["raw_element"])
                    if (
                        not 1 <= record_number <= len(input_elements)
                        or not record["rejection_reason"].strip()
                    ):
                        raise OpenStreetMapLoadError(
                            "OSM rejected row has invalid source row metadata"
                        )
                except (KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
                    if isinstance(error, OpenStreetMapLoadError):
                        raise
                    raise OpenStreetMapLoadError(
                        "OSM rejected CSV contains an invalid row"
                    ) from error
                rejected_elements[
                    json.dumps(rejected_element, ensure_ascii=False, sort_keys=True)
                ] += 1
    except OSError as error:
        raise OpenStreetMapLoadError(
            f"Unable to read OSM rejected CSV: {rejected_path}"
        ) from error

    expected_elements = Counter(
        json.dumps(element, ensure_ascii=False, sort_keys=True)
        for element in input_elements
    )
    if staged_elements + rejected_elements != expected_elements:
        raise OpenStreetMapLoadError(
            "Accepted and rejected OSM records do not reconcile to the raw response"
        )
    if len(rows) != manifest.get("accepted_record_count"):
        raise OpenStreetMapLoadError("OSM staging row count does not match the manifest")
    if sum(rejected_elements.values()) != manifest.get("rejected_record_count"):
        raise OpenStreetMapLoadError("OSM rejected row count does not match the manifest")
    return rows


def load_osm_manifest(
    manifest_path: Path,
    connection_string: str,
    connect: Callable[[str], Any] | None = None,
) -> OpenStreetMapLoadResult:
    """Verify a complete OSM run before transactionally upserting its ways."""
    if not connection_string.strip():
        raise ValueError("A PostgreSQL connection string is required")
    manifest = _read_manifest(manifest_path)
    _, input_elements = _read_raw_bundle(manifest)
    rows = _parse_accepted_rows(manifest, input_elements)

    try:
        import psycopg
        from psycopg.types.json import Jsonb
    except ImportError as error:
        raise OpenStreetMapPostgresLoadError(
            "PostgreSQL support is missing; install the project dependencies"
        ) from error
    if connect is None:
        connect = psycopg.connect

    try:
        with connect(connection_string) as connection:
            with connection.cursor() as cursor:
                parameters = [
                    (*row[:4], Jsonb(row[4]), *row[5:14], Jsonb(row[14]))
                    for row in rows
                ]
                if parameters:
                    cursor.executemany(UPSERT_SQL, parameters)
    except psycopg.Error as error:
        raise OpenStreetMapPostgresLoadError(
            "PostgreSQL OSM upsert failed; the transaction was rolled back"
        ) from error

    return OpenStreetMapLoadResult(
        run_id=str(manifest["run_id"]),
        rows_upserted=len(rows),
    )
