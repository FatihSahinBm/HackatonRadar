"""
Master $0/month Tiered Ingestion Pipeline Orchestrator.

Modes (--mode):
  fast      : Hourly zero-Instagram sensors (<60s):
              Telegram (t.me/s/), A-tier Link-in-Bio diff, Luma API, Devpost API,
              CTFtime API, GDG Türkiye Bevy API.
  deep      : Twice-daily full radar (default):
              All fast sensors + B-tier Link-in-Bio + Itch.io + MLH 2027 + TEKNOFEST +
              Google News RSS + Bright Data Delta-Gated / Apify IG + Tavily + Exa +
              FormProbe live lifecycle re-check of currently listed events.
  discovery : Weekly club & chapter scaling (Phase 3):
              GDG Bevy full TR sync, SKS/Linktree search, ÜNİDES PDFs, IG @mention promotion.
"""

from __future__ import annotations

import argparse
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

from bio_watcher import watch_clubs_link_in_bio
from brightdata_ig import fetch_todays_clubs_via_brightdata
from club_discovery import run_weekly_discovery
from form_probe import verify_live_events_with_form_probe
from free_sources import (
    fetch_ctftime_events,
    fetch_devpost_online_events,
    fetch_gdg_tr_events,
    fetch_google_news_rss,
    fetch_itchio_jams,
    fetch_luma_tr_events,
    fetch_mlh_events,
    fetch_public_telegram_channels,
    fetch_teknofest_events,
)
from multi_search import fetch_via_exa, fetch_via_tavily
from vlm_parser import HARD_NON_OPEN_PATTERNS, is_valid_event_url

EVENTS_FILE = Path(__file__).resolve().parent.parent / "src" / "data" / "events.json"


def normalize_url(url: str) -> str:
    try:
        parsed = urlparse(url.strip())
        return f"{parsed.netloc.lower()}{parsed.path.rstrip('/').lower()}"
    except Exception:
        return url.strip().lower()


def normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9ğüşöçı]+", "", title.lower())


def _parse_date(val: Any) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(val)[:10])
    except Exception:
        return None


def is_event_healthy(event: dict[str, Any], is_new: bool = False) -> tuple[bool, str]:
    """
    Central integrity gate for both existing and newly discovered events:
    - Valid applicationDeadline within active window (new: >= today; existing: >= today - 2d)
    - Event end date not expired (> 2 days past)
    - Date consistency: deadline <= eventEndDate; in-person deadline <= eventStartDate
    - Valid specific event URL (no Google redirects or generic listing homepages)
    - No closed / semi-final countdown / winner recap text
    """
    today = dt.date.today()
    deadline = _parse_date(event.get("applicationDeadline"))
    if deadline is None:
        return False, "missing_deadline"

    min_allowed = today if is_new else (today - dt.timedelta(days=2))
    if deadline < min_allowed:
        return False, f"deadline_expired:{deadline.isoformat()}"
    if deadline > today + dt.timedelta(days=365):
        return False, f"deadline_too_far:{deadline.isoformat()}"

    start_date = _parse_date(event.get("eventStartDate"))
    end_date = _parse_date(event.get("eventEndDate"))

    if end_date is not None:
        if end_date < (today - dt.timedelta(days=2)):
            return False, f"event_ended:{end_date.isoformat()}"
        if start_date is not None and end_date < start_date:
            return False, "end_before_start"
        if deadline > end_date:
            return False, f"deadline_after_end:{deadline.isoformat()}>{end_date.isoformat()}"

    if start_date is not None and str(event.get("format") or "").lower() == "in_person":
        if deadline > start_date:
            return False, f"in_person_deadline_after_start:{deadline.isoformat()}>{start_date.isoformat()}"

    url_ok, url_reason = is_valid_event_url(str(event.get("applyUrl") or ""))
    if not url_ok:
        return False, url_reason

    text_check = f"{event.get('title') or ''}\n{event.get('description') or ''}"
    if HARD_NON_OPEN_PATTERNS.search(text_check):
        return False, "hard_non_open_text"

    return True, "ok"


