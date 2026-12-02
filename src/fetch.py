"""Step 1: fetch every source and append new items to data/raw/YYYY-MM-DD.jsonl.

Items are filed by their publish date in America/New_York and de-duplicated
by URL. Raw files are a scratch buffer (kept in the Actions cache between
runs, never committed); files older than RAW_KEEP_DAYS are deleted.
"""
from __future__ import annotations

import calendar
import html
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import feedparser
import httpx

from common import RAW, UA, load_env, load_yaml, ny_date, raw_path, read_jsonl

RAW_KEEP_DAYS = 3      # today, D, and one spare
MAX_AGE = timedelta(days=2)
BLURB_CHARS = 600

# Query params that only track where a click came from. WSJ's `mod` and BBC's
# `at_*` differ per feed, so without this one article is stored once per feed.
TRACKING_PREFIXES = ("utm_", "cmpid", "taid", "syn-", "at_")
TRACKING_KEYS = {"mod", "icid"}

TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")


def clean(text: str | None, limit: int = BLURB_CHARS) -> str:
    if not text:
        return ""
    text = WS_RE.sub(" ", html.unescape(TAG_RE.sub(" ", text))).strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def norm_url(url: str) -> str:
    """Drop fragments and tracking params so the same article dedupes."""
    p = urlsplit(url.strip())
    q = [(k, v) for k, v in parse_qsl(p.query)
         if not k.lower().startswith(TRACKING_PREFIXES) and k.lower() not in TRACKING_KEYS]
    return urlunsplit((p.scheme, p.netloc.lower(), p.path, urlencode(q), ""))


def item(source: dict, url: str, title: str, published: datetime, blurb: str,
         section: str | None, top: bool = False, **extra) -> dict:
    return {
        "url": norm_url(url),
        "title": clean(title, 300),
        "source": source["name"],
        "bias": source["bias"],
        "section": section,
        "top": top,
        "published": published.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "blurb": clean(blurb),
        **extra,
    }


def fetch_rss(client: httpx.Client, source: dict) -> list[dict]:
    out = []
    for feed in source["feeds"]:
        try:
            r = client.get(feed["url"])
            r.raise_for_status()
        except httpx.HTTPError as e:
            print(f"  ! {source['name']} {feed['url']}: {e}", file=sys.stderr)
            continue
        parsed = feedparser.parse(r.content)
        for e in parsed.entries:
            link, title = e.get("link"), e.get("title")
            if not link or not title:
                continue
            ts = e.get("published_parsed") or e.get("updated_parsed")
            if not ts:
                continue
            published = datetime.fromtimestamp(calendar.timegm(ts), timezone.utc)
            blurb = e.get("summary") or e.get("description") or ""
            out.append(item(source, link, title, published, blurb,
                            feed.get("section"), bool(feed.get("top"))))
    return out


def main() -> int:
    load_env()
    sources = load_yaml("sources.yaml")["sources"]
    now = datetime.now(timezone.utc)
    RAW.mkdir(parents=True, exist_ok=True)

    # Existing URLs across the raw window, for de-duplication.
    today = ny_date(now)
    window = [today - timedelta(days=i) for i in range(RAW_KEEP_DAYS)]
    seen = {it["url"] for d in window for it in read_jsonl(raw_path(d))}

    fetched, ok_sources = [], 0
    with httpx.Client(headers={"User-Agent": UA}, timeout=30, follow_redirects=True) as client:
        for src in sources:
            try:
                got = fetch_rss(client, src)
            except (httpx.HTTPError, KeyError, ValueError) as e:
                print(f"  ! {src['name']}: {type(e).__name__}: {e}", file=sys.stderr)
                continue
            ok_sources += bool(got)
            print(f"  {src['name']}: {len(got)} items")
            fetched.extend(got)

    by_day: dict[date, list[dict]] = {}
    for it in fetched:
        pub = datetime.fromisoformat(it["published"])
        if it["url"] in seen or now - pub > MAX_AGE or pub - now > timedelta(hours=1):
            continue
        seen.add(it["url"])
        by_day.setdefault(ny_date(pub), []).append(it)

    for d, items in sorted(by_day.items()):
        with open(raw_path(d), "a", encoding="utf-8") as f:
            for it in items:
                f.write(json.dumps(it, ensure_ascii=False) + "\n")
        print(f"+ {len(items)} new items -> {raw_path(d).name}")

    for p in RAW.glob("*.jsonl"):
        if date.fromisoformat(p.stem) < window[-1]:
            p.unlink()

    if ok_sources == 0:
        print("No source returned any items.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
