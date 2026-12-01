"""Shared paths, config loading and date helpers."""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config"
RAW = ROOT / "data" / "raw"
WORK = ROOT / "data" / "work"
EDITIONS = ROOT / "data" / "editions"
SITE = ROOT / "site"
TEMPLATES = ROOT / "templates"

NY = ZoneInfo("America/New_York")
LEFT = {"Left", "Lean Left"}
RIGHT = {"Right", "Lean Right"}

UA = "Mozilla/5.0 (compatible; morgans-news-reader/1.0)"


def load_env() -> None:
    """Load .env for local runs; in Actions, secrets come from the step env."""
    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
    except ImportError:
        pass


def load_yaml(name: str) -> dict:
    with open(CONFIG / name, encoding="utf-8") as f:
        return yaml.safe_load(f)


def edition_date() -> date:
    """Day D: EDITION_DATE (YYYY-MM-DD) if set, else yesterday in New York."""
    override = os.environ.get("EDITION_DATE", "").strip()
    if override:
        return date.fromisoformat(override)
    return (datetime.now(NY) - timedelta(days=1)).date()


def ny_date(dt: datetime) -> date:
    return dt.astimezone(NY).date()


def raw_path(d: date) -> Path:
    return RAW / f"{d.isoformat()}.jsonl"


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def read_json(path: Path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)
