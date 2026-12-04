# ROADINTEL

ROADINTEL is a portfolio project for reproducible road-safety data engineering in Kenya. It keeps event-level crash reports, national-level indicators, and geospatial/environmental context as separate data domains with separate ingestion paths.

> **Data note:** `data/sample/reported_crashes.csv` contains invented demonstration records; they are not real crash reports and must not be used to draw conclusions about road safety. The public HDX workbook adapter produces privacy-minimized annual counts of source rows only; it does not produce crash counts or retain the workbook. The World Bank indicator adapter fetches national annual observations; it does not create crash events.

## Current scope

- Local, repeatable batch ingestion from CSV.
- Immutable raw input snapshots identified by a content hash.
- Required-field, timestamp, coordinate-range, and per-file source-ID duplicate checks.
- Curated CSV, quarantined CSV, and JSON run manifest.
- A retrying World Bank API adapter with complete-page validation, response provenance, and a transactional PostgreSQL loader.
- A privacy-minimized HDX workbook adapter that reports source-row coverage by year without retaining direct identifiers or raw incident details.
- An aggregate-only adapter and PostgreSQL loader for the approved World Bank Kenya crash microdata CSVs; it writes annual source-row counts to a separate table, never event rows.
- A bounded OpenStreetMap road-way adapter and verified, transactional PostGIS loader with ODbL attribution.
- A separate NASA POWER daily weather adapter for explicit points and date ranges; weather remains environmental context, not crash-risk evidence.
- Separate dbt marts and read-only profiles for national mortality, annual source-row coverage, and bounded OSM inventory.
- A read-only portfolio dashboard with source coverage, loaded-run summaries, live quality checks, and an OSM road-inventory map; it does not join sources or estimate road risk.
- No event-level crash source is loaded into ROADINTEL. The archived HDX workbook lacks a verified stable source ID and has dates that conflict with catalog coverage metadata. The World Bank microdata access request is approved, but its licensed terms restrict use to the approved scope and aggregated outputs.

The crash CSV flow processes reported records only. It does not estimate actual crash incidence, exposure-adjusted risk, causation, or future accident probability.

## Keep the data domains separate

| Domain | Record level | Status |
|---|---|---|
| Crash events | Source-reported records with dates and locations | World Bank source is licensed; ROADINTEL retains only annual source-row aggregates, while HDX remains a separate annual coverage profile |
| National indicators | Annual country-level road mortality observations | World Bank adapter and PostgreSQL loader implemented; these are not individual crashes |
| Geospatial/environmental context | Road geometry and daily gridded-weather observations | Bounded OSM adapter/loader and separate NASA POWER adapter; neither is joined to crash events |

These domains must not be joined by treating a national annual rate as a crash event. Any later analytical integration will need explicit geographic and temporal rules.

## Source catalog and coverage boundaries

The dashboard's **Sources, runs & quality** page reports the latest data actually loaded into its marts. Coverage values are snapshot counts, not a guarantee of complete source coverage.

| Source | Data grain and current use | Dashboard availability | Key limitation |
|---|---|---|---|
| World Bank / WHO `SH.STA.TRAF.P5` | Annual national road-mortality indicator for Kenya | Included | Country-level rate; not a crash count or location |
| World Bank Kenya crash microdata | Annual accepted source-row aggregates only | Optional; hidden unless explicitly enabled | Not verified crashes, casualties, or fatalities; no event rows are loaded |
| OpenStreetMap | Road-way geometries from one explicit bounded query | Included; selected extract is mapped | Road inventory only; not crash exposure, safety, or risk |
| HDX archived workbook | Privacy-minimized annual source-row coverage | Local adapter output; not connected to the dashboard database | Workbook dates conflict with catalog metadata and it has no verified stable record ID |
| NASA POWER | Daily weather for explicit locations and date ranges | Separate CSV output; not connected to the dashboard database | Environmental context, not street-level observations or crash-risk evidence |
| Sample crash CSV | Invented demonstration records | Local validation demo only | Synthetic data; never evidence about real road safety |

Licensed source files, raw acquisitions, and staging outputs are not dashboard inputs or repository assets. Database credentials are supplied separately through Streamlit Secrets or a local ignored environment file, never committed to the repository. See [analytics readiness](docs/analytics_readiness.md) for definitions, methodology gates, and interpretation limits.

## Architecture

