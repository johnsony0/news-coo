"""Step 1: fetch every source and append new items to data/raw/YYYY-MM-DD.jsonl.

Items are filed by their publish date in America/New_York and de-duplicated
by URL. Raw files are a scratch buffer (kept in the Actions cache between
runs, never committed); files older than RAW_KEEP_DAYS are deleted.
"""
from __future__ import annotations

import calendar
import html
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import feedparser
import httpx

from common import NY, RAW, UA, load_env, load_yaml, ny_date, raw_path, read_jsonl

RAW_KEEP_DAYS = 3      # today, D, and one spare
MAX_AGE = timedelta(days=2)
BLURB_CHARS = 600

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
    q = [(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith(("utm_", "cmpid", "taid"))]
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


def fetch_guardian(client: httpx.Client, source: dict) -> list[dict]:
    key = os.environ.get("GUARDIAN_API_KEY")
    if not key:
        print("  - Guardian: no GUARDIAN_API_KEY, skipping")
        return []
    smap = source["section_map"]
    since = (datetime.now(NY) - timedelta(days=1)).date().isoformat()
    out, page, pages = [], 1, 1
    while page <= min(pages, 5):
        r = client.get("https://content.guardianapis.com/search", params={
            "api-key": key, "section": "|".join(smap), "from-date": since,
            "page-size": 200, "page": page, "order-by": "newest",
            "show-fields": "trailText", "type": "article",
        })
        r.raise_for_status()
        resp = r.json()["response"]
        pages = resp.get("pages", 1)
        for a in resp["results"]:
            out.append(item(
                source, a["webUrl"], a["webTitle"],
                datetime.fromisoformat(a["webPublicationDate"].replace("Z", "+00:00")),
                a.get("fields", {}).get("trailText", ""),
                smap.get(a.get("sectionId")), guardian_id=a["id"],
            ))
        page += 1
        time.sleep(1.1)  # free tier: 1 request/second
    return out


def fetch_nyt(client: httpx.Client, source: dict) -> list[dict]:
    key = os.environ.get("NYT_API_KEY")
    if not key:
        print("  - NYT: no NYT_API_KEY, skipping")
        return []
    smap = source["section_map"]
    r = client.get("https://api.nytimes.com/svc/news/v3/content/nyt/all.json",
                   params={"api-key": key, "limit": 500})
    r.raise_for_status()
    out = []
    for a in r.json().get("results", []):
        if a.get("item_type") != "Article" or not a.get("url"):
            continue
        sub, sec = a.get("subsection") or "", a.get("section") or ""
        section = smap.get(sub, smap.get(sec))
        if sub not in smap and sec not in smap:
            continue  # arts, style, opinion, etc.
        out.append(item(
            source, a["url"], a.get("title", ""),
            datetime.fromisoformat(a["published_date"]),
            a.get("abstract", ""), section,
        ))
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
                api = src.get("api")
                got = (fetch_guardian(client, src) if api == "guardian"
                       else fetch_nyt(client, src) if api == "nyt"
                       else fetch_rss(client, src))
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
