# ROADINTEL

ROADINTEL is a portfolio project for reproducible road-safety data engineering in Kenya. It keeps event-level crash reports, national-level indicators, and geospatial/environmental context as separate data domains with separate ingestion paths.

> **Data note:** No external crash dataset is included or used yet. `data/sample/reported_crashes.csv` contains invented demonstration records; they are not real crash reports and must not be used to draw conclusions about road safety. The World Bank indicator adapter described below fetches national annual observations; it does not create crash events.

## Current scope

- Local, repeatable batch ingestion from CSV.
- Immutable raw input snapshots identified by a content hash.
- Required-field, timestamp, coordinate-range, and per-file source-ID duplicate checks.
- Curated CSV, quarantined CSV, and JSON run manifest.
- A separate World Bank API adapter and staging output for one national road-mortality indicator.
- Optional PostgreSQL/PostGIS service and starter schemas; indicator CSVs are not yet loaded into PostgreSQL.

The crash CSV flow processes reported records only. It does not estimate actual crash incidence, exposure-adjusted risk, causation, or future accident probability.

## Keep the data domains separate

| Domain | Record level | Status |
|---|---|---|
| Crash events | Individual reported crash records with event dates and locations | Dataset access and source schema pending; the current CSV flow uses only clearly synthetic fixtures |
| National indicators | Annual country-level road mortality observations | World Bank indicator adapter implemented; these are not individual crashes |
| Geospatial/environmental context | Road geometry and weather/context observations | Future OpenStreetMap and NASA POWER adapters; not implemented |

These domains must not be joined by treating a national annual rate as a crash event. Any later analytical integration will need explicit geographic and temporal rules.

## Crash microdata access

