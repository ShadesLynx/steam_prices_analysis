# How the project works: pipelines, workflow, dashboard

This document explains **what each Hop pipeline does, step by step**, **what the workflow does**, and
**what each Metabase question is for**. To *open* and *test* everything (pgAdmin, Hop GUI, Metabase), see
[walkthrough.md](walkthrough.md).

---

## 0. The big picture

```
 SOURCES                          CSV FILES (Hop input)              POSTGRESQL                       METABASE
 Hugging Face catalogue  ─┐       data/staging/steam_games.csv  ─┐
 IsThereAnyDeal API      ─┼─ Python ► data/staging/itad_price_...─┼─► Hop ► stg.* ─► dwh.dim_* ─► dwh.fact ─► dashboard
 Wikidata                ─┘       data/staging/wikidata_engines ─┤   (staging)   (dimensions)  (fact)
 hand-made files ──────────────── data/ref/*.csv ────────────────┘
```

- **Python** (`collect/`) only downloads the data and writes it as **CSV files**, like the CSV files of the TP.
- **Hop** does the ETL: it cleans the CSVs into **staging** (`stg`), then builds the **dimensions**,
  then the **fact** (`dwh`).
- **Metabase** reads the star schema and shows the dashboard.

### The star schema

```
                      dim_date (day > month > quarter > year, season)
                          │
   dim_publisher ──── fact_price_daily ──── dim_sale_event (event type > event)
   (segment Indie/AA/AAA)  │   1 row = 1 game x 1 day
                          │   2,880,182 rows
   dim_engine ────────────┤
   (licence > family > engine)
                          │
                      dim_game ──── bridge_game_genre ──── dim_genre (family > genre)
```

**Fact `fact_price_daily`**: one row = the price of **one game on one day** (Steam US store, price at the end
of the day). Measures: `regular_price_usd`, `final_price_usd`, `discount_pct`, `discount_amount_usd`,
`is_discounted` (0/1), `is_price_change` (0/1), `days_since_release`.

Every foreign key points to a dimension. **Key 0** means "Unknown" (or "No event" for sales), so there is
never a NULL key.

---

## 1. The pipelines (6 files in `hop/`)

They run in this order. **Dimensions are loaded before the fact**, because the fact needs their keys.

### p01_staging: the 6 CSV files → 6 staging tables

Six independent chains, one per file. This is where the data is **cleaned**.

| Chain | Steps | What each step does |
|---|---|---|
| **Games** (`steam_games.csv` → `stg.steam_games`) | CSV input | reads the file and gives each column a **type** (number, date, text) |
| | Filter rows | drops rows **without an app_id** (no key = unusable) |
| | Sort rows + Unique rows | sorts by app_id, then **removes duplicates** (same game twice) |
| | If null | **missing values**: no name → "(Untitled)", no publisher/developer → "(Unknown)" (8,839 games), no owners → 0 |
| | Table output | empties `stg.steam_games`, then inserts: 124,146 games |
| **Prices** (`itad_price_events.csv` → `stg.itad_price_event`) | CSV input | one row per price change: game, timestamp, price and regular price **in cents** |
| | Sort rows + Unique rows | removes **190 duplicate** price changes (same game, same time) |
| | Java expression | `2018-06-21T19:00:00+02:00` → an instant stored in **UTC** (the times come with different offsets) |
| | Table output | 107,722 price changes |
| **Engines** (`wikidata_engines.csv` → `stg.wikidata_game_engine`) | CSV input > Sort > Unique > Table output | game → engine pairs from Wikidata, duplicates removed |
| **Reference files** (3 chains) | CSV input > Table output | `engine_family.csv`, `sale_events.csv`, `publisher_segment_override.csv` are copied as they are |

### p02_dim_date_engine_event: the 3 dimensions that do not depend on the games

Three chains, each **Table input → Insert/Update**:

