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
    PRIMARY KEY (run_id, indicator_code, country_iso3, observation_year),
    CHECK (value_is_missing = (indicator_value IS NULL)),
    CHECK (jsonb_typeof(raw_observation) = 'object'),
    CHECK (source_response_sha256 ~ '^[0-9a-f]{64}$')
);

CREATE INDEX IF NOT EXISTS stg_world_bank_indicator_year_idx
    ON stg_world_bank_national_indicator (indicator_code, country_iso3, observation_year);

CREATE TABLE IF NOT EXISTS stg_worldbank_kenya_crash_coverage (
    run_id TEXT NOT NULL,
    source_variant TEXT NOT NULL
        CHECK (source_variant IN ('manualcode', 'algorithmcode')),
    observation_year SMALLINT NOT NULL
        CHECK (observation_year BETWEEN 1900 AND 2100),
    source_record_count BIGINT NOT NULL CHECK (source_record_count > 0),
    source_file_name TEXT NOT NULL,
    source_file_sha256 CHAR(64) NOT NULL
        CHECK (source_file_sha256 ~ '^[0-9a-f]{64}$'),
    ingested_at TIMESTAMPTZ NOT NULL,
    acquired_at TIMESTAMPTZ,
    PRIMARY KEY (run_id, source_variant, observation_year)
);

CREATE TABLE IF NOT EXISTS stg_osm_road_segment (
    run_id TEXT NOT NULL,
    osm_way_id BIGINT NOT NULL,
    highway TEXT NOT NULL,
    geometry GEOMETRY(LineString, 4326) NOT NULL,
    tags JSONB NOT NULL,
    osm_data_timestamp TIMESTAMPTZ,
    bbox_south DOUBLE PRECISION NOT NULL,
    bbox_west DOUBLE PRECISION NOT NULL,
    bbox_north DOUBLE PRECISION NOT NULL,
    bbox_east DOUBLE PRECISION NOT NULL,
    retrieved_at TIMESTAMPTZ NOT NULL,
    source_response_sha256 CHAR(64) NOT NULL,
    license TEXT NOT NULL,
    attribution TEXT NOT NULL,
    raw_element JSONB NOT NULL,
    PRIMARY KEY (run_id, osm_way_id),
    CHECK (osm_way_id > 0),
    CHECK (jsonb_typeof(tags) = 'object'),
    CHECK (jsonb_typeof(raw_element) = 'object'),
    CHECK (source_response_sha256 ~ '^[0-9a-f]{64}$'),
    CHECK (bbox_south < bbox_north),
    CHECK (bbox_west < bbox_east),
    CHECK (bbox_south >= -5.0 AND bbox_north <= 5.5),
    CHECK (bbox_west >= 33.5 AND bbox_east <= 42.5)
);

CREATE INDEX IF NOT EXISTS stg_osm_road_segment_geom_gix
    ON stg_osm_road_segment USING GIST (geometry);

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
