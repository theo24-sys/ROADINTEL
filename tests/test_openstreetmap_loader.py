from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import psycopg

from roadintel.adapters.openstreetmap_roads import BoundingBox, fetch_osm_roads
from roadintel.loaders.openstreetmap_roads import (
    OpenStreetMapLoadError,
    OpenStreetMapPostgresLoadError,
    load_osm_manifest,
)


class FakeHttpResponse(io.BytesIO):
    def __init__(self, body: bytes, content_type: str = "application/json"):
        super().__init__(body)
        self.status = 200
        self.headers = {
            "Content-Length": str(len(body)),
            "Content-Type": content_type,
        }


def api_response(payload: object) -> FakeHttpResponse:
    return FakeHttpResponse(json.dumps(payload).encode("utf-8"))


def synthetic_way(way_id: int, valid: bool = True) -> dict[str, object]:
    geometry = (
        [{"lat": -1.3, "lon": 36.7}, {"lat": -1.31, "lon": 36.8}]
        if valid
        else [{"lat": -1.3, "lon": 500.0}, {"lat": -1.31, "lon": 36.8}]
    )
    return {
        "type": "way",
        "id": way_id,
        "tags": {"highway": "primary", "name": f"Synthetic road {way_id}"},
        "geometry": geometry,
    }


def build_osm_run(root: Path) -> Path:
    payload = {
        "version": 0.6,
        "generator": "Synthetic test response",
        "osm3s": {"timestamp_osm_base": "2026-12-03T10:00:00Z"},
        "elements": [synthetic_way(1), synthetic_way(2, valid=False)],
    }
    with patch(
        "roadintel.adapters.http.urlopen",
        return_value=api_response(payload),
    ):
        result = fetch_osm_roads(
            BoundingBox.parse("-1.5,36.6,-1.2,37.0"),
            root / "output",
        )
    return result.staging_directory / "manifest.json"


def build_osm_api_run(root: Path) -> Path:
    body = b"""<?xml version="1.0" encoding="UTF-8"?>
<osm version="0.6" generator="test">
  <node id="10" lat="-1.3" lon="36.7" user="Public contributor" uid="123" />
  <node id="11" lat="-1.31" lon="36.8" user="Public contributor" uid="123" />
  <way id="20" user="Public contributor" uid="123">
    <nd ref="10" /><nd ref="11" />
    <tag k="highway" v="primary" />
  </way>
</osm>
"""
    with patch(
        "roadintel.adapters.http.urlopen",
        return_value=FakeHttpResponse(body, "application/xml"),
    ):
        result = fetch_osm_roads(
            BoundingBox.parse("-1.5,36.6,-1.2,37.0"),
            root / "osm-api-output",
            provider="osm-api",
        )
    return result.staging_directory / "manifest.json"


class FakeCursor:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.query: str | None = None
        self.parameters: list[tuple[object, ...]] = []

    def __enter__(self) -> "FakeCursor":
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> bool:
        return False

    def executemany(self, query: str, parameters: list[tuple[object, ...]]) -> None:
        self.query = query
        self.parameters = parameters
        if self.error is not None:
            raise self.error


class FakeConnection:
    def __init__(self, cursor: FakeCursor) -> None:
        self.fake_cursor = cursor
        self.committed = False
        self.rolled_back = False

    def __enter__(self) -> "FakeConnection":
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> bool:
        self.committed = exc_type is None
        self.rolled_back = exc_type is not None
        return False

    def cursor(self) -> FakeCursor:
        return self.fake_cursor


class OpenStreetMapLoaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.manifest_path = build_osm_run(self.root)

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_upserts_verified_ways_with_geometry_and_attribution(self) -> None:
        cursor = FakeCursor()
        connection = FakeConnection(cursor)

        result = load_osm_manifest(
            self.manifest_path,
            "postgresql://local-test/roadintel",
            connect=lambda _: connection,
        )

        self.assertEqual(result.rows_upserted, 1)
        self.assertIn("ST_GeomFromGeoJSON", cursor.query)
        self.assertIn("ON CONFLICT", cursor.query)
        self.assertEqual(len(cursor.parameters), 1)
        parameters = cursor.parameters[0]
        self.assertEqual(parameters[1], 1)
        self.assertEqual(parameters[3], '{"type":"LineString","coordinates":[[36.7,-1.3],[36.8,-1.31]]}')
        self.assertEqual(parameters[4].obj, {"highway": "primary", "name": "Synthetic road 1"})
        self.assertEqual(parameters[12], "ODbL-1.0")
        self.assertEqual(parameters[13], "© OpenStreetMap contributors")
        self.assertTrue(connection.committed)
        self.assertFalse(connection.rolled_back)

    def test_upserts_ways_derived_from_verified_osm_api_xml(self) -> None:
        manifest_path = build_osm_api_run(self.root)
        cursor = FakeCursor()
        connection = FakeConnection(cursor)

        result = load_osm_manifest(
            manifest_path,
            "postgresql://local-test/roadintel",
            connect=lambda _: connection,
        )

        self.assertEqual(result.rows_upserted, 1)
        self.assertEqual(cursor.parameters[0][1], 20)
        self.assertEqual(
            cursor.parameters[0][3],
            '{"type":"LineString","coordinates":[[36.7,-1.3],[36.8,-1.31]]}',
        )
        self.assertEqual(cursor.parameters[0][4].obj, {"highway": "primary"})
        self.assertNotIn("user", cursor.parameters[0][14].obj)
        self.assertTrue(connection.committed)

    def test_refuses_modified_staging_before_opening_database(self) -> None:
        manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        staging_path = Path(manifest["staging_output"])
        staging_path.write_text(
            staging_path.read_text(encoding="utf-8").replace("36.7", "36.9"),
            encoding="utf-8",
        )
        connect = Mock()

        with self.assertRaisesRegex(OpenStreetMapLoadError, "reconcile to the raw"):
            load_osm_manifest(
                self.manifest_path,
                "postgresql://localhost/roadintel",
                connect=connect,
            )

        connect.assert_not_called()

    def test_refuses_incomplete_acquisition_before_opening_database(self) -> None:
        manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        manifest["is_complete"] = False
        self.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        connect = Mock()

        with self.assertRaisesRegex(OpenStreetMapLoadError, "incomplete"):
            load_osm_manifest(
                self.manifest_path,
                "postgresql://localhost/roadintel",
                connect=connect,
            )

        connect.assert_not_called()

    def test_database_error_rolls_back_and_is_reported(self) -> None:
        cursor = FakeCursor(error=psycopg.OperationalError("synthetic database failure"))
        connection = FakeConnection(cursor)

        with self.assertRaisesRegex(
            OpenStreetMapPostgresLoadError,
            "transaction was rolled back",
        ):
            load_osm_manifest(
                self.manifest_path,
                "postgresql://localhost/roadintel",
                connect=lambda _: connection,
            )

        self.assertTrue(connection.rolled_back)
        self.assertFalse(connection.committed)


if __name__ == "__main__":
    unittest.main()