| Chain | Builds | How |
|---|---|---|
| Calendar | `dim_date`: 9,496 days (2005 to 2030) + key 0 | the calendar is **generated** by SQL (one row per day with month, quarter, year, ISO week, season). `date_key` = `20180621` |
| Engines | `dim_engine`: 76 engines + key 0 | from the reference file: engine, family (e.g. Unreal Engine 4 → "Unreal Engine"), licence (In-house / Commercial / Open source) |
| Sale events | `dim_sale_event`: 59 Steam sales + key 0 "No event" | name, type (Seasonal / Themed), start, end (**exclusive**), duration |

**Insert/Update** looks up the row by its **natural key** (the date, the engine name, the event name + start).
If the row exists it is updated, otherwise it is inserted. So running it twice never creates a duplicate, and
a member keeps its surrogate key.

### p03_dim_publisher: publishers with their segment

| Step | What it does |
|---|---|
| Table input | for each publisher of the tracked games, computes an **estimated gross** = sum over its catalogue of (owners × price) |
| Number range | **segment rule**: < $10M → Indie, < $500M → AA, otherwise AAA |
| Java expression | if the publisher is in the hand-made **override** list, the override wins (e.g. Warner Bros. → AAA) |
| Insert/Update | `dim_publisher`: 642 publishers + key 0 "(Unknown)" |

The segment is a **proxy** (an estimate), not an official definition. Say so at the oral.

### p04_dim_game_genre: games and genres

| Chain | Steps | What it does |
|---|---|---|
| Games | Table input | the 987 games that have a price history, with their publisher, engine (best Wikidata match) and **launch price** (first price seen) |
| | Java expression | launch price: **cents → dollars** (`/ 100.0`; with `/ 100` the cents would be lost: 999 / 100 = 9) |
| | Insert/Update | `dim_game` |
| Genres | Table input | splits `'Action|Indie'` into one row per distinct genre |
| | Value mapper | **hierarchy**: genre → family (Action → Gameplay, Indie → Business model, Violent → Content descriptor...) |
| | Insert/Update | `dim_genre`: 19 genres + key 0 |

### p05_bridge_game_genre: which game has which genres

A game can have several genres, so the fact cannot point to a single genre. The **bridge** table links games
to genres.

| Step | What it does |
|---|---|
| Table input | one row per (game, genre) with a **weight** = 1 / number of genres of the game |
| Database lookup ×2 | replaces app_id by `game_key` and the genre name by `genre_key` (like in the TP fact) |
| Table output | empties then fills `bridge_game_genre`: 2,623 rows |

Why the weight: a game with 3 genres has weight 1/3 in each, so a total per genre does not count it 3 times.

### p06_fact_price_daily: the fact (same pattern as `load_fact_sales` of the TP)

