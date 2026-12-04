from __future__ import annotations

import json
import os
import unittest
from unittest.mock import patch

import pandas as pd
import pydeck as pdk

from roadintel.dashboard.app import (
    _indicator_chart,
    _licensed_coverage_enabled,
    _osm_road_layers,
    _osm_road_style,
    _render_sources_and_quality,
    _setting,
)


class DashboardConfigTests(unittest.TestCase):
    def test_environment_setting_takes_precedence_over_streamlit_secret(self) -> None:
        with patch.dict(os.environ, {"ROADINTEL_DATABASE_URL": "environment-url"}):
            with patch(
                "roadintel.dashboard.app.st.secrets",
                {"ROADINTEL_DATABASE_URL": "cloud-secret-url"},
            ):
                self.assertEqual(
                    _setting("ROADINTEL_DATABASE_URL"),
                    "environment-url",
                )

    def test_streamlit_secret_is_used_when_environment_setting_is_absent(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with patch(
                "roadintel.dashboard.app.st.secrets",
                {"ROADINTEL_DATABASE_URL": "cloud-secret-url"},
            ):
                self.assertEqual(
                    _setting("ROADINTEL_DATABASE_URL"),
                    "cloud-secret-url",
                )

    def test_licensed_coverage_is_disabled_unless_explicitly_enabled(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with patch("roadintel.dashboard.app.st.secrets", {}):
                self.assertFalse(_licensed_coverage_enabled())

        with patch.dict(
            os.environ,
            {"ROADINTEL_SHOW_LICENSED_COVERAGE": "true"},
        ):
            self.assertTrue(_licensed_coverage_enabled())

    def test_invalid_licensed_coverage_setting_fails_explicitly(self) -> None:
        with patch.dict(
            os.environ,
            {"ROADINTEL_SHOW_LICENSED_COVERAGE": "sometimes"},
        ):
            with self.assertRaisesRegex(ValueError, "must be a boolean"):
                _licensed_coverage_enabled()

    def test_indicator_chart_encodes_year_categories_and_observed_values(self) -> None:
        chart = _indicator_chart(
            pd.DataFrame(
                [
                    {"observation_year": "2018", "indicator_value": 28.0},
                    {"observation_year": "2019", "indicator_value": 28.3},
                ]
            )
        ).to_dict()

        self.assertEqual(chart["encoding"]["x"]["field"], "observation_year")
        self.assertEqual(chart["encoding"]["x"]["type"], "ordinal")
        self.assertEqual(chart["encoding"]["y"]["field"], "indicator_value")
        self.assertFalse(chart["encoding"]["y"]["scale"]["zero"])
        dataset_name = chart["data"]["name"]
        self.assertEqual(chart["datasets"][dataset_name][1]["indicator_value"], 28.3)

    def test_summary_page_does_not_query_licensed_data_when_disabled(self) -> None:
        indicator = {
            "run_id": "indicator-run",
            "loaded_at": "2026-12-04T00:00:00+00:00",
            "observation_count": 66,
            "observed_count": 20,
            "missing_count": 46,
            "first_year": 1960,
            "last_year": 2025,
            "quality_issue_count": 0,
        }
        osm_run = {
            "run_id": "osm-run",
            "retrieved_at": "2026-12-04T00:00:00+00:00",
            "way_count": 457,
            "bbox_south": -1.295,
            "bbox_west": 36.815,
            "bbox_north": -1.285,
            "bbox_east": 36.825,
        }
        osm_quality = {
            "run_id": "osm-run",
            "geometry_issue_count": 0,
            "highway_issue_count": 0,
            "attribution_issue_count": 0,
        }

        with patch(
            "roadintel.dashboard.app._load_profile",
            side_effect=[indicator, [osm_run], osm_quality],
        ) as load_profile:
            with patch("roadintel.dashboard.app.st") as streamlit:
                _render_sources_and_quality(show_licensed_coverage=False)

        self.assertEqual(load_profile.call_count, 3)
        frames = [
            call.args[0]
            for call in streamlit.dataframe.call_args_list
        ]
        self.assertEqual(len(frames), 3)
        self.assertIn(
            "Hidden; optional panel is disabled",
            frames[0]["Loaded coverage"].tolist(),
        )
        self.assertNotIn(
            "Licensed source (algorithmcode)",
            frames[1]["Source"].tolist(),
        )
        self.assertEqual(frames[2]["Status"].tolist(), ["PASS", "PASS"])
        self.assertEqual(frames[2]["Missing observations"].tolist(), ["46", "—"])

    def test_osm_road_styles_deemphasize_minor_paths(self) -> None:
        major_color, major_width = _osm_road_style("trunk")
        local_color, local_width = _osm_road_style("residential")
        path_color, path_width = _osm_road_style("footway")

        self.assertGreater(major_width, local_width)
        self.assertGreater(local_width, path_width)
        self.assertNotEqual(major_color, local_color)
        self.assertLess(path_color[3], major_color[3])

    def test_osm_map_serializes_geometries_as_unfilled_geojson_lines(self) -> None:
        layers = _osm_road_layers(
            [
                {
                    "osm_way_id": 1,
                    "highway": "residential",
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[36.8, -1.2], [36.81, -1.21]],
                    },
                },
                {
                    "osm_way_id": 2,
                    "highway": "service",
                    "geometry": None,
                },
            ]
        )

        serialized = json.loads(pdk.Deck(layers=layers).to_json())["layers"]

        self.assertEqual(len(serialized), 1)
        self.assertEqual(serialized[0]["@@type"], "GeoJsonLayer")
        self.assertFalse(serialized[0]["filled"])
        self.assertEqual(
            serialized[0]["data"]["features"][0]["geometry"]["type"],
            "LineString",
        )


if __name__ == "__main__":
    unittest.main()
