# CLAUDE.md: project context for Claude Code

Read this first. It explains what this repo is, the constraints, and how to help without breaking them.
Keep this file up to date (see "Current status" at the bottom).

## What we are building
A **data warehouse on Steam game prices and discounts**, for a university mini-project
(ISET Charguia, Licence DSI, data warehouse course). Two students work as a pair.
Question we study: how do prices and discounts relate to **seasons / sale events, genres, game engines,
publishers, and segment (Indie / AA / AAA)**, and are there emerging patterns
(launch-price inflation by year, price decay after release, publishers that discount most).

Stack: **PostgreSQL + Apache Hop (ETL) + Metabase (dashboards) + Docker Compose.** Python only for API extraction.

## Hard constraints from the teacher (do not violate)
1. **The fact table must have MORE THAN 2,000,000 rows.**
2. One fact table with a stated grain, **at least 4 dimensions**, at least one multi-level hierarchy, a time dimension, surrogate keys.
3. ETL in **Apache Hop**: dimensions first, fact after; a workflow chaining pipelines with row-count controls;
   **re-runnable without errors or duplicates**.
4. Metabase dashboards showing at least one **roll-up, drill-down and slice/dice**.
5. Bonus: MOLAP layer (materialized views with `ROLLUP`/`CUBE`), with before/after timings.
6. Deliverables: PDF report, Hop project, SQL scripts, `docker-compose.yaml`, reproduction instructions.
7. **Oral exam is individual.** Each student must be able to explain and modify everything live
   (add a dimension/measure, explain a join, debug an introduced bug).

## How to help (important)
- **Teach while you build.** Prefer simple, readable solutions over clever ones. Explain *why* in comments or in the PR text.
  Never add something the students could not explain at the oral.
- Ask before big design changes (grain, dimensions, key strategy). Small fixes: just do them.
- Do not silently change the schema: update `sql/init/01_ddl.sql`, the Hop pipelines and this file together.
- The report, and the students' explanations of their own choices, must be in **their own words**. Do not write report prose
  unless asked; help with structure and facts instead.
- Code, identifiers, commits and comments in **English**. The report is probably in French.

## Data sources (see README for licences)
| Source | Use |
|---|---|
| FronkonGames Steam Games Dataset (Hugging Face / Kaggle, MIT) | game, publisher, genre, owners (current snapshot, no history) |
| **IsThereAnyDeal API v2** | Steam **US/USD** price-change log, the source of the fact |
| Wikidata (P1733 Steam app ID, P408 engine) | engines (expect many "Unknown") |
| Valve Steamworks docs / Steam news | sale-event calendar, hand-made CSV in `data/ref/` |
| Mendeley "Steam Games Dataset" (CC BY 4.0) | **fallback only**: 2,000 apps, 2019-2020, needs hourly grain to pass 2M |

**Never use SteamDB.info** (its FAQ forbids scraping, even for coursework). Do not suggest scraping it.
ITAD: keep API responses **unmodified** in staging, do not redistribute raw data, cite ITAD.

## Architecture and layout
```
collect/   Python extraction ONLY (API -> raw JSON, throttled, resumable). No business transformation here.
data/raw/  raw downloads (git-ignored)      data/ref/  small hand-made CSVs (committed, with source_url)
hop/       Apache Hop project: pipelines p01..p06, workflow wf_main.hwf
sql/init/  DDL (00_create_metabase_db.sql, 01_ddl.sql incl. reporting views)   sql/molap/
metabase/  exported questions + screenshots     report/  final PDF
```
**All transformation (cleaning, typing, dedup, lookups, loading) is done in Hop**, as the course requires.
The one deliberate exception: the daily expansion in `p06` uses a SQL `generate_series` query inside a Hop *Table input*
(faster than Clone Row on millions of rows). Be ready to explain the pure-Hop alternative.

## Data model (star schema, schemas `stg` and `dwh`)
- **Fact `dwh.fact_price_daily`**, grain: **one Steam game x one calendar day (UTC), Steam US store, price in effect at end of day.**
  PK `(game_key, date_key)`. Measures: `regular_price_usd`, `final_price_usd`, `discount_pct`, `discount_amount_usd`,
  `is_discounted`, `is_price_change`, `days_since_release`.
  Additivity: prices and discount % are **non-additive over time** (use AVG/MIN/MAX); flags and counts are additive.
- **Dimensions:** `dim_date` (day, ISO week, month, quarter, year, season), `dim_game`, `dim_publisher` (segment),
  `dim_engine` (licence type > family > engine), `dim_sale_event` (event type > event), `dim_genre` + `bridge_game_genre` (weighted).
