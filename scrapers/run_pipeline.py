"""
Master $0/month Ingestion Pipeline Orchestrator.
Runs all free collectors (Bright Data IG 3-day rotation, CTFtime, GDG TR, Telegram),
deduplicates events by normalized URL/title, and updates src/data/events.json.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ENV_LOCAL = Path(__file__).resolve().parent.parent / ".env.local"


def load_local_env() -> None:
    """Load .env.local if present without overwriting existing environment variables."""
    if not ENV_LOCAL.exists():
        return
    for line in ENV_LOCAL.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


load_local_env()

from brightdata_ig import fetch_todays_clubs_via_brightdata
from free_sources import (
    fetch_ctftime_events,
    fetch_gdg_tr_events,
    fetch_itchio_jams,
    fetch_public_telegram_channels,
)
from multi_search import fetch_via_exa, fetch_via_tavily

EVENTS_FILE = Path(__file__).resolve().parent.parent / "src" / "data" / "events.json"


def normalize_url(url: str) -> str:
    try:
        parsed = urlparse(url.strip())
        return f"{parsed.netloc.lower()}{parsed.path.rstrip('/').lower()}"
    except Exception:
        return url.strip().lower()


def normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9ğüşöçı]+", "", title.lower())


def is_not_expired(event: dict[str, Any]) -> bool:
    try:
        deadline = dt.date.fromisoformat(str(event["applicationDeadline"])[:10])
        return deadline >= (dt.date.today() - dt.timedelta(days=2))
    except Exception:
        return True


def merge_and_deduplicate(
    existing: list[dict[str, Any]],
    incoming: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    seen_titles: set[str] = set()
    seen_urls: set[str] = set()

    for ev in existing:
        if not is_not_expired(ev):
            continue
        by_id[ev["id"]] = ev
        seen_titles.add(normalize_title(ev["title"]))
        seen_urls.add(normalize_url(ev["applyUrl"]))

    added = 0
    for ev in incoming:
        if not is_not_expired(ev):
            continue
        norm_title = normalize_title(ev["title"])
        norm_url = normalize_url(ev["applyUrl"])
        if ev["id"] in by_id or norm_title in seen_titles:
            continue
        if norm_url in seen_urls and "instagram.com" not in norm_url and "itch.io/jams" not in norm_url:
            continue
        by_id[ev["id"]] = ev
        seen_titles.add(norm_title)
        seen_urls.add(norm_url)
        added += 1

    print(f"[Pipeline] {added} yeni etkinlik eklendi. Toplam aktif etkinlik: {len(by_id)}")
    return sorted(by_id.values(), key=lambda x: str(x.get("applicationDeadline") or "9999-12-31"))


def main() -> None:
    existing = json.loads(EVENTS_FILE.read_text(encoding="utf-8")) if EVENTS_FILE.exists() else []
    incoming: list[dict[str, Any]] = []

    print("[Pipeline] Ücretsiz veri toplama başlatılıyor...")
    incoming.extend(fetch_ctftime_events(limit=8))
    incoming.extend(fetch_gdg_tr_events())
    incoming.extend(fetch_itchio_jams(limit=8))
    incoming.extend(fetch_public_telegram_channels())
    incoming.extend(fetch_todays_clubs_via_brightdata())
    incoming.extend(fetch_via_tavily())
    incoming.extend(fetch_via_exa())

    merged = merge_and_deduplicate(existing, incoming)
    EVENTS_FILE.write_text(
        json.dumps(merged, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"[Pipeline] Güncellendi -> {EVENTS_FILE}")


if __name__ == "__main__":
    main()
