# MOLAP bonus - benchmark

Median of 15 executions after one warm-up run, PostgreSQL 16 in Docker, local laptop.

| Query | Star schema (ms) | Materialized view (ms) | Speed-up | Rows |
|---|---:|---:|---:|---:|
| A. % on sale and discount depth by year x segment | 518.0 | 0.87 | x593 | 60 / 60 |
| B. Discount depth by sale-event type (roll-up of every other axis) | 385.8 | 0.64 | x602 | 4 / 4 |
| C. % on sale per year > quarter > month (ROLLUP of the date hierarchy) | 1724.7 | 1.15 | x1496 | 245 / 245 |

## Cube Core (pre-aggregation `molap.price_daily_monthly`)

Same questions sent to Cube's SQL API (port 15432). Cube reads its rollup table (about 18k rows) instead of the fact. The time includes Cube's own layer (SQL parsing, query planning, one more network hop), which is why it is slower than a direct materialized view but still much faster than the star schema.

| Query | Cube SQL API (ms) | Rows |
|---|---:|---:|
| A. % on sale and discount depth by year x segment | 115.9 | 60 |
| B. Discount depth by sale-event type (roll-up of every other axis) | 75.6 | 4 |
| C. % on sale per month (date hierarchy) | 115.7 | 171 |

Cube rollup storage in PostgreSQL (schema `molap`): 2 table(s), 5296 kB.

## Storage

| Relation | Size | Approx. rows |
|---|---:|---:|
| fact_price_daily | 380 MB | 2660000 |
| dim_date | 1368 kB | 9496 |
| mv_price_cube | 392 kB | 1508 |
| dim_game | 248 kB | 988 |
| bridge_game_genre | 232 kB | 2623 |
| dim_publisher | 184 kB | 643 |
| mv_price_rollup_date | 64 kB | 245 |
| dim_sale_event | 48 kB | 60 |
| dim_engine | 48 kB | 77 |
| dim_genre | 48 kB | -1 |
| etl_audit | 32 kB | -1 |

Full refresh of both materialized views: **16.6 s** (run by this script; re-run it after each ETL load).
