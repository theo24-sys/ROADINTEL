from __future__ import annotations

import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import psycopg

from roadintel.adapters.worldbank_kenya_crash_coverage import (
    SOURCE_COLUMNS,
    summarize_worldbank_kenya_crashes,
)
from roadintel.loaders.worldbank_kenya_crash_coverage import (
    CrashCoverageLoadError,
    CrashCoveragePostgresLoadError,
    load_crash_coverage_manifest,
)


class FakeCursor:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.query: str | None = None
        self.parameters: list[tuple[object, ...]] = []

    def __enter__(self) -> "FakeCursor":
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> bool:
        return False

    def executemany(self, query: str, parameters: list[tuple[object, ...]]) -> None:
        self.query = query
        self.parameters = parameters
        if self.error is not None:
            raise self.error


class FakeConnection:
    def __init__(self, cursor: FakeCursor) -> None:
        self.fake_cursor = cursor
        self.committed = False
        self.rolled_back = False

    def __enter__(self) -> "FakeConnection":
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> bool:
        self.committed = exc_type is None
        self.rolled_back = exc_type is not None
        return False

    def cursor(self) -> FakeCursor:
        return self.fake_cursor


def build_coverage_run(root: Path) -> Path:
    input_path = root / "synthetic-crashes.csv"
    rows = [
        {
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
        },
        {
            "crash_id": "SYNTHETIC-ID-2",
            "crash_datetime": "2021-06-07T08:09:10+03:00",
            "crash_date": "2021-06-07",
            "latitude": "-1.31",
            "longitude": "36.81",
            "n_crash_reports": "1",
            "contains_fatality_words": "0",
            "contains_pedestrian_words": "1",
            "contains_matatu_words": "0",
            "contains_motorcycle_words": "0",
        },
    ]
    with input_path.open("w", encoding="utf-8-sig", newline="") as source_file:
        writer = csv.DictWriter(source_file, fieldnames=SOURCE_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    result = summarize_worldbank_kenya_crashes(
        input_path,
        root / "output",
        "algorithmcode",
    )
    return result.staging_directory / "manifest.json"


class CrashCoverageLoaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.manifest_path = build_coverage_run(self.root)

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_upserts_verified_annual_aggregates_only(self) -> None:
        cursor = FakeCursor()
        connection = FakeConnection(cursor)

        result = load_crash_coverage_manifest(
            self.manifest_path,
            "postgresql://local-test/roadintel",
            connect=lambda _: connection,
        )

        self.assertEqual(result.rows_upserted, 2)
        self.assertIn("ON CONFLICT", cursor.query)
        self.assertNotIn("crash_id", cursor.query)
        self.assertNotIn("latitude", cursor.query)
        self.assertEqual(
            [row[1:4] for row in cursor.parameters],
            [("algorithmcode", 2020, 1), ("algorithmcode", 2021, 1)],
        )
        self.assertEqual(cursor.parameters[0][4], "synthetic-crashes.csv")
        self.assertEqual(
            cursor.parameters[0][5],
            hashlib.sha256(
                (self.root / "synthetic-crashes.csv").read_bytes()
            ).hexdigest(),
        )
        self.assertTrue(connection.committed)
        self.assertFalse(connection.rolled_back)

    def test_modified_aggregate_is_refused_before_database_connection(self) -> None:
        manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        aggregate_path = self.manifest_path.parent / "year_counts.csv"
        aggregate_path.write_bytes(aggregate_path.read_bytes().replace(b",1", b",9", 1))
        connect = Mock()

        with self.assertRaisesRegex(CrashCoverageLoadError, "hash does not match"):
            load_crash_coverage_manifest(
                self.manifest_path,
                "postgresql://localhost/roadintel",
                connect=connect,
            )

        self.assertEqual(manifest["accepted_record_count"], 2)
        connect.assert_not_called()

    def test_yearly_counts_must_reconcile_to_manifest_before_connecting(self) -> None:
        manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        manifest["input_record_count"] = 3
        manifest["accepted_record_count"] = 3
        manifest["rejected_record_count"] = 0
        self.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        connect = Mock()

        with self.assertRaisesRegex(CrashCoverageLoadError, "do not sum"):
            load_crash_coverage_manifest(
                self.manifest_path,
                "postgresql://localhost/roadintel",
                connect=connect,
            )

        connect.assert_not_called()

    def test_rejects_row_level_manifest_before_database_connection(self) -> None:
        manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        manifest["source_row_level_data_written"] = True
        self.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        connect = Mock()

        with self.assertRaisesRegex(CrashCoverageLoadError, "row-level data"):
            load_crash_coverage_manifest(
                self.manifest_path,
                "postgresql://localhost/roadintel",
                connect=connect,
            )

        connect.assert_not_called()

    def test_database_error_rolls_back_and_is_reported(self) -> None:
        cursor = FakeCursor(error=psycopg.OperationalError("synthetic database failure"))
        connection = FakeConnection(cursor)

        with self.assertRaisesRegex(
            CrashCoveragePostgresLoadError,
            "transaction was rolled back",
        ):
            load_crash_coverage_manifest(
                self.manifest_path,
                "postgresql://localhost/roadintel",
                connect=lambda _: connection,
            )

        self.assertTrue(connection.rolled_back)
        self.assertFalse(connection.committed)


if __name__ == "__main__":
    unittest.main()