```mermaid
flowchart TB
  subgraph Sources
    wdi["World Bank Indicators API<br/>SH.STA.TRAF.P5"]
    osmapi["OSM API / Overpass<br/>explicit Kenya bounding box"]
    licensed["Licensed crash CSVs<br/>local only"]
    hdx["HDX workbook<br/>local adapter"]
    nasa["NASA POWER API<br/>explicit point and dates"]
    sample["Synthetic sample CSV"]
  end

  subgraph Ingestion["Validation and orchestration"]
    indicatorflow["World Bank adapter<br/>pagination, schema, provenance"]
    osmflow["OSM adapter<br/>ways, tags, geometry, attribution"]
    coverageflow["Aggregate-only adapter<br/>validate in memory; no row outputs"]
    hdxflow["Privacy-minimized adapter<br/>annual source-row counts"]
    weatherflow["Weather adapter<br/>complete date coverage"]
    csvflow["CSV validation pipeline<br/>curated, quarantine, manifest"]
    prefect["Prefect flows<br/>bounded retries and run tracking"]
  end

  subgraph Storage["PostgreSQL / PostGIS and local outputs"]
    indicatorstage["National indicator staging"]
    osmstage["Bounded OSM road staging"]
    coveragestage["Annual licensed source-row aggregates"]
    localoutputs["Local-only HDX / NASA outputs<br/>no dashboard database loader"]
    csvoutputs["Synthetic CSV demo outputs"]
  end

  subgraph Warehouse["dbt warehouse"]
    indicatormart["National indicator mart"]
    osmmart["OSM road inventory mart"]
    coveragemart["Annual source-row coverage mart"]
    dbttests["dbt data tests<br/>quality and grain checks"]
  end

  subgraph Presentation["Read-only Streamlit dashboard"]
    dashboard["Source profiles, coverage,<br/>loaded-run checks, methodology"]
    map["Selected OSM road map<br/>inventory only"]
  end

  wdi --> indicatorflow --> indicatorstage
  osmapi --> osmflow --> osmstage
  licensed --> coverageflow --> coveragestage
  hdx --> hdxflow --> localoutputs
  nasa --> weatherflow --> localoutputs
  sample --> csvflow --> csvoutputs
  prefect -. orchestrates .-> indicatorflow
  prefect -. orchestrates .-> osmflow
  prefect -. orchestrates .-> coverageflow
  indicatorstage --> indicatormart
  osmstage --> osmmart
  coveragestage --> coveragemart
  indicatormart --> dashboard
  osmmart --> dashboard
  osmmart --> map
  coveragemart --> dashboard
  indicatormart -. tested by .-> dbttests
  osmmart -. tested by .-> dbttests
  coveragemart -. tested by .-> dbttests
```

## Licensed World Bank crash source: aggregate coverage only

The World Bank Microdata Library request is approved. The two supplied local files, `ma3route_crashes_manualcode.csv` and `ma3route_crashes_algorithmcode.csv`, share this verified CSV header:

`crash_id`, `crash_datetime`, `crash_date`, `latitude`, `longitude`, `n_crash_reports`, `contains_fatality_words`, `contains_pedestrian_words`, `contains_matatu_words`, `contains_motorcycle_words`.

The supplied documentation describes the manual variant as manually coded/geolocated crashes from July 2017 through July 2018 and the algorithm variant as automatically coded/geolocated crashes from August 2012 through July 2023. It says `crash_id` is a unique crash ID; crash dates/times come from the first reporting tweet; locations are geocoded from tweet text; and reports within 500 m and 4 hours are clustered into an individual crash. `n_crash_reports` is the number of tweets in a cluster. The four `contains_*_words` fields indicate specified words in tweets, not verified injury or severity classifications. The documentation warns that the algorithm can misclassify crashes and locations. Timestamp timezone and coordinate reference are not specified.

The adapter checks non-empty and duplicate IDs in memory, parses and cross-checks the two date fields without timezone conversion, and validates coordinates against global numeric latitude/longitude ranges without asserting a CRS. It writes only annual source-row counts and aggregate validation counts. It does not write IDs, coordinates, timestamps, row-level rejections, or raw copies. A separate loader can place only the annual counts and file provenance in `stg_worldbank_kenya_crash_coverage`; it does not load source records or join this table to OSM, weather, indicators, or any other dataset.

Keep both licensed source CSVs outside the repository. Run each file independently from the project root:

```powershell
.\.venv\Scripts\python.exe -m roadintel.cli worldbank-kenya-crash-coverage path\to\ma3route_crashes_algorithmcode.csv --variant algorithmcode
.\.venv\Scripts\python.exe -m roadintel.cli worldbank-kenya-crash-coverage path\to\ma3route_crashes_manualcode.csv --variant manualcode
```

