from __future__ import annotations

import csv
import hashlib
import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.utils.datetime import to_excel

from roadintel.adapters.hdx_kenya_accidents import (
    DATASET_IDENTIFIER,
    HdxWorkbookError,
    stage_hdx_kenya_accidents,
)


class HdxKenyaAccidentsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.input_path = self.root / "kenya-accidents-database.xlsx"

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def create_workbook(self) -> None:
        workbook = Workbook()
        sheet_2016 = workbook.active
        sheet_2016.title = "2016"
        sheet_2016.append(
            [
                "TIME 24 HOURS",
                "COUNTY",
                "Date DD/MM/YYYY",
                "NAME OF VICTIM",
                "BRIEF ACCIDENT DETAILS",
            ]
        )
        sheet_2016.append(
            [
                "08:30",
                "Nairobi",
                datetime(2016, 4, 1),
                "Synthetic Name A",
                "Synthetic narrative",
            ]
        )
        sheet_2016.append(
            [
                "08:30",
                "Nairobi",
                datetime(2016, 4, 1),
                "Synthetic Name B",
                "Synthetic narrative",
            ]
        )
        sheet_2016.append(["09:00", "Nairobi", "31/02/2016", "Synthetic Name C", ""])
        sheet_2016.append(["09:00", None, datetime(2016, 4, 3), "Synthetic Name D", ""])
        sheet_2016.append([None, None, None, "Ignored synthetic name", ""])

        sheet_2017 = workbook.create_sheet("2017")
        sheet_2017.append(["Date DD/MM/YYYY", "COUNTY", "VICTIM", "NO."])
        sheet_2017.append(
            [
                to_excel(date(2017, 2, 22), workbook.epoch),
                "Mombasa",
                "Synthetic",
                1,
            ]
        )
        workbook.save(self.input_path)
        workbook.close()

    def test_maps_differing_sheet_layouts_and_outputs_only_annual_row_counts(self) -> None:
        self.create_workbook()

        result = stage_hdx_kenya_accidents(
            self.input_path,
            self.root / "output",
            acquisition_timestamp_utc="2026-12-03T10:00:00+03:00",
        )

        self.assertEqual(
            (
                result.input_record_count,
                result.accepted_record_count,
                result.rejected_record_count,
                result.ignored_blank_row_count,
            ),
            (5, 3, 2, 1),
        )
        with (result.staging_directory / "year_counts.csv").open(
            encoding="utf-8-sig",
            newline="",
        ) as output_file:
            rows = list(csv.DictReader(output_file))
        self.assertEqual(
            [(row["observation_year"], row["source_record_count"]) for row in rows],
            [("2016", "2"), ("2017", "1")],
        )
        output_text = "\n".join(
            path.read_text(encoding="utf-8-sig")
            for path in result.staging_directory.iterdir()
            if path.is_file()
        )
        self.assertNotIn("Synthetic Name", output_text)
        self.assertNotIn("Synthetic narrative", output_text)
        self.assertNotIn("08:30", output_text)

    def test_manifest_records_source_hash_provenance_and_privacy_minimization(self) -> None:
        self.create_workbook()

        result = stage_hdx_kenya_accidents(
            self.input_path,
            self.root / "output",
            acquisition_timestamp_utc="2026-12-03T10:00:00+03:00",
        )

        manifest = json.loads(
            (result.staging_directory / "manifest.json").read_text(encoding="utf-8")
        )
        self.assertEqual(manifest["dataset_identifier"], DATASET_IDENTIFIER)
        self.assertEqual(
            manifest["source_file_sha256"],
            hashlib.sha256(self.input_path.read_bytes()).hexdigest(),
        )
        self.assertEqual(manifest["accepted_record_count"], 3)
        self.assertEqual(manifest["rejected_record_count"], 2)
        self.assertEqual(manifest["acquisition_timestamp_utc"], "2026-12-03T07:00:00+00:00")
        self.assertFalse(manifest["source_file_retained"])
        self.assertIn("not verified", manifest["source_identifier_status"])
        self.assertFalse((result.staging_directory / "raw.xlsx").exists())

    def test_rejects_unverified_header_layout_before_creating_staging_output(self) -> None:
        workbook = Workbook()
        sheet = workbook.active
        sheet.append(["COUNTY", "ACCIDENT DATE"])
        sheet.append(["Nairobi", date(2016, 4, 1)])
        workbook.save(self.input_path)
        workbook.close()

        output_root = self.root / "output"
        with self.assertRaisesRegex(HdxWorkbookError, "verified COUNTY"):
            stage_hdx_kenya_accidents(self.input_path, output_root)

        self.assertFalse((output_root / "staging").exists())

    def test_requires_timezone_for_acquisition_timestamp(self) -> None:
        self.create_workbook()

        with self.assertRaisesRegex(ValueError, "must include a timezone"):
            stage_hdx_kenya_accidents(
                self.input_path,
                self.root / "output",
                acquisition_timestamp_utc="2026-12-03T10:00:00",
            )

        self.assertFalse((self.root / "output" / "staging").exists())


if __name__ == "__main__":
    unittest.main()
