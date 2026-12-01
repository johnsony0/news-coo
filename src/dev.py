"""Local dev server: render the site, serve it, and re-render + live-reload the
browser whenever a template, render.py or an edition changes.

  python src/dev.py            real editions from data/editions/
  python src/dev.py --sample   same editions with placeholder AI text and a quiz,
                               to work on the full layout without spending credits
  python src/dev.py --editions data/work/ai-test   editions from another folder

Then open http://localhost:8000 (on your phone too, via --host 0.0.0.0 and
your computer's LAN address). Output goes to data/work/dev-site/, never site/.
Stdlib only: no extra installs.
"""
from __future__ import annotations

import argparse
import copy
import functools
import http.server
import subprocess
import sys
import threading
import time
from pathlib import Path

from common import EDITIONS, ROOT, WORK, read_json, write_json

OUT = WORK / "dev-site"
SAMPLE_DIR = WORK / "sample-editions"
WATCH = [ROOT / "templates", ROOT / "src" / "render.py"]
P = "[Sample] "


def make_sample(ed: dict) -> dict:
    """Fill an edition with placeholder text shaped like real AI output."""
    ed = copy.deepcopy(ed)
    ed["ahead"] = ed.get("ahead") or [
        {"when": "Tuesday", "what": P + "A scheduled vote or hearing, in one plain sentence.", "story": "top-1"},
        {"when": "This week", "what": P + "A data release or decision readers should watch for.", "story": "top-2"},
        {"when": "Dec 10", "what": P + "A deadline mentioned in a section story.", "story": None},
    ]
    ed["model"] = ed.get("model") or "haiku"
    para = (P + "A conversational paragraph explaining what happened, with "
            "**one key phrase bolded**, who is involved and enough background "
            "to follow along without clicking through.")
    for s in ed["sections"]:
        top = s["id"] == "top"
        if top:
            s["quiz"] = s.get("quiz") or [
                {"q": f"{P}Question about story {i}: {e['headline'][:60]}?",
                 "options": ["The right answer", "A plausible wrong answer",
                             "Another wrong answer"][i % 3:] +
                            ["The right answer", "A plausible wrong answer",
                             "Another wrong answer"][:i % 3],
                 "answer": (3 - i % 3) % 3,
                 "why": P + "One sentence explaining the right answer.", "story": i}
                for i, e in enumerate(s["events"], 1)]
        elif not s.get("overview"):
            s["overview"] = [P + f"First {s['label'].lower()} bullet in one plain sentence.",
                             P + "Second bullet with a **bolded phrase**.",
                             P + "Third bullet, a little shorter."]
        for i, e in enumerate(s["events"]):
            if e.get("ai"):
                continue
            e.update(
                ai=True, kicker=s["label"] if not top else "Topic tag",
                lede=P + "One hook sentence that says what happened and why to keep reading.",
                body=[para] * (3 if top else 2),
                key_numbers=["**3.8%**: a placeholder figure", "**$11.8B**: another one"]
                if i % 2 == 0 else [],
                why_it_matters=P + "One or two sentences on the bigger picture.",
                what_next=P + "One sentence on what happens next." if i % 3 != 2 else None,
                framing=P + "How left- and right-rated outlets differed in emphasis."
                if e.get("both_sides") else None)
    return ed


def build(editions: Path, sample: bool) -> bool:
    src = editions
    if sample:
        SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
        for old in SAMPLE_DIR.glob("*.json"):
            old.unlink()
        for p in sorted(editions.glob("*.json")):
            write_json(SAMPLE_DIR / p.name, make_sample(read_json(p)))
        src = SAMPLE_DIR
    proc = subprocess.run([sys.executable, str(ROOT / "src" / "render.py"),
                           "--editions", str(src), "--out", str(OUT), "--dev"],
                          capture_output=True, text=True)
    print(time.strftime("%H:%M:%S"), (proc.stdout or proc.stderr).strip().splitlines()[-1:])
    if proc.returncode:
        print(proc.stderr, file=sys.stderr)
    return proc.returncode == 0


def snapshot(editions: Path) -> dict:
    files = {}
    for w in [*WATCH, editions]:
        for p in ([w] if w.is_file() else w.rglob("*")):
            if p.is_file():
                files[p] = p.stat().st_mtime_ns
    return files


class Handler(http.server.SimpleHTTPRequestHandler):
    version = "0"

    def do_GET(self):
        if self.path == "/__version":
            body = Handler.version.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, *args):  # keep the console for rebuild messages
        pass


def watch(editions: Path, sample: bool) -> None:
    last = snapshot(editions)
    while True:
        time.sleep(0.5)
        now = snapshot(editions)
        if now != last:
            last = now
            if build(editions, sample):
                Handler.version = str(time.time())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sample", action="store_true", help="placeholder AI text + quiz")
    ap.add_argument("--editions", type=Path, default=EDITIONS,
                    help="folder of edition JSON files (default: data/editions)")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()

    editions = args.editions.resolve()
    if not build(editions, args.sample):
        return 1
    threading.Thread(target=watch, args=(editions, args.sample), daemon=True).start()
    handler = functools.partial(Handler, directory=str(OUT))
    server = http.server.ThreadingHTTPServer((args.host, args.port), handler)
    shown = "localhost" if args.host in ("127.0.0.1", "0.0.0.0") else args.host
    print(f"Serving http://{shown}:{args.port}/  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