By default, the aggregate-only outputs are written under `data\staging\worldbank_kenya_crash_coverage\`; this path is Git-ignored. These are counts of valid source CSV rows, not verified crash, victim, fatality, or unique-incident counts. To load one run's yearly counts into the separate aggregate-only PostgreSQL table, set `ROADINTEL_DATABASE_URL` and run:

```powershell
.\.venv\Scripts\python.exe -m roadintel.cli load-worldbank-kenya-crash-coverage data\staging\worldbank_kenya_crash_coverage\YOUR_RUN_ID\manifest.json
```

The loader verifies the manifest, exact aggregate CSV hash, variant, years, and count reconciliation before its transaction. Repeating the same load is idempotent. Follow the approved research scope and Microdata Library terms; access approval is not permission to redistribute the source files or to link them with other datasets.

The catalog requests citation of both the dataset and its related paper:

- Milusheva, S. (2024). *Road Traffic Crashes 2012-2023* [Dataset]. World Bank, Development Data Group. [https://doi.org/10.48529/ZJMW-PJ61](https://doi.org/10.48529/ZJMW-PJ61)
- Milusheva, S., Marty, R., Bedoya, G., Williams, S., Resor, E., et al. (2021). “Applying machine learning and geolocation techniques to social media data (Twitter) to develop a resource for urban planning.” *PLOS ONE*, 16(2), e0244317. [https://doi.org/10.1371/journal.pone.0244317](https://doi.org/10.1371/journal.pone.0244317)

See the [dataset investigation report](docs/worldbank_dataset_investigation.md) and [data dictionary](docs/data_dictionary.md) for verified columns, the aggregate-only design, and unresolved variable definitions.

## Public HDX workbook: coverage profile only

The [HDX Kenya Road Accidents database](https://data.humdata.org/dataset/kenya-road-accidents-database) is marked archived and CC BY in HDX metadata. Its downloadable XLSX was inspected: it has 2016 and 2017 sheets, but the workbook's 2017 dates conflict with the catalog period ending in June 2016. It includes a victim-name field and free-text incident details, has no coordinates or verified stable source identifier, and provides no verified codebook for several coded columns.

ROADINTEL therefore does not load it as crash-event data. The adapter validates only the `COUNTY` and `Date DD/MM/YYYY` columns, emits annual counts of accepted workbook rows, records the source-file hash, and does not retain the workbook or any row-level values:

```powershell
.\.venv\Scripts\python.exe -m roadintel.cli hdx-kenya-accidents path\to\kenya-accidents-database.xlsx
```

The counts are dataset-row coverage statistics—not crash, victim, or fatality totals. See the [HDX investigation report](docs/hdx_dataset_investigation.md) for workbook headers, date coverage, attribution, privacy handling, and unresolved limitations.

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

The adapter retries transient HTTP failures with bounded backoff and timeout, records HTTP status, selected response headers, attempts, and retrieval time, and verifies stable pagination plus the API-declared record count. It writes staging output only after a complete retrieval; failed or incomplete retrievals raise an error and do not produce a success manifest. Malformed rows are written to `rejected.csv`; duplicate indicator-country-year observations are not silently dropped.

Each raw artifact is preserved byte-for-byte, with a per-file SHA-256. The deterministic bundle hash is SHA-256 over canonical JSON descriptors (ordered filenames, byte counts, and per-file hashes); response headers and retrieval times are recorded separately and excluded from the payload hash. The [data dictionary](docs/data_dictionary.md) documents this algorithm and the schemas.

Attribute the series to the World Bank's World Development Indicators and its stated source organization, WHO Global Health Observatory. The adapter retains the API's source note and organization in each staged row. This project does not assert a particular redistribution license for the third-party source data; check the applicable World Bank and WHO terms before publishing or redistributing observations.

### Load a complete indicator run into PostgreSQL

The loader verifies the complete-run marker, manifest counts, raw artifact hashes, bundle hash, and row/domain consistency before opening a database transaction. It uses a parameterized `INSERT ... ON CONFLICT` upsert keyed by run, indicator, country, and year. Re-loading the same manifest is idempotent; a new acquisition retains a separate run snapshot.

Install the project dependencies, start the optional PostGIS service described below, and set a local connection string without committing it:

```powershell
$env:ROADINTEL_DATABASE_URL = "postgresql://roadintel:<URL-encoded-password>@localhost:5432/roadintel"
.\.venv\Scripts\python.exe -m roadintel.cli load-worldbank-indicator data\staging\worldbank_indicators\YOUR_RUN_ID\manifest.json
```

Apply `sql\init.sql` to an existing database if its volume was initialized before the indicator or licensed-coverage aggregate table was added. The database loaders have mocked transaction/upsert tests and live PostgreSQL checks are documented below.

## OpenStreetMap road-network staging

The `openstreetmap-roads` adapter fetches OpenStreetMap highway ways for one explicit bounding box. It refuses coordinates outside the configured broad Kenya bounds and does not default to a nationwide download. The default Overpass provider returns JSON; `--provider osm-api` uses the official OSM map endpoint and its XML response when Overpass is unavailable. Use a small study area and respect the source service's capacity:

```powershell
.\.venv\Scripts\python.exe -m roadintel.cli openstreetmap-roads --provider osm-api --bbox=-1.2905,36.8200,-1.2895,36.8210
```

The adapter preserves the exact provider request and response, stores OSM tags and WGS84 LineString geometry, validates way IDs and coordinates, and writes invalid ways to a rejection file. The OSM API XML response is retained byte-for-byte in the ignored local raw-data directory; its contributor metadata is not copied into staged rows or the database. Transient endpoint failures are retried with bounded backoff; timeouts, response-size limits, malformed or incomplete responses, and Overpass query remarks fail explicitly without creating a success manifest. No OSM data snapshot is included in the repository.

Load a completed run into `stg_osm_road_segment` after initializing the PostGIS schema and setting `ROADINTEL_DATABASE_URL` as described below:

```powershell
.\.venv\Scripts\python.exe -m roadintel.cli load-osm-roads data\staging\openstreetmap_roads\YOUR_RUN_ID\manifest.json
```

Before opening a database transaction, the loader verifies source-specific request/response hashes, bundle provenance, accepted/rejected counts, and that staged geometry/tags reconcile to the preserved source response. For XML runs it resolves highway-way node references from the captured map response and discards contributor metadata from staged records. It performs an idempotent upsert keyed by `(run_id, osm_way_id)`. OSM is licensed under the [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/); retain attribution and review share-alike requirements before redistributing derived databases.

## NASA POWER daily weather context

The `nasa-power-weather` adapter uses NASA POWER's [Daily API](https://power.larc.nasa.gov/docs/services/api/temporal/daily/) for an explicitly supplied point and date range within ROADINTEL's broad Kenya bounding box (not a precise national boundary check). It retrieves precipitation (`PRECTOTCORR`), 2 m temperature (`T2M`), 2 m relative humidity (`RH2M`), and 2 m wind speed (`WS2M`). The adapter requests UTC dates, retains exact request/response artifacts and provenance, and converts the documented fill value (`-999`) to missing values rather than zero. It records both the requested point and the returned grid point; POWER data are at native grid resolution, so a coordinate request must not be interpreted as a street-level weather measurement.

Example request (choose an appropriate location and period):

```powershell
.\.venv\Scripts\python.exe -m roadintel.cli nasa-power-weather --latitude -1.2864 --longitude 36.8172 --start-date 2023-01-01 --end-date 2023-01-31
```

The results are a separate environmental-context series, not crash records or evidence of causation or segment risk. Do not join the daily series to crashes until event data, spatial/temporal coverage, and a defensible evaluation design are available. See the [NASA POWER API documentation](https://power.larc.nasa.gov/docs/services/api/) and [parameter dictionary](https://power.larc.nasa.gov/parameters/) for source details and units. Follow NASA POWER attribution and data-use guidance; ROADINTEL does not grant rights to the external data.

## Warehouse models and orchestration

M5 uses dbt to create three separate view models in `public_roadintel_marts`:

- `crash_source_coverage_yearly` from the aggregate-only licensed-source table.
- `national_road_mortality_yearly` from the national-indicator staging table.
- `osm_road_segments` from the OSM road staging table.

Each model reads one staging table. There are no joins between crash coverage, national indicators, and OSM. dbt tests check required values, valid aggregate grain/counts, indicator null consistency, and OSM geometry type/SRID/attribution. NASA POWER remains a separate CSV output because it has no database loader.

Install the optional warehouse and orchestration tools:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[warehouse,orchestration]"
```

