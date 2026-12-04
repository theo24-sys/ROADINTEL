"""Streamlit presentation for separate-domain ROADINTEL profiles."""

from __future__ import annotations

import math
import os
from typing import Any, Callable

import altair as alt
import pandas as pd
import pydeck as pdk
import psycopg
import streamlit as st
from psycopg.rows import dict_row
from streamlit.errors import StreamlitSecretNotFoundError

from roadintel.analytics.profiles import (
    available_crash_coverage_variants,
    latest_crash_coverage,
    latest_crash_coverage_summary,
    latest_indicator_observations,
    latest_indicator_run_summary,
    marts_schema,
    osm_highway_distribution,
    osm_inventory_runs,
    osm_road_paths,
    osm_run_quality_summary,
)


def _setting(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is not None:
        return value

    try:
        value = st.secrets.get(name, default)
    except StreamlitSecretNotFoundError:
        return default
    return str(value) if value is not None else default


def _licensed_coverage_enabled() -> bool:
    value = (_setting("ROADINTEL_SHOW_LICENSED_COVERAGE", "false") or "")
    normalized = value.strip().casefold()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off", ""}:
        return False
    raise ValueError(
        "ROADINTEL_SHOW_LICENSED_COVERAGE must be a boolean value"
    )


def _indicator_chart(data: pd.DataFrame) -> alt.Chart:
    return (
        alt.Chart(data)
        .mark_circle(size=70)
        .encode(
            x=alt.X(
                "observation_year:O",
                sort="ascending",
                axis=alt.Axis(title="Year", labelAngle=-45),
            ),
            y=alt.Y(
                "indicator_value:Q",
                scale=alt.Scale(zero=False),
                axis=alt.Axis(title="Rate per 100,000 population"),
            ),
            tooltip=[
                alt.Tooltip("observation_year:O", title="Year"),
                alt.Tooltip(
                    "indicator_value:Q",
                    title="Rate",
                    format=".2f",
                ),
            ],
        )
        .properties(height=320)
    )


def _osm_road_style(highway: str) -> tuple[list[int], float]:
    if highway in {
        "motorway",
        "motorway_link",
        "trunk",
        "trunk_link",
        "primary",
        "primary_link",
    }:
        return [188, 87, 68, 225], 2.2
    if highway in {
        "secondary",
        "secondary_link",
        "tertiary",
        "tertiary_link",
    }:
        return [201, 143, 66, 205], 1.6
    if highway in {"residential", "living_street", "unclassified"}:
        return [57, 118, 153, 185], 1.15
    if highway in {
        "service",
        "track",
        "path",
        "footway",
        "pedestrian",
        "cycleway",
        "steps",
        "bridleway",
    }:
        return [123, 142, 153, 125], 0.8
    return [100, 119, 132, 150], 1.0


def _osm_road_layers(roads: list[dict[str, Any]]) -> list[pdk.Layer]:
    features_by_style: dict[
        tuple[tuple[int, ...], float],
        list[dict[str, Any]],
    ] = {}
    for road in roads:
        if road["coordinates"]:
            color, width = _osm_road_style(str(road["highway"]))
            feature = {
                "type": "Feature",
                "geometry": {
                    "type": "LineString",
                    "coordinates": road["coordinates"],
                },
                "properties": {
                    "osm_way_id": road["osm_way_id"],
                    "highway": road["highway"],
                },
            }
            features_by_style.setdefault((tuple(color), width), []).append(feature)

    return [
        pdk.Layer(
            "GeoJsonLayer",
            data={"type": "FeatureCollection", "features": features},
            get_line_color=list(color),
            get_line_width=width,
            line_width_units="pixels",
            line_width_min_pixels=1,
            filled=False,
            stroked=True,
            pickable=True,
            auto_highlight=True,
        )
        for (color, width), features in features_by_style.items()
    ]


def _load_profile(reader: Callable[[Any], Any]) -> Any | None:
    database_url = _setting("ROADINTEL_DATABASE_URL")
    if not database_url:
        st.error(
            "Set ROADINTEL_DATABASE_URL in the environment or Streamlit secrets."
        )
        return None

    try:
        with psycopg.connect(
            database_url,
            connect_timeout=5,
            row_factory=dict_row,
        ) as connection:
            connection.execute("SET TRANSACTION READ ONLY")
            return reader(connection)
    except (psycopg.Error, ValueError) as error:
        st.error(
            f"Could not load this source profile ({type(error).__name__}). "
            "Check the database connection, marts schema, and dbt build."
        )
        return None


def _render_indicator_profile() -> None:
    st.header("National road-mortality indicator")
    st.caption(
        "World Bank/WHO annual country-level mortality rate. "
        "This is not a crash count or a location-level measure."
    )
    rows = _load_profile(latest_indicator_observations)
    if rows is None:
        return
    if not rows:
        st.info("No national-indicator mart rows are available yet.")
        return

    observed = [
        row
        for row in rows
        if not row["value_is_missing"] and row["indicator_value"] is not None
    ]
    missing_count = sum(
        row["value_is_missing"] or row["indicator_value"] is None for row in rows
    )
    latest = observed[-1] if observed else None
    first_column, second_column, third_column = st.columns(3)
    first_column.metric(
        "Latest observed year",
        str(latest["observation_year"]) if latest else "Unavailable",
    )
    second_column.metric(
        "Latest source value",
        f"{float(latest['indicator_value']):.2f}" if latest else "Unavailable",
        help="The indicator is defined per 100,000 population; the source unit field is preserved as returned.",
    )
    third_column.metric("Missing annual observations", f"{missing_count} / {len(rows)}")

    if observed:
        chart = pd.DataFrame(
            [
                {
                    "observation_year": str(row["observation_year"]),
                    "indicator_value": float(row["indicator_value"]),
                }
                for row in observed
            ]
        )
        st.altair_chart(_indicator_chart(chart), width="stretch")
        st.caption(
            "Points show observed values only. Missing years are not filled, "
            "interpolated, or changed to zero."
        )
    else:
        st.info("The selected run contains no non-missing observations to plot.")

    table = pd.DataFrame(
        [
            {
                "Year": row["observation_year"],
                "Value": row["indicator_value"],
                "Value missing": row["value_is_missing"],
                "Source unit": row["unit"] or "(blank in source)",
                "API last updated": row["api_last_updated"],
            }
            for row in rows
        ]
    )
    st.dataframe(table, hide_index=True, width="stretch")
    st.caption(
        "Source: World Bank World Development Indicators, series "
        "`SH.STA.TRAF.P5`; stated source organization: WHO Global Health Observatory."
    )


def _render_crash_coverage_profile() -> None:
    st.header("Licensed-source coverage")
    st.caption(
        "This panel reports annual accepted CSV source-row coverage only. "
        "It does not report verified crashes, casualties, or fatalities."
    )
    variants = _load_profile(available_crash_coverage_variants)
    if variants is None:
        return
    if not variants:
        st.info("No aggregate-only licensed-source coverage is available yet.")
        return

    source_variant = st.selectbox(
        "View one source variant",
        options=variants,
        help="Variants are displayed separately and are not compared or linked.",
    )
    rows = _load_profile(
        lambda connection: latest_crash_coverage(connection, source_variant)
    )
    if rows is None:
        return
    if not rows:
        st.info("No annual source-row coverage is available for this variant.")
        return

    source_rows = sum(int(row["source_record_count"]) for row in rows)
    first_column, second_column = st.columns(2)
    first_column.metric("Accepted source rows in selected run", f"{source_rows:,}")
    second_column.metric(
        "Years represented",
        f"{min(row['observation_year'] for row in rows)} to "
        f"{max(row['observation_year'] for row in rows)}",
    )
    chart = pd.DataFrame(
        [
            {
                "observation_year": row["observation_year"],
                "source_record_count": int(row["source_record_count"]),
            }
            for row in rows
        ]
    )
    st.bar_chart(
        chart,
        x="observation_year",
        y="source_record_count",
        height=320,
    )
    st.caption(
        f"Selected variant: `{source_variant}`. Counts are accepted source rows, "
        "not crash incidence or fatality statistics. Source files are not shown."
    )


def _render_osm_profile() -> None:
    st.header("OpenStreetMap road inventory")
    st.caption(
        "A bounded road-network snapshot for one explicit query area. "
        "It is not crash data, exposure, or a safety measure."
    )
    runs = _load_profile(osm_inventory_runs)
    if runs is None:
        return
    if not runs:
        st.info("No bounded OSM road inventory is available yet.")
        return

    runs_by_id = {str(run["run_id"]): run for run in runs}
    selected_run_id = st.selectbox(
        "Select an OSM extract",
        options=list(runs_by_id),
        format_func=lambda run_id: (
            f"{runs_by_id[run_id]['retrieved_at']} | "
            f"{runs_by_id[run_id]['way_count']} ways"
        ),
    )
    selected_run = runs_by_id[selected_run_id]
    first_column, second_column = st.columns(2)
    first_column.metric("Highway ways in this extract", f"{selected_run['way_count']:,}")
    second_column.metric(
        "Query bounding box (S, W, N, E)",
        ", ".join(
            f"{float(selected_run[key]):.5f}"
            for key in ("bbox_south", "bbox_west", "bbox_north", "bbox_east")
        ),
    )

    roads = _load_profile(
        lambda connection: osm_road_paths(
            connection,
            str(selected_run["run_id"]),
        )
    )
    if roads is None:
        return
    if roads:
        south = float(selected_run["bbox_south"])
        west = float(selected_run["bbox_west"])
        north = float(selected_run["bbox_north"])
        east = float(selected_run["bbox_east"])
        span = max(north - south, east - west)
        zoom = min(18.0, max(8.0, math.log2(360.0 / span) - 1.0))
        deck = pdk.Deck(
            layers=_osm_road_layers(roads),
            initial_view_state=pdk.ViewState(
                latitude=(south + north) / 2,
                longitude=(west + east) / 2,
                zoom=zoom,
            ),
            map_style="https://basemaps.cartocdn.com/gl/positron-gl-style/style.json",
            tooltip={
                "text": "OSM way: {properties.osm_way_id}\n"
                "Highway: {properties.highway}"
            },
        )
        st.caption(
            "Road geometries from the selected OSM extract. This is a road "
            "inventory map, not a crash or hotspot map."
        )
        st.caption(
            "Line color and width group OSM highway classes only: red for major "
            "routes, amber for secondary/tertiary, slate for local streets, and "
            "pale gray for service roads and paths. Styling does not encode risk."
        )
        st.pydeck_chart(deck, height=450, width="stretch")
    else:
        st.info("No OSM road geometries are available for this extract.")

    distribution = _load_profile(
        lambda connection: osm_highway_distribution(
            connection,
            str(selected_run["run_id"]),
        )
    )
    if distribution is None:
        return
    if distribution:
        chart = pd.DataFrame(
            [
                {"highway": row["highway"], "way_count": int(row["way_count"])}
                for row in distribution
            ]
        )
        st.bar_chart(chart, x="highway", y="way_count", height=320)

    st.caption(
        "Basemap: CARTO Positron. Road data © OpenStreetMap contributors; "
        "licensed under ODbL 1.0. "
        "Ways are summarized only within their selected OSM extract."
    )


def _render_sources_and_quality(show_licensed_coverage: bool) -> None:
    st.header("Data sources and coverage")
    st.caption(
        "Coverage describes data loaded into ROADINTEL, not completeness of "
        "the source or national coverage."
    )

    indicator = _load_profile(latest_indicator_run_summary)
    osm_runs = _load_profile(osm_inventory_runs)
    latest_osm_run = osm_runs[0] if osm_runs else None
    osm_quality = (
        _load_profile(
            lambda connection: osm_run_quality_summary(
                connection,
                str(latest_osm_run["run_id"]),
            )
        )
        if latest_osm_run
        else None
    )

    coverage_summaries: list[dict[str, Any]] = []
    coverage_query_failed = False
    if show_licensed_coverage:
        variants = _load_profile(available_crash_coverage_variants)
        if variants is None:
            coverage_query_failed = True
        elif variants:
            for source_variant in variants:
                summary = _load_profile(
                    lambda connection, variant=source_variant: (
                        latest_crash_coverage_summary(connection, variant)
                    )
                )
                if summary:
                    coverage_summaries.append(summary)
                else:
                    coverage_query_failed = True

    indicator_coverage = (
        f"{indicator['first_year']}–{indicator['last_year']}; "
        f"{indicator['observation_count']} annual observations "
        f"({indicator['observed_count']} observed, "
        f"{indicator['missing_count']} missing)"
        if indicator
        else "No loaded run"
    )
    osm_coverage = (
        f"{latest_osm_run['way_count']} ways; bbox "
        f"{float(latest_osm_run['bbox_south']):.4f}, "
        f"{float(latest_osm_run['bbox_west']):.4f}, "
        f"{float(latest_osm_run['bbox_north']):.4f}, "
        f"{float(latest_osm_run['bbox_east']):.4f}"
        if latest_osm_run
        else "No loaded run"
    )
    source_rows = [
        {
            "Source": "World Bank / WHO road-mortality indicator",
            "Geographic / temporal scope": "Kenya; annual country-level observations",
            "Loaded coverage": indicator_coverage,
            "Interpretation": "A national rate, not crash counts or locations.",
        },
        {
            "Source": "OpenStreetMap",
            "Geographic / temporal scope": "Explicit, bounded query area",
            "Loaded coverage": osm_coverage,
            "Interpretation": "Road inventory only; not crash exposure or risk.",
        },
    ]
    if show_licensed_coverage:
        if coverage_summaries:
            for summary in coverage_summaries:
                source_rows.append(
                    {
                        "Source": (
                            "Licensed World Bank crash source — "
                            f"{summary['source_variant']}"
                        ),
                        "Geographic / temporal scope": "Kenya; annual aggregates",
                        "Loaded coverage": (
                            f"{summary['first_year']}–{summary['last_year']}; "
                            f"{summary['annual_row_count']} year rows; "
                            f"{summary['accepted_source_row_count']:,} accepted "
                            "source rows"
                        ),
                        "Interpretation": (
                            "Accepted source-row counts, not verified crashes "
                            "or fatalities."
                        ),
                    }
                )
        elif coverage_query_failed:
            source_rows.append(
                {
                    "Source": "Licensed World Bank crash source",
                    "Geographic / temporal scope": "Kenya; annual aggregates",
                    "Loaded coverage": "Unavailable; query error shown above",
                    "Interpretation": "No event-level records are displayed.",
                }
            )
        else:
            source_rows.append(
                {
                    "Source": "Licensed World Bank crash source",
                    "Geographic / temporal scope": "Kenya; annual aggregates",
                    "Loaded coverage": "No aggregate run loaded",
                    "Interpretation": "No event-level records are displayed.",
                }
            )
    else:
        source_rows.append(
            {
                "Source": "Licensed World Bank crash source",
                "Geographic / temporal scope": "Kenya; annual aggregates",
                "Loaded coverage": "Hidden; optional panel is disabled",
                "Interpretation": "No query is made while the panel is disabled.",
            }
        )
    source_rows.extend(
        [
            {
                "Source": "HDX archived workbook",
                "Geographic / temporal scope": "Local adapter output only",
                "Loaded coverage": "Not loaded into the dashboard database",
                "Interpretation": (
                    "Annual source-row coverage only; not crash incidence."
                ),
            },
            {
                "Source": "NASA POWER",
                "Geographic / temporal scope": "Explicit locations and date ranges",
                "Loaded coverage": "Separate CSV output; no database loader",
                "Interpretation": (
                    "Environmental context only; not street-level risk."
                ),
            },
        ]
    )
    st.dataframe(pd.DataFrame(source_rows), hide_index=True, width="stretch")

    st.header("Latest loaded runs")
    st.caption(
        "These are successfully loaded snapshots. Failed Prefect runs, run "
        "durations, and historical orchestration state are not stored in these marts."
    )
    run_rows: list[dict[str, Any]] = []
    if indicator:
        run_rows.append(
            {
                "Source": "National indicator",
                "Run ID": indicator["run_id"],
                "Loaded at": indicator["loaded_at"],
                "Rows": int(indicator["observation_count"]),
                "Row meaning": "Annual observations, including missing values",
            }
        )
    if latest_osm_run:
        run_rows.append(
            {
                "Source": "OSM",
                "Run ID": latest_osm_run["run_id"],
                "Loaded at": latest_osm_run["retrieved_at"],
                "Rows": int(latest_osm_run["way_count"]),
                "Row meaning": "Road ways in selected bounded extract",
            }
        )
    for summary in coverage_summaries:
        run_rows.append(
            {
                "Source": f"Licensed source ({summary['source_variant']})",
                "Run ID": summary["run_id"],
                "Loaded at": summary["loaded_at"],
                "Rows": int(summary["annual_row_count"]),
                "Row meaning": "Annual source-row aggregate records",
            }
        )
    if run_rows:
        st.dataframe(pd.DataFrame(run_rows), hide_index=True, width="stretch")
    else:
        st.info("No loaded data runs are available to summarize.")

    st.header("Live data-quality checks")
    quality_rows: list[dict[str, Any]] = []
    if indicator:
        indicator_issues = int(indicator["quality_issue_count"])
        quality_rows.append(
            {
                "Source": "National indicator",
                "Checks": (
                    "Missing-value flag consistency; year range "
                    "(1900–2100)"
                ),
                "Missing observations": f"{int(indicator['missing_count']):,}",
                "Check failures": indicator_issues,
                "Status": "PASS" if indicator_issues == 0 else "CHECK",
            }
        )
    if osm_quality:
        geometry_issues = int(osm_quality["geometry_issue_count"])
        highway_issues = int(osm_quality["highway_issue_count"])
        attribution_issues = int(osm_quality["attribution_issue_count"])
        osm_issues = geometry_issues + highway_issues + attribution_issues
        quality_rows.append(
            {
                "Source": "OSM",
                "Checks": (
                    "Valid LineString geometry / SRID 4326; highway tag; "
                    "OpenStreetMap attribution"
                ),
                "Missing observations": "—",
                "Check failures": osm_issues,
                "Status": "PASS" if osm_issues == 0 else "CHECK",
            }
        )
    for summary in coverage_summaries:
        issue_count = int(summary["quality_issue_count"])
        quality_rows.append(
            {
                "Source": f"Licensed source ({summary['source_variant']})",
                "Checks": "Positive source-row counts; year range (1900–2100)",
                "Missing observations": "—",
                "Check failures": issue_count,
                "Status": "PASS" if issue_count == 0 else "CHECK",
            }
        )
    if quality_rows:
        st.dataframe(pd.DataFrame(quality_rows), hide_index=True, width="stretch")
    else:
        st.info("No live data-quality checks are available for loaded runs.")
    st.caption(
        "These checks inspect currently loaded mart rows; they are not dbt "
        "test-run history. Run `dbt build` separately to execute the warehouse "
        "tests and views."
    )


def main() -> None:
    st.set_page_config(
        page_title="ROADINTEL | Kenya Road Data Profiles",
        layout="wide",
    )
    st.title("ROADINTEL")
    st.subheader("Kenya road-safety data engineering")
    st.write(
        "A reproducible, source-separated view of data coverage and quality. "
        "This dashboard does not estimate crash risk or identify hotspots."
    )
    st.warning(
        "Data sources are shown independently. Licensed-source coverage is "
        "disabled unless explicitly enabled. No cross-source joins or risk "
        "rankings are performed."
    )

    configured_schema = _setting("ROADINTEL_MARTS_SCHEMA")
    if configured_schema is not None:
        os.environ["ROADINTEL_MARTS_SCHEMA"] = configured_schema
    try:
        marts_schema()
    except ValueError as error:
        st.error(str(error))
        return
    if not _setting("ROADINTEL_DATABASE_URL"):
        st.error(
            "Set ROADINTEL_DATABASE_URL in the environment or Streamlit secrets."
        )
        return
    try:
        show_licensed_coverage = _licensed_coverage_enabled()
    except ValueError as error:
        st.error(str(error))
        return

    tab_names = ["National indicator"]
    if show_licensed_coverage:
        tab_names.append("Source-row coverage")
    tab_names.extend(
        [
            "OSM road inventory",
            "Sources, runs & quality",
            "Method & limitations",
        ]
    )
    tabs = st.tabs(tab_names)

    with tabs[0]:
        _render_indicator_profile()

    tab_index = 1
    if show_licensed_coverage:
        with tabs[tab_index]:
            _render_crash_coverage_profile()
        tab_index += 1

    with tabs[tab_index]:
        _render_osm_profile()
    with tabs[tab_index + 1]:
        _render_sources_and_quality(show_licensed_coverage)
    with tabs[tab_index + 2]:
        st.header("Responsible interpretation")
        st.markdown(
            """
            - The national indicator is annual and country-level; it does not identify crash locations.
            - Licensed-source values are accepted input-row counts only. The coverage panel is disabled unless explicitly enabled; no event-level records or source files are exposed here.
            - OSM results describe the selected extract and are not crash exposure or risk.
            - Null observations remain missing; the dashboard never substitutes zero or interpolates gaps.
            - NASA POWER weather remains a separate local CSV profile because it has no database loader.

            Hotspot detection and segment-level risk analysis require suitable event-level data,
            verified definitions, permission for any proposed linkage, a defensible exposure
            denominator, and an evaluation design. See `docs/analytics_readiness.md`.
            """
        )


if __name__ == "__main__":
    main()
