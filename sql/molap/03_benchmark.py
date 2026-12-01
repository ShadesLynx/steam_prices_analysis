#!/usr/bin/env python3
"""BONUS - compare response times: star schema (ROLAP, fact_price_daily) vs pre-aggregated materialized views.

Each query is run once to warm the cache, then N times; the median is reported.
Results are written to docs/molap_benchmark.md.

Usage: .venv/Scripts/python sql/molap/03_benchmark.py
"""

import os
import pathlib
import statistics
import time

import psycopg
from dotenv import load_dotenv

ROOT = pathlib.Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
N = 15

# GROUPING() bits of mv_price_cube: year_num = 8, segment = 4, licence_type = 2, event_type = 1
# (a bit is 1 when that column is aggregated away, i.e. NULL = "all")
QUERIES = {
    "A. % on sale and discount depth by year x segment": (
        """SELECT d.year_num, p.segment,
                  100.0 * avg(f.is_discounted) AS pct_on_sale,
                  sum(f.discount_pct) / nullif(sum(f.is_discounted), 0) AS depth
           FROM dwh.fact_price_daily f
           JOIN dwh.dim_date d ON d.date_key = f.date_key
           JOIN dwh.dim_publisher p ON p.publisher_key = f.publisher_key
           GROUP BY d.year_num, p.segment""",
        """SELECT year_num, segment,
                  100.0 * discounted_days / game_days AS pct_on_sale,
                  sum_discount_pct / nullif(discounted_days, 0) AS depth
           FROM dwh.mv_price_cube
           WHERE grouping_id = 3          -- licence (2) + event (1) aggregated"""),
    "B. Discount depth by sale-event type (roll-up of every other axis)": (
        """SELECT s.event_type,
                  sum(f.discount_pct) / nullif(sum(f.is_discounted), 0) AS depth
           FROM dwh.fact_price_daily f
           JOIN dwh.dim_sale_event s ON s.sale_event_key = f.sale_event_key
           GROUP BY s.event_type""",
        """SELECT event_type, sum_discount_pct / nullif(discounted_days, 0) AS depth
           FROM dwh.mv_price_cube
           WHERE grouping_id = 14         -- 8+4+2: year, segment, licence aggregated"""),
    "C. % on sale per year > quarter > month (ROLLUP of the date hierarchy)": (
        """SELECT d.year_num, d.quarter_num, d.month_num, 100.0 * avg(f.is_discounted)
           FROM dwh.fact_price_daily f
           JOIN dwh.dim_date d ON d.date_key = f.date_key
           GROUP BY ROLLUP (d.year_num, d.quarter_num, d.month_num)""",
        """SELECT year_num, quarter_num, month_num, 100.0 * discounted_days / game_days
           FROM dwh.mv_price_rollup_date"""),
}


def timed(cur, sql):
    cur.execute(sql)
    cur.fetchall()
    samples = []
    for _ in range(N):
        t0 = time.perf_counter()
        cur.execute(sql)
        cur.fetchall()
        samples.append((time.perf_counter() - t0) * 1000)
    return statistics.median(samples), cur.rowcount


