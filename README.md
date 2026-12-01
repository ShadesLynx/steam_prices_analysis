# Steam Price & Discount Data Warehouse

University mini-project (data warehouse course). This is a PostgreSQL star schema of the **daily Steam US price
of 1,000 games**, loaded with **Apache Hop** and analysed in **Metabase**. It is used to study how prices and
discounts relate to sale events, seasons, genres, game engines and publisher segment (Indie / AA / AAA).

See [CLAUDE.md](CLAUDE.md) for the constraints, conventions and current status.

| Layer | Content |
|---|---|
| Sources | FronkonGames Steam catalogue (Hugging Face, MIT) · IsThereAnyDeal API v2 price history · Wikidata engines (CC0) · hand-made reference CSVs |
| Extract (Python, no business rules) | `collect/` |
| Staging | `stg.*`, truncated and reloaded by Hop |
| Star schema | `dwh.fact_price_daily` (game x UTC day) + `dim_date`, `dim_game`, `dim_publisher`, `dim_engine`, `dim_sale_event`, `dim_genre` + `bridge_game_genre` |
| ETL | Hop project `hop/`: 6 short pipelines `p01`-`p06` reading CSV files (TP style), workflow `wf_main.hwf` |
| Controls | `dwh.etl_audit` (the workflow fails if a control fails) |
| BI | 2 Metabase dashboards built by `dashboard/metabase_setup.py` (star schema + MOLAP) |
| Bonus MOLAP | **Cube Core** (Docker service `cube`, model in `cube/`): rollup pre-aggregates used by the MOLAP dashboard; plus PostgreSQL materialized views with `CUBE` / `ROLLUP` (`sql/molap/`) |

## Data sources and licences

- **FronkonGames Steam Games Dataset**, Hugging Face `FronkonGames/steam-games-dataset`, MIT licence.
  The revision used is recorded in `data/manifests/`.
- **IsThereAnyDeal API v2** (<https://isthereanydeal.com>), Steam US price history. The raw responses are kept
  unmodified in `data/raw/itad/` and are **not redistributed**. An API key is required (`ITAD_API_KEY` in `.env`).
- **Wikidata** (CC0): P1733 (Steam app id) to P408 (engine).
- `data/ref/` (hand-made, committed): engine families, publisher segment overrides, sale-event calendar.
  The calendar is **detected from the ITAD data** (`collect/draft_sale_calendar.py`), and each event must be
  checked against Steam announcements.

## Prerequisites

Docker Desktop · Python 3.11+ · Apache Hop 2.15 client (Java 17+) · an ITAD API key

## Reproduce (Windows PowerShell)

```powershell
copy .env.example .env                     # then set ITAD_API_KEY (never commit .env)
docker compose up -d postgres metabase cube   # PostgreSQL 127.0.0.1:5433, Metabase :3000, Cube Playground :4000

# 1. extract (Python)
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python collect\download_hf_catalogue.py   # catalogue -> data/raw/huggingface
.venv\Scripts\python collect\itad_collect.py --sample 1000   # ~30 min, resumable
.venv\Scripts\python collect\wikidata_engines.py
.venv\Scripts\python collect\export_flat_csv.py         # -> the 3 CSV files of data/staging (Hop inputs)
# data/ref/sale_events.csv is committed; to redraft it: collect\draft_sale_calendar.py --force

# 2. register the Hop project once (from the Hop install folder)
cd <HOP_HOME>
.\hop-conf.bat --project-create --project steam_dw --project-home <REPO>\hop --project-config-file project-config.json
.\hop-conf.bat --environment-create --environment local --environment-project steam_dw --environment-purpose Development --environment-config-files <REPO>\hop\env-local.json

# 3. ETL (or open hop\wf_main.hwf in Hop GUI and press Run)
.\hop-run.bat -j steam_dw -e local -r local -f <REPO>\hop\wf_main.hwf

# 4. dashboard and bonus benchmark
cd <REPO>
.venv\Scripts\python dashboard\metabase_setup.py
.venv\Scripts\python sql\molap\03_benchmark.py
```

`sql/init/` runs only on a fresh Docker volume. The workflow also re-applies `01_ddl.sql` (idempotent) at
every run. To start from scratch: `docker compose down -v`.

## Repository layout

```text
collect/      Python extraction only (catalogue, ITAD, Wikidata, sale-calendar draft)
data/ref/     small hand-made reference CSVs (committed)      data/raw, data/staging: git-ignored
hop/          Hop project: p01..p06 pipelines, wf_main.hwf, connection (variables only), environments
sql/init/     00_create_metabase_db.sql, 01_ddl.sql (tables, keys and the reporting views for Metabase)
sql/molap/    pre-aggregated cube + benchmark
dashboard/    Metabase setup script
docs/         etl_and_dashboard.md (what each pipeline / question does), walkthrough.md (how to view and test), benchmark
```
