select run_id, osm_way_id
from {{ ref('osm_road_segments') }}
where geometry is null
    or st_srid(geometry) <> 4326
    or st_geometrytype(geometry) <> 'ST_LineString'
    or not st_isvalid(geometry)
    or highway is null
    or attribution <> '© OpenStreetMap contributors'
