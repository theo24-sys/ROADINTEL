select
    run_id,
    country_iso3,
    country_name,
    indicator_code,
    indicator_name,
    observation_year,
    indicator_value,
    value_is_missing,
    unit,
    observation_status,
    api_last_updated,
    acquired_at,
    source_response_sha256
from {{ source('roadintel_staging', 'national_indicator') }}
