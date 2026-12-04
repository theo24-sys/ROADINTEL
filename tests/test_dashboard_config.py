from __future__ import annotations

import os
import unittest
from unittest.mock import patch

import pandas as pd

from roadintel.dashboard.app import (
    _indicator_chart,
    _licensed_coverage_enabled,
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


if __name__ == "__main__":
    unittest.main()
