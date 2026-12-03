from __future__ import annotations

import csv
import hashlib
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from roadintel import __version__
from roadintel.pipeline import (
    CANONICAL_SCHEMA_VERSION,
    InputSchemaError,
    SourceProvenance,
    run_pipeline,
)


class PipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.input_path = self.root / "crashes.csv"

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def write_input(self, content: str) -> None:
        self.input_path.write_text(content, encoding="utf-8")

    def test_curates_valid_row_and_quarantines_invalid_and_duplicate_rows(self) -> None:
        self.write_input(
            "source_id,crash_datetime,latitude,longitude,severity,county,road_name,source\n"
            "A1,2024-06-12T08:30:00+03:00,-1.2864,36.8172,fatal,Nairobi,A2,fixture\n"
            "A2,not-a-date,-1.2,36.8,serious,Nairobi,A2,fixture\n"
            "A1,2024-06-13T08:30:00,-1.2,36.8,slight,Nairobi,A2,fixture\n"
        )

        result = run_pipeline(self.input_path, self.root / "output")

        self.assertEqual((result.input_rows, result.curated_rows, result.quarantined_rows), (3, 1, 2))
        curated_path = result.output_directory / "curated.csv"
        with curated_path.open(encoding="utf-8-sig", newline="") as curated_file:
            curated_rows = list(csv.DictReader(curated_file))
        self.assertEqual(curated_rows[0]["crash_datetime"], "2024-06-12T05:30:00+00:00")
        self.assertEqual(curated_rows[0]["source"], "fixture")

        with (result.output_directory / "quarantine.csv").open(
            encoding="utf-8-sig", newline=""
        ) as quarantine_file:
            quarantine_rows = list(csv.DictReader(quarantine_file))
        self.assertIn("valid ISO-8601", quarantine_rows[0]["errors"])
        self.assertIn("duplicate source_id", quarantine_rows[1]["errors"])

        manifest = json.loads((result.output_directory / "manifest.json").read_text())
        self.assertEqual(manifest["input_rows"], 3)
        self.assertTrue(Path(manifest["raw_snapshot"]).is_file())
        self.assertEqual(Path(manifest["raw_snapshot"]).read_bytes(), self.input_path.read_bytes())

    def test_rejects_missing_required_headers(self) -> None:
        self.write_input("source_id,latitude,longitude\nA1,-1.2,36.8\n")

        with self.assertRaises(InputSchemaError):
            run_pipeline(self.input_path, self.root / "output")

        self.assertFalse((self.root / "output" / "raw").exists())

    def test_quarantines_non_finite_and_out_of_bounds_coordinates(self) -> None:
        self.write_input(
            "source_id,crash_datetime,latitude,longitude\n"
            "A1,2024-06-12T08:30:00,NaN,36.8\n"
            "A2,2024-06-12T08:30:00,-1.2,50\n"
        )

        result = run_pipeline(self.input_path, self.root / "output")

        self.assertEqual(result.curated_rows, 0)
        self.assertEqual(result.quarantined_rows, 2)
        errors = (result.output_directory / "quarantine.csv").read_text(encoding="utf-8-sig")
        self.assertIn("latitude must be finite", errors)
        self.assertIn("longitude is outside", errors)

    def test_manifest_records_source_provenance_and_record_counts(self) -> None:
        self.write_input(
            "source_id,crash_datetime,latitude,longitude\n"
            "SYN-001,2024-06-12T08:30:00+03:00,-1.2,36.8\n"
        )
        provenance = SourceProvenance(
            source_name="synthetic_test_fixture",
            dataset_identifier="synthetic-only-not-world-bank",
            dataset_version="synthetic-v1",
        )

        result = run_pipeline(self.input_path, self.root / "output", provenance)

        manifest = json.loads((result.output_directory / "manifest.json").read_text())
        self.assertEqual(manifest["source_name"], "synthetic_test_fixture")
        self.assertEqual(
            manifest["dataset_identifier"], "synthetic-only-not-world-bank"
        )
        self.assertEqual(
            manifest["source_file_sha256"],
            hashlib.sha256(self.input_path.read_bytes()).hexdigest(),
        )
        self.assertEqual(manifest["schema_version"], CANONICAL_SCHEMA_VERSION)
        self.assertEqual(manifest["pipeline_version"], __version__)
        self.assertEqual(manifest["accepted_record_count"], 1)
        self.assertEqual(manifest["rejected_record_count"], 0)
        self.assertIsNotNone(datetime.fromisoformat(manifest["acquisition_timestamp_utc"]))

    def test_checked_in_example_manifest_matches_synthetic_fixture(self) -> None:
        project_root = Path(__file__).resolve().parents[1]
        fixture_path = project_root / "data" / "sample" / "reported_crashes.csv"
        manifest_path = (
            project_root / "examples" / "manifests" / "synthetic-fixture.json"
        )

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

        self.assertTrue(manifest["example_only"])
        self.assertEqual(
            manifest["source_file_sha256"],
            hashlib.sha256(fixture_path.read_bytes()).hexdigest(),
        )
        self.assertEqual(manifest["dataset_identifier"], "synthetic-only-not-world-bank")
        self.assertEqual(manifest["accepted_record_count"], 3)
        self.assertEqual(manifest["rejected_record_count"], 0)


if __name__ == "__main__":
    unittest.main()
