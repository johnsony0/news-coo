"""Steps 2-5: filter to day D, embed, group into events, rank.

Writes data/work/YYYY-MM-DD.json: the selected events per section, ready for
summarize.py. No AI here; embeddings run locally via fastembed (ONNX).
"""
from __future__ import annotations

import os
import re
import sys
from collections import Counter
from datetime import datetime

import numpy as np
from sklearn.cluster import AgglomerativeClustering

from common import (LEFT, RIGHT, ROOT, WORK, edition_date, load_env,
                    load_yaml, ny_date, raw_path, read_jsonl, write_json)

MODEL = "sentence-transformers/all-MiniLM-L6-v2"

# Opinion columns and editorials, not news: NYT/WSJ /opinion/, Guardian
# /commentisfree/, and titles like "Opinion | ...".
OPINION_URL_RE = re.compile(r"/(opinion|opinions|commentisfree)/")
OPINION_TITLE_RE = re.compile(r"^\s*opinion\s*[|:]", re.I)


def is_opinion(it: dict) -> bool:
    return bool(OPINION_URL_RE.search(it["url"]) or OPINION_TITLE_RE.match(it["title"]))


def embed(texts: list[str]) -> np.ndarray:
    from fastembed import TextEmbedding

    cache = os.environ.get("FASTEMBED_CACHE_PATH") or str(ROOT / ".cache" / "fastembed")
    model = TextEmbedding(model_name=MODEL, cache_dir=cache)
    vecs = np.array(list(model.embed(texts)), dtype=np.float32)
    return vecs / np.linalg.norm(vecs, axis=1, keepdims=True).clip(min=1e-9)


def cluster(vecs: np.ndarray, threshold: float) -> np.ndarray:
    if len(vecs) < 2:
        return np.zeros(len(vecs), dtype=int)
    return AgglomerativeClustering(
        n_clusters=None, metric="cosine", linkage="average",
        distance_threshold=threshold,
    ).fit_predict(vecs)


def build_events(items: list[dict], vecs: np.ndarray, cfg: dict) -> list[dict]:
    th = cfg["thresholds"]
    labels = cluster(vecs, th["event"])
    events = []
    for lab in np.unique(labels):
        idx = np.where(labels == lab)[0]
        members = [items[i] for i in idx]
        # Same-story groups inside the event (tight threshold).
        sub = cluster(vecs[idx], th["story"])
        stories = [[members[j] for j in np.where(sub == s)[0]] for s in np.unique(sub)]
        stories.sort(key=len, reverse=True)

        outlets = sorted({m["source"] for m in members})
        biases = {m["bias"] for m in members}
        both_sides = bool(biases & LEFT) and bool(biases & RIGHT)
        is_top = any(m["top"] for m in members)
        sections = Counter(m["section"] for m in members if m["section"])
        score = len(outlets) + (1 if is_top else 0) + (1 if both_sides else 0)
        centroid = vecs[idx].mean(axis=0)
        events.append({
            "_vec": centroid / max(float(np.linalg.norm(centroid)), 1e-9),
            "score": score,
            "outlets": outlets,
            "both_sides": both_sides,
            "top_feed": is_top,
            "section": sections.most_common(1)[0][0] if sections else None,
            "stories": stories,
        })
    # Rank: score, then number of articles, then recency.
    events.sort(key=lambda e: (e["score"], sum(map(len, e["stories"])),
                               max(m["published"] for s in e["stories"] for m in s)),
                reverse=True)
    return events


def assign_sections(events: list[dict], items: list[dict], vecs: np.ndarray,
                    min_sim: float, no_guess: set[str]) -> None:
    """Give events built only from general/top-stories feeds (no section) the
    section whose articles they most resemble, so they aren't dropped.
    Sections in `no_guess` (e.g. local news) never receive guessed events."""
    labelled: dict[str, list[int]] = {}
    for i, it in enumerate(items):
        if it["section"] and it["section"] not in no_guess:
            labelled.setdefault(it["section"], []).append(i)
    if not labelled:
        return
    names = list(labelled)
    cents = np.array([vecs[labelled[n]].mean(axis=0) for n in names])
    cents /= np.linalg.norm(cents, axis=1, keepdims=True).clip(min=1e-9)
    for ev in events:
        if ev["section"] is None:
            sims = cents @ ev["_vec"]
            best = int(np.argmax(sims))
            # Below this the event isn't really about any section (sport,
            # celebrity, local crime): leave it out, as before.
            if sims[best] >= min_sim:
                ev["section"] = names[best]
                ev["section_guessed"] = True


def select(events: list[dict], cfg: dict) -> dict[str, list[dict]]:
    picked: dict[str, list[dict]] = {s["id"]: [] for s in cfg["sections"]}
    chosen: list[np.ndarray] = []
    dup = cfg["thresholds"]["duplicate"]

    def is_dup(ev: dict) -> bool:
        # Two events about the same news (e.g. "Spain votes" and "Spain's far
        # right eyes power") that clustering kept apart: keep only the first.
        return any(float(c @ ev["_vec"]) >= dup for c in chosen)

    not_top = {s["id"] for s in cfg["sections"] if s.get("in_top") is False}
    used = set()
    for i, ev in enumerate(events):
        if len(picked["top"]) >= cfg["top_stories"]:
            break
        if ev["score"] < 2 or ev["section"] in not_top:  # top stories need more than one outlet
            continue
        used.add(i)
        if not is_dup(ev):
            picked["top"].append(ev)
            chosen.append(ev["_vec"])
    limits = {s["id"]: s.get("max", cfg["per_section"]) for s in cfg["sections"]}
    for i, ev in enumerate(events):
        sec = ev["section"]
        if i in used or sec not in picked or sec == "top" or len(picked[sec]) >= limits[sec]:
            continue
        if not is_dup(ev):
            picked[sec].append(ev)
            chosen.append(ev["_vec"])
    return picked


def main() -> int:
    load_env()
    cfg = load_yaml("sections.yaml")
    d = edition_date()
    # An item for day D can sit in D's file; filter strictly by NY date anyway.
    items = [it for it in read_jsonl(raw_path(d))
             if ny_date(datetime.fromisoformat(it["published"])) == d
             and not is_opinion(it)]
    print(f"Day {d}: {len(items)} items")
    if not items:
        print("No items for this day.", file=sys.stderr)
        return 1

    vecs = embed([f"{it['title']}. {it['blurb']}" for it in items])
    events = build_events(items, vecs, cfg)
    no_guess = {s["id"] for s in cfg["sections"] if s.get("guess") is False}
    assign_sections(events, items, vecs, cfg["thresholds"]["section_guess"], no_guess)
    picked = select(events, cfg)
    for evs in picked.values():
        for ev in evs:
            del ev["_vec"]

    for sec, evs in picked.items():
        print(f"  {sec}: {len(evs)} events")
        for ev in evs[:3]:
            print(f"    [{ev['score']}] {ev['stories'][0][0]['title'][:90]}  ({', '.join(ev['outlets'])})")
    write_json(WORK / f"{d.isoformat()}.json", {
        "date": d.isoformat(),
        "item_count": len(items),
        "event_count": len(events),
        "sections": picked,
    })
    return 0


if __name__ == "__main__":
    sys.exit(main())
