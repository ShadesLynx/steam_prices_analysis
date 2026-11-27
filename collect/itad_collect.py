#!/usr/bin/env python3
"""EXTRACT ONLY: download the Steam US price history of selected games from the IsThereAnyDeal API v2.

No business transformation here (see CLAUDE.md): API responses are stored *unmodified* as JSON
under data/raw/itad/ (git-ignored, never redistributed). Cleaning, typing, UTC conversion and the
daily expansion are done in Apache Hop.

Steps
  1. selection : candidate games are read from the Hugging Face catalogue export
                 (paid, >= MIN_REVIEWS reviews, released before CUTOFF), then a seeded random
                 sample is drawn -> data/raw/itad/selection.csv (reproducible)
  2. lookup    : POST /lookup/id/shop/61/v1   Steam app id -> ITAD game id (batched)
  3. history   : GET  /games/history/v2       one call per game, country=US, shops=61 (Steam),
                 with an early `since` (otherwise ITAD only returns the last 3 months)

The script is resumable: games whose JSON already exists are skipped. It is throttled
(--delay seconds between calls) and backs off on HTTP 429 / 5xx.

Usage
  python collect/itad_collect.py --sample 50            # pilot
  python collect/itad_collect.py --sample 1000          # full run (re-uses the pilot files)
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import pathlib
import sys
import time

import pandas as pd
import requests
from dotenv import load_dotenv

ROOT = pathlib.Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

API = "https://api.isthereanydeal.com"
STEAM_SHOP_ID = 61
SINCE = "2005-01-01T00:00:00Z"          # early date: get the full history
CATALOGUE = ROOT / "data" / "raw" / "huggingface" / "steam_games_train.parquet"
OUT = ROOT / "data" / "raw" / "itad"
HISTORY_DIR = OUT / "history"
SELECTION = OUT / "selection.csv"
LOOKUP = OUT / "lookup_steam_to_itad.json"
LOG = OUT / "collect_log.csv"


def api_key() -> str:
    key = os.getenv("ITAD_API_KEY", "").strip()
    if not key:
        sys.exit("ITAD_API_KEY is missing from .env")
    return key


def call(method: str, path: str, delay: float, **kw) -> requests.Response:
    """HTTP call with throttling and exponential back-off on 429/5xx."""
    for attempt in range(6):
        time.sleep(delay)
        r = requests.request(method, API + path, timeout=60, **kw)
        if r.status_code == 429 or r.status_code >= 500:
            wait = int(r.headers.get("Retry-After", 0)) or 2 ** (attempt + 2)
            print(f"  HTTP {r.status_code} on {path}, retry in {wait}s")
            time.sleep(wait)
            continue
        return r
    r.raise_for_status()
    return r


# ------------------------------------------------------------------ 1. selection
def select_games(sample: int, min_reviews: int, cutoff: str, seed: int) -> pd.DataFrame:
    """Seeded random sample of the candidate pool. The pool is sorted by appID first so that
    the same seed always gives the same games; a larger --sample keeps the smaller one's games
    (prefix of the same permutation), so the pilot files are re-used by the full run."""
    df = pd.read_parquet(CATALOGUE, columns=["appID", "name", "price", "positive", "negative",
                                             "release_date"])
    df["release"] = pd.to_datetime(df["release_date"], format="%b %d, %Y", errors="coerce")
    pool = df[(df["price"] > 0)
              & ((df["positive"] + df["negative"]) >= min_reviews)
              & (df["release"] < pd.Timestamp(cutoff))].copy()
    pool["appID"] = pool["appID"].astype(int)
    pool = pool.sort_values("appID").sample(frac=1.0, random_state=seed).head(sample)
    OUT.mkdir(parents=True, exist_ok=True)
    pool[["appID", "name"]].rename(columns={"appID": "app_id"}).to_csv(SELECTION, index=False)
    print(f"Selection: {len(pool)} games (pool rule: paid, >= {min_reviews} reviews, "
          f"released before {cutoff}, seed {seed}) -> {SELECTION}")
    return pool


# ------------------------------------------------------------------ 2. lookup
def lookup_ids(app_ids: list[int], key: str, delay: float) -> dict:
    known = json.loads(LOOKUP.read_text(encoding="utf-8")) if LOOKUP.exists() else {}
    todo = [f"app/{a}" for a in app_ids if f"app/{a}" not in known]
    for i in range(0, len(todo), 100):
        batch = todo[i:i + 100]
        r = call("POST", f"/lookup/id/shop/{STEAM_SHOP_ID}/v1", delay, params={"key": key}, json=batch)
        r.raise_for_status()
        known.update(r.json())
        LOOKUP.write_text(json.dumps(known, indent=1), encoding="utf-8")
    print(f"Lookup: {sum(1 for a in app_ids if known.get(f'app/{a}'))}/{len(app_ids)} games have an ITAD id")
    return known


# ------------------------------------------------------------------ 3. history
def fetch_history(app_ids: list[int], ids: dict, key: str, delay: float) -> None:
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    new_log = not LOG.exists()
    with LOG.open("a", newline="", encoding="utf-8") as log:
        w = csv.writer(log)
        if new_log:
            w.writerow(["app_id", "itad_id", "http_status", "entries", "downloaded_at_utc"])
        for n, app_id in enumerate(app_ids, 1):
            target = HISTORY_DIR / f"{app_id}.json"
            itad_id = ids.get(f"app/{app_id}")
            if target.exists() or not itad_id:
                continue
            r = call("GET", "/games/history/v2", delay, params={
                "key": key, "id": itad_id, "country": "US", "shops": str(STEAM_SHOP_ID), "since": SINCE})
            entries = len(r.json()) if r.ok else 0
            if r.ok:
                target.write_text(r.text, encoding="utf-8")       # unmodified API response
            w.writerow([app_id, itad_id, r.status_code, entries,
                        dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")])
            log.flush()
            if n % 50 == 0:
                print(f"  {n}/{len(app_ids)} games")


def main() -> int:
    p = argparse.ArgumentParser(description="Download Steam US price history from ITAD")
    p.add_argument("--sample", type=int, default=50, help="number of games (50 = pilot)")
    p.add_argument("--min-reviews", type=int, default=1000)
    p.add_argument("--cutoff", default="2025-11-01", help="only games released before this date")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--delay", type=float, default=1.0, help="seconds between API calls")
    a = p.parse_args()

    key = api_key()
    games = select_games(a.sample, a.min_reviews, a.cutoff, a.seed)
    app_ids = games["appID"].tolist()
    ids = lookup_ids(app_ids, key, a.delay)
    fetch_history(app_ids, ids, key, a.delay)
    got = sum(1 for x in app_ids if (HISTORY_DIR / f"{x}.json").exists())
    print(f"History files: {got}/{len(app_ids)} in {HISTORY_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
