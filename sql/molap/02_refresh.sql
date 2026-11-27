-- =====================================================================
-- BONUS - MOLAP-like pre-aggregated layer (PostgreSQL materialized views)
-- Run by sql/molap/03_benchmark.py (bonus, outside the main workflow). Created the first time, refreshed every run.
--
-- Rule (CLAUDE.md): never store AVG in a materialized view. Store SUMs and COUNTs,
-- divide at query time, so roll-ups stay exact.
-- =====================================================================

-- CUBE over 4 axes: every combination incl. sub-totals (NULL = "all"), 2^4 = 16 grouping sets.
CREATE MATERIALIZED VIEW IF NOT EXISTS dwh.mv_price_cube AS
SELECT d.year_num,
       p.segment,
       e.licence_type,
       s.event_type,
       GROUPING(d.year_num, p.segment, e.licence_type, s.event_type) AS grouping_id,
       count(*)                     AS game_days,
       sum(f.is_discounted)         AS discounted_days,
       sum(f.is_price_change)       AS price_changes,
       sum(f.final_price_usd)       AS sum_final_price,
       sum(f.regular_price_usd)     AS sum_regular_price,
       sum(f.discount_pct)          AS sum_discount_pct,
       sum(f.discount_pct) FILTER (WHERE f.is_discounted = 1) AS sum_discount_pct_when_discounted
FROM dwh.fact_price_daily f
JOIN dwh.dim_date d       ON d.date_key = f.date_key
JOIN dwh.dim_publisher p  ON p.publisher_key = f.publisher_key
JOIN dwh.dim_engine e     ON e.engine_key = f.engine_key
JOIN dwh.dim_sale_event s ON s.sale_event_key = f.sale_event_key
GROUP BY CUBE (d.year_num, p.segment, e.licence_type, s.event_type)
WITH NO DATA;

CREATE INDEX IF NOT EXISTS ix_mv_price_cube
  ON dwh.mv_price_cube (grouping_id, year_num, segment, licence_type, event_type);

-- ROLLUP of the date hierarchy year > quarter > month.
CREATE MATERIALIZED VIEW IF NOT EXISTS dwh.mv_price_rollup_date AS
SELECT d.year_num, d.quarter_num, d.month_num,
       GROUPING(d.year_num, d.quarter_num, d.month_num) AS grouping_id,
       count(*)                 AS game_days,
       sum(f.is_discounted)     AS discounted_days,
       sum(f.final_price_usd)   AS sum_final_price,
       sum(f.regular_price_usd) AS sum_regular_price,
       sum(f.discount_pct)      AS sum_discount_pct
FROM dwh.fact_price_daily f
JOIN dwh.dim_date d ON d.date_key = f.date_key
GROUP BY ROLLUP (d.year_num, d.quarter_num, d.month_num)
WITH NO DATA;

CREATE INDEX IF NOT EXISTS ix_mv_price_rollup_date
  ON dwh.mv_price_rollup_date (grouping_id, year_num, quarter_num, month_num);

REFRESH MATERIALIZED VIEW dwh.mv_price_cube;
REFRESH MATERIALIZED VIEW dwh.mv_price_rollup_date;
