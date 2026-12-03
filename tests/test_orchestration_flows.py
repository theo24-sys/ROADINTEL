from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

from prefect.client.schemas.schedules import CronSchedule
from roadintel.adapters.http import HttpRequestError, RetryableHttpRequestError
from roadintel.loaders.world_bank_indicator import PostgresLoadError
from roadintel.orchestration import flows


class FailedState:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def result(self) -> None:
        raise self.error


class PrefectFlowTests(unittest.TestCase):
    def test_indicator_flow_passes_acquired_manifest_to_loader(self) -> None:
        with (
            patch.object(
                flows,
                "fetch_worldbank_indicator_task",
                return_value="data/staging/indicator/manifest.json",
            ) as fetch,
            patch.object(
                flows,
                "load_worldbank_indicator_task",
                return_value={"rows_upserted": 2},
            ) as load,
        ):
            result = flows.worldbank_indicator_flow.fn("data")

        self.assertEqual(result, {"rows_upserted": 2})
        fetch.assert_called_once_with("data")
        load.assert_called_once_with("data/staging/indicator/manifest.json")

    def test_osm_flow_keeps_explicit_bbox_and_source_provider(self) -> None:
        with (
            patch.object(
                flows,
                "fetch_osm_roads_task",
                return_value="data/staging/osm/manifest.json",
            ) as fetch,
            patch.object(
                flows,
                "load_osm_roads_task",
                return_value={"rows_upserted": 1},
            ) as load,
        ):
            flows.osm_roads_flow.fn("-1.29,36.82,-1.28,36.83", "data", "osm-api")

        fetch.assert_called_once_with("-1.29,36.82,-1.28,36.83", "data", "osm-api")
        load.assert_called_once_with("data/staging/osm/manifest.json")

    def test_licensed_flow_loads_only_the_aggregate_manifest(self) -> None:
        with (
            patch.object(
                flows,
                "aggregate_worldbank_crash_coverage_task",
                return_value="data/staging/coverage/manifest.json",
            ) as aggregate,
            patch.object(
                flows,
                "load_worldbank_crash_coverage_task",
                return_value={"aggregate_rows_upserted": 12},
            ) as load,
        ):
            result = flows.worldbank_crash_coverage_flow.fn(
                "local-source.csv",
                "algorithmcode",
                "data",
            )

        self.assertEqual(result, {"aggregate_rows_upserted": 12})
        aggregate.assert_called_once_with("local-source.csv", "algorithmcode", "data")
        load.assert_called_once_with("data/staging/coverage/manifest.json")

    def test_retry_conditions_limit_retries_to_transient_or_database_errors(self) -> None:
        self.assertTrue(
            flows._retry_http_failure(
                Mock(),
                Mock(),
                FailedState(RetryableHttpRequestError("temporary network failure")),
            )
        )
        self.assertFalse(
            flows._retry_http_failure(
                Mock(),
                Mock(),
                FailedState(ValueError("invalid input")),
            )
        )
        self.assertFalse(
            flows._retry_http_failure(
                Mock(),
                Mock(),
                FailedState(HttpRequestError("permanent HTTP error")),
            )
        )
        self.assertTrue(
            flows._retry_database_failure(
                Mock(),
                Mock(),
                FailedState(PostgresLoadError("temporary database failure")),
            )
        )
        self.assertFalse(
            flows._retry_database_failure(
                Mock(),
                Mock(),
                FailedState(ValueError("invalid manifest")),
            )
        )

    def test_monthly_schedule_uses_nairobi_timezone(self) -> None:
        with patch.object(flows.worldbank_indicator_flow, "serve") as serve:
            flows.serve_worldbank_indicator_schedule()

        kwargs = serve.call_args.kwargs
        self.assertEqual(kwargs["name"], "worldbank-indicator-monthly")
        self.assertEqual(kwargs["parameters"], {"output_root": "data"})
        self.assertIsInstance(kwargs["schedule"], CronSchedule)
        self.assertEqual(kwargs["schedule"].cron, "0 6 1 * *")
        self.assertEqual(kwargs["schedule"].timezone, "Africa/Nairobi")


if __name__ == "__main__":
    unittest.main()
