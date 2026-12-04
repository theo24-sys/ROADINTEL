# ROADINTEL portfolio case study

## Project summary

ROADINTEL is a reproducible data-engineering project for Kenya road-safety information. It ingests heterogeneous sources, validates and preserves provenance, loads domain-specific data into PostgreSQL/PostGIS, builds separate dbt marts, and orchestrates independent pipelines with Prefect.

The deliverable is an ingestion-quality and coverage system—not a crash-risk prediction or hotspot model. The available sources differ in geography, time coverage, record meaning, and permitted use. ROADINTEL preserves those boundaries in both its storage design and dashboard.

## Problem and design

Road-safety sources can be incomplete, differently defined, and subject to distinct reuse conditions. Treating every dataset as compatible crash-event data would create misleading analysis and could violate source terms.

The system therefore:

- Preserves raw acquisition artifacts and hashes where appropriate, validates inputs, quarantines invalid rows, and emits run manifests.
- Stores World Bank national indicators, aggregate-only licensed-source coverage, and bounded OSM roads in separate staging tables.
- Keeps the NASA POWER weather adapter separate because no database loader is implemented.
- Uses dbt views with one staging source apiece and quality tests for domain-specific invariants.
- Uses independent Prefect flows with bounded retries, idempotent database loaders, and local run history.
- Provides a read-only dashboard with separate source panels and explicit limitations.

## What the dashboard reports

- **National indicator:** observed annual country-level mortality values and missing-observation counts. Missing years remain missing.
- **Licensed source coverage:** accepted input-row counts by year, one source variant at a time. These are not verified crashes, casualties, or fatalities. No source files or event-level rows are shown.
- **OSM inventory:** a map, way counts, bounding box, and highway-tag distribution for an explicitly selected extract. This is not a road-safety measure.
- **Sources, runs & quality:** source scope, latest successfully loaded snapshots, and live checks of current mart rows. This is not a complete Prefect failure history or dbt test-run history.
- **Method & limitations:** source definitions, missing-data handling, and gates for any future integrated analysis.

No values are joined across panels. The dashboard does not identify hotspots, rank road segments, estimate causal effects, or infer risk from source-row counts.

## Engineering outcomes

- CSV and API ingestion with schema/domain checks, quarantine handling, provenance, and deterministic run manifests.
- Transactional PostgreSQL/PostGIS loaders with idempotent upserts.
- Three isolated dbt marts and automated tests for required values, aggregate grain/counts, null consistency, geometry, SRID, and attribution.
- Prefect flows for public indicator, bounded OSM, aggregate-only licensed coverage, and separate NASA POWER acquisition.
- Local Streamlit presentation requiring a read-only database connection.
- Unit tests run in GitHub Actions; the warehouse can also be validated locally with `dbt build`.

## Local demo

1. Install the project and optional tools:

   ```powershell
   .\.venv\Scripts\python.exe -m pip install -e ".[warehouse,orchestration,presentation]"
   ```

2. Configure a local `.env` with `POSTGRES_PASSWORD` and start PostGIS with `docker compose up -d`.
3. Set local credentials in PowerShell, then acquire and load the public sources:

   ```powershell
   $passwordLine = Get-Content .env | Where-Object { $_ -match '^POSTGRES_PASSWORD=' } | Select-Object -First 1
   $env:POSTGRES_PASSWORD = $passwordLine.Substring('POSTGRES_PASSWORD='.Length).Trim('"')
   $escapedPassword = [uri]::EscapeDataString($env:POSTGRES_PASSWORD)
   $env:ROADINTEL_DATABASE_URL = "postgresql://roadintel:$escapedPassword@localhost:5432/roadintel"
   .\.venv\Scripts\roadintel-flow.exe worldbank-indicator
   .\.venv\Scripts\roadintel-flow.exe osm-roads --bbox=-1.2905,36.8200,-1.2895,36.8210 --provider osm-api
   ```

   The licensed-source panel is optional and requires the approved local CSVs; they are not included in the repository.

4. Build the marts:

   ```powershell
   .\.venv\Scripts\dbt.exe build --project-dir warehouse --profiles-dir warehouse
   ```

5. Start the dashboard:

   ```powershell
   .\.venv\Scripts\streamlit.exe run src\roadintel\dashboard\app.py
   ```

   Review the national indicator, OSM road inventory, source coverage, loaded-run checks, and methodology/limitations pages. The OSM map shows road inventory only; it does not mark crashes or hotspots.

For acquisition and scheduling commands, see the project [README](../README.md). Local demo data, raw payloads, and licensed source files are not included in the repository.

## Deployment safety

The repository includes only the explicitly synthetic crash fixture, not licensed crash CSVs or private raw acquisitions. The repository hygiene tests fail if restricted data paths, licensed source filenames, common secret files, or embedded PostgreSQL URL credentials are found in tracked inputs or production code. Configure the dashboard database URL only through Streamlit Secrets and use a database role restricted to `SELECT` on the marts. The repository checks cannot inspect Streamlit Cloud's Secrets or deployed runtime; verify those separately.

## Interpretation and reuse limits

The licensed World Bank microdata adapter emits only annual source-row aggregates. Access approval does not grant redistribution rights or permission to link datasets. The public HDX workbook is also used only for source-row coverage. OSM attribution and ODbL obligations remain applicable; external data rights are not granted by the ROADINTEL code license.

Integrated event-level or road-segment analysis remains gated on verified data definitions, suitable data and coverage, written permission for any proposed linkage, a defensible exposure denominator, and a documented evaluation design. See [analytics readiness](analytics_readiness.md).
