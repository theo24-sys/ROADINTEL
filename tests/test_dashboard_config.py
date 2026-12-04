from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from roadintel.dashboard.app import _licensed_coverage_enabled, _setting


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


if __name__ == "__main__":
    unittest.main()
