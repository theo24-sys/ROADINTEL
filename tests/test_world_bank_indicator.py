from __future__ import annotations

import csv
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from roadintel.adapters.world_bank_indicator import (
    INDICATOR_CODE,
    fetch_kenya_road_mortality_indicator,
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


def indicator_metadata_response() -> list[object]:
    return [
        {"page": 1, "pages": 1, "total": 1},
        [
            {
                "id": INDICATOR_CODE,
                "name": "Mortality caused by road traffic injury (per 100,000 population)",
                "source": {"id": "2", "value": "World Development Indicators"},
                "sourceNote": "Synthetic test source note.",
                "sourceOrganization": "Synthetic test organization",
            }
        ],
    ]


def observation(
    year: str,
    value: float | None,
    *,
    indicator_code: str = INDICATOR_CODE,
    country_iso3: str = "KEN",
) -> dict[str, object]:
    return {
        "indicator": {"id": indicator_code, "value": "Synthetic indicator"},
        "country": {"id": "KE", "value": "Kenya"},
        "countryiso3code": country_iso3,
        "date": year,
        "value": value,
        "unit": "",
        "obs_status": "",
        "decimal": 1,
    }


class WorldBankIndicatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_maps_paginates_and_preserves_nulls_with_provenance(self) -> None:
        page_one = [
            {
                "page": 1,
                "pages": 2,
                "total": 4,
                "lastupdated": "2026-11-11",
            },
            [observation("2025", None), observation("2019", 12.5)],
        ]
        page_two = [
            {
                "page": 2,
                "pages": 2,
                "total": 4,
                "lastupdated": "2026-11-11",
            },
            [
                observation("2019", 15.0),
                observation("unknown", 1.0),
            ],
        ]
        responses = [
            api_response(indicator_metadata_response()),
            api_response(page_one),
            api_response(page_two),
        ]

        with patch(
            "roadintel.adapters.http.urlopen",
            side_effect=responses,
        ) as mocked_urlopen:
            result = fetch_kenya_road_mortality_indicator(self.root / "output")

        self.assertEqual(
            (
                result.input_record_count,
                result.accepted_record_count,
                result.rejected_record_count,
            ),
            (4, 2, 2),
        )
        self.assertEqual(mocked_urlopen.call_count, 3)
        observation_urls = [
            urlparse(call.args[0].full_url)
            for call in mocked_urlopen.call_args_list[1:]
        ]
        self.assertTrue(
            all(
                parse_qs(url.query)["page"] == [str(index)]
                for index, url in enumerate(observation_urls, 1)
            )
        )
        self.assertTrue(
            all(
                INDICATOR_CODE in url.path and "/country/KEN/" in url.path
                for url in observation_urls
            )
        )

        with (result.staging_directory / "records.csv").open(
            encoding="utf-8-sig", newline=""
        ) as csv_file:
            rows = list(csv.DictReader(csv_file))
        self.assertEqual(rows[0]["indicator_code"], INDICATOR_CODE)
        self.assertEqual(rows[0]["country_iso3"], "KEN")
        self.assertEqual(rows[0]["country_name"], "Kenya")
        self.assertEqual(rows[0]["observation_year"], "2025")
        self.assertEqual(rows[0]["value"], "")
        self.assertEqual(rows[0]["value_is_missing"], "True")
        self.assertEqual(rows[0]["api_source_id"], "2")
        self.assertEqual(rows[0]["api_source_name"], "World Development Indicators")
        self.assertEqual(rows[0]["source_organization"], "Synthetic test organization")
        self.assertEqual(rows[0]["unit"], "")
        self.assertIsNone(json.loads(rows[0]["raw_observation"])["value"])
        self.assertNotIn("crash_datetime", rows[0])
        self.assertNotIn("latitude", rows[0])

        with (result.staging_directory / "rejected.csv").open(
            encoding="utf-8-sig", newline=""
        ) as csv_file:
            rejected = list(csv.DictReader(csv_file))
        self.assertIn("duplicate", rejected[0]["rejection_reason"])
        self.assertIn("four-digit", rejected[1]["rejection_reason"])

        manifest_path = result.staging_directory / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        raw_directory = self.root / "output" / "raw" / "worldbank_indicators" / result.run_id
        self.assertEqual(manifest["data_domain"], "national_indicator")
        self.assertEqual(manifest["dataset_identifier"], INDICATOR_CODE)
        self.assertEqual(manifest["dataset_version"], "2026-11-11")
        self.assertEqual(manifest["country_iso3"], "KEN")
        self.assertEqual(manifest["page_count"], 2)
        self.assertEqual(manifest["accepted_record_count"], 2)
        self.assertEqual(manifest["rejected_record_count"], 2)
        self.assertEqual(manifest["acquisition_status"], "complete")
        self.assertTrue(manifest["is_complete"])
        self.assertEqual(manifest["expected_record_count"], 4)
        self.assertEqual(manifest["downloaded_record_count"], 4)
        self.assertEqual(len(manifest["raw_artifacts"]), 3)
        self.assertEqual(len(manifest["source_urls"]), 3)
        self.assertEqual(
            manifest["http_responses"][0]["http_status"],
            200,
        )
        self.assertEqual(
            manifest["http_responses"][0]["response_headers"]["etag"],
            '"synthetic-fixture"',
        )
        self.assertTrue(manifest["http_responses"][0]["retrieved_at_utc"])
        self.assertTrue((raw_directory / "observations_page_002.json").is_file())
        self.assertEqual(
            manifest["raw_artifacts"][0]["sha256"],
            hashlib.sha256((raw_directory / "indicator_metadata.json").read_bytes()).hexdigest(),
        )

    def test_rejects_non_numeric_values_and_wrong_country_or_indicator(self) -> None:
        invalid_value = observation("2018", 1.0)
        invalid_value["value"] = "not-a-number"
        missing_value = observation("2015", 1.0)
        del missing_value["value"]
        payload = [
            {"page": 1, "pages": 1, "total": 4, "lastupdated": "2026-11-11"},
            [
                invalid_value,
                missing_value,
                observation("2017", 1.0, country_iso3="UGA"),
                observation("2016", 1.0, indicator_code="OTHER"),
            ],
        ]
        with patch(
            "roadintel.adapters.http.urlopen",
            side_effect=[
                api_response(indicator_metadata_response()),
                api_response(payload),
            ],
        ):
            result = fetch_kenya_road_mortality_indicator(self.root / "output")

        self.assertEqual(result.accepted_record_count, 0)
        self.assertEqual(result.rejected_record_count, 4)
        rejected_text = (result.staging_directory / "rejected.csv").read_text(
            encoding="utf-8-sig"
        )
        self.assertIn("finite number or null", rejected_text)
        self.assertIn("value field is missing", rejected_text)
        self.assertIn("country ISO3", rejected_text)
        self.assertIn("indicator code", rejected_text)

    def test_incomplete_pagination_never_emits_a_complete_run(self) -> None:
        first_page = [
            {"page": 1, "pages": 2, "total": 2, "lastupdated": "2026-11-11"},
            [observation("2020", 1.0)],
        ]
        second_page = [
            {"page": 2, "pages": 2, "total": 2, "lastupdated": "2026-11-11"},
            [],
        ]
        output_root = self.root / "output"
        with patch(
            "roadintel.adapters.http.urlopen",
            side_effect=[
                api_response(indicator_metadata_response()),
                api_response(first_page),
                api_response(second_page),
            ],
        ):
            with self.assertRaisesRegex(ValueError, "does not match pagination"):
                fetch_kenya_road_mortality_indicator(output_root)

        self.assertFalse((output_root / "staging").exists())
        self.assertFalse((output_root / "raw").exists())


if __name__ == "__main__":
    unittest.main()
