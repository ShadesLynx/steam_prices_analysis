# Walkthrough: see and test everything (same steps as the TP)

The TP followed this order: CSV files -> Hop GUI pipelines -> tables with PK/FK in PostgreSQL ->
Metabase questions -> dashboard. This project follows the same order. The differences are noted at each step.

| TP | This project |
|---|---|
| The teacher gave CSV files (dims + fact) | We **extract** the data ourselves with Python (`collect/`), into `data/` |
| Pipelines built in Hop GUI | Same: `hop/p01`...`p06` + workflow `wf_main.hwf`, opened in Hop GUI |
| PK/FK created in PostgreSQL | Same, written once in `sql/init/01_ddl.sql` (also run by the workflow) |
| PostgreSQL + Metabase in Docker | Same (`docker-compose.yml`), PostgreSQL on port **5433** |
| pgAdmin 4 to look at the tables | Same: pgAdmin 4 installed on the PC |
| Metabase questions + dashboard | Same, also rebuildable with `dashboard/metabase_setup.py` |

---

## 0. Start the containers

Open Docker Desktop, then in the project folder:

```powershell
docker compose up -d postgres metabase cube   # cube = MOLAP bonus (Cube Core)
docker compose ps          # both must be "Up", postgres "(healthy)"
```

---

## 1. The source files (the "CSV files" of the TP)

As in the TP, **every Hop pipeline reads CSV files**. Python downloads the sources and writes them as CSV
(`collect/export_flat_csv.py` only reshapes them; all cleaning is done in Hop):

| CSV file (input of Hop) | Content | Comes from |
|---|---|---|
| `data/staging/steam_games.csv` | Steam catalogue, 124,146 games (name, publisher, genres, owners, price...) | Hugging Face dataset |
| `data/staging/itad_price_events.csv` | **107,912 price changes** of 1,000 games (prices in cents) | IsThereAnyDeal API (raw JSON in `data/raw/itad/history/`) |
| `data/staging/wikidata_engines.csv` | game -> engine | Wikidata |
| `data/ref/engine_family.csv` | engine -> family, licence type | hand-made |
| `data/ref/sale_events.csv` | Steam sale calendar (59 events) | detected from the prices, to check by hand |
| `data/ref/publisher_segment_override.csv` | Indie / AA / AAA corrections | hand-made |

You can open any of these files in VS Code or Excel. Example: in `itad_price_events.csv`, Counter-Strike:
Condition Zero (app_id 100) goes from 999 cents to 99 cents on 2018-06-21 (Summer Sale).

---

## 2. The database in pgAdmin 4 (tables, PK, FK, data)

**Register the server** (once): pgAdmin -> right-click *Servers* -> *Register* -> *Server...*

| Tab | Field | Value |
|---|---|---|
| General | Name | `steam_dw (docker)` |
| Connection | Host name/address | `localhost` |
| | Port | **`5433`** (5432 is the local PostgreSQL 18, a different server!) |
| | Maintenance database | `steam_dw` |
| | Username / Password | `dw` / value of `POSTGRES_PASSWORD` in `.env` |

Then open: *steam_dw (docker) > Databases > steam_dw > Schemas*:

- **`stg`** = staging (raw copy, reloaded at each run)
- **`dwh`** = the star schema: `fact_price_daily`, `dim_date`, `dim_game`, `dim_publisher`, `dim_engine`,
  `dim_sale_event`, `dim_genre`, `bridge_game_genre`, plus `etl_audit` (controls)

**See the data:** right-click a table -> *View/Edit Data* -> *First 100 Rows*.

**See the primary and foreign keys:**
- one table: right-click `fact_price_daily` -> *Properties* -> tab *Constraints* (PK `(game_key, date_key)`
  + 5 foreign keys)
- the whole star as a diagram: right-click the database `steam_dw` -> **ERD For Database**

**Queries to run in the Query Tool** (right-click `steam_dw` -> *Query Tool*):

