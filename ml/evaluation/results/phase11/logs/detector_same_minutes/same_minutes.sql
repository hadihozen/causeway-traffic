SHOW default_transaction_read_only;
WITH f AS (SELECT DISTINCT ON (image_id) image_id, created_at, inference_ms FROM traffic_records WHERE data_source='real' AND created_at >= '2026-11-25 15:20:00+00' AND created_at < '2026-11-25 15:50:00+00' ORDER BY image_id, created_at)
SELECT date_trunc('minute', created_at) AS minute, count(*) AS frames, round(percentile_cont(0.5) WITHIN GROUP (ORDER BY inference_ms)::numeric,1) AS median_ms FROM f GROUP BY 1 ORDER BY 1;
