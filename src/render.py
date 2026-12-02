"""Step 8: render every edition in data/editions/ into site/.

Each edition gets one page per section; the latest edition also gets the
undated copies, so the home page is always today's top stories:

site/index.html              latest edition, top stories
site/<section>.html          latest edition, one section (world.html, tech.html ...)
site/YYYY-MM-DD.html         that day's top stories
site/YYYY-MM-DD-<section>.html
site/archive.html            list of all editions

All links are relative so the site works at johnsony0.github.io/news-coo/.

Render other editions somewhere else (src/dev.py uses this):
  python src/render.py --editions path/to/editions --out path/to/preview
"""
from __future__ import annotations

import argparse
import re
import sys
from datetime import date
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape

from common import EDITIONS, ROOT, SITE, TEMPLATES, read_json

TOP = "top"


def long_date(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%A}, {d:%B} {d.day}, {d.year}"


def short_date(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%a} {d:%b} {d.day}"


def bold(text: str | None) -> Markup:
    """Escape text, then turn **phrase** into <strong>phrase</strong>."""
    if not text:
        return Markup("")
    return Markup(re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", str(escape(text))))


def num(v: float) -> str:
    return f"{v:,.2f}"


def pct(v: float) -> str:
    return f"{v:+.2f}%"


BIAS_LABEL = re.compile(
    r"\s*\((?i:(?:lean\s+)?(?:left|right|center))\)"      # "Fox News (Right)"
    # "right-rated Fox News", "lean-left CNBC", "left-leaning NPR": only right before
    # a name (capital letter), so "right-leaning voters" is left alone. Only the bias
    # words are case-insensitive; the capital-letter check must stay case-sensitive.
    r"|\b(?i:(?:lean[- ])?(?:left|right|center)[- ]rated|lean[- ](?:left|right)"
    r"|(?:left|right|center)[- ]leaning)\s+(?=[A-Z])")


def strip_bias(text: str | None) -> str | None:
    """Drop bias labels from a framing sentence; the sources list shows them."""
    if not text:
        return text
    text = BIAS_LABEL.sub("", text)
    return text[:1].upper() + text[1:]


def href(section: str, day: str | None = None) -> str:
    """Page for a section; day=None means the latest (undated) copy."""
    if day is None:
        return "index.html" if section == TOP else f"{section}.html"
    return f"{day}.html" if section == TOP else f"{day}-{section}.html"


def bias_class(b: str) -> str:
    return "b-left" if "Left" in b else ("b-right" if "Right" in b else "b-center")


# ---- Opening note: weather and markets in plain words (no AI, numbers straight from data) ----

# How symbols read in a sentence; anything else uses its config name.
SAY = {"^GSPC": "the S&P 500", "^IXIC": "the Nasdaq", "^DJI": "the Dow",
       "^KS11": "Korea's KOSPI", "^N225": "Japan's Nikkei", "000001.SS": "Shanghai stocks",
       "^HSI": "Hong Kong's Hang Seng", "^STOXX50E": "Europe's Stoxx 50", "GC=F": "gold",
       "BZ=F": "Brent crude", "CL=F": "WTI crude", "NG=F": "natural gas", "HG=F": "copper"}
WET = range(51, 100)    # WMO codes for drizzle, rain, snow, showers, storms
SNOW = {71, 73, 75, 77, 85, 86}


def _move(p: float) -> str:
    a = abs(p)
    if a < 0.05:
        return "was flat"
    verb = (("jumped", "climbed", "rose", "edged up") if p > 0
            else ("tumbled", "fell", "slipped", "edged down"))
    return f"{verb[0 if a >= 2 else 1 if a >= 1 else 2 if a >= 0.25 else 3]} {a:.2f}%"


def _a(n: int) -> str:
    """'a' or 'an' before a spoken number: an 8, an 11, an 18, an 80."""
    s = str(n)
    return "an" if s.startswith("8") or s in ("11", "18") else "a"


def _weather_note(wx: dict) -> str | None:
    days = wx.get("days") or []
    if not days:
        return None
    t = days[0]
    s = (f"Today in {wx['place']}: {t['summary'].lower()}, with a high of **{t['hi']}°** "
         f"and a low of {t['lo']}°.")
    rain = t.get("rain") or 0
    what = "snow" if t["code"] in SNOW else "rain"
    if rain >= 50:
        s += f" Bring an umbrella: there's {_a(rain)} {rain}% chance of {what}."
    elif rain >= 25:
        s += f" There's {_a(rain)} {rain}% chance of {what}."
    if len(days) > 1:
        m = days[1]
        diff = m["hi"] - t["hi"]
        if m["code"] in WET and t["code"] not in WET:
            s += f" Tomorrow brings {m['summary'].lower()}, with a high of {m['hi']}°."
        elif diff <= -5:
            s += f" Tomorrow turns colder, topping out at {m['hi']}°."
        elif diff >= 5:
            s += f" Tomorrow warms up to {m['hi']}°."
        else:
            s += f" Tomorrow looks similar, with a high of {m['hi']}°."
    return s


def _markets_note(mk: dict, edition_day: str) -> str | None:
    quotes = {q["symbol"]: q for g in mk.get("groups") or [] for q in g["items"]}
    group_of = {q["symbol"]: g["label"] for g in mk.get("groups") or [] for q in g["items"]}
    if not quotes:
        return None
    say = lambda q: SAY.get(q["symbol"], q["name"])  # noqa: E731

    parts = []
    us = [quotes[s] for s in ("^GSPC", "^IXIC") if s in quotes]
    if us:
        moves = " and ".join(f"{say(q)} {_move(q['change_pct'])}" for q in us)
        if us[0]["date"] == edition_day:
            parts.append(f"Yesterday on Wall Street, {moves}.")
        else:  # weekend/holiday edition: last session's close
            parts.append(f"Markets were closed yesterday; on "
                         f"{date.fromisoformat(us[0]['date']):%A}, {moves}.")
    # Notable moves elsewhere: the biggest (at least 1.5%) among world markets and
    # commodities. US indexes and the Vanguard funds are covered by the line above.
    others = [q for s, q in quotes.items()
              if group_of[s] not in ("US", "Vanguard") and q.get("kind") != "yield"
              and abs(q["change_pct"]) >= 1.5]
    others.sort(key=lambda q: abs(q["change_pct"]), reverse=True)
    if others:
        bits = [f"{say(q)} {_move(q['change_pct'])}" for q in others[:2]]
        parts.append(f"Elsewhere, {' and '.join(bits)}.")
    ten = quotes.get("^TNX")
    if ten and abs(ten.get("change_bp", 0)) >= 5:
        verb = "rose" if ten["change_bp"] > 0 else "fell"
        parts.append(f"The 10-year Treasury yield {verb} {abs(ten['change_bp'])} basis points "
                     f"to {ten['close']:.2f}%.")
    if not parts:
        return None
    note = " ".join(parts)
    return note[:1].upper() + note[1:]


def opening(ed: dict) -> str | None:
    """Two or three friendly sentences on today's weather and yesterday's markets."""
    bits = [b for b in (_weather_note(ed["weather"]) if ed.get("weather") else None,
                        _markets_note(ed["markets"], ed["date"]) if ed.get("markets") else None)
            if b]
    return " ".join(bits) or None


def normalize(ed: dict) -> dict:
    """Fill fields that older editions (or blurb-only ones) don't have."""
    ed.setdefault("weather", None)
    ed.setdefault("ahead", [])
    mk = ed.setdefault("markets", None)
    if mk:
        # Weekend/holiday edition: every quote is from an earlier session.
        mk["closed"] = all(q["date"] != mk["date"] for g in mk["groups"] for q in g["items"])
    ed["opening"] = opening(ed)
    for s in ed["sections"]:
        s.setdefault("intro", None)
        s.setdefault("overview", None)
        s.setdefault("quiz", [])
        for i, e in enumerate(s["events"]):
            e["anchor"] = f"{s['id']}-{i + 1}"
            if not e.get("body"):
                e["body"] = [e["what_happened"]] if e.get("what_happened") else []
            e.setdefault("lede", None)
            e.setdefault("kicker", None)
            e.setdefault("image", None)
            e["framing"] = strip_bias(e.get("framing"))
            seen: dict[str, str] = {}
            for link in e["links"]:
                seen.setdefault(link["source"], link["bias"])
            e["outlet_bias"] = [{"source": k, "bias": v} for k, v in seen.items()]
            # Outlets per side of the spectrum, for the coverage bar.
            groups = [bias_class(b)[2:] for b in seen.values()]
            e["spectrum"] = {g: groups.count(g) for g in ("left", "center", "right")}
    return ed


def render_all(editions_dir: Path, out: Path, dev: bool = False) -> int:
    files = sorted(editions_dir.glob("*.json"))
    if not files:
        print(f"No editions in {editions_dir}.", file=sys.stderr)
        return 1
    editions = [normalize(read_json(p)) for p in files]

    env = Environment(loader=FileSystemLoader(TEMPLATES),
                      autoescape=select_autoescape(["html"]),
                      trim_blocks=True, lstrip_blocks=True)
    env.filters.update(long_date=long_date, short_date=short_date, bold=bold, num=num, pct=pct,
                       bias_class=bias_class)
    env.globals.update(href=href, dev=dev)
    page_t = env.get_template("section.html")
    archive_t = env.get_template("archive.html")

    if out.resolve() in (ROOT, *ROOT.parents) or not out.resolve().name:
        print(f"Refusing to write into {out}.", file=sys.stderr)
        return 1
    # Overwrite pages in place and remove stale ones afterwards, instead of
    # deleting the folder: on Windows a folder the dev server is reading from
    # can't always be removed.
    out.mkdir(parents=True, exist_ok=True)
    (out / ".nojekyll").touch()
    written: set[str] = set()

    dates = [e["date"] for e in editions]
    latest = dates[-1]
    pages = 0
    for i, ed in enumerate(editions):
        ids = [s["id"] for s in ed["sections"]]
        prev_ed = editions[i - 1] if i > 0 else None
        next_ed = editions[i + 1] if i + 1 < len(editions) else None
        for s in ed["sections"]:
            def neighbour(other):
                if not other:
                    return None
                has = any(x["id"] == s["id"] for x in other["sections"])
                return {"date": other["date"],
                        "href": href(s["id"] if has else TOP, other["date"])}

            for day in ([ed["date"], None] if ed["date"] == latest else [ed["date"]]):
                html = page_t.render(
                    ed=ed, sec=s, day=day, is_latest=ed["date"] == latest,
                    prev=neighbour(prev_ed), next=neighbour(next_ed),
                    section_ids=ids)
                (out / href(s["id"], day)).write_text(html, encoding="utf-8")
                written.add(href(s["id"], day))
                pages += 1

    (out / "archive.html").write_text(
        archive_t.render(editions=list(reversed(editions)), latest=latest),
        encoding="utf-8")
    written.add("archive.html")
    for old in out.glob("*.html"):
        if old.name not in written:
            old.unlink(missing_ok=True)
    print(f"Rendered {len(editions)} edition(s), {pages} pages to {out}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--editions", type=Path, default=EDITIONS)
    ap.add_argument("--out", type=Path, default=SITE)
    ap.add_argument("--dev", action="store_true", help="add the dev server's live reload")
    args = ap.parse_args()
    return render_all(args.editions, args.out, args.dev)


if __name__ == "__main__":
    sys.exit(main())
