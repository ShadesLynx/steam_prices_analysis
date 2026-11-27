# MOLAP bonus - benchmark

Median of 15 executions after one warm-up run, PostgreSQL 16 in Docker, local laptop.

| Query | Star schema (ms) | Materialized view (ms) | Speed-up | Rows |
|---|---:|---:|---:|---:|
| A. % on sale and discount depth by year x segment | 656.8 | 1.12 | x587 | 60 / 60 |
| B. Discount depth by sale-event type (roll-up of every other axis) | 454.5 | 0.82 | x556 | 4 / 4 |
| C. % on sale per year > quarter > month (ROLLUP of the date hierarchy) | 1632.3 | 1.18 | x1385 | 245 / 245 |

## Storage

| Relation | Size | Approx. rows |
|---|---:|---:|
| fact_price_daily | 380 MB | 2620000 |
| dim_date | 1368 kB | 9496 |
| mv_price_cube | 320 kB | 1508 |
| dim_game | 248 kB | 988 |
| bridge_game_genre | 232 kB | 2623 |
| dim_publisher | 184 kB | 643 |
| mv_price_rollup_date | 64 kB | 245 |
| dim_engine | 48 kB | 77 |
| dim_genre | 48 kB | -1 |
| dim_sale_event | 48 kB | 60 |
| etl_audit | 32 kB | -1 |

Full refresh of both materialized views: **17.4 s** (run by this script; re-run it after each ETL load).
