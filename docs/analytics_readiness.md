# ROADINTEL analytics readiness

## Current assessment

Integrated crash-risk or hotspot analysis is **not ready** and is intentionally not implemented.

- The World Bank road-mortality indicator is a country-level annual rate. Its recent annual rows are null, and it cannot identify locations or individual crash events.
- OpenStreetMap provides a road-network snapshot for a requested area. Its road segments are not crash observations and do not include historical crash exposure.
- NASA POWER can provide daily gridded weather context for an explicit point and time range. Its native grid is not a street-level sensor and does not supply crash exposure or event records.
- The candidate crash microdata is request-based licensed data. The verified public catalog record does not provide the source file, exact schema, or redistribution terms.
- The public HDX workbook is archived and its worksheet dates conflict with its catalog coverage period. It contains no coordinates or verified stable source ID, and ROADINTEL uses it only for annual source-row counts; those counts are not crash incidence or fatality statistics.
- News reports about black spots and road deaths are secondary sources. The linked KNBS publication pages are useful primary-source leads, but their relevant road-safety tables and reuse terms have not been verified for this analysis.
- The current crash CSV fixture is explicitly synthetic and must not be used for real analysis.

Combining the national mortality series with a road-network snapshot would not create segment-level crash risk. No join, interpolation, or severity inference is defensible from these inputs alone.

## Analyses currently supportable

1. **Indicator quality profile:** report source, vintage, annual coverage, null counts, and non-null values without filling gaps.
2. **OSM road inventory:** for a completed bounded extract, summarize returned way counts and tag distributions for that query area. This is a snapshot inventory, not a safety measure.
3. **Crash pipeline validation:** test transformations only with clearly marked synthetic fixtures; do not present these outputs as empirical findings.
4. **HDX source coverage:** profile accepted workbook rows by year, with the result labelled as source-row coverage only.
5. **Weather-context quality profile:** for explicitly requested NASA POWER locations and dates, summarize source coverage and missing values, without describing the gridded values as street-level observations.

## Gates for integrated analytics

Before event-level hotspot, temporal, or road-segment analyses:

1. Obtain written authorization and applicable use/redistribution terms for crash data.
2. Inspect the actual source file and data dictionary; verify identifiers, missing-value codes, timestamps, CRS, and geographic coverage.
3. Quantify event completeness and geographic/temporal bias; document that crowdsourced reports are not necessarily representative.
4. Choose a study area and period supported by both verified crash records and road/context data.
5. Define a defensible exposure denominator and evaluation strategy before presenting risk rankings.

Until these gates are met, ROADINTEL reports ingestion quality and source coverage, not crash risk or causal conclusions.

## Dashboard gate

No dashboard is implemented. A focused dashboard should wait until the source pipelines have been validated against local PostGIS, a usable event-level source has been authorized and profiled, and analytical outputs can be framed without implying unsupported crash-risk conclusions.