```sql
-- size of the fact (must be > 2,000,000)
SELECT count(*) FROM dwh.fact_price_daily;

-- the controls written by the last workflow run (all passed = true)
SELECT * FROM dwh.etl_audit ORDER BY audit_id DESC LIMIT 9;

-- one game during the Summer Sale 2018: star join on all dimensions
SELECT d.full_date, g.game_name, f.regular_price_usd, f.final_price_usd, f.discount_pct,
       s.event_name, p.publisher_name, p.segment, e.engine_name
FROM dwh.fact_price_daily f
JOIN dwh.dim_date d        ON d.date_key = f.date_key
JOIN dwh.dim_game g        ON g.game_key = f.game_key
JOIN dwh.dim_sale_event s  ON s.sale_event_key = f.sale_event_key
JOIN dwh.dim_publisher p   ON p.publisher_key = f.publisher_key
JOIN dwh.dim_engine e      ON e.engine_key = f.engine_key
WHERE g.app_id = 100 AND d.full_date BETWEEN '2018-06-19' AND '2018-07-07'
ORDER BY d.full_date;
```

---

## 3. The pipelines in Hop GUI

1. Start `hop-gui.bat` (in `apache-hop-client-2.15.0\hop`).
2. Top-left drop-downs: project **`steam_dw`**, environment **`local`** (already registered on this PC;
   on another PC, see the README, "register the Hop project").
3. The database connection: left bar -> *Metadata* perspective -> *Relational Database Connection* ->
   `steam_dw` -> **Test**. It uses variables only (`${PG_HOST}`, `${PG_PORT}`...), and their values are in `hop/env-local.json`.
4. *File > Open* (Ctrl+O) -> `hop/wf_main.hwf`, or the *Explorer* perspective (folder icon, left bar).
   This is the **workflow**: a straight line, one action per pipeline. Right-click a pipeline action ->
   *Open referenced object* to open it.

There are 6 pipelines, each made of short chains like in the TP (same transforms: CSV input, Sort rows,
Table output, User defined Java expression, Database lookup). Step-by-step explanations are in
[etl_and_dashboard.md](etl_and_dashboard.md).

| Pipeline | Chains | Data quality shown |
|---|---|---|
| `p01_staging` | 6 chains, one per CSV file. Games: CSV input > Filter rows > Sort rows > Unique rows > If null > Table output. Prices: CSV input > Sort > Unique > Java expression (UTC) > Table output | typing, missing key, **duplicates** (190 prices removed), **missing values**, time zones |
| `p02_dim_date_engine_event` | 3 x (Table input > Insert/Update) | |
| `p03_dim_publisher` | Table input > **Number range** (segment rule) > Java expression (override) > Insert/Update | |
| `p04_dim_game_genre` | game: Table input > Java expression (**cents -> dollars**) > Insert/Update ; genre: Table input > Value mapper > Insert/Update | |
| `p05_bridge_game_genre` | Table input > 2 x Database lookup > Table output | |
| `p06_fact_price_daily` | Table input (one row per game per day) > **4 x Database lookup** (surrogate keys) > Java expression (measures) > Table output | unknown members -> key 0 |

Dimensions use **Insert/Update** on their natural key (re-running never duplicates a member and keeps its
surrogate key). Staging tables and the fact use **Table output with "Truncate table"** (emptied and reloaded).

**See the data flowing:** in a pipeline, select a transform -> *Preview* (or right-click -> *Preview*).
This shows the rows at that point.

**Run:** open `wf_main.hwf` -> *Run* (▶) -> run configuration `local`. The *Execution results* tab shows the
read/written row counts of every transform. A full run takes about 4.5 minutes.

> The `.hpl`/`.hwf` files were written by a script and tested with `hop-run`. Open each one once in Hop GUI and
> **save it** (Ctrl+S) so Hop rewrites it in its own format.

