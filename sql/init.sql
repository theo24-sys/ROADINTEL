CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE IF NOT EXISTS dim_source (
    source_key BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_name TEXT NOT NULL UNIQUE,
    dataset_version TEXT,
    license TEXT,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS stg_world_bank_national_indicator (
    run_id TEXT NOT NULL,
    country_iso3 CHAR(3) NOT NULL,
    country_iso2 CHAR(2),
    country_name TEXT NOT NULL,
    indicator_code TEXT NOT NULL,
    indicator_name TEXT NOT NULL,
    observation_year SMALLINT NOT NULL CHECK (observation_year BETWEEN 1900 AND 2100),
    indicator_value NUMERIC,
    value_is_missing BOOLEAN NOT NULL,
    unit TEXT,
    observation_status TEXT,
    decimal_places SMALLINT,
    api_source_id TEXT,
    api_source_name TEXT,
    source_note TEXT,
    source_organization TEXT,
    api_last_updated DATE,
    acquired_at TIMESTAMPTZ NOT NULL,
    source_response_sha256 CHAR(64) NOT NULL,
    raw_observation JSONB NOT NULL,
    PRIMARY KEY (run_id, indicator_code, country_iso3, observation_year)
);

CREATE INDEX IF NOT EXISTS stg_world_bank_indicator_year_idx
    ON stg_world_bank_national_indicator (indicator_code, country_iso3, observation_year);

CREATE TABLE IF NOT EXISTS fact_crash (
    crash_key BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_key BIGINT NOT NULL REFERENCES dim_source(source_key),
    source_id TEXT NOT NULL,
    crash_datetime_text TEXT NOT NULL,
    crash_datetime_utc TIMESTAMPTZ,
    severity TEXT,
    county TEXT,
    road_name TEXT,
    location GEOMETRY(Point, 4326) NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (source_key, source_id),
    CHECK (ST_X(location) BETWEEN 33.5 AND 42.5),
    CHECK (ST_Y(location) BETWEEN -5.0 AND 5.5)
);

CREATE INDEX IF NOT EXISTS fact_crash_location_gix
    ON fact_crash USING GIST (location);

CREATE INDEX IF NOT EXISTS fact_crash_datetime_idx
    ON fact_crash (crash_datetime_utc);
