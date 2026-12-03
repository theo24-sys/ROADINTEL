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
    def __init__(self, body: bytes):
        super().__init__(body)
        self.status = 200
        self.headers = {
            "Content-Length": str(len(body)),
            "Content-Type": "application/json",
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


if __name__ == "__main__":
    unittest.main()
