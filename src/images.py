"""Step 7b: find an openly licensed photo for each story on Wikimedia Commons.

For each event in data/editions/D.json:
1. Candidates: the AI's `image_subject` (a Wikipedia article title, if any),
   then names pulled from the headline and text with plain Python.
2. Look each candidate up on English Wikipedia (keyless API) and take the
   article's lead image. Wikipedia only returns freely licensed lead images
   by default (pilicense=free), and we double-check the license on the file.
3. Keep only real photos (JPEG/PNG/WebP, not SVG flags or logos, not tiny),
   never the same photo twice in one section, and store the author, license
   and links needed for the credit line (CC BY / BY-SA require attribution).
No match -> image: null and the story shows no photo.

Never fails the build: any network or parsing error just means no photo.

  python src/images.py                 edition for EDITION_DATE / yesterday
  python src/images.py --file PATH     another edition file (e.g. a test copy)
  python src/images.py --force         look up again even if already done

Needs WIKI_CONTACT (a URL or email for Wikimedia's User-Agent policy); no API key.
"""
from __future__ import annotations

import argparse
import html
import os
import re
import sys
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from common import EDITIONS, edition_date, load_env, read_json, write_json

API = "https://en.wikipedia.org/w/api.php"
# Wikimedia's User-Agent policy (https://w.wiki/4wJS) requires scripts to name
# themselves and give a contact (a URL or email); without one the API answers 403.
# Set WIKI_CONTACT locally in .env and as a repo variable for the workflow.
CONTACT = os.environ.get("WIKI_CONTACT", "").strip()
UA = f"MorgansNewsBriefing/1.0 ({CONTACT}) python-httpx/{httpx.__version__}"
THUMB_WIDTH = 960
MIN_WIDTH = 500
PHOTO_EXT = (".jpg", ".jpeg", ".png", ".webp")
FREE_HINTS = ("cc0", "cc by", "cc-by", "public domain", "pd", "attribution", "gfdl",
              "ogl", "open government licence")  # OGL: UK government, attribution required

