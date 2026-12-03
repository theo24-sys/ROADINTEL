from __future__ import annotations

import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs

from roadintel.adapters.openstreetmap_roads import (
    BoundingBox,
    fetch_osm_roads,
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


def synthetic_way(
    way_id: int,
    *,
    geometry: list[dict[str, float]] | None = None,
) -> dict[str, object]:
    return {
        "type": "way",
        "id": way_id,
        "tags": {"highway": "primary", "name": f"Synthetic road {way_id}"},
        "geometry": geometry
        or [
            {"lat": -1.3, "lon": 36.7},
            {"lat": -1.31, "lon": 36.8},
        ],
    }


class OpenStreetMapRoadTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.bbox = BoundingBox.parse("-1.5,36.6,-1.2,37.0")

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_stages_valid_ways_and_quarantines_invalid_and_duplicate_ways(self) -> None:
        payload = {
            "version": 0.6,
            "generator": "Synthetic test response",
            "osm3s": {"timestamp_osm_base": "2026-12-03T10:00:00Z"},
            "elements": [
                synthetic_way(1),
                synthetic_way(
                    2,
                    geometry=[
                        {"lat": -1.3, "lon": 500.0},
                        {"lat": -1.31, "lon": 36.8},
                    ],
                ),
                synthetic_way(1),
            ],
        }
        with patch(
            "roadintel.adapters.http.urlopen",
            return_value=api_response(payload),
        ) as mocked_urlopen:
            result = fetch_osm_roads(self.bbox, self.root / "output")

        self.assertEqual(
            (
                result.input_record_count,
                result.accepted_record_count,
                result.rejected_record_count,
            ),
            (3, 1, 2),
        )
        request = mocked_urlopen.call_args.args[0]
        query = parse_qs(request.data.decode("ascii"))["data"][0]
        self.assertIn('way["highway"]', query)
        self.assertIn("out tags geom", query)
        self.assertIn("(-1.5,36.6,-1.2,37)", query)

        with (result.staging_directory / "roads.csv").open(
            encoding="utf-8-sig",
            newline="",
        ) as roads_file:
            rows = list(csv.DictReader(roads_file))
        self.assertEqual(rows[0]["osm_way_id"], "1")
        self.assertEqual(rows[0]["highway"], "primary")
        geometry = json.loads(rows[0]["geometry_geojson"])
        self.assertEqual(geometry["type"], "LineString")
        self.assertEqual(geometry["coordinates"][0], [36.7, -1.3])

        manifest = json.loads(
            (result.staging_directory / "manifest.json").read_text(encoding="utf-8")
        )
        self.assertTrue(manifest["is_complete"])
        self.assertEqual(manifest["data_domain"], "geospatial_context")
        self.assertEqual(manifest["license"], "ODbL-1.0")
        self.assertIn("OpenStreetMap contributors", manifest["attribution"])
        self.assertEqual(manifest["accepted_record_count"], 1)
        self.assertEqual(manifest["rejected_record_count"], 2)

    def test_bbox_must_be_explicit_valid_and_inside_kenya_bounds(self) -> None:
        with self.assertRaisesRegex(ValueError, "four finite coordinates"):
            BoundingBox.parse("-1,36,-2")
        with self.assertRaisesRegex(ValueError, "reversed"):
            BoundingBox.parse("-2,36,-1,35")
        with self.assertRaisesRegex(ValueError, "Kenya bounds"):
            BoundingBox.parse("40,-1,41,0")

    def test_overpass_remark_prevents_a_success_shaped_acquisition(self) -> None:
        output_root = self.root / "output"
        with patch(
            "roadintel.adapters.http.urlopen",
            return_value=api_response(
                {"remark": "query timed out", "elements": []}
            ),
        ):
            with self.assertRaisesRegex(ValueError, "incomplete query"):
                fetch_osm_roads(self.bbox, output_root)

        self.assertFalse((output_root / "staging").exists())
        self.assertFalse((output_root / "raw").exists())

    def test_osm_api_xml_is_preserved_and_stages_minimal_highway_ways(self) -> None:
        xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<osm version="0.6" generator="test">
  <node id="10" lat="-1.3" lon="36.7" user="Public contributor" uid="123" />
  <node id="11" lat="-1.31" lon="36.8" user="Public contributor" uid="123" />
  <way id="20" user="Public contributor" uid="123">
    <nd ref="10" /><nd ref="11" />
    <tag k="highway" v="primary" /><tag k="name" v="Example road" />
  </way>
  <way id="21"><nd ref="10" /><nd ref="11" /><tag k="building" v="yes" /></way>
</osm>
"""
        with patch(
            "roadintel.adapters.http.urlopen",
            return_value=FakeHttpResponse(xml, "application/xml"),
        ) as mocked_urlopen:
            result = fetch_osm_roads(
                self.bbox,
                self.root / "output",
                provider="osm-api",
            )

        request = mocked_urlopen.call_args.args[0]
        self.assertEqual(
            request.full_url,
            "https://api.openstreetmap.org/api/0.6/map?bbox=36.6,-1.5,37,-1.2",
        )
        self.assertEqual(request.get_header("Accept"), "application/xml")
        raw_response = (
            self.root
            / "output"
            / "raw"
            / "openstreetmap_roads"
            / result.run_id
            / "osm_api_response.osm"
        )
        self.assertEqual(raw_response.read_bytes(), xml)

        with (result.staging_directory / "roads.csv").open(
            encoding="utf-8-sig",
            newline="",
        ) as roads_file:
            rows = list(csv.DictReader(roads_file))
        self.assertEqual(len(rows), 1)
        raw_element = json.loads(rows[0]["raw_element"])
        self.assertEqual(raw_element["id"], 20)
        self.assertNotIn("user", raw_element)
        self.assertEqual(
            json.loads(rows[0]["geometry_geojson"])["coordinates"],
            [[36.7, -1.3], [36.8, -1.31]],
        )

        manifest = json.loads(
            (result.staging_directory / "manifest.json").read_text(encoding="utf-8")
        )
        self.assertEqual(manifest["source_format"], "osm_api_xml")
        self.assertEqual(manifest["source_name"], "OpenStreetMap API map endpoint")
        self.assertEqual(manifest["input_record_count"], 1)
        self.assertEqual(manifest["osm_data_timestamp"], None)

    def test_osm_api_xml_missing_referenced_node_fails_without_staging(self) -> None:
        xml = b"""<osm version="0.6">
  <way id="20">
    <nd ref="missing-a" /><nd ref="missing-b" />
    <tag k="highway" v="primary" />
  </way>
</osm>"""
        output_root = self.root / "output"
        with patch(
            "roadintel.adapters.http.urlopen",
            return_value=FakeHttpResponse(xml, "application/xml"),
        ):
            with self.assertRaisesRegex(ValueError, "missing a node"):
                fetch_osm_roads(
                    self.bbox,
                    output_root,
                    provider="osm-api",
                )

        self.assertFalse((output_root / "staging").exists())
        self.assertFalse((output_root / "raw").exists())


if __name__ == "__main__":
    unittest.main()
