#!/usr/bin/env python3
"""EXTRACT step: turn the downloaded sources into simple CSV files for Apache Hop.

Like in the TP (where the teacher gave us CSV files), every Hop pipeline then starts
with a "CSV file input". This script only changes the SHAPE of the data:

  data/staging/steam_games.csv         one row per Steam game (Hugging Face catalogue)
      - list columns -> first developer / first publisher, genres joined with '|'
      - 'Aug 6, 2018' -> '2018-08-06' (ISO date, so Hop can type it), '20000 - 50000' -> min, max
  data/staging/itad_price_events.csv   one row per price change (ITAD JSON files, values unchanged:
                                       timestamp with its offset, prices in CENTS)
  data/staging/wikidata_engines.csv    one row per (game, engine) from the Wikidata query result

Cleaning (missing values, duplicates, typing, unknown members) is done in Hop.
"""

from __future__ import annotations

import csv
import json
import pathlib
import re
from datetime import datetime

import numpy as np
import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[1]
CATALOGUE = ROOT / "data" / "raw" / "huggingface" / "steam_games_train.parquet"
ITAD_DIR = ROOT / "data" / "raw" / "itad" / "history"
WIKIDATA = ROOT / "data" / "raw" / "wikidata" / "game_engines.json"
OUT = ROOT / "data" / "staging"


def text(v) -> str:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return ""
    return " ".join(str(v).split())             # removes tabs / line breaks


def first(values) -> str:
    if values is None:
        return ""
    for v in values:
        if text(v):
            return text(v)
    return ""


def iso_date(s: str) -> str:
    try:
        return datetime.strptime(text(s), "%b %d, %Y").strftime("%Y-%m-%d")
    except ValueError:
        return ""                                # unparseable -> empty (NULL in Hop)


def owners(s: str) -> tuple[str, str]:
    m = re.fullmatch(r"(\d+) - (\d+)", text(s))
    return (m.group(1), m.group(2)) if m else ("", "")


def export_games() -> int:
    df = pd.read_parquet(CATALOGUE, columns=[
        "appID", "name", "release_date", "required_age", "estimated_owners", "price",
        "developers", "publishers", "genres", "positive", "negative"])
    own = df["estimated_owners"].map(owners)
    out = pd.DataFrame({
        "app_id": df["appID"].map(text),
        "name": df["name"].map(text),
        "release_date": df["release_date"].map(iso_date),
        "required_age": df["required_age"],
        "owners_min": own.map(lambda t: t[0]),
        "owners_max": own.map(lambda t: t[1]),
        "price_usd": df["price"],                                 # catalogue price is in DOLLARS
        "developer": df["developers"].map(first),
        "publisher": df["publishers"].map(first),
        "genres": df["genres"].map(lambda g: "|".join(text(x) for x in g) if g is not None else ""),
        "reviews_positive": df["positive"],
        "reviews_negative": df["negative"],
    })
    out.to_csv(OUT / "steam_games.csv", index=False, quoting=csv.QUOTE_MINIMAL, lineterminator="\n")
    return len(out)


def export_itad() -> int:
    n = 0
    with (OUT / "itad_price_events.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["app_id", "event_ts", "shop_id", "currency", "price_cents", "regular_cents", "cut"])
        for path in sorted(ITAD_DIR.glob("*.json")):
            for e in json.loads(path.read_text(encoding="utf-8")):
                w.writerow([path.stem, e["timestamp"], e["shop"]["id"], e["deal"]["price"]["currency"],
                            e["deal"]["price"]["amountInt"], e["deal"]["regular"]["amountInt"], e["deal"]["cut"]])
                n += 1
    return n


def export_wikidata() -> int:
    rows = json.loads(WIKIDATA.read_text(encoding="utf-8"))["results"]["bindings"]
    n = 0
    with (OUT / "wikidata_engines.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["app_id", "engine_qid", "engine_label"])
        for r in rows:
            app = r["appid"]["value"]
            if app.isdigit():                    # a Steam app id is a number; skip malformed Wikidata values
                w.writerow([app, r["engine"]["value"].rsplit("/", 1)[1], r["engineLabel"]["value"]])
                n += 1
    return n


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    print(f"steam_games.csv        {export_games():>8} rows")
    print(f"itad_price_events.csv  {export_itad():>8} rows")
    print(f"wikidata_engines.csv   {export_wikidata():>8} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
