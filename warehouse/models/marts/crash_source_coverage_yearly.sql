select
    run_id,
    source_variant,
    observation_year,
    source_record_count,
    source_file_name,
    source_file_sha256,
    ingested_at,
    acquired_at
from {{ source('roadintel_staging', 'crash_coverage') }}
