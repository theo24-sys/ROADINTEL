"""Bounded OpenStreetMap road-way acquisition via the Overpass API."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import xml.etree.ElementTree as ET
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


OVERPASS_URL = "https://overpass-api.de/api/interpreter"
OSM_API_MAP_URL = "https://api.openstreetmap.org/api/0.6/map"
KENYA_BOUNDS = (-5.0, 33.5, 5.5, 42.5)
SCHEMA_VERSION = "roadintel-osm-road-staging-v1"
STAGING_COLUMNS = (
    "osm_way_id",
    "highway",
    "geometry_geojson",
    "tags_json",
    "osm_data_timestamp",
    "bbox_south",
    "bbox_west",
    "bbox_north",
    "bbox_east",
    "retrieved_at_utc",
    "run_id",
    "source_response_sha256",
    "raw_element",
)


class OpenStreetMapApiError(ValueError):
    """Raised when an OpenStreetMap response cannot be safely interpreted."""


@dataclass(frozen=True)
class BoundingBox:
    south: float
    west: float
    north: float
    east: float

    def __post_init__(self) -> None:
        values = (self.south, self.west, self.north, self.east)
        if not all(_is_finite_number(value) for value in values):
            raise ValueError("bbox must contain four finite coordinates")
        for field_name, value in zip(
            ("south", "west", "north", "east"),
            values,
        ):
            object.__setattr__(self, field_name, round(float(value), 8))
        if not (
            -90 <= self.south < self.north <= 90
            and -180 <= self.west < self.east <= 180
        ):
            raise ValueError("bbox coordinates are invalid or reversed")
        kenya_south, kenya_west, kenya_north, kenya_east = KENYA_BOUNDS
        if not (
            kenya_south <= self.south < self.north <= kenya_north
            and kenya_west <= self.west < self.east <= kenya_east
        ):
            raise ValueError("bbox must be contained within the configured Kenya bounds")

    @classmethod
    def parse(cls, value: str) -> "BoundingBox":
        try:
            parts = [float(part.strip()) for part in value.split(",")]
        except ValueError as error:
            raise ValueError(
                "bbox must be south,west,north,east decimal coordinates"
            ) from error
        if len(parts) != 4 or not all(math.isfinite(part) for part in parts):
            raise ValueError("bbox must contain four finite coordinates")
        return cls(*parts)

    def as_list(self) -> list[float]:
        return [self.south, self.west, self.north, self.east]


@dataclass(frozen=True)
class OpenStreetMapResult:
    run_id: str
    input_record_count: int
    accepted_record_count: int
    rejected_record_count: int
    staging_directory: Path


def _format_coordinate(value: float) -> str:
    text = f"{value:.8f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _overpass_query(bbox: BoundingBox, server_timeout: int) -> str:
    south, west, north, east = (
        _format_coordinate(value)
        for value in bbox.as_list()
    )
    return (
        f'[out:json][timeout:{server_timeout}];'
        f'way["highway"]({south},{west},{north},{east});'
        "out tags geom;"
    )


def osm_api_map_query(bbox: BoundingBox) -> str:
    south, west, north, east = (
        _format_coordinate(value)
        for value in bbox.as_list()
    )
    return f"{OSM_API_MAP_URL}?bbox={west},{south},{east},{north}"


def parse_osm_api_map_response(body: bytes) -> list[dict[str, Any]]:
    """Convert OSM map XML to minimal highway-way objects, omitting contributor metadata."""
    try:
        root = ET.fromstring(body)
    except ET.ParseError as error:
        raise OpenStreetMapApiError("OSM API returned invalid XML") from error
    if root.tag != "osm":
        raise OpenStreetMapApiError("OSM API XML has no osm document root")

    nodes: dict[str, dict[str, Any]] = {}
    ways: list[ET.Element] = []
    for element in root:
        if element.tag == "node":
            node_id = element.get("id")
            latitude = element.get("lat")
            longitude = element.get("lon")
            if not node_id or latitude is None or longitude is None:
                raise OpenStreetMapApiError("OSM API XML contains an incomplete node")
            if node_id in nodes:
                raise OpenStreetMapApiError("OSM API XML contains a duplicate node ID")
            try:
                nodes[node_id] = {
                    "lat": float(latitude),
                    "lon": float(longitude),
                }
            except ValueError as error:
                raise OpenStreetMapApiError(
                    "OSM API XML contains an invalid node coordinate"
                ) from error
        elif element.tag == "way":
            ways.append(element)

    highway_ways: list[dict[str, Any]] = []
    seen_way_ids: set[str] = set()
    for way in ways:
        way_id = way.get("id")
        if not way_id:
            raise OpenStreetMapApiError("OSM API XML contains a way without an ID")
        if way_id in seen_way_ids:
            raise OpenStreetMapApiError("OSM API XML contains a duplicate way ID")
        seen_way_ids.add(way_id)
        tags: dict[str, str] = {}
        for tag in way.findall("tag"):
            key = tag.get("k")
            value = tag.get("v")
            if key is None or value is None or key in tags:
                raise OpenStreetMapApiError("OSM API XML contains invalid way tags")
            tags[key] = value
        if "highway" not in tags:
            continue
        try:
            numeric_way_id = int(way_id)
        except ValueError as error:
            raise OpenStreetMapApiError("OSM API XML contains an invalid way ID") from error
        geometry: list[dict[str, Any]] = []
        for node_reference in way.findall("nd"):
            reference = node_reference.get("ref")
            if reference is None or reference not in nodes:
                raise OpenStreetMapApiError(
                    "OSM API XML is missing a node referenced by a highway way"
                )
            geometry.append(nodes[reference])
        highway_ways.append(
            {
                "type": "way",
                "id": numeric_way_id,
                "tags": tags,
                "geometry": geometry,
            }
        )
    return highway_ways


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


def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _normalize_way(
    element: Any,
    bbox: BoundingBox,
    osm_data_timestamp: str | None,
    retrieved_at_utc: str,
    run_id: str,
    bundle_sha256: str,
) -> tuple[dict[str, Any] | None, list[str], int | None]:
    if not isinstance(element, dict):
        return None, ["element must be a JSON object"], None

    errors: list[str] = []
    way_id = element.get("id")
    if element.get("type") != "way":
        errors.append("element is not an OSM way")
    if isinstance(way_id, bool) or not isinstance(way_id, int) or way_id <= 0:
        errors.append("OSM way id must be a positive integer")
        way_id = None

    tags = element.get("tags")
    if not isinstance(tags, dict) or not all(
        isinstance(key, str) and isinstance(value, str)
        for key, value in (tags.items() if isinstance(tags, dict) else ())
    ):
        errors.append("way tags must be a string-to-string object")
        tags = {}
    highway = tags.get("highway")
    if not isinstance(highway, str) or not highway.strip():
        errors.append("highway tag is missing")

    geometry = element.get("geometry")
    coordinates: list[list[float]] = []
    if not isinstance(geometry, list) or len(geometry) < 2:
        errors.append("road geometry must contain at least two points")
    else:
        for point in geometry:
            if not isinstance(point, dict):
                errors.append("geometry point must be a JSON object")
                continue
            latitude = point.get("lat")
            longitude = point.get("lon")
            if (
                not _is_finite_number(latitude)
                or not _is_finite_number(longitude)
                or not -90 <= latitude <= 90
                or not -180 <= longitude <= 180
            ):
                errors.append("geometry contains an invalid WGS84 coordinate")
                continue
            coordinates.append([float(longitude), float(latitude)])
        if len(coordinates) < 2:
            errors.append("road geometry has fewer than two valid points")

    if errors:
        return None, errors, way_id

    raw_geometry = {
        "type": "LineString",
        "coordinates": coordinates,
    }
    return (
        {
            "osm_way_id": way_id,
            "highway": highway,
            "geometry_geojson": json.dumps(
                raw_geometry,
                ensure_ascii=True,
                separators=(",", ":"),
            ),
            "tags_json": json.dumps(tags, ensure_ascii=False, sort_keys=True),
            "osm_data_timestamp": osm_data_timestamp,
            "bbox_south": bbox.south,
            "bbox_west": bbox.west,
            "bbox_north": bbox.north,
            "bbox_east": bbox.east,
            "retrieved_at_utc": retrieved_at_utc,
            "run_id": run_id,
            "source_response_sha256": bundle_sha256,
            "raw_element": json.dumps(element, ensure_ascii=False, sort_keys=True),
        },
        [],
        way_id,
    )


def _write_csv(
    path: Path,
    columns: tuple[str, ...],
    rows: list[dict[str, Any]],
) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def fetch_osm_roads(
    bbox: BoundingBox,
    output_root: Path,
    timeout: float = 60.0,
    max_retries: int = 2,
    provider: str = "overpass",
) -> OpenStreetMapResult:
    """Fetch highway ways for one explicit Kenya bbox using Overpass or the OSM map API."""
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be a finite number greater than zero")
    if provider == "overpass":
        query = _overpass_query(bbox, max(1, int(timeout)))
        response = request_bytes(
            OVERPASS_URL,
            method="POST",
            timeout=timeout,
            max_retries=max_retries,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                "User-Agent": f"ROADINTEL/{__version__}",
            },
            data=urlencode({"data": query}).encode("ascii"),
        )
        try:
            payload = json.loads(response.body)
        except json.JSONDecodeError as error:
            raise OpenStreetMapApiError("Overpass API returned invalid JSON") from error
        if not isinstance(payload, dict) or not isinstance(payload.get("elements"), list):
            raise OpenStreetMapApiError("Overpass API response has no elements array")
        if payload.get("remark"):
            raise OpenStreetMapApiError(
                f"Overpass API reported an incomplete query: {payload['remark']}"
            )
        osm3s = payload.get("osm3s")
        if osm3s is not None and not isinstance(osm3s, dict):
            raise OpenStreetMapApiError("Overpass API osm3s metadata is invalid")
        osm_data_timestamp = (
            osm3s.get("timestamp_osm_base") if isinstance(osm3s, dict) else None
        )
        if osm_data_timestamp is not None and not isinstance(osm_data_timestamp, str):
            raise OpenStreetMapApiError("Overpass API data timestamp is invalid")
        elements = payload["elements"]
        artifacts = [
            ("overpass_query.ql", query.encode("utf-8")),
            ("overpass_response.json", response.body),
        ]
        source_name = "OpenStreetMap via Overpass API"
        source_urls = [OVERPASS_URL]
        source_format = "overpass_json"
    elif provider == "osm-api":
        query = osm_api_map_query(bbox)
        response = request_bytes(
            query,
            timeout=timeout,
            max_retries=max_retries,
            headers={
                "Accept": "application/xml",
                "User-Agent": f"ROADINTEL/{__version__}",
            },
        )
        elements = parse_osm_api_map_response(response.body)
        osm_data_timestamp = None
        artifacts = [
            ("osm_api_request.url", query.encode("utf-8")),
            ("osm_api_response.osm", response.body),
        ]
        source_name = "OpenStreetMap API map endpoint"
        source_urls = [query]
        source_format = "osm_api_xml"
    else:
        raise ValueError("provider must be 'overpass' or 'osm-api'")

    retrieved_at_utc = response.retrieved_at_utc
    descriptors = response_bundle_descriptors(artifacts)
    bundle_hash = response_bundle_sha256(artifacts)
    run_started = datetime.now(timezone.utc)
    run_id = f"{run_started.strftime('%Y%m%dT%H%M%S%fZ')}_{bundle_hash[:12]}"
    output_root = output_root.expanduser().resolve()
    raw_directory = output_root / "raw" / "openstreetmap_roads" / run_id
    staging_directory = output_root / "staging" / "openstreetmap_roads" / run_id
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
                "artifact_type": "request" if filename.endswith((".ql", ".url")) else "response",
            }
        )

    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    seen_way_ids: set[int] = set()
    for record_number, element in enumerate(elements, start=1):
        normalized, errors, way_id = _normalize_way(
            element,
            bbox,
            osm_data_timestamp,
            retrieved_at_utc,
            run_id,
            bundle_hash,
        )
        if way_id is not None:
            if way_id in seen_way_ids:
                errors = ["duplicate OSM way id"]
                normalized = None
            else:
                seen_way_ids.add(way_id)
        if normalized is not None:
            accepted.append(normalized)
        if errors:
            rejected.append(
                {
                    "record_number": record_number,
                    "rejection_reason": "; ".join(errors),
                    "raw_element": json.dumps(
                        element,
                        ensure_ascii=False,
                        sort_keys=True,
                    ),
                }
            )

    staging_path = staging_directory / "roads.csv"
    rejected_path = staging_directory / "rejected.csv"
    _write_csv(staging_path, STAGING_COLUMNS, accepted)
    _write_csv(
        rejected_path,
        ("record_number", "rejection_reason", "raw_element"),
        rejected,
    )
    manifest = {
        "run_id": run_id,
        "data_domain": "geospatial_context",
        "acquisition_status": "complete",
        "is_complete": True,
        "source_name": source_name,
        "source_format": source_format,
        "dataset_identifier": "OSM highway ways",
        "dataset_version": osm_data_timestamp,
        "license": "ODbL-1.0",
        "attribution": "© OpenStreetMap contributors",
        "license_url": "https://opendatacommons.org/licenses/odbl/1-0/",
        "attribution_url": "https://www.openstreetmap.org/copyright",
        "source_urls": source_urls,
        "query": query,
        "bbox_south_west_north_east": bbox.as_list(),
        "coordinate_reference": "WGS84 (EPSG:4326)",
        "geometry_encoding": "GeoJSON LineString; coordinate order [longitude, latitude]",
        "run_timestamp_utc": run_started.isoformat(),
        "acquisition_timestamp_utc": retrieved_at_utc,
        "osm_data_timestamp": osm_data_timestamp,
        "http_responses": [_response_metadata(response)],
        "bundle_hash_algorithm": RESPONSE_BUNDLE_HASH_ALGORITHM,
        "source_response_sha256": bundle_hash,
        "raw_artifacts": raw_artifacts,
        "schema_version": SCHEMA_VERSION,
        "pipeline_version": __version__,
        "input_record_count": len(elements),
        "expected_record_count": len(elements),
        "downloaded_record_count": len(elements),
        "accepted_record_count": len(accepted),
        "rejected_record_count": len(rejected),
        "staging_output": str(staging_path),
        "rejected_output": str(rejected_path),
    }
    with (staging_directory / "manifest.json").open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as manifest_file:
        json.dump(manifest, manifest_file, indent=2)
        manifest_file.write("\n")

    return OpenStreetMapResult(
        run_id=run_id,
        input_record_count=len(elements),
        accepted_record_count=len(accepted),
        rejected_record_count=len(rejected),
        staging_directory=staging_directory,
    )
