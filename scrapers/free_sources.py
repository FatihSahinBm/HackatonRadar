"""
100% Free ($0/month) Non-Instagram Collectors:
1. CTFtime Official Public JSON API
2. GDG / GDG on Campus Türkiye (Bevy Public JSON API)
3. Itch.io Upcoming Game Jams (Public HTML)
4. Public Telegram Channels via t.me/s/{channel} (Zero-Auth HTML)
"""

from __future__ import annotations

import datetime as dt
import re
import time
from typing import Any

import httpx
from bs4 import BeautifulSoup

from vlm_parser import parse_with_gemini_free, passes_regex_pre_filter

HEADERS = {"User-Agent": "HackRadarTR/1.0 (+https://github.com/hackradar-tr)"}

# Selected GDG / GDG on Campus Türkiye Bevy chapter IDs (public endpoints)
GDG_TR_CHAPTERS = [
    {"id": 620, "city": "İstanbul", "name": "GDG İstanbul"},
    {"id": 622, "city": "Ankara", "name": "GDG Ankara"},
    {"id": 621, "city": "İzmir", "name": "GDG İzmir"},
]

# Public Telegram channels (zero auth via https://t.me/s/<channel>)
PUBLIC_TELEGRAM_CHANNELS: list[str] = [
    # Örnek herkese açık duyuru kanallarını buraya ekleyebilirsiniz:
    # "turkiye_hackathon_duyuru",
]


