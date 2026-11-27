#!/usr/bin/env python3
"""Configure Metabase and (re)build the Steam price dashboard through the Metabase REST API.

Reproducible alternative to clicking in the UI:
  1. first run only: creates the admin user and registers the steam_dw database
  2. syncs the database schema
  3. (re)creates the collection, the questions (cards) and the dashboard with its filters

Cards use Metabase's graphical query language (MBQL), not raw SQL, so that a click
on a chart offers drill-down (year > quarter > month, licence type > engine family...).
They read the reporting views of sql/views/01_reporting_views.sql.

Usage:  .venv/Scripts/python dashboard/metabase_setup.py
"""

from __future__ import annotations

import os
import pathlib
import sys
import time

import requests
from dotenv import load_dotenv

ROOT = pathlib.Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

MB = f"http://127.0.0.1:{os.getenv('METABASE_PORT', '3000')}"
ADMIN_EMAIL = os.getenv("MB_ADMIN_EMAIL", "admin@steam-dw.local")
ADMIN_PASSWORD = os.getenv("MB_ADMIN_PASSWORD", "SteamDW-2026!")
DB_NAME = "Steam DW"
COLLECTION = "Steam DW"
DASHBOARD = "Steam prices and discounts (daily, Steam US)"

S = requests.Session()


def api(method: str, path: str, **kw):
    r = S.request(method, MB + "/api" + path, timeout=300, **kw)
    if r.status_code >= 400:
        raise SystemExit(f"{method} {path} -> {r.status_code}: {r.text[:500]}")
    return r.json() if r.text else None


