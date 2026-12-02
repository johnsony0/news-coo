"""Steps 2-5: filter to day D, embed, group into events, rank.

Writes data/work/YYYY-MM-DD.json: the selected events per section, ready for
summarize.py. No AI here; embeddings run locally via fastembed (ONNX).
"""
from __future__ import annotations

import os
import sys
from collections import Counter
from datetime import datetime

import numpy as np
from sklearn.cluster import AgglomerativeClustering

from common import (LEFT, RIGHT, ROOT, WORK, edition_date, load_env,
                    load_yaml, ny_date, raw_path, read_jsonl, write_json)

MODEL = "sentence-transformers/all-MiniLM-L6-v2"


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
        events.append({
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


def select(events: list[dict], cfg: dict) -> dict[str, list[dict]]:
    picked: dict[str, list[dict]] = {s["id"]: [] for s in cfg["sections"]}
    used = set()
    for i, ev in enumerate(events):
        if len(picked["top"]) >= cfg["top_stories"]:
            break
        if ev["score"] >= 2:  # top stories need more than one outlet
            picked["top"].append(ev)
            used.add(i)
    limits = {s["id"]: s.get("max", cfg["per_section"]) for s in cfg["sections"]}
    for i, ev in enumerate(events):
        sec = ev["section"]
        if i in used or sec not in picked or sec == "top":
            continue
        if len(picked[sec]) < limits[sec]:
            picked[sec].append(ev)
    return picked


def main() -> int:
    load_env()
    cfg = load_yaml("sections.yaml")
    d = edition_date()
    # An item for day D can sit in D's file; filter strictly by NY date anyway.
    items = [it for it in read_jsonl(raw_path(d))
             if ny_date(datetime.fromisoformat(it["published"])) == d]
    print(f"Day {d}: {len(items)} items")
    if not items:
        print("No items for this day.", file=sys.stderr)
        return 1

    vecs = embed([f"{it['title']}. {it['blurb']}" for it in items])
    events = build_events(items, vecs, cfg)
    picked = select(events, cfg)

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
