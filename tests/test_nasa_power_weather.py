from __future__ import annotations

import csv
import hashlib
import io
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from roadintel.adapters.nasa_power_weather import (
    NASA_POWER_PARAMETER_CODES,
    fetch_nasa_power_daily_weather,
)


class FakeHttpResponse(io.BytesIO):
    def __init__(self, body: bytes):
        super().__init__(body)
        self.status = 200
        self.headers = {
            "Content-Length": str(len(body)),
            "Content-Type": "application/json",
            "ETag": '"synthetic-fixture"',
        }


def api_response(payload: object) -> FakeHttpResponse:
    return FakeHttpResponse(json.dumps(payload).encode("utf-8"))


def power_payload(
    *,
    missing_date: bool = False,
    invalid_value: bool = False,
) -> dict[str, object]:
    days = ["20230101", "20230102", "20230103"]
    values = {
        "PRECTOTCORR": [0.14, 1.17, 3.22],
        "T2M": [20.37, 19.7, 18.82],
        "RH2M": [58.09, 67.27, 74.76],
        "WS2M": [4.24, 4.68, 4.66],
    }
    parameter_data = {}
    metadata = {}
    for code, observations in values.items():
        keys = days[:-1] if missing_date else days
        parameter_data[code] = dict(zip(keys, observations))
        if code == "T2M" and invalid_value:
            parameter_data[code]["20230102"] = "not-a-number"
        if code == "RH2M":
            parameter_data[code]["20230102"] = -999.0
        metadata[code] = {
            "units": {
                "PRECTOTCORR": "mm/day",
                "T2M": "C",
                "RH2M": "%",
                "WS2M": "m/s",
            }[code],
            "longname": f"Synthetic {code} parameter",
        }
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [36.817, -1.286, 1642.2]},
        "properties": {"parameter": parameter_data},
        "header": {
            "title": "Synthetic NASA POWER daily response",
            "api": {"version": "v2.test", "name": "POWER Daily API"},
            "sources": ["Synthetic"],
            "fill_value": -999.0,
            "time_standard": "UTC",
            "start": "20230101",
            "end": "20230103",
        },
        "messages": [],
        "parameters": metadata,
        "times": {"data": 0.1, "process": 0.01},
    }


class NasaPowerWeatherTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def fetch(self, payload: object):
        with patch(
            "roadintel.adapters.http.urlopen",
            return_value=api_response(payload),
        ) as mocked_urlopen:
            result = fetch_nasa_power_daily_weather(
                -1.2864,
                36.8172,
                date(2023, 1, 1),
                date(2023, 1, 3),
                self.root / "output",
            )
        return result, mocked_urlopen

    def test_fetches_daily_weather_with_provenance_and_null_fill_values(self) -> None:
        result, mocked_urlopen = self.fetch(power_payload())

        self.assertEqual(
            (
                result.expected_record_count,
                result.accepted_record_count,
                result.rejected_record_count,
            ),
            (3, 3, 0),
        )
        query = parse_qs(urlparse(mocked_urlopen.call_args.args[0].full_url).query)
        self.assertEqual(query["parameters"], [",".join(NASA_POWER_PARAMETER_CODES)])
        self.assertEqual(query["time-standard"], ["UTC"])
        self.assertEqual(query["start"], ["20230101"])
        self.assertEqual(query["end"], ["20230103"])

        with (result.staging_directory / "records.csv").open(
            encoding="utf-8-sig",
            newline="",
        ) as records_file:
            rows = list(csv.DictReader(records_file))
        self.assertEqual(rows[0]["observation_date"], "2023-01-01")
        self.assertEqual(rows[0]["precipitation_mm_day"], "0.14")
        self.assertEqual(rows[0]["grid_latitude"], "-1.286")
        self.assertEqual(rows[1]["relative_humidity_2m_percent"], "")
        self.assertEqual(rows[1]["temperature_2m_c"], "19.7")
        self.assertNotIn("crash_datetime", rows[0])

        manifest = json.loads(
            (result.staging_directory / "manifest.json").read_text(encoding="utf-8")
        )
        self.assertEqual(manifest["data_domain"], "environmental_context")
        self.assertEqual(manifest["time_standard"], "UTC")
        self.assertEqual(manifest["parameter_metadata"]["PRECTOTCORR"]["units"], "mm/day")
        self.assertEqual(manifest["http_responses"][0]["http_status"], 200)
        self.assertTrue(manifest["is_complete"])
        self.assertEqual(len(manifest["raw_artifacts"]), 2)
        response_path = Path(manifest["raw_artifacts"][1]["path"])
        self.assertEqual(
            manifest["raw_artifacts"][1]["sha256"],
            hashlib.sha256(response_path.read_bytes()).hexdigest(),
        )

    def test_rejects_bad_daily_value_without_losing_other_dates(self) -> None:
        result, _ = self.fetch(power_payload(invalid_value=True))

        self.assertEqual(result.expected_record_count, 3)
        self.assertEqual(result.accepted_record_count, 2)
        self.assertEqual(result.rejected_record_count, 1)
        rejected = (result.staging_directory / "rejected.csv").read_text(
            encoding="utf-8-sig"
        )
        self.assertIn("T2M is not a finite numeric value", rejected)

    def test_incomplete_date_coverage_fails_without_staging_output(self) -> None:
        with patch(
            "roadintel.adapters.http.urlopen",
            return_value=api_response(power_payload(missing_date=True)),
        ):
            with self.assertRaisesRegex(ValueError, "incomplete dates"):
                fetch_nasa_power_daily_weather(
                    -1.2864,
                    36.8172,
                    date(2023, 1, 1),
                    date(2023, 1, 3),
                    self.root / "output",
                )

        self.assertFalse((self.root / "output" / "staging").exists())
        self.assertFalse((self.root / "output" / "raw").exists())

    def test_rejects_invalid_location_and_future_date_before_request(self) -> None:
        with patch("roadintel.adapters.http.urlopen") as mocked_urlopen:
            with self.assertRaisesRegex(ValueError, "broad Kenya bounds"):
                fetch_nasa_power_daily_weather(
                    0.0,
                    -1.0,
                    date(2023, 1, 1),
                    date(2023, 1, 3),
                    self.root / "output",
                )
            with self.assertRaisesRegex(ValueError, "cannot be in the future"):
                fetch_nasa_power_daily_weather(
                    -1.2864,
                    36.8172,
                    date(2023, 1, 1),
                    date(2999, 1, 3),
                    self.root / "output",
                )
        mocked_urlopen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
