select run_id, country_iso3, indicator_code, observation_year
from {{ ref('national_road_mortality_yearly') }}
group by run_id, country_iso3, indicator_code, observation_year
having count(*) > 1
    or bool_or(value_is_missing <> (indicator_value is null))
    or min(observation_year) < 1900
    or max(observation_year) > 2100