Set `POSTGRES_PASSWORD` from your ignored local `.env` in the current PowerShell session, then build the views and run their data tests:

```powershell
$passwordLine = Get-Content .env | Where-Object { $_ -match '^POSTGRES_PASSWORD=' } | Select-Object -First 1
$env:POSTGRES_PASSWORD = $passwordLine.Substring('POSTGRES_PASSWORD='.Length).Trim('"')
.\.venv\Scripts\dbt.exe build --project-dir warehouse --profiles-dir warehouse
Remove-Item Env:\POSTGRES_PASSWORD
```

The dbt profile reads credentials only from environment variables. `target`, package downloads, and logs are Git-ignored.

M6 uses Prefect flows to run each adapter independently. HTTP acquisition tasks have bounded adapter and Prefect retries; database-load retries reuse the same verified manifest and rely on idempotent upserts. Prefect run history can be kept on the local machine with its local server; no Prefect Cloud account is required:

```powershell
$env:PREFECT_API_URL = "http://127.0.0.1:4200/api"
.\.venv\Scripts\prefect.exe server start --host 127.0.0.1 --port 4200
```

In another PowerShell session, set `PREFECT_API_URL` and `ROADINTEL_DATABASE_URL` in that session, then run one flow:

```powershell
.\.venv\Scripts\roadintel-flow.exe worldbank-indicator
.\.venv\Scripts\roadintel-flow.exe osm-roads --bbox=-1.2905,36.8200,-1.2895,36.8210 --provider osm-api
.\.venv\Scripts\roadintel-flow.exe worldbank-crash-coverage path\to\ma3route_crashes_algorithmcode.csv --variant algorithmcode
```

