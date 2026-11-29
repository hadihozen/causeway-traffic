-- Independent cross-check of the scorer (read-only). Observed level of a bucket =
-- the stored +0 observation row whose target_time is that bucket (C-1 says these
-- agree with the scorer's own level for all 1112 rows).
WITH obs AS (
  SELECT DISTINCT location_id, direction, target_time, congestion_level AS lvl
  FROM prediction_results
  WHERE data_source='real' AND horizon_minutes=0 AND generated_at < '2026-11-25T15:05:00Z'
    AND confidence_basis LIKE '%observed class of the latest bucket%'
), f AS (
  SELECT p.* FROM prediction_results p
  WHERE p.data_source='real' AND p.method='random_forest' AND p.horizon_minutes IN (30,60,120)
    AND p.generated_at < '2026-11-25T15:05:00Z'
    AND p.target_time + interval '5 minutes' <= '2026-11-25T15:05:00Z'
)
SELECT f.horizon_minutes h, count(*) n,
       round(avg((f.congestion_level = o.lvl)::int)::numeric, 4) acc_model,
       round(avg((coalesce(pa.lvl, pb.lvl) = o.lvl)::int)::numeric, 4) acc_persist,
       sum((coalesce(pa.lvl,pb.lvl) IS NULL)::int) no_persist
FROM f JOIN obs o ON o.location_id=f.location_id AND o.direction=f.direction AND o.target_time=f.target_time
LEFT JOIN obs pa ON pa.location_id=f.location_id AND pa.direction=f.direction AND pa.target_time=f.target_time - make_interval(mins => f.horizon_minutes)
LEFT JOIN obs pb ON pb.location_id=f.location_id AND pb.direction=f.direction AND pb.target_time=f.target_time - make_interval(mins => f.horizon_minutes + 5)
GROUP BY 1 ORDER BY 1;
-- duplicates check: any bucket with two different stored +0 levels?
SELECT count(*) AS buckets_with_two_levels FROM (
  SELECT location_id, direction, target_time FROM prediction_results
  WHERE data_source='real' AND horizon_minutes=0 AND confidence_basis LIKE '%observed class of the latest bucket%'
  GROUP BY 1,2,3 HAVING count(DISTINCT congestion_level) > 1) x;