# --------------------------------------------------------------- setup / login
def setup_or_login() -> int:
    props = api("GET", "/session/properties")
    if not props.get("has-user-setup"):
        print("First run: creating admin user and database connection")
        api("POST", "/setup", json={
            "token": props["setup-token"],
            "user": {"first_name": "DW", "last_name": "Admin", "email": ADMIN_EMAIL,
                     "password": ADMIN_PASSWORD, "site_name": "Steam DW"},
            "prefs": {"site_name": "Steam DW", "site_locale": "en", "allow_tracking": False},
        })
    sess = api("POST", "/session", json={"username": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    S.headers["X-Metabase-Session"] = sess["id"]

    dbs = api("GET", "/database")
    dbs = dbs["data"] if isinstance(dbs, dict) else dbs
    for db in dbs:
        if db["name"] == DB_NAME:
            return db["id"]
    db = api("POST", "/database", json={
        "engine": "postgres", "name": DB_NAME,
        "details": {"host": "postgres", "port": 5432, "dbname": os.getenv("POSTGRES_DB", "steam_dw"),
                    "user": os.getenv("POSTGRES_USER", "dw"),
                    "password": os.getenv("POSTGRES_PASSWORD"), "ssl": False,
                    "schema-filters-type": "inclusion", "schema-filters-patterns": "dwh"},
    })
    return db["id"]


def wait_for_fields(db_id: int, tables: list[str]) -> dict:
    api("POST", f"/database/{db_id}/sync_schema")
    for _ in range(60):
        meta = api("GET", f"/database/{db_id}/metadata")
        found = {t["name"]: t for t in meta["tables"] if t["name"] in tables and t.get("fields")}
        if len(found) == len(tables):
            return {name: {"id": t["id"], "fields": {f["name"]: f["id"] for f in t["fields"]}}
                    for name, t in found.items()}
        time.sleep(3)
    raise SystemExit(f"Tables {tables} not visible in Metabase after sync")


# --------------------------------------------------------------- MBQL helpers
class T:
    """Field reference helper for one table."""

    def __init__(self, meta: dict):
        self.id, self.f = meta["id"], meta["fields"]

    def __call__(self, name, unit=None):
        return ["field", self.f[name], {"temporal-unit": unit} if unit else None]


def named(expr, name):
    return ["aggregation-options", expr, {"name": name, "display-name": name}]


def pct(expr):
    return ["*", expr, 100]


def card(db_id, coll_id, name, table: T, query: dict, display: str, viz: dict | None = None,
         description: str = ""):
    q = dict(query) if "source-query" in query else {"source-table": table.id, **query}
    created = api("POST", "/card", json={
        "name": name, "description": description or None, "collection_id": coll_id,
        "display": display, "visualization_settings": viz or {},
        "dataset_query": {"database": db_id, "type": "query", "query": q},
    })
    created["_source_table"] = table.id
    return created


def share(t):
    """% of game-days on sale (is_discounted is 0/1, so its average is a share)."""
    return named(pct(["avg", t("is_discounted")]), "% of game-days on sale")


def depth(t):
    """Average discount of the days ON SALE. Days not on sale have discount_pct = 0,
    so sum(discount_pct) / number of days on sale = average depth when discounted."""
    return named(["/", ["sum", t("discount_pct")], ["sum", t("is_discounted")]], "avg discount % (on sale)")


# --------------------------------------------------------------- build
def main() -> int:
    db_id = setup_or_login()
    meta = wait_for_fields(db_id, ["v_price_daily", "v_price_daily_genre", "dim_game"])
    F, FG, DG = T(meta["v_price_daily"]), T(meta["v_price_daily_genre"]), T(meta["dim_game"])

    # idempotent: archive the previous cards/dashboards of the collection, then rebuild
    coll_id = None
    for c in api("GET", "/collection"):
        if c.get("name") == COLLECTION and not c.get("archived") and c.get("id") != "root":
            coll_id = c["id"]
    if coll_id:
        for item in api("GET", f"/collection/{coll_id}/items")["data"]:
            kind = {"card": "card", "dashboard": "dashboard"}.get(item["model"])
            if kind:
                api("PUT", f"/{kind}/{item['id']}", json={"archived": True})
    else:
        coll_id = api("POST", "/collection", json={"name": COLLECTION, "color": "#509EE3"})["id"]

    cards = {}
    # ---- KPIs
    cards["kpi_rows"] = card(db_id, coll_id, "Fact rows (game x day)", F, {"aggregation": [["count"]]}, "scalar")
    cards["kpi_games"] = card(db_id, coll_id, "Games tracked", F,
                              {"aggregation": [["distinct", F("game_key")]]}, "scalar")
    cards["kpi_share"] = card(db_id, coll_id, "% of game-days on sale", F, {"aggregation": [share(F)]}, "scalar",
                              {"scalar.suffix": " %", "scalar.decimals": 1})
    cards["kpi_depth"] = card(db_id, coll_id, "Average discount when on sale", F, {"aggregation": [depth(F)]},
                              "scalar", {"scalar.suffix": " %", "scalar.decimals": 1})

    # ---- Q1 seasonality: drill-down year > quarter > month by clicking, roll-up in the pivot
    cards["q1"] = card(db_id, coll_id, "Q1 - Share of games on sale per month (click a point to drill down)", F,
                       {"aggregation": [share(F)], "breakout": [F("full_date", "month")],
                        # before 2014 only a handful of games have a history: shares are not meaningful
                        "filter": [">=", F("year_num"), 2014]}, "line",
                       description="Date hierarchy: zoom from year to quarter, month, week, day.")
    cards["q1_rollup"] = card(db_id, coll_id, "Q1b - Roll-up: year > quarter (with sub-totals)", F,
                              {"aggregation": [share(F), depth(F)],
                               "breakout": [F("year_num"), F("year_quarter")],
                               "filter": [">=", F("year_num"), 2018]}, "pivot")
    # ---- Q2 sale events
    cards["q2"] = card(db_id, coll_id, "Q2 - Discount depth by sale-event type and year", F,
                       {"aggregation": [depth(F)], "breakout": [F("year_num"), F("event_type")],
                        "filter": [">=", F("year_num"), 2014]}, "bar")
    # ---- Q3 genres through the weighted bridge
    cards["q3"] = card(db_id, coll_id, "Q3 - Share of game-days on sale by genre (weighted bridge)", FG,
                       {"aggregation": [named(pct(["/", ["sum", ["*", FG("weight"), FG("is_discounted")]],
                                                    ["sum", FG("weight")]]), "% on sale (weighted)")],
                        "breakout": [FG("genre_name")], "order-by": [["desc", ["aggregation", 0]]]}, "row")
    # ---- Q4 engines
    cards["q4"] = card(db_id, coll_id, "Q4 - Discounts by engine licence type (click to drill to engine family)", F,
                       {"aggregation": [share(F), depth(F)], "breakout": [F("licence_type")]}, "bar")
    # ---- Q5 segment / publishers
    cards["q5"] = card(db_id, coll_id, "Q5 - Indie vs AA vs AAA: frequency and depth of discounts", F,
                       {"aggregation": [share(F), depth(F)], "breakout": [F("segment")]}, "bar")
    # nested query: aggregate per publisher first, then keep publishers with >= 3 games
    # (otherwise one-game publishers with a permanent discount fill the top 15)
    pub_agg = {"source-table": F.id,
               "aggregation": [share(F), named(["distinct", F("game_key")], "games")],
               "breakout": [F("publisher_name")],
               "filter": ["!=", F("publisher_name"), "(Unknown)"]}
    on_sale = ["field", "% of game-days on sale", {"base-type": "type/Float"}]
    cards["q5_pub"] = card(db_id, coll_id, "Q5b - Publishers (3+ games) that discount the most", F,
                           {"source-query": pub_agg,
                            "filter": [">=", ["field", "games", {"base-type": "type/Integer"}], 3],
                            "order-by": [["desc", on_sale]], "limit": 15}, "table")
    # ---- Q6 price decay after release
    cards["q6"] = card(db_id, coll_id, "Q6 - Price decay: final price / launch price by months since release", F,
                       {"aggregation": [named(["avg", F("price_vs_launch")], "price / launch price")],
                        "breakout": [F("months_since_release"), F("segment")],
                        "filter": ["between", F("months_since_release"), 0, 96]}, "line")
    # ---- Q7 launch-price inflation (a dimension attribute)
    cards["q7"] = card(db_id, coll_id, "Q7 - Average launch price by release year", DG,
                       {"aggregation": [named(["avg", DG("launch_price_usd")], "avg launch price"),
                                        named(["count"], "games")],
                        "breakout": [DG("release_year")],
                        "filter": ["between", DG("release_year"), 2007, 2025]}, "bar",
                       {"graph.metrics": ["avg launch price"]})

    dash = api("POST", "/dashboard", json={"name": DASHBOARD, "collection_id": coll_id,
                                            "description": "dwh.fact_price_daily - grain: game x UTC day, Steam US"})
    params = [
        {"id": "p_date", "name": "Date", "slug": "date", "type": "date/all-options", "sectionId": "date"},
        {"id": "p_segment", "name": "Segment", "slug": "segment", "type": "string/=", "sectionId": "string"},
        {"id": "p_event", "name": "Sale-event type", "slug": "event_type", "type": "string/=",
         "sectionId": "string"},
        {"id": "p_licence", "name": "Engine licence", "slug": "licence_type", "type": "string/=",
         "sectionId": "string"},
    ]
    layout = [("kpi_rows", 0, 0, 6, 3), ("kpi_games", 0, 6, 6, 3), ("kpi_share", 0, 12, 6, 3),
              ("kpi_depth", 0, 18, 6, 3),
              ("q1", 3, 0, 16, 8), ("q1_rollup", 3, 16, 8, 8),
              ("q2", 11, 0, 12, 8), ("q5", 11, 12, 12, 8),
              ("q3", 19, 0, 12, 10), ("q4", 19, 12, 12, 10),
              ("q6", 29, 0, 16, 9), ("q5_pub", 29, 16, 8, 9),
              ("q7", 38, 0, 24, 7)]
    filters_on = {"p_date": "full_date", "p_segment": "segment", "p_event": "event_type",
                  "p_licence": "licence_type"}
    tables = {F.id: F, FG.id: FG, DG.id: DG}
    dashcards = []
    for i, (key, row, col, w, h) in enumerate(layout):
        c = cards[key]
        t = tables[c["_source_table"]]
        maps = [] if t is DG else [
            {"parameter_id": pid, "card_id": c["id"], "target": ["dimension", t(field)]}
            for pid, field in filters_on.items()]
        dashcards.append({"id": -(i + 1), "card_id": c["id"], "row": row, "col": col,
                          "size_x": w, "size_y": h, "parameter_mappings": maps})
    api("PUT", f"/dashboard/{dash['id']}", json={"parameters": params, "dashcards": dashcards})

    bad = []
    for key, c in cards.items():
        res = api("POST", f"/card/{c['id']}/query")
        if res.get("status") != "completed":
            bad.append((key, res.get("error")))
    for key, err in bad:
        print(f"  card {key} FAILED: {err}")
    print(f"Dashboard ready: {MB}/dashboard/{dash['id']}  ({len(cards)} cards, {len(bad)} failing)")
    print(f"Login: {ADMIN_EMAIL} / (MB_ADMIN_PASSWORD in .env)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