- **Keys:** integer surrogate keys; `date_key` = YYYYMMDD; **key 0 = "Unknown" / "No event"** member in each dimension.
- **SCD:** Type 1 by default. Optional Type 2 demo on `dim_publisher.segment`.
- **Segment rule (Indie/AA/AAA)** is a documented **proxy**, not an official definition: publisher-level estimated gross
  (`owners midpoint x launch price`) with thresholds, plus a small override list. Store `segment_rule_version`.
  Always state its limits. **As implemented (rule v1, `p05`):** the *catalogue* price is used (the ITAD launch price is
  only known for the 987 tracked games, not for the rest of each publisher's catalogue); thresholds < $10M Indie,
  < $500M AA, else AAA; overrides in `data/ref/publisher_segment_override.csv`.

## ETL conventions (Apache Hop)
- Pipelines (one per ETL stage, each made of short chains): `p01_staging` (6 CSV -> stg), `p02_dim_date_engine_event`,
  `p03_dim_publisher`, `p04_dim_game_genre`, `p05_bridge_game_genre`, `p06_fact_price_daily`. Workflow: `wf_main.hwf`
  (10 actions). `p05` is separate because the bridge needs the keys that `p04` has just created.
  Explained step by step in `docs/etl_and_dashboard.md`.
- Day series use **DATE arithmetic** (`start + generate_series(0, n)`), never `generate_series(date, date, interval)`:
  that one returns timestamptz, depends on the Hop JVM time zone and lost 2030-12-31 under Africa/Tunis.
- **Keep pipelines simple, TP style**: CSV file input -> a few native transforms -> output. Python writes the CSV
  inputs (`collect/export_flat_csv.py`, shape only); cleaning stays in Hop (Filter rows, Sort + Unique rows, If null).
- Staging tables and the fact are **truncate + reload** (Table output "Truncate table"; the fact window = whole table,
  protected by the PK). Dimensions use Insert/Update on natural keys. A re-run gives identical counts.
- The workflow is a straight line (no Abort branches: a failed action stops it). MOLAP refresh is outside it
  (`sql/molap/03_benchmark.py`).
- `wf_main` writes row counts to `dwh.etl_audit` and **fails** if counts are wrong (e.g. fact <= 2,000,000, orphan keys, duplicates).
- **No passwords or hard-coded hosts in Hop connections.** Use `${PG_HOST}`, `${PG_PORT}`, `${PG_DB}`, `${PG_USER}`, `${PG_PASSWORD}`.
  CI fails otherwise.
- `.hpl`/`.hwf` are XML and merge badly: **one person edits a given file at a time.** Do not reformat or mass-edit them.
- If you must edit Hop XML by hand, keep diffs minimal and tell the user to reopen the file in the Hop GUI to validate it.

## Known pitfalls (check for these)
- Cents vs dollars (a 100x price bug): ITAD gives `amountInt` in cents; FronkonGames prices are in dollars.
- Time zones: ITAD timestamps carry offsets, convert to UTC. Sale windows start at 10:00 Pacific, treat `end_date` as **exclusive**.
- Always pass an early `since` to ITAD `history/v2`, otherwise only the last 3 months come back.
- Free-to-play games: price 0, no discount semantics; exclude from the fact, keep in `dim_game`.
- Multi-valued fields (publishers, genres): split to rows; genre totals need the **bridge weight** or they double count.
- Never store `AVG` in a materialized view: store sums and counts, divide at query time.
- Division by zero on free games: use `NULLIF`.
- Some FronkonGames CSV versions have a header with 39 columns but 40 data columns: check the first rows.
- Correlations: compute **per game**, not on millions of autocorrelated daily rows. Correlation is not causation.

## Commands
```bash
cp .env.example .env                              # set POSTGRES_PASSWORD, ITAD_API_KEY
docker compose up -d postgres metabase cube      # postgres on HOST port 5433 (5432 is used by the course TP), metabase :3000,
                                                  # cube (MOLAP) playground :4000, SQL API :15432
docker compose exec postgres psql -U dw -d steam_dw    # SQL shell
python collect/itad_collect.py --sample 50        # extraction pilot (then --sample 1000; resumable)
python collect/wikidata_engines.py                # engines
python collect/draft_sale_calendar.py --force     # redraft data/ref/sale_events.csv from the ITAD data
<HOP_HOME>/hop-run.bat -j steam_dw -e local -r local -f hop/wf_main.hwf   # ETL with the local Hop 2.15 client
python dashboard/metabase_setup.py                # (re)build the Metabase dashboard
python sql/molap/03_benchmark.py                  # MOLAP benchmark -> docs/molap_benchmark.md
```
The Docker `hop` service (`--profile etl`) exists but has **not been tested**; the local Hop client is used.
Postgres init scripts in `sql/init/` run **only on a fresh volume**. To re-apply: `docker compose down -v`.

## Git workflow
Protected `main`, PRs only, 1 approval from the other person, squash merge. Branches `feat/...`, `fix/...`, `docs/...`.
Commit prefixes: `feat:`, `fix:`, `docs:`, `chore:`, `data:`, `sql:`. See `CONTRIBUTING.md`.
**Never commit** `.env`, API keys, or anything in `data/raw/`. Never force-push `main`.

## Not yet verified (do not assume)
- Whether ITAD accepts coursework as "personal" use (email sent? reply?).
  (Measured: Steam-US history goes back to 2012 for the oldest games; the fact covers 2012-09-04 .. 2026-11-24.)
- Exact Docker image tags and Hop container env var names for our Hop version (Docker `hop` service untested).
- **Sale-event names.** `data/ref/sale_events.csv` was **detected from the ITAD data** (day where >= 15% of active
  games start a discount together, until the day >= 10% stop together; `collect/draft_sale_calendar.py`), and
  the names were inferred from the month. Every row has an empty `source_url`: check each event against Steam
  announcements and fill it in. Known gaps: Halloween 2022-2024 fall below the threshold; Nov 2019 is "Unidentified".
- Engine labels marked "to verify" in `data/ref/engine_family.csv`.
- Measured, not assumed: Wikidata engine coverage = **422 / 987 games (43%)**; the rest map to engine key 0.

## Current status (update this section as you go)
- [ ] Teacher validated the topic (outside her suggested list)
- [~] ITAD key OK (in `.env`); terms email still to confirm
- [x] 50-game pilot done (2026-11-25): avg **2,934 active days/game**, 108 price changes/game, all USD,
      `amount`*100 = `amountInt` always, history starts at release (median gap 0 days). 852 games needed for 2.5M,
      so **N = 1,000 games (about 2.9M rows)**. Selection: paid, >= 1,000 reviews, released before 2025-11-01,
      seeded random sample (seed 42) -> `data/raw/itad/selection.csv`. Collector: `collect/itad_collect.py`.
- Verified ITAD API facts: `POST /lookup/id/shop/61/v1` (body `["app/730", ...]`, batches of 100 OK),
  `GET /games/history/v2?id=&country=US&shops=61&since=...` returns entries newest-first:
  `timestamp` (with offset), `deal.price.amount|amountInt`, `deal.regular`, `deal.cut`. No rate-limit headers seen;
  the collector throttles to 1 call/s. docs.isthereanydeal.com blocks automated fetches.
- [x] Full collection: 1,000 games, all HTTP 200; 13 have an empty Steam-US history -> **987 games in the fact**.
- [x] `sql/init/01_ddl.sql` written (+ `00_create_metabase_db.sql`); a fresh volume builds cleanly.
- [x] Hop pipelines p01-p06 + `wf_main` (simplified 2026-12-01 from 10 pipelines / 15 actions to 6 / 10, same results). Hop files were generated by script, then run with Hop 2.15:
      **open and save each one once in Hop GUI** and make sure you can explain every transform.
- [x] **Fact = 2,880,182 rows** (2026-11-25). Simplified to TP style the same day (CSV inputs, short chains, straight
      workflow); from a fresh volume, two runs gave identical counts, 4/4 controls passed each time (`dwh.etl_audit`).
      A full run takes about 4.5 min (p06 about 4 min). p01 removes 190 duplicate ITAD rows and fills 8,839 missing
      publishers. 6/6 controls (2 staging + 4 fact). Calendar bug fixed 2026-12-01: dim_date now ends on 2030-12-31.
- [x] Metabase dashboard (13 cards): drill-down (Q1 date, Q4 licence > family), roll-up (Q1b pivot with sub-totals),
      slice/dice (4 dashboard filters). Built by `dashboard/metabase_setup.py`.
- [x] MOLAP benchmark: x260 to x1,300 faster, cube values identical to the star schema (`docs/molap_benchmark.md`).
- [x] **Cube Core** (2026-12-01): service `cube` (image `cubejs/cube:v1.8.30`), model `cube/model/cubes/price_daily.yml`,
      rollup `monthly` stored in PostgreSQL schema `molap` (about 18k rows). Metabase DB "Steam DW - Cube (MOLAP)" (SQL API
      :15432) + dashboard "MOLAP - answered by Cube pre-aggregates" (8 cards, Segment filter). Verified: every card
      uses the rollup (Cube `usedPreAggregations`), values identical to the star. Pitfall: filter time with
      `year_num` (rollup dimension); a raw `full_date >= ...` filter does NOT match the rollup and reads the fact.
- [ ] Verify sale-event names and fill `source_url`; verify engine rows marked "to verify".
- [ ] Open question: `days_since_release` is negative on 127,743 rows (331 games): the catalogue release date is
      the 1.0 / re-release date for Early Access and remastered games. Proposed fix (not applied, waiting for a
      decision): use LEAST(release_date, first ITAD price day) = "days since first sold".
- [ ] Known data issue to discuss: the same publisher under two spellings ("BANDAI NAMCO Entertainment" /
      "Bandai Namco Entertainment") gives two dimension members.
- [ ] Report PDF + mock oral
