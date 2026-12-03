select
    run_id,
    osm_way_id,
    highway,
    geometry,
    tags,
    bbox_south,
    bbox_west,
    bbox_north,
    bbox_east,
    retrieved_at,
    source_response_sha256,
    license,
    attribution
from {{ source('roadintel_staging', 'osm_road_segment') }}
