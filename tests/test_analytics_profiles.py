from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from roadintel.analytics.profiles import (
    available_crash_coverage_variants,
    latest_crash_coverage,
    latest_crash_coverage_summary,
    latest_indicator_observations,
    latest_indicator_run_summary,
    marts_schema,
    osm_highway_distribution,
    osm_inventory_runs,
    osm_run_quality_summary,
    osm_road_features,
)


class FakeCursor:
    def __init__(self, rows: list[dict[str, object]]) -> None:
        self.rows = rows

    def fetchall(self) -> list[dict[str, object]]:
        return self.rows


class FakeConnection:
    def __init__(self, rows: list[dict[str, object]] | None = None) -> None:
        self.rows = rows or []
        self.query: str | None = None
        self.parameters: tuple[object, ...] = ()

    def execute(
        self,
        query: str,
        parameters: tuple[object, ...] = (),
    ) -> FakeCursor:
        self.query = str(query)
        self.parameters = parameters
        return FakeCursor(self.rows)


class SourceProfileTests(unittest.TestCase):
    def test_schema_name_is_validated_before_sql_interpolation(self) -> None:
        with patch.dict(os.environ, {"ROADINTEL_MARTS_SCHEMA": "safe_schema"}):
            self.assertEqual(marts_schema(), "safe_schema")
        with patch.dict(
            os.environ,
            {"ROADINTEL_MARTS_SCHEMA": 'x"; DROP SCHEMA public;--'},
        ):
            with self.assertRaisesRegex(ValueError, "PostgreSQL identifier"):
                marts_schema()

    def test_indicator_profile_reads_only_latest_indicator_snapshot(self) -> None:
        connection = FakeConnection(
            [{"observation_year": 2019, "indicator_value": 20.0}]
        )

        rows = latest_indicator_observations(connection)

        self.assertEqual(rows[0]["observation_year"], 2019)
        self.assertIn(
            '"public_roadintel_marts"."national_road_mortality_yearly"',
            connection.query,
        )
        self.assertNotIn(" join ", connection.query.casefold())

    def test_crash_coverage_is_selected_for_one_variant_only(self) -> None:
        connection = FakeConnection([{"source_variant": "manualcode"}])

        rows = latest_crash_coverage(connection, "manualcode")

        self.assertEqual(rows[0]["source_variant"], "manualcode")
        self.assertEqual(connection.parameters, ("manualcode", "manualcode"))
        self.assertIn('"crash_source_coverage_yearly"', connection.query)
        self.assertNotIn(" join ", connection.query.casefold())

    def test_latest_run_summaries_are_source_isolated_and_parameterized(self) -> None:
        indicator_connection = FakeConnection(
            [
                {
                    "run_id": "indicator-run",
                    "observation_count": 66,
                    "missing_count": 46,
                    "quality_issue_count": 0,
                }
            ]
        )
        coverage_connection = FakeConnection(
            [
                {
                    "run_id": "coverage-run",
                    "source_variant": "manualcode",
                    "accepted_source_row_count": 101,
                }
            ]
        )
        osm_connection = FakeConnection(
            [{"run_id": "osm-run", "way_count": 457, "geometry_issue_count": 0}]
        )

        indicator = latest_indicator_run_summary(indicator_connection)
        coverage = latest_crash_coverage_summary(
            coverage_connection,
            "manualcode",
        )
        osm = osm_run_quality_summary(osm_connection, "osm-run")

        self.assertEqual(indicator["observation_count"], 66)
        self.assertEqual(indicator["quality_issue_count"], 0)
        self.assertEqual(coverage["accepted_source_row_count"], 101)
        self.assertEqual(coverage_connection.parameters, ("manualcode", "manualcode"))
        self.assertEqual(osm["way_count"], 457)
        self.assertEqual(osm_connection.parameters, ("osm-run",))
        for connection, relation in (
            (indicator_connection, '"national_road_mortality_yearly"'),
            (coverage_connection, '"crash_source_coverage_yearly"'),
            (osm_connection, '"osm_road_segments"'),
        ):
            self.assertIn(relation, connection.query)
            self.assertNotIn(" join ", connection.query.casefold())

    def test_crash_summary_rejects_unknown_variant_before_query(self) -> None:
        connection = FakeConnection()

        with self.assertRaisesRegex(ValueError, "source_variant"):
            latest_crash_coverage_summary(connection, "unexpected")
        self.assertIsNone(connection.query)

    def test_unknown_crash_variant_fails_before_query(self) -> None:
        connection = FakeConnection()

        with self.assertRaisesRegex(ValueError, "source_variant"):
            latest_crash_coverage(connection, "unknown")
        self.assertIsNone(connection.query)

    def test_osm_inventory_and_tag_profiles_use_only_osm_mart(self) -> None:
        runs_connection = FakeConnection([{"run_id": "osm-run", "way_count": 13}])
        tags_connection = FakeConnection([{"highway": "residential", "way_count": 13}])
        paths_connection = FakeConnection(
            [
                {
                    "osm_way_id": 1,
                    "highway": "residential",
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[36.8, -1.2], [36.81, -1.21]],
                    },
                }
            ]
        )

        runs = osm_inventory_runs(runs_connection)
        distribution = osm_highway_distribution(tags_connection, "osm-run")
        paths = osm_road_features(paths_connection, "osm-run")

        self.assertEqual(runs[0]["way_count"], 13)
        self.assertEqual(distribution[0]["highway"], "residential")
        self.assertEqual(
            paths[0]["geometry"]["type"],
            "LineString",
        )
        self.assertEqual(
            paths[0]["geometry"]["coordinates"],
            [[36.8, -1.2], [36.81, -1.21]],
        )
        self.assertEqual(paths_connection.parameters, ("osm-run",))
        for query in (
            runs_connection.query,
            tags_connection.query,
            paths_connection.query,
        ):
            self.assertIn('"osm_road_segments"', query)
            self.assertNotIn(" join ", query.casefold())

    def test_available_variants_are_listed_without_aggregating_them(self) -> None:
        connection = FakeConnection(
            [{"source_variant": "algorithmcode"}, {"source_variant": "manualcode"}]
        )

        variants = available_crash_coverage_variants(connection)

        self.assertEqual(variants, ["algorithmcode", "manualcode"])
        self.assertIn("SELECT DISTINCT source_variant", connection.query)
        self.assertNotIn("SUM(", connection.query.upper())


if __name__ == "__main__":
    unittest.main()
