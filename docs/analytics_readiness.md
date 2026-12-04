# ROADINTEL analytics readiness

## Current assessment

Integrated crash-risk or hotspot analysis is **not ready** and is intentionally not implemented.

- The World Bank road-mortality indicator is a country-level annual rate. Its recent annual rows are null, and it cannot identify locations or individual crash events.
- OpenStreetMap provides a road-network snapshot for a requested area. Its road segments are not crash observations and do not include historical crash exposure.
- NASA POWER can provide daily gridded weather context for an explicit point and time range. Its native grid is not a street-level sensor and does not supply crash exposure or event records.
- The World Bank Microdata Library request is approved, and two local CSV variants are available. ROADINTEL only produces annual source-row aggregates and does not join the licensed source to other datasets. The source is crowdsourced, and its documentation warns that the algorithmic variant can misclassify crashes and locations.
- The public HDX workbook is archived and its worksheet dates conflict with its catalog coverage period. It contains no coordinates or verified stable source ID, and ROADINTEL uses it only for annual source-row counts; those counts are not crash incidence or fatality statistics.
- News reports about black spots and road deaths are secondary sources. The linked KNBS publication pages are useful primary-source leads, but their relevant road-safety tables and reuse terms have not been verified for this analysis.
- The current crash CSV fixture is explicitly synthetic and must not be used for real analysis.

Combining the national mortality series with a road-network snapshot would not create segment-level crash risk. No join, interpolation, or severity inference is defensible from these inputs alone.

## Analyses currently supportable

1. **Indicator quality profile:** report source, vintage, annual coverage, null counts, and non-null values without filling gaps.
2. **OSM road inventory:** for a completed bounded extract, summarize returned way counts and tag distributions for that query area. This is a snapshot inventory, not a safety measure.
3. **Crash pipeline validation:** test transformations only with clearly marked synthetic fixtures; do not present these outputs as empirical findings.
4. **HDX source coverage:** profile accepted workbook rows by year, with the result labelled as source-row coverage only.
5. **World Bank source coverage:** report yearly counts of accepted CSV rows and aggregate validation counts only; do not describe them as verified crash, victim, or fatality counts.
6. **Weather-context quality profile:** for explicitly requested NASA POWER locations and dates, summarize source coverage and missing values, without describing the gridded values as street-level observations.

ROADINTEL's M7 profiles and M8 dashboard present the national indicator, licensed-source row coverage, and bounded OSM inventory independently. The dashboard reads one mart per source panel, preserves indicator gaps, and reports licensed coverage only as source-row counts. Its source/run summary includes only successfully loaded snapshots and live checks on current mart rows; it does not expose failed Prefect runs or historical dbt test results. NASA POWER remains a separate CSV profile and is not included in the database dashboard.

## Gates for integrated analytics

Before event-level hotspot, temporal, or road-segment analyses:

1. Keep use within the approved Microdata Library application and terms; approval does not grant source-data redistribution rights.
2. The supplied PDF documents the variables and coding periods. Before any semantic analysis, verify the timestamp timezone, coordinate reference, data-quality rates, and the algorithm's accuracy for the intended study; do not treat word flags as verified event outcomes.
3. Quantify event completeness and geographic/temporal bias; document that crowdsourced reports are not necessarily representative.
4. Define the study scope using only permitted data; keep any road/context summaries separate from the licensed crash records unless linkage is explicitly authorized.
5. Define a defensible exposure denominator and evaluation strategy before presenting risk rankings.
6. Under the current implementation, do not link licensed microdata to any other dataset. Any proposed linkage requires prior written permission under the applicable terms and a disclosure-risk review.

Until these gates are met, ROADINTEL reports ingestion quality and source coverage, not crash risk or causal conclusions.

## Portfolio dashboard boundary

The dashboard is a read-only presentation of source-specific coverage and quality. It is not a crash-risk product: no licensed row-level data, external joins, hotspot rankings, or causal claims are displayed. It requires the user to build the dbt marts and provide a read-only PostgreSQL connection.