| Step | What it does |
|---|---|
| Table input | **daily expansion**: ITAD only gives the days when a price *changes*. This SQL repeats each price on every day until the next change, so we get one row per game per day. It also finds the sale event of each day. |
| Database lookup: game | app_id → `game_key` (and the game's publisher and engine names) |
| Database lookup: publisher | publisher name → `publisher_key` (0 if unknown) |
| Database lookup: engine | engine name → `engine_key` (0 if unknown: 57% of games have no engine on Wikidata) |
| Database lookup: sale event | event of that day → `sale_event_key` (0 = no sale running) |
| Java expression | the **measures**: cents → dollars, discount amount, discount %, is_discounted |
| Table output | empties then fills `fact_price_daily`: **2,880,182 rows** |

All lookups use a cache (the dimension is read once into memory), which is why 2.9 million rows load in about
4 minutes.

---

## 2. The workflow (`wf_main.hwf`)

The workflow runs everything **in the right order, in one click**:

```
Start → Create tables → p01 staging → p02 dims (date, engine, event) → p03 publisher
      → p04 game + genre → p05 bridge → p06 fact → Write controls → All controls passed?
```

| Action | Role |
|---|---|
| Create tables | runs `sql/init/01_ddl.sql`. It is written with `IF NOT EXISTS`, so it does nothing if the tables already exist |
| p01 … p06 | the pipelines above. If one fails, the workflow **stops there** |
| Write controls | writes 6 checks into `dwh.etl_audit` (see below) |
| All controls passed? | reads the checks of this run. If one is false, the workflow **ends in error** |

The 6 controls (`SELECT * FROM dwh.etl_audit ORDER BY audit_id DESC LIMIT 6;`):

| Control | Expected |
|---|---|
| staging: games | > 100,000 rows read |
| staging: price changes | > 100,000 rows read |
| fact rows | > 2,000,000 (teacher's rule) |
| fact rows = expected game-days | exactly one row per game per day, from its first price to the last day of the data |
| fact rows with unknown game | 0 |
| tracked games without a dimension row | 0 |

**Re-runnable**: staging, bridge and fact are emptied and reloaded, and dimensions use Insert/Update. Running the
workflow twice gives exactly the same tables. A full run takes about **4.5 minutes**.

---

## 3. The Metabase dashboard

**"Steam prices and discounts (daily, Steam US)"**: <http://localhost:3000/dashboard/5>

The questions read two **views** (`dwh.v_price_daily`, `dwh.v_price_daily_genre`), which join the fact to its
dimensions so that Metabase can group by "segment", "season" and so on.

Two indicators come back often:
- **% of game-days on sale** = average of `is_discounted` × 100 = how often games are discounted.
- **avg discount % (on sale)** = average discount of the days *on sale only* = how deep the discounts are.

### Dashboard filters (slice and dice)

| Filter | Example |
|---|---|
| Date | only 2024, or only June |
| Segment | Indie / AA / AAA |
| Sale-event type | Seasonal sale / Themed sale / No event |
| Engine licence | In-house / Commercial / Open source / Freeware / Unknown |

**Slice** = one filter (e.g. Segment = Indie). **Dice** = several filters together (e.g. AAA + Seasonal sale +
2023). Every card except Q7 follows the filters.

### The cards

| Card | Question it answers | Why it is useful | OLAP |
|---|---|---|---|
| **Fact rows** | How big is the fact? | proves the > 2,000,000 rows rule (2,880,182) | |
| **Games tracked** | How many games? | 987 games with a price history | |
| **% of game-days on sale** | How often is a game discounted? | about 1 day in 5 (19.2%) | |
| **Average discount when on sale** | How big is a discount? | about −60% on average | |
| **Q1: Share of games on sale per month** | When do discounts happen? | shows the peaks of the big Steam sales (June/July, November, December) | **drill-down**: click a point → see it by week, then by day |
| **Q1b: Roll-up year > quarter** | Same, summarised | pivot table with a **sub-total per year** and a grand total | **roll-up** |
| **Q2: Discount depth by sale-event type and year** | Are discounts deeper during the big sales? Do they change over the years? | compares Seasonal sales, Themed sales and normal days | |
| **Q3: Share on sale by genre** | Which genres are discounted most? | uses the bridge weights, so a 3-genre game is not counted 3 times | |
| **Q4: Discounts by engine licence type** | Do studios with their own engine discount differently? | In-house vs Commercial vs Open source | **drill-down**: click a bar → engine family |
| **Q5: Indie vs AA vs AAA** | Do big publishers discount more often / more deeply? | AAA and AA discount deeper (−63% to −65%) than Indie (−54%) | |
| **Q5b: Publishers (3+ games) that discount the most** | Who is "always on sale"? | top 15 publishers by share of days on sale | |
| **Q6: Price decay after release** | How fast does a price fall after launch? | final price / launch price, by months since release, one line per segment | |
| **Q7: Average launch price by release year** | Are launch prices going up (inflation)? | from ~$9 in 2007 to ~$24 in 2024 | |

---

## 4. One fact row, read with its dimensions

```
fact_price_daily:  game_key 1 | date_key 20180621 | publisher_key 140 | engine_key 3 | sale_event_key 21
                   regular 9.99 | final 0.99 | discount 90.09 % | is_discounted 1 | is_price_change 1
```

| Key | Dimension row |
|---|---|
| game_key 1 | Counter-Strike: Condition Zero (released 2004, launch price $9.99) |
| date_key 20180621 | Thursday 21 June 2018, 2018-Q2, Summer |
| publisher_key 140 | Valve, segment AAA |
| engine_key 3 | GoldSrc, family "Valve Source", Commercial |
| sale_event_key 21 | Steam Summer Sale 2018 (21 June → 5 July) |

In words: **on 21 June 2018, first day of the Summer Sale, Counter-Strike: Condition Zero (Valve, AAA) went from
$9.99 to $0.99 (−90%)**. On 5 July, the end of the sale, it is back at $9.99 with `sale_event_key = 0` (No event).

---

## 5. Bonus: MOLAP with Cube Core

### What it is

**Cube Core** (Docker service `cube`) is an OLAP server placed between the warehouse and Metabase:

```
fact_price_daily (2.9M rows) ──► Cube Core ──► rollup table molap.price_daily_monthly (18k rows) ──► Metabase
                                  │                                                                  "MOLAP" dashboard
                                  └─ cube definition: cube/model/cubes/price_daily.yml
```

The cube `price_daily` (file `cube/model/cubes/price_daily.yml`) declares:

| Part | Content |
|---|---|
| **Dimensions** | date (`full_date`, with month / quarter / year), `year_num`, segment, engine licence, engine family, sale-event type, sale event, season |
| **Additive measures** | game_days (count), discounted_days, price_changes, sum of discount %, sum of prices |
| **Ratios** | share_on_sale = 100 × discounted_days / game_days ; avg_discount_on_sale = sum of discount % / discounted_days ; avg_final_price |
| **Pre-aggregation** `monthly` | a **rollup**: the additive measures grouped by every dimension above, per month. Cube computes it once and stores it in PostgreSQL (schema **`molap`**, about 18,000 rows instead of 2,880,182) |

When a question only uses these dimensions (at month level or coarser), Cube answers it **from the rollup** without reading
the fact: that is MOLAP. The ratios are recomputed from the sums, so they stay exact at any level (we never store an
average in a pre-aggregate).

**Refresh**: every 10 minutes Cube checks `max(etl_loaded_at)` of the fact. If the Hop workflow has reloaded the
fact, the rollup is rebuilt automatically.

### The MOLAP dashboard

**"MOLAP - answered by Cube pre-aggregates"**: <http://localhost:3000/dashboard/6>

Metabase has a second database, **"Steam DW - Cube (MOLAP)"**, which is Cube's SQL interface (host `cube`, port
15432). The questions are SQL with `MEASURE(...)`, a Cube function that asks for a measure of the cube:

```sql
SELECT DATE_TRUNC('year', full_date) AS year, segment,
       MEASURE(share_on_sale) AS pct_on_sale, MEASURE(avg_discount_on_sale) AS avg_discount
FROM price_daily
WHERE year_num >= 2014
GROUP BY 1, 2
```

| Card | Purpose |
|---|---|
| Game-days summarised by the rollup | proves the rollup covers the whole fact (2,880,182 game-days) |
| % of game-days on sale / Average discount when on sale | same KPIs as the main dashboard, here from the pre-aggregate |
| Share of games on sale per month | seasonality, from the rollup |
| Roll-up by year and segment | **roll-up**: months aggregated to years, per segment |
| Discount depth by sale-event type and year | are discounts deeper during the big sales? |
| Discounts by engine licence and family | the engine hierarchy (licence > family) |
| The 15 deepest Steam sales | which sale events had the biggest discounts |

The dashboard has a **Segment** filter (slice). The numbers are **identical** to the main dashboard (checked:
AA 20.97% on sale / 63.22% depth in both).

**Tip**: to filter on time, use `year_num` (a dimension of the rollup), not `full_date >= '...'`. Cube does not match a
raw date filter to the monthly rollup, so such a query would read the 2.9M-row fact again (we tested it).

### How to show it works (oral)

1. **Playground** <http://localhost:4000>: choose measures and dimensions, run. The query is marked as using the
   pre-aggregation, and its *Generated SQL* reads `molap.price_daily_monthly_...`, not the fact.
2. **pgAdmin**: schema `molap` contains the rollup table (`price_daily_monthly_...`, about 18k rows).
3. **Timings** (`docs/molap_benchmark.md`): the same question takes about 460-1,450 ms on the fact, about 75-115 ms through
   Cube, and about 1 ms on the PostgreSQL materialized views (`sql/molap/02_refresh.sql`, the other MOLAP option, no
   extra server).