The candidate source is the [World Bank Microdata Library study](https://microdata.worldbank.org/index.php/catalog/6249), reference `KEN_2012-2023_RTC_v01_M`, DOI [10.48529/ZJMW-PJ61](https://doi.org/10.48529/ZJMW-PJ61). Its metadata describes crowdsourced Ma3Route crash reports for Kenya, with coverage primarily in Nairobi, from August 2012 to July 2023.

The catalog's **Get Microdata** route requires login to request access to licensed data. The publicly visible record does not identify a specific redistribution license, source data filename, data-file format, or exact variable names. Its PDF, DDI/XML, and JSON links describe metadata formats; they do not establish the microdata file format. Therefore ROADINTEL does not yet include a crash-microdata adapter or claim a verified column mapping. Do not ingest or redistribute the restricted file until access and its exact terms are confirmed.

See the [dataset investigation report](docs/worldbank_dataset_investigation.md) for verified metadata, citations, and unresolved items. A synthetic manifest example is available at [examples/manifests/synthetic-fixture.json](examples/manifests/synthetic-fixture.json); it does not represent the World Bank dataset.

The catalog requests citation of both the dataset and its related paper:

- Milusheva, S. (2024). *Road Traffic Crashes 2012-2023* [Dataset]. World Bank, Development Data Group. [https://doi.org/10.48529/ZJMW-PJ61](https://doi.org/10.48529/ZJMW-PJ61)
- Milusheva, S., Marty, R., Bedoya, G., Williams, S., Resor, E., et al. (2021). “Applying machine learning and geolocation techniques to social media data (Twitter) to develop a resource for urban planning.” *PLOS ONE*, 16(2), e0244317. [https://doi.org/10.1371/journal.pone.0244317](https://doi.org/10.1371/journal.pone.0244317)

## National road-mortality indicator

The independent `worldbank-indicator` adapter fetches the World Bank Indicators API series `SH.STA.TRAF.P5`, **Mortality caused by road traffic injury (per 100,000 population)**, for Kenya (`KEN`). Its source organization is WHO's Global Health Observatory; the World Bank API source is World Development Indicators. The [Indicators API documentation](https://datahelpdesk.worldbank.org/knowledgebase/articles/889392-about-the-indicators-api-documentation) describes the API and states that API keys are not required.

This is an annual, country-level mortality indicator, not crash-event data or a count of records from the candidate crash dataset. At verification on 2026-12-03, the API returned 66 annual observations, including 46 nulls, and reported `lastupdated` as 2026-11-11; values for 2020-2025 were null, with 2019 the latest non-null year. API contents can change. Null observations are retained as missing values, never changed to zero or interpolated. The API's `unit` field is preserved as returned (it may be blank); the indicator name and source note carry the published per-100,000 interpretation.

Run the adapter from the project root (requires internet access):

```powershell
.\.venv\Scripts\python.exe -m roadintel.cli worldbank-indicator
```

Outputs are separated from crash data:

```text
data\
  raw\worldbank_indicators\<run-id>\       # exact API JSON response pages
  staging\worldbank_indicators\<run-id>\
    records.csv
    rejected.csv
    manifest.json
```

The manifest records the indicator and domain, API source metadata, response-bundle SHA-256, acquisition time, schema and pipeline versions, and input/accepted/rejected counts. Malformed rows are written to `rejected.csv`; duplicate indicator-country-year observations are not silently dropped. The separate `stg_world_bank_national_indicator` table in `sql/init.sql` is a schema only; no database loader is implemented. Generated `data\raw` and `data\staging` outputs are Git-ignored.

Attribute the series to the World Bank's World Development Indicators and its stated source organization, WHO Global Health Observatory. The adapter retains the API's source note and organization in each staged row. This project does not assert a particular redistribution license for the third-party source data; check the applicable World Bank and WHO terms before publishing or redistributing observations.

## Run locally

Requires Python 3.10 or later. No third-party Python packages are needed for the pipeline or its tests.

From the project root in PowerShell, create a virtual environment and install the project:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m roadintel.cli run data\sample\reported_crashes.csv
```

Using the virtual environment's Python directly avoids needing to change PowerShell's execution policy to activate it. By default, generated files are written under `data\processed`. You can choose another output directory:

```powershell
.\.venv\Scripts\python.exe -m roadintel.cli run path\to\reported_crashes.csv --output-dir path\to\output
```

Each run creates a uniquely named folder under:

```text
data/
  raw/<run-id>/input.csv
  processed/<run-id>/
    curated.csv
    quarantine.csv
    manifest.json
```

The crash CSV manifest records source provenance, the input SHA-256, acquisition time (when ROADINTEL snapshots the supplied file), schema and pipeline versions, accepted/rejected counts, and output paths. The original source file is copied byte-for-byte into the raw folder before processing. See [the synthetic manifest example](examples/manifests/synthetic-fixture.json).

## Input CSV format

Required headers:

| Column | Meaning |
|---|---|
| `source_id` | Stable record identifier in the source dataset |
| `crash_datetime` | ISO-8601 date/time, for example `2024-06-12T08:30:00+03:00` |
| `latitude` | WGS84 latitude; this MVP accepts coordinates within broad Kenya bounds |
| `longitude` | WGS84 longitude; this MVP accepts coordinates within broad Kenya bounds |

Optional headers: `severity`, `county`, `road_name`, and `source`. Blank optional values remain blank; an absent or blank `source` is recorded as `unspecified`. Timestamps with a timezone are normalized to UTC; timestamps without one remain timezone-naive because the source timezone is not safe to assume.

Rows with missing or invalid required values, out-of-bounds coordinates, or a repeated non-empty `source_id` within the same input file are quarantined with an explanation. The first occurrence of a source ID owns that ID even if its row is invalid; later occurrences are quarantined as duplicates.

## Tests

The test command is included in the setup sequence above. The project uses Python's built-in `unittest` runner and does not require `pytest`.

## Optional PostGIS

Docker and Docker Compose are required only for this optional service. Before starting it, create a local `.env` file beside `docker-compose.yml` containing a new local-only `POSTGRES_PASSWORD` value. `.env` is ignored by Git; do not commit it.

```powershell
docker compose up -d
```

The database listens on `localhost:5432`. The Compose service requires the password from your local `.env` file and will not start without it. The schemas are in `sql\init.sql`; the pipelines write portable CSV outputs and do not yet load either domain into PostgreSQL. The crash schema keeps a timestamp text value and a separate nullable UTC timestamp so timezone-naive source values are not silently assigned a timezone.

Stop the service with `docker compose down`. To preserve its local database volume, do not add `-v`.

## Next milestones

1. Resolve licensed access, exact schema, and redistribution terms for authorized crash-event data.
2. Add separate adapters for geospatial/environmental context and document their provenance.
3. Add database loaders for each domain without conflating indicator rows and crash events.
4. Add spatial/temporal analysis with documented limits and evaluation.
5. Add a focused dashboard only after the pipelines and analytical limits are clear.

Do not commit restricted source data or present synthetic fixtures as observations.

## License

The ROADINTEL project code is licensed under the MIT License; see `LICENSE`. This license does not grant rights to any external datasets added in the future. Follow each dataset's own license and attribution requirements before redistributing it.
