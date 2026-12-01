"""Step 8: render every edition in data/editions/ into site/.

Each edition gets one page per section; the latest edition also gets the
undated copies, so the home page is always today's top stories:

site/index.html              latest edition, top stories
site/<section>.html          latest edition, one section (world.html, tech.html ...)
site/YYYY-MM-DD.html         that day's top stories
site/YYYY-MM-DD-<section>.html
site/archive.html            list of all editions

All links are relative so the site works at johnsony0.github.io/morgans/.

Render other editions somewhere else (src/dev.py uses this):
  python src/render.py --editions path/to/editions --out path/to/preview
"""
from __future__ import annotations

import argparse
import re
import shutil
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


def href(section: str, day: str | None = None) -> str:
    """Page for a section; day=None means the latest (undated) copy."""
    if day is None:
        return "index.html" if section == TOP else f"{section}.html"
    return f"{day}.html" if section == TOP else f"{day}-{section}.html"


def bias_class(b: str) -> str:
    return "b-left" if "Left" in b else ("b-right" if "Right" in b else "b-center")


def normalize(ed: dict) -> dict:
    """Fill fields that older editions (or blurb-only ones) don't have."""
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
            seen: dict[str, str] = {}
            for link in e["links"]:
                seen.setdefault(link["source"], link["bias"])
            e["outlet_bias"] = [{"source": k, "bias": v} for k, v in seen.items()]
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
    env.filters.update(long_date=long_date, short_date=short_date, bold=bold,
                       bias_class=bias_class)
    env.globals.update(href=href, dev=dev)
    page_t = env.get_template("section.html")
    archive_t = env.get_template("archive.html")

    if out.exists():
        if out.resolve() in (ROOT, *ROOT.parents) or not out.resolve().name:
            print(f"Refusing to wipe {out}.", file=sys.stderr)
            return 1
        shutil.rmtree(out)
    out.mkdir(parents=True)
    (out / ".nojekyll").touch()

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
                pages += 1

    (out / "archive.html").write_text(
        archive_t.render(editions=list(reversed(editions)), latest=latest),
        encoding="utf-8")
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
