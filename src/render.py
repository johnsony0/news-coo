"""Step 8: render every edition in data/editions/ into site/.

site/index.html        latest edition
site/YYYY-MM-DD.html   one page per edition
site/archive.html      list of all editions

All links are relative so the site works at johnsony0.github.io/morgans/.
"""
from __future__ import annotations

import shutil
import sys
from datetime import date

from jinja2 import Environment, FileSystemLoader, select_autoescape

from common import EDITIONS, SITE, TEMPLATES, read_json


def long_date(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%A}, {d:%B} {d.day}, {d.year}"


def main() -> int:
    files = sorted(EDITIONS.glob("*.json"))
    if not files:
        print("No editions to render.", file=sys.stderr)
        return 1
    editions = [read_json(p) for p in files]

    env = Environment(loader=FileSystemLoader(TEMPLATES),
                      autoescape=select_autoescape(["html"]),
                      trim_blocks=True, lstrip_blocks=True)
    env.filters["long_date"] = long_date
    day_t, archive_t = env.get_template("day.html"), env.get_template("archive.html")

    if SITE.exists():
        shutil.rmtree(SITE)
    SITE.mkdir(parents=True)
    (SITE / ".nojekyll").touch()

    dates = [e["date"] for e in editions]
    for i, ed in enumerate(editions):
        nav = {"prev": dates[i - 1] if i > 0 else None,
               "next": dates[i + 1] if i + 1 < len(dates) else None}
        (SITE / f"{ed['date']}.html").write_text(
            day_t.render(ed=ed, nav=nav, latest=False), encoding="utf-8")

    latest = editions[-1]
    (SITE / "index.html").write_text(
        day_t.render(ed=latest, nav={"prev": dates[-2] if len(dates) > 1 else None,
                                     "next": None}, latest=True),
        encoding="utf-8")
    (SITE / "archive.html").write_text(
        archive_t.render(editions=list(reversed(editions))), encoding="utf-8")
    print(f"Rendered {len(editions)} edition(s) to {SITE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
