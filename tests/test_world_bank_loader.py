from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import psycopg

from roadintel.adapters.world_bank_indicator import (
    INDICATOR_CODE,
    fetch_kenya_road_mortality_indicator,
)
from roadintel.loaders.world_bank_indicator import (
    IndicatorLoadError,
    PostgresLoadError,
    load_indicator_manifest,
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


def build_indicator_run(root: Path) -> Path:
    metadata = [
        {"page": 1, "pages": 1, "total": 1},
        [
            {
                "id": INDICATOR_CODE,
                "name": "Synthetic annual mortality indicator",
                "source": {"id": "2", "value": "Synthetic source"},
                "sourceNote": "Synthetic test data.",
                "sourceOrganization": "Synthetic organization",
            }
        ],
    ]
    observations = [
        {
            "page": 1,
            "pages": 1,
            "total": 2,
            "lastupdated": "2026-11-11",
        },
        [
            {
                "indicator": {"id": INDICATOR_CODE, "value": "Synthetic indicator"},
                "country": {"id": "KE", "value": "Kenya"},
                "countryiso3code": "KEN",
                "date": "2020",
                "value": 12.5,
                "unit": "",
                "obs_status": "",
                "decimal": 1,
            },
            {
                "indicator": {"id": INDICATOR_CODE, "value": "Synthetic indicator"},
                "country": {"id": "KE", "value": "Kenya"},
                "countryiso3code": "KEN",
                "date": "2019",
                "value": None,
                "unit": "",
                "obs_status": "",
                "decimal": 1,
            },
        ],
    ]
    with patch(
        "roadintel.adapters.http.urlopen",
        side_effect=[api_response(metadata), api_response(observations)],
    ):
        result = fetch_kenya_road_mortality_indicator(root / "output")
    return result.staging_directory / "manifest.json"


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


class WorldBankLoaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.manifest_path = build_indicator_run(self.root)

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_upserts_verified_rows_and_commits_transaction(self) -> None:
        cursor = FakeCursor()
        connection = FakeConnection(cursor)
        connection_strings: list[str] = []

        def connect(connection_string: str) -> FakeConnection:
            connection_strings.append(connection_string)
            return connection

        result = load_indicator_manifest(
            self.manifest_path,
            "postgresql://local-test/roadintel",
            connect=connect,
        )

        self.assertEqual(result.rows_upserted, 2)
        self.assertEqual(len(cursor.parameters), 2)
        self.assertIn("ON CONFLICT", cursor.query)
        self.assertEqual(cursor.parameters[0][7], 12.5)
        self.assertEqual(cursor.parameters[1][7], None)
        self.assertEqual(cursor.parameters[1][8], True)
        self.assertEqual(connection_strings, ["postgresql://local-test/roadintel"])
        self.assertTrue(connection.committed)
        self.assertFalse(connection.rolled_back)

    def test_corrupted_raw_artifact_is_refused_before_connecting(self) -> None:
        manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        raw_path = Path(manifest["raw_artifacts"][0]["path"])
        body = bytearray(raw_path.read_bytes())
        body[0] ^= 1
        raw_path.write_bytes(body)
        connect = Mock()

        with self.assertRaisesRegex(IndicatorLoadError, "hash mismatch"):
            load_indicator_manifest(
                self.manifest_path,
                "postgresql://localhost/roadintel",
                connect=connect,
            )

        connect.assert_not_called()

    def test_incomplete_acquisition_is_refused_before_connecting(self) -> None:
        manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        manifest["is_complete"] = False
        self.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        connect = Mock()

        with self.assertRaisesRegex(IndicatorLoadError, "incomplete"):
            load_indicator_manifest(
                self.manifest_path,
                "postgresql://localhost/roadintel",
                connect=connect,
            )

        connect.assert_not_called()

    def test_database_error_rolls_back_and_is_reported(self) -> None:
        cursor = FakeCursor(error=psycopg.OperationalError("synthetic database failure"))
        connection = FakeConnection(cursor)

        with self.assertRaisesRegex(PostgresLoadError, "transaction was rolled back"):
            load_indicator_manifest(
                self.manifest_path,
                "postgresql://localhost/roadintel",
                connect=lambda _: connection,
            )

        self.assertTrue(connection.rolled_back)
        self.assertFalse(connection.committed)


if __name__ == "__main__":
    unittest.main()