---

## 4. Metabase: questions and dashboard

1. <http://localhost:3000>, log in with `MB_ADMIN_EMAIL` / `MB_ADMIN_PASSWORD` from `.env`.
2. The database connection: *Admin settings > Databases > Steam DW*. It uses host **`postgres`**, port **`5432`**:
   Metabase runs *inside* Docker, so it reaches PostgreSQL by its container name, not by localhost:5433.
3. *Collections > Steam DW*: the 13 questions and the dashboard **"Steam prices and discounts (daily, Steam US)"**.
4. Open a question -> *Open editor* to see how it is built (table, summarize, group by, filter), as in the TP.

Where the OLAP operations are:

| Operation | Where |
|---|---|
| **Drill-down** | Q1: click a point -> *See this month by week / day*. Q4: click a bar -> break out by `engine_family` |
| **Roll-up** | Q1b pivot table: year -> quarter with **sub-totals** and grand total |
| **Slice** | one dashboard filter, e.g. *Segment = Indie* |
| **Dice** | several filters together, e.g. *Segment = AAA* + *Sale-event type = Seasonal sale* + a date range |

To make a question by hand as in the TP: *+ New > Question > Steam DW > V Price Daily* -> *Summarize*
"Average of Discount Pct" *by* "Event Type" -> *Visualize* -> *Save* -> add it to the dashboard.

If the dashboard is ever lost: `.venv\Scripts\python dashboard\metabase_setup.py` rebuilds it.

---

## 4b. Bonus MOLAP: Cube Core

- **Cube Playground** <http://localhost:4000>: pick measures (e.g. *% of game-days on sale*) and dimensions (e.g.
  *Publisher segment*), run. The generated SQL reads the rollup table `molap.price_daily_monthly_...`.
- **pgAdmin**: schema `molap` = the pre-aggregated table built by Cube (about 18k rows instead of 2.9M).
- **Metabase**: dashboard **"MOLAP - answered by Cube pre-aggregates"** (<http://localhost:3000/dashboard/6>),
  on the database "Steam DW - Cube (MOLAP)". Open a card to see its SQL with `MEASURE(...)`.
- Explanations: [etl_and_dashboard.md](etl_and_dashboard.md#5-bonus-molap-with-cube-core).

---

## 5. Test it (what the teacher may ask)

| Test | How | Expected |
|---|---|---|
| Fact > 2M rows | `SELECT count(*) FROM dwh.fact_price_daily` | 2,880,182 |
| Re-runnable, no duplicates | run `wf_main` twice, then `SELECT run_at, value FROM dwh.etl_audit WHERE check_name = 'fact rows'` | the same count each run |
| Controls | `SELECT * FROM dwh.etl_audit ORDER BY audit_id DESC LIMIT 9` | all `passed = true` |
| PK protects the grain | `INSERT INTO dwh.fact_price_daily SELECT * FROM dwh.fact_price_daily LIMIT 1;` | error: duplicate key |
| FK protects the star | `UPDATE dwh.fact_price_daily SET engine_key = 999 WHERE game_key = 1 AND date_key = 20200101;` | error: foreign key violation |
| A failed control stops the workflow | temporarily change `> 2000000` to `> 9000000` in the action *Write controls (etl_audit)* of `wf_main` | the workflow stops at *All controls passed?* (result false) |

Ideas for "modify it live" (the oral):
- **add an attribute:** e.g. `dim_game.required_age` already exists; add `dim_date.is_month_end` = add the column
  in `01_ddl.sql` + one line in the calendar Table input SQL of p02 + a mapping in the Insert/Update
- **add a measure:** e.g. `price_vs_launch` (final / launch price) = one formula in the p06 Java expression + a fact column + a Table output mapping
- **introduced bug to find:** replace `/ 100.0` by `/ 100` in p06 -> integer division, prices lose their cents (9.99 -> 9); remove it -> prices 100x too high
