from __future__ import annotations

import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from roadintel.adapters.worldbank_kenya_crash_coverage import (
    DATASET_IDENTIFIER,
    SOURCE_COLUMNS,
    WorldBankCrashCsvError,
    summarize_worldbank_kenya_crashes,
)


class WorldBankKenyaCrashCoverageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.input_path = self.root / "synthetic-crashes.csv"

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def write_csv(self, rows: list[dict[str, str]]) -> None:
        with self.input_path.open("w", encoding="utf-8-sig", newline="") as output_file:
            writer = csv.DictWriter(output_file, fieldnames=SOURCE_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)

    @staticmethod
    def source_row(**overrides: str) -> dict[str, str]:
        row = {
            "crash_id": "SYNTHETIC-ID-1",
            "crash_datetime": "2020-01-02T03:04:05+03:00",
            "crash_date": "2020-01-02",
            "latitude": "-1.3",
            "longitude": "36.8",
            "n_crash_reports": "2",
            "contains_fatality_words": "0",
            "contains_pedestrian_words": "0",
            "contains_matatu_words": "1",
            "contains_motorcycle_words": "0",
        }
        row.update(overrides)
        return row

    def test_writes_only_yearly_source_row_aggregates(self) -> None:
        self.write_csv(
            [
                self.source_row(),
                self.source_row(
                    crash_id="SYNTHETIC-ID-2",
                    crash_datetime="2021-06-07T08:09:10",
                    crash_date="2021-06-07",
                ),
            ]
        )

        result = summarize_worldbank_kenya_crashes(
            self.input_path,
            self.root / "output",
            "algorithmcode",
        )

        self.assertEqual(
            (
                result.input_record_count,
                result.accepted_record_count,
                result.rejected_record_count,
            ),
            (2, 2, 0),
        )
        with (result.staging_directory / "year_counts.csv").open(
            encoding="utf-8-sig",
            newline="",
        ) as output_file:
            rows = list(csv.DictReader(output_file))
        self.assertEqual(
            [
                (row["source_variant"], row["observation_year"], row["source_record_count"])
                for row in rows
            ],
            [("algorithmcode", "2020", "1"), ("algorithmcode", "2021", "1")],
        )
        output_text = "\n".join(
            path.read_text(encoding="utf-8-sig")
            for path in result.staging_directory.iterdir()
            if path.is_file()
        )
        self.assertNotIn("SYNTHETIC-ID", output_text)
        self.assertNotIn("-1.3", output_text)
        self.assertNotIn("03:04:05", output_text)

    def test_rejects_missing_invalid_and_disagreeing_fields_as_aggregates(self) -> None:
        self.write_csv(
            [
                self.source_row(
                    crash_id="",
                    crash_date="",
                    latitude="91",
                ),
                self.source_row(
                    crash_id="SYNTHETIC-ID-2",
                    crash_datetime="2020-01-03T03:04:05",
                    crash_date="2020-01-02",
                    longitude="181",
                ),
            ]
        )

        result = summarize_worldbank_kenya_crashes(
            self.input_path,
            self.root / "output",
            "manualcode",
        )

        self.assertEqual(result.accepted_record_count, 0)
        self.assertEqual(result.rejected_record_count, 2)
        manifest = json.loads(
            (result.staging_directory / "manifest.json").read_text(encoding="utf-8")
        )
        self.assertEqual(manifest["rejection_reason_counts"]["missing_crash_id"], 1)
        self.assertEqual(manifest["rejection_reason_counts"]["missing_crash_date"], 1)
        self.assertEqual(manifest["rejection_reason_counts"]["invalid_coordinate"], 2)
        self.assertEqual(manifest["rejection_reason_counts"]["date_fields_disagree"], 1)
        self.assertEqual(manifest["validation_status"], "completed_with_rejections")
        with (result.staging_directory / "year_counts.csv").open(
            encoding="utf-8-sig",
            newline="",
        ) as output_file:
            self.assertEqual(list(csv.DictReader(output_file)), [])

    def test_duplicate_source_identifiers_are_counted_but_never_written(self) -> None:
        self.write_csv(
            [
                self.source_row(),
                self.source_row(
                    crash_datetime="2022-01-02T03:04:05",
                    crash_date="2022-01-02",
                ),
            ]
        )

        result = summarize_worldbank_kenya_crashes(
            self.input_path,
            self.root / "output",
            "algorithmcode",
        )

        self.assertEqual(result.accepted_record_count, 1)
        self.assertEqual(result.rejected_record_count, 1)
        manifest_text = (
            result.staging_directory / "manifest.json"
        ).read_text(encoding="utf-8")
        self.assertIn('"duplicate_crash_id": 1', manifest_text)
        self.assertNotIn("SYNTHETIC-ID-1", manifest_text)
        self.assertIn(DATASET_IDENTIFIER, manifest_text)

    def test_manifest_records_provenance_without_copying_microdata(self) -> None:
        self.write_csv([self.source_row()])

        result = summarize_worldbank_kenya_crashes(
            self.input_path,
            self.root / "output",
            "manualcode",
            acquisition_timestamp_utc="2026-12-03T10:00:00+03:00",
        )

        manifest = json.loads(
            (result.staging_directory / "manifest.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            manifest["source_file_sha256"],
            hashlib.sha256(self.input_path.read_bytes()).hexdigest(),
        )
        self.assertEqual(manifest["dataset_identifier"], DATASET_IDENTIFIER)
        self.assertEqual(manifest["source_variant"], "manualcode")
        self.assertEqual(
            manifest["acquisition_timestamp_utc"],
            "2026-12-03T07:00:00+00:00",
        )
        self.assertFalse(manifest["source_file_copied_to_output"])
        self.assertFalse(manifest["source_row_level_data_written"])
        self.assertFalse(manifest["source_identifiers_written"])
        aggregate_path = result.staging_directory / "year_counts.csv"
        self.assertEqual(
            manifest["output_file_size_bytes"],
            aggregate_path.stat().st_size,
        )
        self.assertEqual(
            manifest["output_file_sha256"],
            hashlib.sha256(aggregate_path.read_bytes()).hexdigest(),
        )
        self.assertIn("only the aggregate output may be loaded separately", manifest["aggregation_policy"])
        self.assertEqual(
            {path.name for path in result.staging_directory.iterdir()},
            {"year_counts.csv", "manifest.json"},
        )

    def test_rejects_unverified_schema_and_unknown_variant(self) -> None:
        self.input_path.write_text("crash_id,latitude\nx,-1\n", encoding="utf-8")

        with self.assertRaisesRegex(WorldBankCrashCsvError, "headers"):
            summarize_worldbank_kenya_crashes(
                self.input_path,
                self.root / "output",
                "algorithmcode",
            )
        with self.assertRaisesRegex(ValueError, "source_variant"):
            summarize_worldbank_kenya_crashes(
                self.input_path,
                self.root / "output",
                "combined",
            )
        self.assertFalse((self.root / "output" / "staging").exists())

    def test_requires_timezone_for_acquisition_timestamp(self) -> None:
        self.write_csv([self.source_row()])

        with self.assertRaisesRegex(ValueError, "must include a timezone"):
            summarize_worldbank_kenya_crashes(
                self.input_path,
                self.root / "output",
                "algorithmcode",
                acquisition_timestamp_utc="2026-12-03T10:00:00",
            )

        self.assertFalse((self.root / "output" / "staging").exists())


if __name__ == "__main__":
    unittest.main()