def merge_and_deduplicate(
    existing: list[dict[str, Any]],
    incoming: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    seen_titles: set[str] = set()
    seen_urls: set[str] = set()

    dropped_existing = 0
    for ev in existing:
        ok, reason = is_event_healthy(ev, is_new=False)
        if not ok:
            dropped_existing += 1
            print(f"[Pipeline Temizlik] Mevcut kayıt düşürüldü ({reason}): {ev.get('id')} - {ev.get('title')}")
            continue
        by_id[ev["id"]] = ev
        seen_titles.add(normalize_title(ev["title"]))
        seen_urls.add(normalize_url(ev["applyUrl"]))

    added = 0
    rejected_new = 0
    for ev in incoming:
        ok, reason = is_event_healthy(ev, is_new=True)
        if not ok:
            rejected_new += 1
            print(f"[Pipeline RED] Yeni aday reddedildi ({reason}): {ev.get('title')}")
            continue
        norm_title = normalize_title(ev["title"])
        norm_url = normalize_url(ev["applyUrl"])
        if ev["id"] in by_id or norm_title in seen_titles or norm_url in seen_urls:
            continue
        by_id[ev["id"]] = ev
        seen_titles.add(norm_title)
        seen_urls.add(norm_url)
        added += 1

    print(
        f"[Pipeline] {added} yeni etkinlik eklendi, {rejected_new} aday reddedildi, "
        f"{dropped_existing} eski/hatalı kayıt temizlendi. Toplam aktif etkinlik: {len(by_id)}"
    )
    return sorted(by_id.values(), key=lambda x: str(x.get("applicationDeadline") or "9999-12-31"))


def run_fast_mode() -> list[dict[str, Any]]:
    """Hourly zero-Instagram high-speed sensors."""
    incoming: list[dict[str, Any]] = []
    print("[Pipeline:FAST] Hızlı $0 sensörler başlatılıyor (Telegram + Link-in-Bio + Luma + Devpost + CTFtime + GDG)...")
    incoming.extend(fetch_public_telegram_channels())
    incoming.extend(watch_clubs_link_in_bio(tier_filter="A", max_clubs=30, max_duration_sec=40.0))
    incoming.extend(fetch_luma_tr_events())
    incoming.extend(fetch_devpost_online_events(limit=8))
    incoming.extend(fetch_ctftime_events(limit=8))
    incoming.extend(fetch_gdg_tr_events())
    return incoming


def run_deep_mode() -> list[dict[str, Any]]:
    """Twice-daily deep radar (fast sensors + full web/RSS/Instagram Delta-Gating)."""
    incoming: list[dict[str, Any]] = []
    print("[Pipeline:DEEP] Tam kapsamlı $0 veri toplama başlatılıyor...")
    incoming.extend(fetch_public_telegram_channels())
    incoming.extend(watch_clubs_link_in_bio(tier_filter=None, max_clubs=65))
    incoming.extend(fetch_luma_tr_events())
    incoming.extend(fetch_devpost_online_events(limit=8))
    incoming.extend(fetch_ctftime_events(limit=8))
    incoming.extend(fetch_gdg_tr_events())
    incoming.extend(fetch_itchio_jams(limit=10))
    incoming.extend(fetch_mlh_events(limit=8))
    incoming.extend(fetch_teknofest_events(limit=8))
    incoming.extend(fetch_google_news_rss(limit=8))
    incoming.extend(fetch_todays_clubs_via_brightdata())
    incoming.extend(fetch_via_tavily())
    incoming.extend(fetch_via_exa())
    return incoming


def main() -> None:
    parser = argparse.ArgumentParser(description="HackatonRadar $0/month tiered ingestion pipeline")
    parser.add_argument(
        "--mode",
        choices=("fast", "deep", "discovery"),
        default="deep",
        help="fast (saatlik), deep (günlük tam tarama), discovery (haftalık kulüp keşfi)",
    )
    args = parser.parse_args()

    if args.mode == "discovery":
        run_weekly_discovery()
        return

    existing = json.loads(EVENTS_FILE.read_text(encoding="utf-8")) if EVENTS_FILE.exists() else []

    if args.mode == "fast":
        incoming = run_fast_mode()
    else:
        existing = verify_live_events_with_form_probe(existing)
        incoming = run_deep_mode()

    merged = merge_and_deduplicate(existing, incoming)
    EVENTS_FILE.write_text(
        json.dumps(merged, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"[Pipeline:{args.mode.upper()}] Güncellendi -> {EVENTS_FILE}")


if __name__ == "__main__":
    main()
