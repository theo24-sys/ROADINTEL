select run_id, source_variant, observation_year
from {{ ref('crash_source_coverage_yearly') }}
group by run_id, source_variant, observation_year
having count(*) > 1
    or min(observation_year) < 1900
    or max(observation_year) > 2100
    or min(source_record_count) <= 0
