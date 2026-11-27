#!/usr/bin/env python3
"""Draft the Steam sale-event calendar (data/ref/sale_events.csv) from the ITAD price history.

Why: historical sale dates found online are incomplete (see CLAUDE.md). Big Steam sales are
visible in the data itself: on the first day a large share of games starts a discount at the
same time, and on the last day they all stop together.

Method (reproducible, documented in the report):
  1. for each game and UTC day, is_discounted = discount (cut) > 0 at the end of the day
  2. per day: starts = games that go from not discounted to discounted, ends = the reverse,
     active = games with a known price that day
  3. a window opens on a day where starts >= 15% of active games and closes on the first day
     (within 35 days) where ends >= 10% of active games. end_date is EXCLUSIVE.
  4. the event NAME is inferred from the month (Summer / Winter / Autumn / Spring / Halloween /
     Lunar New Year). It is a DRAFT: every row must be checked against Steam announcements
     (https://store.steampowered.com/news/ and Steamworks "upcoming sales") and source_url filled.

Usage: python collect/draft_sale_calendar.py [--force]
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[1]
HISTORY = ROOT / "data" / "raw" / "itad" / "history"
TARGET = ROOT / "data" / "ref" / "sale_events.csv"
END = "2026-11-24"
START_RATIO, END_RATIO, MAX_DAYS, MIN_ACTIVE = 0.15, 0.10, 35, 50


def daily_panel() -> pd.DataFrame:
    cols = []
    for f in sorted(HISTORY.glob("*.json")):
        h = json.loads(f.read_text(encoding="utf-8"))
        if not h:
            continue
        d = pd.DataFrame({"ts": pd.to_datetime([e["timestamp"] for e in h], utc=True),
                          "cut": [e["deal"]["cut"] for e in h]})
        d["day"] = d["ts"].dt.floor("D").dt.tz_localize(None)
        d = d.sort_values("ts").groupby("day").last()                       # price at end of day
        s = d["cut"].reindex(pd.date_range(d.index.min(), END)).ffill()
        cols.append((s > 0).astype(float).rename(f.stem))
    panel = pd.concat(cols, axis=1)
    return pd.DataFrame({"starts": (panel.diff() == 1).sum(axis=1),
                         "ends": (panel.diff() == -1).sum(axis=1),
                         "active": panel.notna().sum(axis=1)})


def name_event(start: pd.Timestamp, days: int) -> tuple[str, str]:
    m, y = start.month, start.year
    if m in (6, 7):
        return f"Steam Summer Sale {y}", "Seasonal sale"
    if m == 12 or (m == 1 and days >= 10):
        return f"Steam Winter Sale {y}", "Seasonal sale"
    if m == 3:
        return f"Steam Spring Sale {y}", "Seasonal sale"
    if m == 10 and start.day >= 25 and days <= 7:
        return f"Steam Halloween Sale {y}", "Themed sale"
    if (m == 11 and start.day >= 18) or (m in (9, 10) and days >= 6):
        return f"Steam Autumn Sale {y}", "Seasonal sale"
    if m in (1, 2) and days <= 8:
        return f"Lunar New Year Sale {y}", "Themed sale"
    return f"Unidentified mass discount {start.date()}", "Unidentified"


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--force", action="store_true", help="overwrite an existing (possibly hand-edited) file")
    a = p.parse_args()
    if TARGET.exists() and not a.force:
        sys.exit(f"{TARGET} exists (it may contain manual corrections). Use --force to overwrite.")

    df = daily_panel()
    days, rows, i = df.index, [], 0
    while i < len(days):
        active = df["active"].iloc[i]
        if active >= MIN_ACTIVE and df["starts"].iloc[i] / active >= START_RATIO:
            j = i + 1
            while j < len(days) and j <= i + MAX_DAYS and df["ends"].iloc[j] / df["active"].iloc[j] < END_RATIO:
                j += 1
            if j < len(days) and j <= i + MAX_DAYS:
                start, end = days[i], days[j]
                name, etype = name_event(start, (end - start).days)
                rows.append({"event_name": name, "event_type": etype,
                             "start_date": start.date(), "end_date": end.date(),
                             "source_url": "",
                             "note": f"detected from ITAD: {df['starts'].iloc[i]}/{active} games start, "
                                     f"{df['ends'].iloc[j]} end; name inferred from month - to verify"})
                i = j
                continue
        i += 1
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(TARGET, index=False)
    print(f"{len(rows)} events -> {TARGET}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