Only the public World Bank indicator flow has an optional monthly schedule. Register and serve it with `roadintel-flow serve-worldbank-indicator`; keep that command running for the schedule to execute (Prefect pauses the schedule when the serving process shuts down). OSM remains explicitly bounded and manual, while the licensed coverage flow remains a manual local-file operation. Do not schedule or join licensed data contrary to its approved terms.

## M7 source profiles and M8 portfolio dashboard

M7 provides independent summaries of the latest loaded mart run for each source:

- The national indicator profile shows observed values and missing-observation counts. It does not fill or interpolate missing years.
- Licensed crash-source coverage is selected and displayed one variant at a time. Values are accepted source-row counts, not crash, casualty, or fatality counts.
- The OSM profile maps road geometries and describes the selected extract's way count, bounding box, and highway-tag distribution. It is a road inventory, not crash data, exposure, a hotspot map, or a safety measure.

M8 presents these profiles in a read-only Streamlit dashboard. Its **Sources, runs & quality** page documents source scope, reports loaded coverage, and evaluates live checks on the latest loaded mart rows. The checks are not a Prefect failure history or dbt test-run history; run `dbt build` separately to execute warehouse tests. The **Method & limitations** page explains the interpretation boundaries. Each data query reads only its own mart; there are no cross-domain joins. The dashboard does not display source CSVs, event-level licensed records, or crash-risk rankings.

### Portfolio demo

The demo follows the data from validation through the warehouse to the dashboard:

