#!/usr/bin/env python3
"""EXTRACT ONLY: game engines from Wikidata.

One SPARQL query returns every Wikidata item that has a Steam application ID (P1733)
and a software engine (P408). The raw result is saved unmodified to
data/raw/wikidata/game_engines.json; filtering and mapping are done in Hop (p03).

Wikidata content is CC0. Expect many games without an engine (coverage is measured in p03).
"""

from __future__ import annotations

import json
import pathlib
import sys

import requests

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "raw" / "wikidata" / "game_engines.json"
ENDPOINT = "https://query.wikidata.org/sparql"
QUERY = """
SELECT ?item ?appid ?engine ?engineLabel WHERE {
  ?item wdt:P1733 ?appid ;
        wdt:P408  ?engine .
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en,mul". }
}
"""


def main() -> int:
    r = requests.get(ENDPOINT, params={"query": QUERY, "format": "json"}, timeout=300,
                     headers={"User-Agent": "steam-dw-coursework/1.0 (educational data warehouse project)",
                              "Accept": "application/sparql-results+json"})
    r.raise_for_status()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(r.text, encoding="utf-8")
    rows = r.json()["results"]["bindings"]
    print(f"{len(rows)} (game, engine) pairs -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
