CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE IF NOT EXISTS dim_source (
    source_key BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_name TEXT NOT NULL UNIQUE,
    dataset_version TEXT,
    license TEXT,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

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