def fetch_ctftime_events(limit: int = 8) -> list[dict[str, Any]]:
    """Fetch upcoming online CTFs from CTFtime official public API."""
    now_ts = int(time.time())
    end_ts = now_ts + 45 * 24 * 3600
    url = f"https://ctftime.org/api/v1/events/?limit={limit}&start={now_ts}&finish={end_ts}"
    results: list[dict[str, Any]] = []
    try:
        with httpx.Client(timeout=15.0) as client:
            res = client.get(url, headers=HEADERS)
            if res.status_code != 200:
                return []
            for item in res.json():
                if item.get("onsite"):
                    continue  # Online CTF'ler Türkiye'deki tüm ekiplere açık
                start_iso = str(item.get("start", ""))[:10]
                end_iso = str(item.get("finish", ""))[:10] or start_iso
                title = str(item.get("title", "")).strip()
                if not title or not start_iso:
                    continue
                results.append(
                    {
                        "id": f"ctftime-{item.get('id')}",
                        "title": title,
                        "organizer": (item.get("organizers") or [{}])[0].get("name", "CTFtime"),
                        "type": "ctf",
                        "format": "online",
                        "city": "Online",
                        "applicationDeadline": start_iso,
                        "eventStartDate": start_iso,
                        "eventEndDate": end_iso,
                        "minTeamSize": 1,
                        "maxTeamSize": 5,
                        "eligibility": "all",
                        "skills": ["cyber_ctf"],
                        "prizeSummary": f"CTFtime Ağırlık: {item.get('weight', 0)} • Global Sıralama",
                        "prizeTypes": ["certificate"],
                        "applyUrl": item.get("url") or item.get("ctftime_url"),
                        "sourcePlatform": "ctftime",
                        "sourceHandle": "CTFtime",
                        "sourceUrl": item.get("ctftime_url", "https://ctftime.org"),
                        "description": (item.get("description") or "Online Jeopardy/Attack-Defense CTF yarışması.")
                        .replace("\r\n", " ")
                        .replace("\n", " ")[:190],
                        "isVerified": True,
                        "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                    }
                )
    except Exception as exc:
        print(f"[CTFtime] Hata: {exc}")
    return results


def fetch_gdg_tr_events() -> list[dict[str, Any]]:
    """Fetch upcoming Turkish GDG hackathons/ideathons from Bevy public JSON API."""
    results: list[dict[str, Any]] = []
    keywords = ("hackathon", "ideathon", "jam", "build with ai", "maraton", "yarışma")
    with httpx.Client(timeout=15.0) as client:
        for ch in GDG_TR_CHAPTERS:
            url = (
                f"https://gdg.community.dev/api/event_slim/for_chapter/{ch['id']}/"
                "?status=Live&include_cohosted_events=true"
            )
            try:
                res = client.get(url, headers=HEADERS)
                if res.status_code != 200:
                    continue
                for ev in res.json().get("results", []):
                    title = str(ev.get("title", "")).strip()
                    if not any(k in title.lower() for k in keywords):
                        continue
                    start_iso = str(ev.get("start_date", ""))[:10]
                    if not start_iso:
                        continue
                    ev_url = ev.get("url") or "https://gdg.community.dev/"
                    if ev_url.startswith("/"):
                        ev_url = f"https://gdg.community.dev{ev_url}"
                    results.append(
                        {
                            "id": f"gdg-{ev.get('id')}",
                            "title": title,
                            "organizer": ch["name"],
                            "type": "ideathon" if "ideathon" in title.lower() else "hackathon",
                            "format": "in_person",
                            "city": ch["city"],
                            "applicationDeadline": start_iso,
                            "eventStartDate": start_iso,
                            "eventEndDate": start_iso,
                            "minTeamSize": 1,
                            "maxTeamSize": 4,
                            "eligibility": "all",
                            "skills": ["ai_ml", "web_mobile"],
                            "prizeSummary": "Topluluk Ödülleri & Google Cloud Kredileri",
                            "prizeTypes": ["certificate"],
                            "applyUrl": ev_url,
                            "sourcePlatform": "gdg_bevy",
                            "sourceHandle": ch["name"],
                            "sourceUrl": ev_url,
                            "description": str(ev.get("description_short") or title)[:190],
                            "isVerified": True,
                            "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                        }
                    )
            except Exception as exc:
                print(f"[GDG-{ch['name']}] Hata: {exc}")
    return results


def fetch_itchio_jams(limit: int = 8) -> list[dict[str, Any]]:
    """Fetch upcoming online game jams from Itch.io public HTML listing."""
    url = "https://itch.io/jams/upcoming"
    results: list[dict[str, Any]] = []
    try:
        with httpx.Client(timeout=15.0, follow_redirects=True) as client:
            res = client.get(url, headers=HEADERS)
            if res.status_code != 200:
                return []
            soup = BeautifulSoup(res.text, "html.parser")
            cards = soup.select(".jam_cell")[:limit]
            today = dt.date.today()
            for card in cards:
                link_el = card.select_one(".primary_info a")
                if not link_el or not link_el.get("href"):
                    continue
                title = link_el.get_text(" ", strip=True)
                href = str(link_el["href"])
                if href.startswith("/"):
                    href = f"https://itch.io{href}"
                host_el = card.select_one(".hosted_by a")
                host = host_el.get_text(" ", strip=True) if host_el else "Itch.io Topluluğu"
                date_el = card.select_one(".date_countdown")
                start_iso = ""
                if date_el and date_el.get("title"):
                    m = re.search(r"(\d{4}-\d{2}-\d{2})", str(date_el["title"]))
                    if m:
                        start_iso = m.group(1)
                if not start_iso:
                    continue
                slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:36]
                results.append(
                    {
                        "id": f"itch-{slug}",
                        "title": title,
                        "organizer": host,
                        "type": "game_jam",
                        "format": "online",
                        "city": "Online",
                        "applicationDeadline": start_iso,
                        "eventStartDate": start_iso,
                        "eventEndDate": start_iso,
                        "minTeamSize": 1,
                        "maxTeamSize": 5,
                        "eligibility": "all",
                        "skills": ["game_dev"],
                        "prizeSummary": "Itch.io Online Game Jam • Topluluk Oylaması",
                        "prizeTypes": ["certificate"],
                        "applyUrl": href,
                        "sourcePlatform": "itchio",
                        "sourceHandle": host,
                        "sourceUrl": href,
                        "description": f"{host} tarafından Itch.io üzerinde düzenlenen online oyun geliştirme maratonu.",
                        "isVerified": True,
                        "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                    }
                )
    except Exception as exc:
        print(f"[Itch.io] Hata: {exc}")
    return results


def fetch_public_telegram_channels() -> list[dict[str, Any]]:
    """Zero-auth public Telegram channel scraper using https://t.me/s/<channel>."""
    results: list[dict[str, Any]] = []
    if not PUBLIC_TELEGRAM_CHANNELS:
        return results

    with httpx.Client(timeout=15.0) as client:
        for ch in PUBLIC_TELEGRAM_CHANNELS:
            try:
                res = client.get(f"https://t.me/s/{ch}", headers=HEADERS)
                if res.status_code != 200:
                    continue
                soup = BeautifulSoup(res.text, "html.parser")
                messages = soup.select(".tgme_widget_message_text")[-8:]
                for msg in messages:
                    text = msg.get_text("\n", strip=True)
                    if not passes_regex_pre_filter(text):
                        continue
                    parsed = parse_with_gemini_free(
                        caption=text,
                        default_city="Online",
                        source_url=f"https://t.me/s/{ch}",
                    )
                    if not parsed or not parsed.get("applicationDeadline"):
                        continue
                    deadline = parsed["applicationDeadline"]
                    start_date = parsed.get("eventStartDate") or deadline
                    end_date = parsed.get("eventEndDate") or start_date
                    slug_id = re.sub(r"[^a-z0-9]+", "-", f"tg-{ch}-{parsed['title'][:30]}".lower()).strip("-")
                    results.append(
                        {
                            "id": slug_id,
                            "title": parsed["title"],
                            "organizer": parsed.get("organizer") or f"t.me/{ch}",
                            "type": parsed.get("type", "hackathon"),
                            "format": parsed.get("format", "online"),
                            "city": parsed.get("city", "Online"),
                            "applicationDeadline": deadline,
                            "eventStartDate": start_date,
                            "eventEndDate": end_date,
                            "minTeamSize": int(parsed.get("minTeamSize", 1)),
                            "maxTeamSize": int(parsed.get("maxTeamSize", 4)),
                            "eligibility": parsed.get("eligibility", "all"),
                            "skills": parsed.get("skills", ["ai_ml", "web_mobile"]),
                            "prizeSummary": parsed.get("prizeSummary", "Duyuruda belirtilmiştir"),
                            "prizeTypes": parsed.get("prizeTypes", ["certificate"]),
                            "applyUrl": f"https://t.me/s/{ch}",
                            "sourcePlatform": "telegram",
                            "sourceHandle": f"t.me/{ch}",
                            "sourceUrl": f"https://t.me/s/{ch}",
                            "description": parsed.get("description", text[:180]),
                            "isVerified": True,
                            "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                        }
                    )
            except Exception as exc:
                print(f"[Telegram-{ch}] Hata: {exc}")
    return results
