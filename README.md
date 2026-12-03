# ROADINTEL

ROADINTEL is a portfolio project for reproducible road-safety data engineering in Kenya. The first milestone is deliberately small: ingest a CSV of reported crashes, preserve the original file, validate and standardize records, and write curated and quarantined outputs with a run manifest.

> **Data note:** No external crash dataset is included or used yet. `data/sample/reported_crashes.csv` contains invented demonstration records; they are not real crash reports and must not be used to draw conclusions about road safety.

## Current scope

- Local, repeatable batch ingestion from CSV.
- Immutable raw input snapshots identified by a content hash.
- Required-field, timestamp, coordinate-range, and per-file source-ID duplicate checks.
- Curated CSV, quarantined CSV, and JSON run manifest.
- Optional PostgreSQL/PostGIS service and starter schema for the next milestone.

This MVP analyzes reported records only. It does not estimate actual crash incidence, exposure-adjusted risk, causation, or future accident probability.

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

The manifest records the input SHA-256, run time, record counts, and output paths. The original source file is copied byte-for-byte into the raw folder before processing.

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

The database listens on `localhost:5432`. The Compose service requires the password from your local `.env` file and will not start without it. The starter schema is in `sql\init.sql`; the first pipeline milestone writes portable CSV outputs and does not yet load the warehouse. It keeps a timestamp text value and a separate nullable UTC timestamp so timezone-naive source values are not silently assigned a timezone.

Stop the service with `docker compose down`. To preserve its local database volume, do not add `-v`.

## Next milestones

1. Verify the selected public crash dataset's license, fields, coverage, and geographic quality before using real data.
2. Add a source-specific adapter and documented provenance for that dataset.
3. Add tests for source-specific transformations and database loading.
4. Load validated records into PostGIS and add spatial/temporal analysis.
5. Add a focused dashboard after the pipeline and analytical limits are clear.

Do not commit restricted source data or present synthetic fixtures as observations.

## License

The ROADINTEL project code is licensed under the MIT License; see `LICENSE`. This license does not grant rights to any external datasets added in the future. Follow each dataset's own license and attribution requirements before redistributing it.
