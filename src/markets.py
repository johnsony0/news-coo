"""Step 7c: add the day's market closes to the edition (no AI, no key).

For each symbol in config/markets.yaml, take the daily close on the edition day
(in the exchange's own time zone) and the change from the previous session.
On weekends and holidays the latest earlier close is used and marked with its
date. Each quote also carries its change over the week and the year to date
(shown on weekend editions: the week on Sunday, the year on Monday) and its
closes for a small trend line over the same span (the daily view uses the
last SPARK_DAYS closes). Data: Yahoo Finance's public chart endpoint, which is unofficial and may
change; any failure just leaves the markets box out.

  python src/markets.py                 edition for EDITION_DATE / yesterday
  python src/markets.py --file PATH     another edition file
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx

from common import EDITIONS, edition_date, load_yaml, read_json, warn, write_json

CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
# A plain client name; no contact details are sent.
UA = f"NewsCooBriefing/1.0 python-httpx/{httpx.__version__}"
SPARK_DAYS = 20


def daily_closes(client: httpx.Client, symbol: str, day: date) -> list[tuple[date, float]]:
    """(exchange-local date, close) for sessions up to and including `day`."""
    # From late December of last year (year-to-date baseline), and at least ~6
    # weeks back (week baseline and trend line) early in the year.
    first = min(date(day.year - 1, 12, 20), day - timedelta(days=45))
    start = datetime(first.year, first.month, first.day, tzinfo=timezone.utc)
    end = datetime(day.year, day.month, day.day, tzinfo=timezone.utc) + timedelta(days=2)
    r = client.get(CHART.format(symbol=symbol), params={
        "period1": int(start.timestamp()), "period2": int(end.timestamp()), "interval": "1d"})
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    offset = timedelta(seconds=res["meta"].get("gmtoffset", 0))
    closes = res["indicators"]["quote"][0]["close"]
    out = []
    for ts, c in zip(res.get("timestamp") or [], closes):
        local = (datetime.fromtimestamp(ts, timezone.utc) + offset).date()
        if c is not None and local <= day:
            out.append((local, float(c)))
    return out


FAILED: list[str] = []  # "SYMBOL: reason", for the end-of-run warning


def quote(client: httpx.Client, item: dict, day: date) -> dict | None:
    try:
        rows = daily_closes(client, item["symbol"], day)
    except httpx.HTTPStatusError as e:
        FAILED.append(f"{item['symbol']}: HTTP {e.response.status_code}")
        return None
    except httpx.HTTPError as e:
        FAILED.append(f"{item['symbol']}: {type(e).__name__} {str(e)[:80]}")
        return None
    except (KeyError, IndexError, TypeError, ValueError) as e:
        FAILED.append(f"{item['symbol']}: unexpected reply ({type(e).__name__}: {str(e)[:60]})")
        return None
    if len(rows) < 2:
        FAILED.append(f"{item['symbol']}: fewer than 2 closes up to {day} (bad ticker or no data)")
        return None
    (d0, prev), (d1, close) = rows[-2], rows[-1]
    is_yield = item.get("kind") == "yield"
    out = {"symbol": item["symbol"], "name": item["name"], "date": d1.isoformat(),
           "close": round(close, 3), **move(close, prev, is_yield)}
    for k in ("kind", "prefix", "unit"):
        if item.get(k):
            out[k] = item[k]
    # The week: from the last close at least 7 days before this one (last Friday's).
    week = [r for r in rows if r[0] <= d1 - timedelta(days=7)]
    if week:
        out["week"] = {"from": week[-1][0].isoformat(), **move(close, week[-1][1], is_yield),
                       "spark": [round(c, 3) for d, c in rows if d >= week[-1][0]]}
    # Year to date: from the last close of last year.
    ytd = [r for r in rows if r[0].year < d1.year]
    if ytd:
        year = [c for d, c in rows if d >= ytd[-1][0]]
        # About one point a week, always ending on the latest close.
        year = year[::-5][::-1] if len(year) > 60 else year
        out["ytd"] = {"from": ytd[-1][0].isoformat(), **move(close, ytd[-1][1], is_yield),
                      "spark": [round(c, 3) for c in [ytd[-1][1]] * (year[0] != ytd[-1][1]) + year]}
    out["spark"] = [round(c, 3) for _, c in rows[-SPARK_DAYS:]]
    return out


def move(close: float, base: float, is_yield: bool) -> dict:
    """Change from `base` to `close`; yields also in basis points."""
    change = close - base
    out = {"change": round(change, 3),
           "change_pct": round(change / base * 100, 2) if base else 0.0}
    if is_yield:  # yields move in basis points, not percent
        out["change_bp"] = round(change * 100)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--file", type=Path)
    args = ap.parse_args()
    path = args.file or EDITIONS / f"{edition_date().isoformat()}.json"
    if not path.exists():
        warn(f"No edition at {path}, so there is nothing to add markets to. Did the "
             "Summarize step fail?", "Markets skipped")
        return 1
    ed = read_json(path)
    day = date.fromisoformat(ed["date"])
    cfg = load_yaml("markets.yaml")

    groups = []
    with httpx.Client(headers={"User-Agent": UA}, timeout=20) as client:
        for g in cfg["groups"]:
            items = [q for q in (quote(client, it, day) for it in g["items"]) if q]
            if items:
                groups.append({"label": g["label"], "items": items})
                for q in items:
                    print(f"  {q['name']:<14} {q['close']:>12,.2f}  {q['change_pct']:+6.2f}%  ({q['date']})")
    ed["markets"] = {"date": day.isoformat(), "groups": groups} if groups else None
    write_json(path, ed)
    got = sum(len(g["items"]) for g in groups)
    print(f"Markets: {got} quotes for {day}.")
    if FAILED:
        hint = ""
        if not got:
            hint = (" Every symbol failed: Yahoo Finance's unofficial chart endpoint may be "
                    "down, blocking GitHub's servers, or changed. HTTP 429 = rate limited "
                    "(retry later); HTTP 401/403 = blocked.")
        elif any("fewer than 2" in f for f in FAILED):
            hint = " Check those tickers in config/markets.yaml on finance.yahoo.com."
        warn(f"{len(FAILED)} of {got + len(FAILED)} market quotes failed: "
             + "; ".join(FAILED[:8]) + ("; ..." if len(FAILED) > 8 else "") + "." + hint,
             "Markets: no quotes" if not got else "Markets: some quotes missing")
    return 0


if __name__ == "__main__":
    sys.exit(main())