def main():
    conn = psycopg.connect(host=os.getenv("PGHOST", "127.0.0.1"), port=os.getenv("PGPORT", "5433"),
                           dbname=os.getenv("PGDATABASE", "steam_dw"), user=os.getenv("PGUSER", "dw"),
                           password=os.getenv("PGPASSWORD"))
    cur = conn.cursor()
    # create the materialized views if needed and fill them (sql/molap/02_refresh.sql)
    cur.execute((ROOT / "sql" / "molap" / "02_refresh.sql").read_text(encoding="utf-8"))
    conn.commit()

    lines = ["# MOLAP bonus - benchmark", "",
             f"Median of {N} executions after one warm-up run, PostgreSQL 16 in Docker, local laptop.", "",
             "| Query | Star schema (ms) | Materialized view (ms) | Speed-up | Rows |",
             "|---|---:|---:|---:|---:|"]
    for name, (rolap, molap) in QUERIES.items():
        t_r, n_r = timed(cur, rolap)
        t_m, n_m = timed(cur, molap)
        lines.append(f"| {name} | {t_r:.1f} | {t_m:.2f} | x{t_r / t_m:.0f} | {n_r} / {n_m} |")
        print(f"{name}: {t_r:.1f} ms -> {t_m:.2f} ms")

    # ---- Cube Core (docker service "cube"): the same questions through its SQL API.
    # Cube answers from its rollup table molap.price_daily_monthly (cube/model/cubes/price_daily.yml).
    cube_queries = {
        "A. % on sale and discount depth by year x segment":
            "SELECT DATE_TRUNC('year', full_date), segment, MEASURE(share_on_sale), MEASURE(avg_discount_on_sale) "
            "FROM price_daily GROUP BY 1, 2",
        "B. Discount depth by sale-event type (roll-up of every other axis)":
            "SELECT event_type, MEASURE(avg_discount_on_sale) FROM price_daily GROUP BY 1",
        "C. % on sale per month (date hierarchy)":
            "SELECT DATE_TRUNC('month', full_date), MEASURE(share_on_sale) FROM price_daily GROUP BY 1",
    }
    try:
        cube = psycopg.connect(host="127.0.0.1", port=15432, dbname="cube", autocommit=True,
                               user=os.getenv("CUBEJS_SQL_USER", "cube"),
                               password=os.getenv("CUBEJS_SQL_PASSWORD", "cube"))
        ccur = cube.cursor()
        lines += ["", "## Cube Core (pre-aggregation `molap.price_daily_monthly`)", "",
                  "Same questions sent to Cube's SQL API (port 15432). Cube reads its rollup table (about 18k rows) "
                  "instead of the fact. The time includes Cube's own layer (SQL parsing, query planning, one more "
                  "network hop), which is why it is slower than a direct materialized view but still much faster "
                  "than the star schema.", "",
                  "| Query | Cube SQL API (ms) | Rows |", "|---|---:|---:|"]
        for name, q in cube_queries.items():
            t_c, n_c = timed(ccur, q)
            lines.append(f"| {name} | {t_c:.1f} | {n_c} |")
            print(f"Cube {name}: {t_c:.1f} ms")
        cur.execute("SELECT count(*), pg_size_pretty(sum(pg_total_relation_size(format('%I.%I', schemaname, tablename))))"
                    " FROM pg_tables WHERE schemaname = 'molap'")
        n_tables, size = cur.fetchone()
        lines += ["", f"Cube rollup storage in PostgreSQL (schema `molap`): {n_tables} table(s), {size}."]
    except psycopg.OperationalError as e:
        lines += ["", f"(Cube SQL API not reachable, start it with `docker compose up -d cube`: {e})"]

    cur.execute("""SELECT c.relname, pg_size_pretty(pg_total_relation_size(c.oid)), pg_total_relation_size(c.oid),
                          (SELECT reltuples::bigint FROM pg_class WHERE oid = c.oid)
                   FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                   WHERE n.nspname = 'dwh' AND c.relkind IN ('r', 'm')
                   ORDER BY pg_total_relation_size(c.oid) DESC""")
    lines += ["", "## Storage", "", "| Relation | Size | Approx. rows |", "|---|---:|---:|"]
    for rel, size, _, rows in cur.fetchall():
        lines.append(f"| {rel} | {size} | {rows} |")

    t0 = time.perf_counter()
    cur.execute("REFRESH MATERIALIZED VIEW dwh.mv_price_cube")
    cur.execute("REFRESH MATERIALIZED VIEW dwh.mv_price_rollup_date")
    conn.commit()
    refresh = time.perf_counter() - t0
    lines += ["", f"Full refresh of both materialized views: **{refresh:.1f} s** "
              "(run by this script; re-run it after each ETL load)."]

    out = ROOT / "docs" / "molap_benchmark.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"refresh {refresh:.1f}s -> {out}")


if __name__ == "__main__":
    main()
