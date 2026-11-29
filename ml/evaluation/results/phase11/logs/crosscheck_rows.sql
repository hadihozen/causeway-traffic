SELECT f.id, l.code, f.direction, f.horizon_minutes h, f.generated_at, f.target_time, f.congestion_level forecast, f.confidence_level conf,
  (SELECT string_agg(DISTINCT z.congestion_level, ',') FROM prediction_results z WHERE z.horizon_minutes=0 AND z.location_id=f.location_id AND z.direction=f.direction AND z.target_time=f.target_time AND z.confidence_basis LIKE '%observed class%') observed_same_pair,
  (SELECT string_agg(DISTINCT z.congestion_level, ',') FROM prediction_results z WHERE z.horizon_minutes=0 AND z.location_id=f.location_id AND z.direction<>f.direction AND z.target_time=f.target_time AND z.confidence_basis LIKE '%observed class%') observed_other_dir,
  (SELECT string_agg(DISTINCT z.congestion_level, ',') FROM prediction_results z WHERE z.horizon_minutes=0 AND z.location_id<>f.location_id AND z.location_id IN (1,2) AND z.direction=f.direction AND z.target_time=f.target_time AND z.confidence_basis LIKE '%observed class%') observed_other_loc,
  (SELECT string_agg(DISTINCT z.congestion_level, ',') FROM prediction_results z WHERE z.horizon_minutes=0 AND z.location_id=f.location_id AND z.direction=f.direction AND z.target_time=f.target_time - make_interval(mins=>f.horizon_minutes) AND z.confidence_basis LIKE '%observed class%') persistence_anchor,
  (SELECT count(DISTINCT t.camera_region_id) FROM traffic_records t WHERE t.data_source='real' AND t.location_id=f.location_id AND t.direction=f.direction AND t.observed_at>=f.target_time AND t.observed_at<f.target_time+interval '5 min') regions_in_bucket,
  (SELECT max(t.created_at) FROM traffic_records t WHERE t.data_source='real' AND t.location_id=f.location_id AND t.direction=f.direction AND t.observed_at>=f.target_time AND t.observed_at<f.target_time+interval '5 min') last_created
FROM prediction_results f JOIN locations l ON l.id=f.location_id
WHERE f.method='random_forest' AND f.data_source='real' AND (
 (f.location_id=1 AND f.direction='MY_TO_SG' AND f.horizon_minutes=30 AND f.target_time='2026-11-25T09:00:00Z') OR
 (f.location_id=2 AND f.direction='SG_TO_MY' AND f.horizon_minutes=60 AND f.target_time='2026-11-25T12:00:00Z') OR
 (f.location_id=1 AND f.direction='SG_TO_MY' AND f.horizon_minutes=120 AND f.target_time='2026-11-25T10:30:00Z'))
ORDER BY f.id;
SELECT region.location_id, region.direction, count(*) FILTER (WHERE region.is_active AND region.is_confirmed) active_confirmed, count(*) total FROM camera_regions region GROUP BY 1,2 ORDER BY 1,2;
