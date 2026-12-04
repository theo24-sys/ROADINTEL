# ROADINTEL data dictionary

ROADINTEL keeps event-level crashes, country-level indicators, and geospatial/environmental context in separate adapters and outputs; where implemented, database staging tables remain domain-specific.

## Licensed World Bank crash-source coverage

Source: [World Bank Microdata Library study `KEN_2012-2023_RTC_v01_M`](https://microdata.worldbank.org/index.php/catalog/6249), DOI [10.48529/ZJMW-PJ61](https://doi.org/10.48529/ZJMW-PJ61). The user reports that access is approved. The two licensed CSV variants are processed separately, and the raw source files are not copied into ROADINTEL.

The verified input headers are `crash_id`, `crash_datetime`, `crash_date`, `latitude`, `longitude`, `n_crash_reports`, `contains_fatality_words`, `contains_pedestrian_words`, `contains_matatu_words`, and `contains_motorcycle_words`. The supplied PDF describes `manualcode` as manual coding/geolocation from July 2017 through July 2018 and `algorithmcode` as algorithmic coding/geolocation from August 2012 through July 2023. It says `crash_id` is a unique crash ID; the date/time comes from the first tweet reporting a crash; reports within 500 metres and four hours are clustered; and `n_crash_reports` is the number of tweets in a cluster. The PDF explicitly warns the algorithm can misclassify crashes and locations.

The keyword flags record word presence: fatality terms are `dead`, `died`, `body`, `killed`, or `fatal`; pedestrian is `pedestrian`; matatu is `matatu`; and motorcycle terms are `boda`, `motorcycle`, or `motor cycle`. They do not establish verified casualties, severity, or vehicle involvement. The PDF does not specify the timestamp timezone or coordinate reference system. The adapter does not infer either.

The adapter writes only yearly source-row counts:

| Field | Type | Meaning |
|---|---|---|
| `source_variant` | text | Explicit input choice, `manualcode` or `algorithmcode`; files are not linked or compared |
| `observation_year` | integer | Year parsed from `crash_date` after checking its calendar date agrees with `crash_datetime` |
| `source_record_count` | integer | Accepted input CSV rows for that year; not verified crashes, victims, fatalities, or unique incidents |

The run manifest records file hash, source variant, schema/pipeline versions, acquisition and ingestion timestamps, aggregate accepted/rejected counts, aggregate rejection-reason counts, and the size and SHA-256 of `year_counts.csv`. Source IDs are checked for duplicates in memory only. Neither IDs, coordinates, timestamps, row-level rejections, nor raw records are written. An aggregate-only loader verifies the manifest and output hash before loading annual counts into `stg_worldbank_kenya_crash_coverage`; it does not load source records or join this table to another dataset.

The aggregate staging table contains `run_id`, `source_variant`, `observation_year`, `source_record_count`, `source_file_name`, `source_file_sha256`, `ingested_at`, and nullable `acquired_at`. Its primary key is `(run_id, source_variant, observation_year)`. Re-loading the same manifest is idempotent.

## HDX source-row coverage profile

Source: the archived [HDX Kenya Road Accidents database](https://data.humdata.org/dataset/kenya-road-accidents-database), resource `kenya-accidents-database.xlsx`. HDX metadata identifies NTSA as the source and lists CC BY. The workbook contains direct identifiers and free-text incident details, so ROADINTEL does not preserve the raw workbook or row-level contents. The adapter writes `year_counts.csv` and `rejected.csv`; invalid rows are identified only by sheet and row number.

| Field | Type | Meaning |
|---|---|---|
| `observation_year` | integer | Year parsed from the workbook's `Date DD/MM/YYYY` column |
| `source_record_count` | integer | Count of accepted workbook rows for that year; not crash, victim, or fatality count |
| `run_id` | text | Unique local staging run |
| `source_file_sha256` | 64-character hash | SHA-256 of the supplied workbook; the workbook itself is not copied into ROADINTEL output |

The source has no verified stable record identifier or coordinates. Its 2017 worksheet dates conflict with the catalog metadata period. The adapter does not infer timestamps, severity, coordinates, cause-code meaning, or event identity. See the [HDX investigation report](hdx_dataset_investigation.md).

## World Bank national indicator

Source: World Bank Indicators API v2, indicator `SH.STA.TRAF.P5`, country `KEN`. Its indicator source is World Development Indicators and its stated source organization is WHO Global Health Observatory.

The adapter writes `records.csv` and loads only these records to `stg_world_bank_national_indicator`.

| Field | Type | Meaning |
|---|---|---|
| `country_iso3` | text | API country code; required to be `KEN` |
| `country_iso2` | text | Country identifier returned by the API |
| `country_name` | text | Country name returned by the API |
| `indicator_code` | text | API series code, `SH.STA.TRAF.P5` |
| `indicator_name` | text | API indicator label |
| `observation_year` | integer | Four-digit annual observation year |
| `value` / `indicator_value` | numeric, nullable | API value; null is an accepted missing observation, not zero |
| `value_is_missing` | boolean | Explicit null marker for `value` |
| `unit` | text, nullable | API unit field, preserved as represented in the raw observation |
| `observation_status` | text, nullable | API `obs_status` field |
| `decimal_places` | integer, nullable | API `decimal` field |
| `api_source_id` | text | Indicator source identifier returned by metadata |
| `api_source_name` | text | Indicator source name returned by metadata |
| `source_note` | text | API-provided indicator note |
| `source_organization` | text | API-provided source organization |
| `api_last_updated` | date, nullable | API pagination metadata `lastupdated` |
| `acquired_at_utc` / `acquired_at` | timestamp with time zone | ROADINTEL retrieval time |
| `run_id` | text | Unique acquisition identifier; same-run reloads upsert |
| `source_response_sha256` | 64-character hash | Deterministic bundle hash described below |
| `raw_observation` | JSON / JSONB | Original observation object, including source nulls |

This is a national annual mortality rate, not an individual crash count. The API's `unit` may be blank; ROADINTEL does not fill it from the indicator label. See the [README](../README.md) for the observation vintage and attribution caveat.

## OpenStreetMap road ways

Source: OpenStreetMap highway ways retrieved either from Overpass JSON or the official OSM map API XML endpoint for one explicitly supplied bounding box contained within the configured broad Kenya bounds. There is no implicit country-wide request. Output is written to `roads.csv`; the verified transactional PostGIS loader targets `stg_osm_road_segment`. OSM API XML requests resolve each highway way's node references into WGS84 coordinates.

| Field | Type | Meaning |
|---|---|---|
| `osm_way_id` | integer | OSM way identifier returned by the selected OSM source |
| `highway` | text | Original OSM `highway` tag |
| `geometry_geojson` / `geometry` | GeoJSON / LineString | WGS84 geometry; GeoJSON coordinate order is `[longitude, latitude]` |
| `tags_json` / `tags` | JSON / JSONB | Original way tags; tag names and values are not guessed or normalized |
| `osm_data_timestamp` | timestamp with time zone, nullable | Overpass `timestamp_osm_base`, when supplied; null for the map API response |
| `bbox_south`, `bbox_west`, `bbox_north`, `bbox_east` | numeric | Query bounding box in WGS84 |
| `retrieved_at_utc` / `retrieved_at` | timestamp with time zone | ROADINTEL retrieval time |
| `run_id` | text | Acquisition identifier |
| `source_response_sha256` | 64-character hash | Hash of the ordered provider request and exact response bundle |
| `raw_element` | JSON / JSONB | Minimal highway-way object derived from the source; contributor metadata is excluded |
| `license`, `attribution` | text | ODbL and OpenStreetMap contributor attribution, stored with the DB staging record |

Ways are not clipped to the bounding box: a selected way can include coordinates outside it. The bbox records the query area, not a geometry clipping operation. Invalid ways are written to `rejected.csv`; malformed or failed API responses do not produce a successful manifest. The exact OSM map API XML is retained only under the Git-ignored local raw-data path and may contain public contributor metadata; only highway tags, way IDs, and coordinates are copied to staging and PostGIS.

OpenStreetMap data is licensed under the [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/). Attribute **© OpenStreetMap contributors** and review the share-alike obligations before redistributing a derived database. See the [OSM copyright notice](https://www.openstreetmap.org/copyright), [Overpass API documentation](https://wiki.openstreetmap.org/wiki/Overpass_API), and [OSM API v0.6 map endpoint documentation](https://wiki.openstreetmap.org/wiki/API_v0.6#Map_Data).

## NASA POWER daily weather context

Source: NASA POWER [Daily Point API](https://power.larc.nasa.gov/docs/services/api/temporal/daily/) for an explicit WGS84 coordinate and UTC date range. Input coordinates are checked against ROADINTEL's broad Kenya bounding box, not a country polygon. The requested coordinates and returned native-grid coordinates are stored separately. POWER daily meteorological data are gridded; the point response is not a street-level sensor reading. NASA documentation notes native source resolution, so repeated requests to the same grid cell should be avoided.

`records.csv` contains one row per requested day:

| Field | Type | Meaning |
|---|---|---|
| `requested_latitude`, `requested_longitude` | numeric | Explicit input coordinate in WGS84 |
| `grid_latitude`, `grid_longitude` | numeric | Point coordinate returned by NASA POWER |
| `grid_elevation_m` | numeric, nullable | Elevation returned with point geometry, if present |
| `observation_date` | date | Daily date in UTC |
| `precipitation_mm_day` | numeric, nullable | `PRECTOTCORR`, unit reported by API (expected `mm/day`) |
| `temperature_2m_c` | numeric, nullable | `T2M`, unit reported by API (expected `C`) |
| `relative_humidity_2m_percent` | numeric, nullable | `RH2M`, unit reported by API (expected `%`) |
| `wind_speed_2m_m_s` | numeric, nullable | `WS2M`, unit reported by API (expected `m/s`) |
| `run_id` | text | Unique acquisition identifier |
| `source_response_sha256` | 64-character hash | Deterministic bundle hash of request and response |

NASA POWER's response metadata defines the fill value; ROADINTEL writes it as a null. Missing days or incomplete parameter date maps fail acquisition rather than producing a success manifest. Invalid individual daily values are written to `rejected.csv`. The manifest preserves parameter units/long names, source metadata, HTTP provenance, returned grid location, and the complete date range. This adapter does not create crash events or infer road-segment risk.

## Response-bundle integrity

The World Bank bundle is the ordered list of exact metadata/observation response files. The OSM bundle is the exact provider request followed by its response (Overpass query/JSON or OSM map API URL/XML); the NASA POWER bundle is its exact request URL followed by the response body. The manifest stores each artifact's byte count and individual SHA-256. `source_response_sha256` is computed by:

1. Building ordered descriptors with `filename`, `size_bytes`, and the file's SHA-256.
2. Serializing the descriptor list as UTF-8 JSON with sorted object keys, no optional whitespace, and ASCII escaping.
3. Hashing those canonical JSON bytes with SHA-256.

HTTP status, an allowlist of non-sensitive response headers, attempt history, attempt count, and retrieval timestamps are recorded alongside artifacts but are deliberately excluded from the bundle hash. This makes the payload hash reproducible while retaining retrieval evidence. API requests have a per-attempt timeout, bounded retries with backoff, and a 50 MiB response limit. A World Bank run is written to staging only after every declared page is retrieved, pagination metadata remains consistent, and the number of records equals the API's declared total. Incomplete acquisitions raise an error and do not create a staging manifest.

## Domain boundaries

| Domain | PostgreSQL staging target | Integration status |
|---|---|---|
| Crash events | No event-level crash rows are loaded | Licensed source rows remain outside ROADINTEL's database |
| Licensed crash coverage | `stg_worldbank_kenya_crash_coverage` | Annual source-row aggregates only; kept separate from all other datasets |
| National indicators | `stg_world_bank_national_indicator` | Loader implemented; annual aggregates remain separate from events |
| Geospatial context | `stg_osm_road_segment` | Bounded OSM adapter and transactional loader implemented |
| Environmental context | CSV staging only | NASA POWER daily adapter implemented; no database loader; separate from crash events |

Do not treat annual mortality values as crash events or join them to OSM ways as if they were route-specific risk measures.

## Warehouse marts and orchestration

The dbt project exposes three independent views in the configured marts schema:

| Model | Single staging source | Output meaning |
|---|---|---|
| `crash_source_coverage_yearly` | `stg_worldbank_kenya_crash_coverage` | Annual accepted source-row coverage, not crash or casualty totals |
| `national_road_mortality_yearly` | `stg_world_bank_national_indicator` | Country-level annual mortality observations; null values remain missing |
| `osm_road_segments` | `stg_osm_road_segment` | Bounded OSM road ways with geometry, query bounding box, and attribution |

These are separate-domain views, not integrated analytical outputs. Each reads exactly one staging table and none joins or derives values from another source. dbt schema tests enforce required fields and allowed crash-source variants; singular tests check aggregate grain/counts, indicator null consistency, and OSM geometry/SRID/attribution. NASA POWER remains in separate CSV staging because it has no database loader.

Prefect provides independent acquisition/load flows for the database-backed sources and a fetch-only flow for NASA POWER. Acquisition retries are limited to transient HTTP errors; database retries reuse the same manifest, relying on loader upserts for idempotency. Only the public national-indicator flow has a monthly schedule; OSM queries require an explicit bounding box, and licensed crash-source processing is manual and aggregate-only. A local Prefect server stores run history on the user's machine.

## M7 profiles and M8 dashboard

The analytics profile readers use the latest loaded mart snapshot independently:

- The national indicator profile retains missing years and plots only observed annual values.
- Licensed coverage is filtered to one approved source variant and reports accepted source rows only.
- OSM inventory is selected by extract run and reports way counts, bounding box, and highway-tag distribution.

The Streamlit dashboard runs read-only database transactions and does not join source domains. The dashboard is local by design; no licensed source file or event-level record is bundled for public demonstration. NASA POWER remains a separate CSV profile because it has no database loader.