# Words that start sentences or name roles, not subjects worth a photo.
STOP = set("""
A An The And But Or Of In On At To For From By With As After Before Over Under Into
This That These Those It Its He She They We You I His Her Their Our Who What When Where Why How
Monday Tuesday Wednesday Thursday Friday Saturday Sunday January February March April May June
July August September October November December
Mr Mrs Ms Dr Rep Sen Gov Pres President Vice Prime Minister Secretary Chief Executive CEO Chair
Chairman Chancellor Leader Speaker Judge Justice General Officer Director Senator Representative Governor
Former Old Breaking Analysis Opinion Live Update Updates Watch Exclusive Report Reports
US U.S UK EU AI Inc Corp Co Ltd LLC Sunday's Monday's
""".split())
CONNECT = {"of", "de", "del", "da", "la", "le", "von", "van", "bin", "al", "and", "&", "the"}
WORD = re.compile(r"[^\W\d_][\w'’.&-]*", re.UNICODE)


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9 ]+", " ", s).split(" (")[0].strip()


def clean_text(s: str | None) -> str:
    return re.sub(r"\*\*(.+?)\*\*", r"\1", s or "")


def name_candidates(ev: dict, outlets: set[str]) -> list[str]:
    """Capitalised phrases (people, companies, places), most promising first."""
    head = clean_text(ev.get("headline"))
    words = head.split()
    title_case = len(words) > 3 and sum(w[:1].isupper() for w in words) > 0.7 * len(words)
    # Title Case headlines capitalise everything, so only use their text for scoring.
    parts = ([] if title_case else [head]) + [clean_text(ev.get("lede"))] +             [clean_text(p) for p in ev.get("body") or []]
    text = " | ".join(x for x in parts if x)
    for o in sorted(outlets, key=len, reverse=True):  # outlet names aren't subjects
        text = re.sub(re.escape(o), " | ", text, flags=re.I)
        head = re.sub(re.escape(o), " | ", head, flags=re.I)
    counts: Counter[str] = Counter()
    mid: Counter[str] = Counter()  # occurrences not at the start of a sentence
    run: list[str] = []
    state = {"starts_sentence": False}

    def flush():
        while run and run[-1].lower() in CONNECT:
            run.pop()
        if run:
            name = " ".join(run)
            counts[name] += 1
            if not state["starts_sentence"]:
                mid[name] += 1
        run.clear()

    prev_end, prev_word = 0, ""
    for m in WORD.finditer(text):
        # Any punctuation between two words (comma, bracket, full stop) ends a name.
        gap = text[prev_end:m.start()]
        sentence_break = prev_end == 0 or bool(re.search(r"[.!?|]", gap)) or             (prev_word.endswith(".") and len(prev_word) > 3)
        if gap.strip() or sentence_break:
            flush()
        if not run:
            state["starts_sentence"] = sentence_break
        prev_end, prev_word = m.end(), m.group()
        w = m.group()
        bare = re.sub(r"['’]s$", "", w).rstrip(".")
        if bare[:1].isupper() and bare not in STOP:
            run.append(bare)
        elif run and w.lower() in CONNECT:
            run.append(w)
        else:
            flush()
    flush()
    # Fold "Sánchez" into "Pedro Sánchez" when both appear.
    for short in list(counts):
        for long in counts:
            if short != long and len(long.split()) > len(short.split()) and short in long.split():
                counts[long] += counts[short]
                counts[short] = 0
    prominent = head + " " + clean_text(ev.get("lede"))

    def keep(c: str, n: int) -> bool:
        if not n or len(c) <= 2:
            return False
        # A name must be in the headline/lede or come up twice: not a passing mention.
        if n < 2 and c not in prominent:
            return False
        # A lone word only ever seen opening a sentence is usually just grammar ("Man", "Holiday").
        return " " in c or mid[c] > 0

    score = {c: n * (2 if " " in c else 1) + (2 if c in head else 0)
             for c, n in counts.items() if keep(c, n)}
    return sorted(score, key=score.get, reverse=True)[:5]


def api(client: httpx.Client, **params) -> dict:
    params.update(format="json", formatversion=2)
    r = client.get(API, params=params)
    r.raise_for_status()
    return r.json()


def page_image(client: httpx.Client, query: str, exact: bool) -> tuple[str, str] | None:
    """(article title, File:name) for a matching article with a free lead image."""
    common = dict(prop="pageimages|pageprops", piprop="name", pilicense="free", redirects=1)
    if exact:
        pages = api(client, action="query", titles=query, **common)["query"].get("pages", [])
    else:
        pages = api(client, action="query", generator="search", gsrsearch=query,
                    gsrnamespace=0, gsrlimit=3, **common).get("query", {}).get("pages", [])
        pages.sort(key=lambda p: p.get("index", 99))
    want = norm(query)
    for p in pages:
        if p.get("missing") or "disambiguation" in (p.get("pageprops") or {}):
            continue
        title = p.get("title", "")
        t = norm(title)
        # Search results must really be about the candidate, not just mention it.
        # One-word candidates need an exact title ("Vox (political party)" counts:
        # norm() drops the bracket); longer names may have one extra word.
        multi = " " in want
        if not exact and not (t == want or (multi and (
                t.startswith(want + " ") or
                (want in t and len(t.split()) <= len(want.split()) + 1)))):
            continue
        if p.get("pageimage"):
            return title, p["pageimage"]
    return None


def strip_html(s: str | None) -> str:
    s = html.unescape(re.sub(r"<[^>]+>", "", s or ""))
    return re.sub(r"\s+", " ", s).strip()


def file_info(client: httpx.Client, filename: str) -> dict | None:
    if not filename.lower().endswith(PHOTO_EXT):
        return None
    pages = api(client, action="query", titles=f"File:{filename}", prop="imageinfo",
                iiprop="url|size|extmetadata", iiurlwidth=THUMB_WIDTH)["query"]["pages"]
    info = (pages[0].get("imageinfo") or [None])[0] if pages else None
    if not info or info.get("width", 0) < MIN_WIDTH:
        return None
    meta = {k: (v or {}).get("value") for k, v in (info.get("extmetadata") or {}).items()}
    license_name = strip_html(meta.get("LicenseShortName"))
    if str(meta.get("NonFree", "")).lower() == "true" or not license_name or \
            not any(h in license_name.lower() for h in FREE_HINTS):
        return None
    author = strip_html(meta.get("Artist")) or strip_html(meta.get("Credit")) or "Unknown author"
    return {
        "src": info.get("thumburl") or info["url"],
        "width": info.get("thumbwidth") or info["width"],
        "height": info.get("thumbheight") or info["height"],
        "file_page": info.get("descriptionurl"),
        "author": author[:90],
        "license": license_name,
        "license_url": meta.get("LicenseUrl"),
    }


def find_image(client: httpx.Client, ev: dict, outlets: set[str], used: set[str]) -> dict | None:
    tries = []
    if ev.get("image_subject"):
        tries.append((str(ev["image_subject"]), True))
    tries += [(c, False) for c in name_candidates(ev, outlets)]
    seen = set()
    for query, exact in tries:
        if norm(query) in seen:
            continue
        seen.add(norm(query))
        try:
            hit = page_image(client, query, exact)
            if not hit or hit[1] in used:
                continue
            info = file_info(client, hit[1])
        except (httpx.HTTPError, KeyError, ValueError, IndexError):
            continue
        if info:
            used.add(hit[1])
            return {**info, "subject": hit[0], "file": hit[1],
                    "article": "https://en.wikipedia.org/wiki/" + hit[0].replace(" ", "_")}
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--file", type=Path)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    load_env()
    global CONTACT, UA
    CONTACT = os.environ.get("WIKI_CONTACT", "").strip()
    UA = f"MorgansNewsBriefing/1.0 ({CONTACT}) python-httpx/{httpx.__version__}"
    path = args.file or EDITIONS / f"{edition_date().isoformat()}.json"
    if not path.exists():
        print(f"No edition at {path}.", file=sys.stderr)
        return 1
    if not CONTACT:
        print("WIKI_CONTACT not set: skipping photos (Wikimedia requires a contact "
              "URL or email in the User-Agent).")
        return 0
    ed = read_json(path)

    found = total = 0
    with httpx.Client(headers={"User-Agent": UA}, timeout=20) as client:
        for sec in ed["sections"]:
            todo = [e for e in sec["events"] if args.force or "image" not in e]
            outlets_for = [set(e.get("outlets") or []) for e in todo]
            # Look up a section's stories in parallel, then settle duplicates in order.
            with ThreadPoolExecutor(4) as pool:
                prelim = list(pool.map(lambda i: find_image(client, todo[i], outlets_for[i], set()),
                                       range(len(todo))))
            used: set[str] = set()
            for ev, outlets, img in zip(todo, outlets_for, prelim):
                if img and img["file"] in used:  # same photo as an earlier story: look for another
                    img = find_image(client, ev, outlets, used)
                ev["image"] = img
                if img:
                    used.add(img["file"])
                    found += 1
                total += 1
                print(f"  {'+' if img else '-'} {ev['headline'][:60]:<60} "
                      f"{img['subject'] + ' | ' + img['license'] if img else ''}")
    write_json(path, ed)
    print(f"Photos: {found}/{total} stories got a Wikimedia Commons image.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