1. Run the synthetic CSV example and the unit tests using the commands in [Run locally](#run-locally). The sample records are invented and demonstrate validation/quarantine behavior only.
2. For the live-data walkthrough, follow the [local demo](docs/portfolio_report.md#local-demo) to fetch the public World Bank indicator and a small bounded OSM extract, load them into PostGIS, and build the dbt marts.
3. Open the dashboard and review **National indicator**, **OSM road inventory**, **Sources, runs & quality**, and **Method & limitations**. Enable **Source-row coverage** only if public display of the approved aggregates is authorized.

This demonstration intentionally does not produce crash hotspots: no event-level crash locations are loaded or joined to road geometry.

Install the presentation extra alongside the warehouse and orchestration tools:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[warehouse,orchestration,presentation]"
```

Build the dbt views first, set the local database connection, then launch the dashboard:

```powershell
$env:ROADINTEL_DATABASE_URL = "postgresql://roadintel:<URL-encoded-password>@localhost:5432/roadintel"
.\.venv\Scripts\streamlit.exe run src\roadintel\dashboard\app.py
```

The default marts schema is `public_roadintel_marts`. If you configured another schema, set `ROADINTEL_MARTS_SCHEMA` to that PostgreSQL identifier. Dashboard database transactions are read-only.

See the [portfolio case study](docs/portfolio_report.md) for the project narrative, architecture, demo steps, and interpretation limits.

### Deploying a public dashboard

The dashboard can run on Streamlit Community Cloud and read from a hosted PostgreSQL/PostGIS database such as Supabase. The database must already contain the required marts; deploying the Streamlit app does not load data or run dbt. Enable PostGIS in Supabase, load only data approved for public display, and build the marts against that database.

The root `requirements.txt` installs the project and its presentation dependency. In Streamlit Community Cloud, select this repository and branch, then set the main file to `src/roadintel/dashboard/app.py`. Add the connection settings in the app's secrets configuration:

```toml
ROADINTEL_DATABASE_URL = "postgresql://<read-only-user>:<password>@<host>:<port>/<database>?sslmode=require"
ROADINTEL_MARTS_SCHEMA = "public_roadintel_marts"
ROADINTEL_SHOW_LICENSED_COVERAGE = "false"
```

Use a dedicated database role with `SELECT` access only to the marts required by the dashboard; do not use a Supabase service-role key or database owner credentials. Put connection credentials only in Streamlit Community Cloud's Secrets settings or a local ignored `.env`; never commit them. The repository hygiene test checks that licensed CSVs, raw/staging/processed data, and common secret files are not tracked, and that production code has no embedded PostgreSQL URL credentials. It cannot inspect Streamlit Cloud's Secrets or deployed runtime; verify those settings separately and rotate any credential that has been exposed. The licensed-source coverage panel is disabled by default. If you have explicit authorization for public display of the annual aggregates, set `ROADINTEL_SHOW_LICENSED_COVERAGE = "true"` in Streamlit Secrets; never upload the licensed source CSVs or expose event-level rows.

OpenStreetMap data is licensed under the [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/). Attribute **© OpenStreetMap contributors** and review the share-alike requirements before redistributing a derived database. See the [official copyright and license notice](https://www.openstreetmap.org/copyright), [Overpass API documentation](https://wiki.openstreetmap.org/wiki/Overpass_API), and [OSM API v0.6 map endpoint documentation](https://wiki.openstreetmap.org/wiki/API_v0.6#Map_Data).

## Analytics readiness

Integrated hotspot or segment-risk analytics remain blocked. The national mortality series has no event locations, OSM is a road snapshot rather than crash/exposure history, and the HDX workbook has no verified stable record identifier and conflicts with its catalog coverage dates. The World Bank source is accessible under licensed terms, but ROADINTEL processes it only into annual aggregates and makes no external joins. Its variable definitions and any broader analytical permissions remain unverified. See [analytics readiness](docs/analytics_readiness.md) for current limits and next gates.

## Run locally

Requires Python 3.10 or later. The CSV and HTTP API adapters use the Python standard library; the HDX workbook adapter uses openpyxl, and PostgreSQL/PostGIS loading uses psycopg 3. These dependencies are installed with the project.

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

The database listens on `localhost:5432`. The Compose service requires the password from your local `.env` file and will not start without it. The schemas are in `sql\init.sql`; database loaders use the `ROADINTEL_DATABASE_URL` environment variable. Set it in PowerShell and load completed manifests with `load-worldbank-indicator`, `load-worldbank-kenya-crash-coverage`, or `load-osm-roads`. The crash schema keeps a timestamp text value and a separate nullable UTC timestamp so timezone-naive source values are not silently assigned a timezone.

To confirm the PostGIS service is ready, run `docker compose ps` and wait for `healthy`. The local PostGIS 3.4.3 service has been started and its staging tables verified. The World Bank indicator adapter fetched 66 public observations and its loader was verified against this database: 66 rows loaded, including 46 null observations, and a repeated load was idempotent. For OSM, a small authentic Nairobi extract was retrieved from the official OSM map API after public Overpass endpoints failed. The verified loader inserted 13 highway ways; all 13 have SRID 4326 LineString geometry and OSM attribution. Reloading the same manifest remained idempotent. The licensed-source loader also loaded yearly aggregates for each supplied variant into its separate staging table; repeating both loads was idempotent. No row-level licensed data was loaded or joined. Raw source XML and staging output are Git-ignored; OSM contributor metadata is not copied into database rows.

Stop the service with `docker compose down`. To preserve its local database volume, do not add `-v`.

## Remaining gates

1. Any future event-level analysis requires suitable source data, verified definitions, documented permission for the intended use and linkage, an exposure denominator, and an evaluation design.
2. The current dashboard reports ingestion quality and source coverage; it does not claim crash risk, causal effects, or hotspot locations.

Do not commit restricted source data or present synthetic fixtures as observations.

## License

The ROADINTEL project code is licensed under the MIT License; see `LICENSE`. This license does not grant rights to any external datasets added in the future. Follow each dataset's own license and attribution requirements before redistributing it.
