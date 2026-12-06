"""
100% Free ($0/month) Zero-Instagram Collectors:
1. CTFtime Official Public JSON API
2. GDG & GDG on Campus Türkiye (Bevy Public JSON API — loaded from gdg_chapters.json)
3. Luma Public Discovery JSON API (Istanbul + Tech/AI TR coordinates — zero LLM)
4. Devpost Open Online Hackathons JSON API (zero LLM)
5. Itch.io Upcoming Game Jams (fixed .jam selector, Turkish + high-signal global)
6. MLH 2027 Season Events (schema.org/Event microdata — zero LLM)
7. TEKNOFEST Active Competitions (deterministic 'Başvuru Tamamlandı' filtering)
8. Public Telegram Channels via t.me/s/{channel} (incremental msg ID + FormProbe)
9. Google News TR RSS (when:3d, canonical URL resolution + Gemini parser)
"""

from __future__ import annotations

import datetime as dt
import json
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urlparse

import httpx
from bs4 import BeautifulSoup

from form_probe import probe_registration_url
from vlm_parser import (
    HARD_NON_OPEN_PATTERNS,
    MONTH_MAP_EN,
    fetch_page_context,
    is_valid_event_url,
    parse_with_gemini_free,
    passes_regex_pre_filter,
)

DATA_DIR = Path(__file__).resolve().parent.parent / "src" / "data"
GDG_CHAPTERS_FILE = DATA_DIR / "gdg_chapters.json"
SCRAPER_STATE_FILE = DATA_DIR / "scraper_state.json"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
}

DEFAULT_GDG_TR_CHAPTERS = [
    {"id": 620, "city": "İstanbul", "name": "GDG İstanbul"},
    {"id": 622, "city": "Ankara", "name": "GDG Ankara"},
    {"id": 621, "city": "İzmir", "name": "GDG İzmir"},
    {"id": 1344, "city": "Gaziantep", "name": "GDG Gaziantep"},
    {"id": 237, "city": "Bursa", "name": "GDG Bursa"},
    {"id": 806, "city": "Eskişehir", "name": "GDG Eskişehir"},
    {"id": 2674, "city": "Ankara", "name": "GDG on Campus ODTÜ"},
    {"id": 2766, "city": "İstanbul", "name": "GDG on Campus İÜC"},
    {"id": 3375, "city": "İstanbul", "name": "GDG on Campus İÜ"},
    {"id": 2713, "city": "Kocaeli", "name": "GDG on Campus GTÜ"},
    {"id": 2675, "city": "İzmir", "name": "GDG on Campus DEÜ"},
    {"id": 3395, "city": "Denizli", "name": "GDG on Campus PAÜ"},
]

# Verified active Turkish public Telegram channels (zero-auth via https://t.me/s/<channel>)
PUBLIC_TELEGRAM_CHANNELS: list[str] = [
    "oyunsektoruetkinlikleri",
    "siberdinc",
    "turksiberbirligi",
    "cengturkeyetkinlik",
    "patikadevelopers",
]

COMPETITION_TITLE_RE = re.compile(
    r"(hackathon|game\s*jam|ideathon|datathon|buildathon|code\s*jam|ctf|capture\s+the\s+flag|"
    r"yarışma|yarisma|challenge|maraton|build\s+with\s+ai)",
    re.IGNORECASE,
)

TURKISH_HINT_RE = re.compile(
    r"([ğüşöçıİĞÜŞÖÇ]|türkiye|turkiye|turkey|istanbul|ankara|izmir|gaziantep|kocaeli|bursa|"
    r"oyun|üniversite|topluluk|magara|mağara|odtü|itü|ytü|hkü|gaün)",
    re.IGNORECASE,
)

PREFERRED_APPLY_DOMAINS = (
    "docs.google.com/forms",
    "forms.gle",
    "lu.ma/",
    "luma.com/",
    "typeform.com/to/",
    "tally.so/r/",
    "jotform.com/",
    "kommunity.com/",
    "coderspace.io/",
    "techcareer.net/",
    "youthall.com/",
    "itch.io/jam/",
    "devpost.com",
    "ctftime.org/event/",
    "teknofest.org/",
    "forms.office.com",
    "forms.cloud.microsoft",
)


def _load_scraper_state() -> dict[str, Any]:
    if SCRAPER_STATE_FILE.exists():
        try:
            return json.loads(SCRAPER_STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"telegram_last_ids": {}}


def _save_scraper_state(state: dict[str, Any]) -> None:
    try:
        SCRAPER_STATE_FILE.write_text(
            json.dumps(state, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except Exception:
        pass


def _infer_event_type(text: str) -> str:
    low = text.lower()
    if "game jam" in low or "gamejam" in low or " jam" in low:
        return "game_jam"
    if "ctf" in low or "capture the flag" in low or "siber" in low:
        return "ctf"
    if "datathon" in low or "veri bilimi" in low or "kaggle" in low:
        return "datathon"
    if "ideathon" in low or "fikir maraton" in low:
        return "ideathon"
    return "hackathon"


def _infer_skills(ev_type: str, text: str) -> list[str]:
    low = text.lower()
    skills: list[str] = []
    if ev_type == "game_jam" or any(k in low for k in ("unity", "godot", "unreal", "oyun", "game")):
        skills.append("game_dev")
    if ev_type == "ctf" or any(k in low for k in ("ctf", "siber", "cyber", "security")):
        skills.append("cyber_ctf")
    if ev_type == "datathon" or any(k in low for k in ("data", "veri", "kaggle", "analytics")):
        skills.append("data_science")
    if any(k in low for k in ("ai", "llm", "yapay zeka", "machine learning", "agent", "gemini", "ml")):
        skills.append("ai_ml")
    if any(k in low for k in ("web3", "blockchain", "crypto", "fintech", "solana", "ethereum")):
        skills.append("web3_fintech")
    if any(k in low for k in ("iot", "robot", "donanım", "hardware", "çip", "chip", "iha")):
        skills.append("hardware_iot")
    if ev_type == "ideathon" or any(k in low for k in ("ideathon", "girişim", "startup", "iş geliştirme")):
        skills.append("ideathon_biz")
    if not skills:
        skills = ["ai_ml", "web_mobile"]
    return list(dict.fromkeys(skills))[:4]


# ---------------------------------------------------------------------------
# 1. CTFtime Official Public JSON API
# ---------------------------------------------------------------------------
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
                    continue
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
    print(f"[CTFtime] {len(results)} yaklaşan online CTF çekildi.")
    return results


# ---------------------------------------------------------------------------
# 2. GDG & GDG on Campus Türkiye (Bevy Public JSON API)
# ---------------------------------------------------------------------------
def _load_gdg_chapters() -> list[dict[str, Any]]:
    if GDG_CHAPTERS_FILE.exists():
        try:
            data = json.loads(GDG_CHAPTERS_FILE.read_text(encoding="utf-8"))
            chapters = data.get("chapters") if isinstance(data, dict) else data
            if isinstance(chapters, list) and chapters:
                return chapters
        except Exception:
            pass
    return DEFAULT_GDG_TR_CHAPTERS


def _fetch_single_gdg_chapter(ch: dict[str, Any]) -> list[dict[str, Any]]:
    url = (
        f"https://gdg.community.dev/api/event_slim/for_chapter/{ch['id']}/"
        "?status=Live&include_cohosted_events=true"
    )
    found: list[dict[str, Any]] = []
    today = dt.date.today()
    try:
        with httpx.Client(timeout=10.0) as client:
            res = client.get(url, headers=HEADERS)
            if res.status_code != 200:
                return []
            for ev in res.json().get("results", []):
                title = str(ev.get("title", "")).strip()
                desc_short = str(ev.get("description_short") or "")
                haystack = f"{title} {desc_short}"
                if not COMPETITION_TITLE_RE.search(haystack):
                    continue
                if HARD_NON_OPEN_PATTERNS.search(haystack):
                    continue
                start_iso = str(ev.get("start_date", ""))[:10]
                end_iso = str(ev.get("end_date", ""))[:10] or start_iso
                if not start_iso:
                    continue
                try:
                    if dt.date.fromisoformat(start_iso) < today:
                        continue
                except ValueError:
                    continue
                ev_url = str(ev.get("url") or "https://gdg.community.dev/")
                if ev_url.startswith("/"):
                    ev_url = f"https://gdg.community.dev{ev_url}"
                ev_type = _infer_event_type(haystack)
                found.append(
                    {
                        "id": f"gdg-{ev.get('id')}",
                        "title": title,
                        "organizer": ch["name"],
                        "type": ev_type,
                        "format": "online" if "online" in haystack.lower() else "in_person",
                        "city": "Online" if "online" in haystack.lower() else ch.get("city", "İstanbul"),
                        "applicationDeadline": start_iso,
                        "eventStartDate": start_iso,
                        "eventEndDate": end_iso if end_iso >= start_iso else start_iso,
                        "minTeamSize": 1,
                        "maxTeamSize": 4,
                        "eligibility": "university" if "on campus" in ch["name"].lower() else "all",
                        "skills": _infer_skills(ev_type, haystack),
                        "prizeSummary": "Topluluk Ödülleri & Google Geliştirici Sertifikası",
                        "prizeTypes": ["certificate"],
                        "applyUrl": ev_url,
                        "sourcePlatform": "gdg_bevy",
                        "sourceHandle": ch["name"],
                        "sourceUrl": ev_url,
                        "description": (desc_short or title)[:190],
                        "isVerified": True,
                        "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                    }
                )
    except Exception:
        pass
    return found


def fetch_gdg_tr_events() -> list[dict[str, Any]]:
    """Fetch upcoming Turkish GDG & GDG on Campus competitions concurrently via Bevy public API."""
    chapters = _load_gdg_chapters()
    results: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(_fetch_single_gdg_chapter, ch) for ch in chapters]
        for fut in as_completed(futures):
            for ev in fut.result():
                if ev["id"] not in seen_ids:
                    seen_ids.add(ev["id"])
                    results.append(ev)
    print(f"[GDG Bevy] {len(chapters)} TR şubesi tarandı -> {len(results)} aktif yarışma bulundu.")
    return results


# ---------------------------------------------------------------------------
# 3. Luma Public Discovery JSON API (Zero-Auth, Zero-LLM)
# ---------------------------------------------------------------------------
def fetch_luma_tr_events() -> list[dict[str, Any]]:
    """
    Fetch active Turkish & Istanbul tech/AI hackathons/ideathons/game jams from
    Luma's public discovery API (https://api.luma.com/discover/get-paginated-events).
    """
    queries = [
        ("istanbul", None, None, "İstanbul"),
        ("tech", 41.0082, 28.9784, "İstanbul"),
        ("ai", 41.0082, 28.9784, "İstanbul"),
        ("tech", 39.9334, 32.8597, "Ankara"),
        ("tech", 38.4237, 27.1428, "İzmir"),
    ]
    results: list[dict[str, Any]] = []
    seen_api_ids: set[str] = set()
    now_utc = dt.datetime.now(dt.timezone.utc)

    try:
        with httpx.Client(timeout=15.0) as client:
            for slug, lat, lng, default_city in queries:
                params: dict[str, Any] = {"slug": slug, "pagination_limit": 25}
                if lat is not None and lng is not None:
                    params["latitude"] = lat
                    params["longitude"] = lng
                res = client.get(
                    "https://api.luma.com/discover/get-paginated-events",
                    params=params,
                    headers={"User-Agent": HEADERS["User-Agent"], "Accept": "application/json"},
                )
                if res.status_code != 200:
                    continue
                for entry in res.json().get("entries", []):
                    ev = entry.get("event") or {}
                    ticket = entry.get("ticket_info") or {}
                    api_id = str(ev.get("api_id") or "")
                    if not api_id or api_id in seen_api_ids:
                        continue
                    seen_api_ids.add(api_id)

                    if ticket.get("is_sold_out") is True:
                        continue

                    title = str(ev.get("name") or "").strip()
                    if not title or not COMPETITION_TITLE_RE.search(title):
                        continue
                    if HARD_NON_OPEN_PATTERNS.search(title):
                        continue

                    start_raw = str(ev.get("start_at") or "")
                    end_raw = str(ev.get("end_at") or start_raw)
                    if not start_raw:
                        continue
                    try:
                        start_dt = dt.datetime.fromisoformat(start_raw.replace("Z", "+00:00"))
                        if start_dt < now_utc:
                            continue
                    except ValueError:
                        continue

                    start_iso = start_raw[:10]
                    end_iso = end_raw[:10] if len(end_raw) >= 10 else start_iso
                    ev_slug = str(ev.get("url") or "").strip("/")
                    if not ev_slug:
                        continue
                    apply_url = ev_slug if ev_slug.startswith("http") else f"https://luma.com/{ev_slug}"

                    geo = ev.get("geo_address_info") or {}
                    country = str(geo.get("country") or "")
                    city_raw = str(geo.get("city") or geo.get("city_state") or "")
                    loc_type = str(ev.get("location_type") or "").lower()
                    is_online = loc_type == "online" or "online" in title.lower()
                    if not is_online and country and country.lower() not in ("turkey", "türkiye", "tr"):
                        continue

                    city = "Online" if is_online else (city_raw.split(",")[0].strip() or default_city)
                    hosts = entry.get("hosts") or []
                    organizer = str(hosts[0].get("name")) if hosts and isinstance(hosts[0], dict) else "Luma Topluluğu"
                    ev_type = _infer_event_type(title)

                    results.append(
                        {
                            "id": f"luma-{re.sub(r'[^a-z0-9]+', '-', ev_slug.lower()).strip('-')[:36]}",
                            "title": title,
                            "organizer": organizer,
                            "type": ev_type,
                            "format": "online" if is_online else "in_person",
                            "city": city,
                            "applicationDeadline": start_iso,
                            "eventStartDate": start_iso,
                            "eventEndDate": end_iso if end_iso >= start_iso else start_iso,
                            "minTeamSize": 1,
                            "maxTeamSize": 4,
                            "eligibility": "all",
                            "skills": _infer_skills(ev_type, title),
                            "prizeSummary": "Luma Etkinlik Sayfasında Belirtilmiştir",
                            "prizeTypes": ["certificate"],
                            "applyUrl": apply_url,
                            "sourcePlatform": "luma",
                            "sourceHandle": organizer,
                            "sourceUrl": apply_url,
                            "description": f"{organizer} tarafından Luma üzerinde düzenlenen {title} etkinliği."[:190],
                            "isVerified": True,
                            "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                        }
                    )
    except Exception as exc:
        print(f"[Luma API] Hata: {exc}")
    print(f"[Luma API] {len(results)} açık TR/İstanbul yarışması bulundu.")
    return results


# ---------------------------------------------------------------------------
# 4. Devpost Official Public JSON API (Zero-Auth, Zero-LLM)
# ---------------------------------------------------------------------------
def _parse_devpost_period(period_str: str) -> tuple[str | None, str | None]:
    """
    Parse Devpost submission_period_dates like:
    'Nov 12 - Dec 18, 2026' or 'Dec 01, 2026 - Jan 15, 2027' -> (start_iso, end_iso).
    """
    if not period_str or "-" not in period_str:
        return None, None
    parts = [p.strip() for p in period_str.split("-", 1)]
    if len(parts) != 2:
        return None, None

    def _parse_part(text: str, fallback_year: int | None) -> dt.date | None:
        m = re.match(r"([A-Za-z]{3,9})\s+(\d{1,2})(?:,?\s*(\d{4}))?", text)
        if not m:
            return None
        mon_key = m.group(1).lower()
        month = MONTH_MAP_EN.get(mon_key)
        if not month:
            for full_name, num in MONTH_MAP_EN.items():
                if full_name.startswith(mon_key[:3]):
                    month = num
                    break
        if not month:
            return None
        day = int(m.group(2))
        year = int(m.group(3)) if m.group(3) else fallback_year
        if not year:
            return None
        try:
            return dt.date(year, month, day)
        except ValueError:
            return None

    end_d = _parse_part(parts[1], dt.date.today().year)
    if not end_d:
        return None, None
    start_d = _parse_part(parts[0], end_d.year)
    if start_d and start_d > end_d:
        try:
            start_d = dt.date(end_d.year - 1, start_d.month, start_d.day)
        except ValueError:
            start_d = end_d
    return (start_d.isoformat() if start_d else end_d.isoformat()), end_d.isoformat()


def fetch_devpost_online_events(limit: int = 8) -> list[dict[str, Any]]:
    """Fetch open global online hackathons from Devpost's public JSON API."""
    url = "https://devpost.com/api/hackathons?status[]=open&challenge_type[]=online&order_by=deadline&page=1"
    results: list[dict[str, Any]] = []
    today = dt.date.today()
    try:
        with httpx.Client(timeout=15.0) as client:
            res = client.get(url, headers={"User-Agent": HEADERS["User-Agent"], "Accept": "application/json"})
            if res.status_code != 200:
                return []
            for h in res.json().get("hackathons", []):
                if len(results) >= limit:
                    break
                if str(h.get("open_state") or "").lower() != "open":
                    continue
                if h.get("invite_only"):
                    continue
                title = str(h.get("title") or "").strip()
                ev_url = str(h.get("url") or "").strip()
                if not title or not ev_url:
                    continue

                # Skip small/spam global hackathons unless cash prize or >= 60 participants
                reg_count = int(h.get("registrations_count") or 0)
                prize_raw = BeautifulSoup(str(h.get("prize_amount") or ""), "html.parser").get_text(" ", strip=True)
                has_cash = bool(re.search(r"[\$€£₺]\s*[1-9]", prize_raw))
                if not has_cash and reg_count < 60:
                    continue

                start_iso, end_iso = _parse_devpost_period(str(h.get("submission_period_dates") or ""))
                if not end_iso:
                    continue
                try:
                    end_d = dt.date.fromisoformat(end_iso)
                    if end_d < today:
                        continue
                except ValueError:
                    continue

                themes = [str(t.get("name") or "") for t in (h.get("themes") or []) if isinstance(t, dict)]
                haystack = f"{title} {' '.join(themes)}"
                ev_type = _infer_event_type(haystack)
                organizer = str(h.get("organization_name") or "Devpost").strip()
                prize_summary = (
                    f"{prize_raw} Ödül • {reg_count} Katılımcı"
                    if has_cash
                    else f"Global Online Hackathon • {reg_count} Katılımcı"
                )
                results.append(
                    {
                        "id": f"devpost-{h.get('id')}",
                        "title": title,
                        "organizer": organizer,
                        "type": ev_type,
                        "format": "online",
                        "city": "Online",
                        "applicationDeadline": end_iso,
                        "eventStartDate": start_iso or end_iso,
                        "eventEndDate": end_iso,
                        "minTeamSize": 1,
                        "maxTeamSize": 5,
                        "eligibility": "all",
                        "skills": _infer_skills(ev_type, haystack),
                        "prizeSummary": prize_summary,
                        "prizeTypes": ["cash", "certificate"] if has_cash else ["certificate"],
                        "applyUrl": ev_url,
                        "sourcePlatform": "devpost",
                        "sourceHandle": organizer,
                        "sourceUrl": ev_url,
                        "description": (
                            f"{organizer} tarafından Devpost'ta düzenlenen global online yarışma. "
                            f"Temalar: {', '.join(themes[:3]) or 'Genel Teknoloji'}."
                        )[:190],
                        "isVerified": True,
                        "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                    }
                )
    except Exception as exc:
        print(f"[Devpost API] Hata: {exc}")
    print(f"[Devpost API] {len(results)} açık global online hackathon çekildi.")
    return results


# ---------------------------------------------------------------------------
# 5. Itch.io Upcoming Game Jams (FIXED .jam selector)
# ---------------------------------------------------------------------------
def fetch_itchio_jams(limit: int = 10) -> list[dict[str, Any]]:
    """Fetch upcoming online game jams from Itch.io public HTML listing (.jam cards)."""
    url = "https://itch.io/jams/upcoming?sort=starting-soon"
    results: list[dict[str, Any]] = []
    today = dt.date.today()
    try:
        with httpx.Client(timeout=15.0, follow_redirects=True) as client:
            res = client.get(url, headers=HEADERS)
            if res.status_code != 200:
                return []
            soup = BeautifulSoup(res.text, "html.parser")
            cards = soup.select(".jam")
            candidates: list[tuple[int, dict[str, Any]]] = []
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
                if date_el:
                    raw_dt = str(date_el.get("title") or date_el.get_text(" ", strip=True))
                    m = re.search(r"(\d{4}-\d{2}-\d{2})", raw_dt)
                    if m:
                        start_iso = m.group(1)
                if not start_iso:
                    continue
                try:
                    start_d = dt.date.fromisoformat(start_iso)
                    if start_d < today or start_d > today + dt.timedelta(days=180):
                        continue
                except ValueError:
                    continue

                card_text = card.get_text(" ", strip=True)
                dur_days = 3
                dur_m = re.search(r"Lasts\s+(\d+)\s+day", card_text, re.IGNORECASE)
                if dur_m:
                    dur_days = max(1, min(int(dur_m.group(1)), 45))
                elif re.search(r"Lasts\s+(\d+)\s+week", card_text, re.IGNORECASE):
                    wk_m = re.search(r"Lasts\s+(\d+)\s+week", card_text, re.IGNORECASE)
                    dur_days = max(7, min(int(wk_m.group(1)) * 7, 60))
                end_iso = (start_d + dt.timedelta(days=dur_days)).isoformat()

                joined = 0
                joined_m = re.search(r"([\d,]+)\s+joined", card_text, re.IGNORECASE)
                if joined_m:
                    joined = int(joined_m.group(1).replace(",", ""))

                is_tr = bool(TURKISH_HINT_RE.search(f"{title} {host}"))
                is_featured = "featured" in card_text.lower() or "ranked" in card_text.lower()
                # Filter out tiny noise jams unless Turkish-relevant
                if not is_tr and joined < 100 and not is_featured:
                    continue

                priority = (10000 if is_tr else 0) + (500 if is_featured else 0) + joined
                slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:36]
                candidates.append(
                    (
                        priority,
                        {
                            "id": f"itch-{slug}",
                            "title": title,
                            "organizer": host,
                            "type": "game_jam",
                            "format": "online",
                            "city": "Online",
                            "applicationDeadline": start_iso,
                            "eventStartDate": start_iso,
                            "eventEndDate": end_iso,
                            "minTeamSize": 1,
                            "maxTeamSize": 5,
                            "eligibility": "all",
                            "skills": ["game_dev"],
                            "prizeSummary": (
                                f"Itch.io Game Jam • {joined:,} Katılımcı".replace(",", ".")
                                if joined > 0
                                else "Itch.io Online Game Jam • Topluluk Oylaması"
                            ),
                            "prizeTypes": ["certificate"],
                            "applyUrl": href,
                            "sourcePlatform": "itchio",
                            "sourceHandle": host,
                            "sourceUrl": href,
                            "description": f"{host} tarafından Itch.io üzerinde düzenlenen {dur_days} günlük online oyun geliştirme maratonu.",
                            "isVerified": True,
                            "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                        },
                    )
                )
            candidates.sort(key=lambda x: x[0], reverse=True)
            results = [ev for _, ev in candidates[:limit]]
    except Exception as exc:
        print(f"[Itch.io] Hata: {exc}")
    print(f"[Itch.io] {len(results)} yüksek kaliteli yaklaşan Game Jam çekildi.")
    return results


# ---------------------------------------------------------------------------
# 6. MLH 2027 Season Events (schema.org/Event microdata — Zero-LLM)
# ---------------------------------------------------------------------------
def fetch_mlh_events(limit: int = 8) -> list[dict[str, Any]]:
    """Fetch upcoming Online/Hybrid/Turkey student hackathons from MLH 2027 Season."""
    url = "https://mlh.io/seasons/2027/events"
    results: list[dict[str, Any]] = []
    today = dt.date.today()
    try:
        with httpx.Client(timeout=15.0, follow_redirects=True) as client:
            res = client.get(url, headers=HEADERS)
            if res.status_code != 200:
                return []
            soup = BeautifulSoup(res.text, "html.parser")
            for ev_el in soup.select('[itemtype*="schema.org/Event"]'):
                if len(results) >= limit:
                    break
                name_el = ev_el.select_one('[itemprop="name"]')
                link_el = ev_el.select_one("a[href]")
                start_meta = ev_el.select_one('meta[itemprop="startDate"]')
                end_meta = ev_el.select_one('meta[itemprop="endDate"]')
                mode_meta = ev_el.select_one('meta[itemprop="eventAttendanceMode"]')
                country_meta = ev_el.select_one('meta[itemprop="addressCountry"]')
                city_meta = ev_el.select_one('meta[itemprop="addressLocality"]')

                title = name_el.get_text(" ", strip=True) if name_el else ""
                href = str(link_el["href"]) if link_el and link_el.get("href") else ""
                start_iso = str(start_meta.get("content") or "")[:10] if start_meta else ""
                end_iso = str(end_meta.get("content") or "")[:10] if end_meta else start_iso
                if not title or not href or not start_iso:
                    continue

                try:
                    start_d = dt.date.fromisoformat(start_iso)
                    if start_d < today:
                        continue
                except ValueError:
                    continue

                mode_val = str(mode_meta.get("content") or "").lower() if mode_meta else ""
                country_val = str(country_meta.get("content") or "").lower() if country_meta else ""
                card_text = ev_el.get_text(" ", strip=True).lower()
                is_online = "online" in mode_val or "mixed" in mode_val or "digital" in card_text or "online" in card_text
                is_tr = country_val in ("tr", "turkey", "türkiye")
                if not is_online and not is_tr:
                    continue

                ev_format = "hybrid" if "mixed" in mode_val else ("online" if is_online else "in_person")
                city = (
                    str(city_meta.get("content") or "İstanbul")
                    if is_tr and city_meta
                    else "Online"
                )
                slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:36]
                results.append(
                    {
                        "id": f"mlh-{slug}",
                        "title": title,
                        "organizer": "Major League Hacking (MLH)",
                        "type": "hackathon",
                        "format": ev_format,
                        "city": city,
                        "applicationDeadline": start_iso,
                        "eventStartDate": start_iso,
                        "eventEndDate": end_iso if end_iso >= start_iso else start_iso,
                        "minTeamSize": 1,
                        "maxTeamSize": 4,
                        "eligibility": "university",
                        "skills": ["ai_ml", "web_mobile"],
                        "prizeSummary": "MLH Resmi Sezon Ödülleri & Sponsor Donanımları",
                        "prizeTypes": ["hardware", "certificate"],
                        "applyUrl": href,
                        "sourcePlatform": "mlh",
                        "sourceHandle": "MLH 2027",
                        "sourceUrl": url,
                        "description": f"Major League Hacking 2027 resmi sezonunda yer alan {title} öğrenci hackathonu.",
                        "isVerified": True,
                        "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                    }
                )
    except Exception as exc:
        print(f"[MLH 2027] Hata: {exc}")
    print(f"[MLH 2027] {len(results)} Türkiye'den katılınabilir MLH hackathonu çekildi.")
    return results


# ---------------------------------------------------------------------------
# 7. TEKNOFEST Active Competitions (Deterministic Closed Tag Filtering)
# ---------------------------------------------------------------------------
def fetch_teknofest_events(limit: int = 10) -> list[dict[str, Any]]:
    """
    Scan https://www.teknofest.org/tr/yarismalar/ for active tech/software/AI/CTF competitions.
    Deterministically ignores any card marked 'Başvuru Tamamlandı'.
    """
    url = "https://www.teknofest.org/tr/yarismalar/"
    results: list[dict[str, Any]] = []
    tech_filter = re.compile(
        r"(hackathon|hackmasters|yapay\s+zeka|blokzincir|siber|pardus|çip|chip|"
        r"yazılım|oyun|fintech|veri|dil\s+ajan|robot|iha|insansız)",
        re.IGNORECASE,
    )
    try:
        with httpx.Client(timeout=18.0, follow_redirects=True) as client:
            res = client.get(url, headers=HEADERS)
            if res.status_code != 200:
                return []
            soup = BeautifulSoup(res.text, "html.parser")
            seen_hrefs: set[str] = set()
            open_links: list[tuple[str, str]] = []
            for a in soup.select('a[href*="/tr/yarismalar/"]'):
                href = str(a.get("href") or "").strip()
                if not href or href.rstrip("/") in ("/tr/yarismalar", "https://www.teknofest.org/tr/yarismalar"):
                    continue
                if "yarisma-takvimi" in href or "basvuru" in href:
                    continue
                full_url = href if href.startswith("http") else f"https://www.teknofest.org{href}"
                if full_url in seen_hrefs:
                    continue
                # Check card container text for 'Başvuru Tamamlandı'
                card = a.find_parent(["div", "article", "li"]) or a
                card_text = card.get_text(" ", strip=True)
                if "başvuru tamamlandı" in card_text.lower() or "başvurular tamamlandı" in card_text.lower():
                    continue
                title = a.get_text(" ", strip=True)
                if len(title) < 5 or not tech_filter.search(title):
                    continue
                seen_hrefs.add(full_url)
                open_links.append((title, full_url))

            for title, full_url in open_links[:limit]:
                ctx = fetch_page_context(full_url, fallback_text=title)
                if "başvuru tamamlandı" in ctx["text"].lower() or "başvurular sona erdi" in ctx["text"].lower():
                    continue
                parsed = parse_with_gemini_free(
                    caption=f"TEKNOFEST Yarışması: {title}\n{ctx['text']}",
                    default_city="İstanbul",
                    published_at=ctx["published_at"],
                    source_url=full_url,
                )
                if not parsed or not parsed.get("applicationDeadline"):
                    continue
                deadline = parsed["applicationDeadline"]
                start_date = parsed.get("eventStartDate") or deadline
                end_date = parsed.get("eventEndDate") or start_date
                slug = re.sub(r"[^a-z0-9]+", "-", f"tf-{title[:34]}".lower()).strip("-")
                results.append(
                    {
                        "id": slug,
                        "title": parsed.get("title") or title,
                        "organizer": "TEKNOFEST & T3 Vakfı",
                        "type": parsed.get("type") or _infer_event_type(title),
                        "format": parsed.get("format") or "hybrid",
                        "city": parsed.get("city") or "İstanbul",
                        "applicationDeadline": deadline,
                        "eventStartDate": start_date,
                        "eventEndDate": end_date,
                        "minTeamSize": int(parsed.get("minTeamSize") or 1),
                        "maxTeamSize": int(parsed.get("maxTeamSize") or 6),
                        "eligibility": parsed.get("eligibility") or "university",
                        "skills": parsed.get("skills") or _infer_skills("hackathon", title),
                        "prizeSummary": parsed.get("prizeSummary") or "TEKNOFEST Nakdi Ödül & Malzeme Desteği",
                        "prizeTypes": parsed.get("prizeTypes") or ["cash", "certificate"],
                        "applyUrl": full_url,
                        "sourcePlatform": "teknofest",
                        "sourceHandle": "TEKNOFEST",
                        "sourceUrl": full_url,
                        "description": parsed.get("description") or f"TEKNOFEST kapsamında açık teknoloji yarışması: {title}.",
                        "isVerified": True,
                        "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                    }
                )
    except Exception as exc:
        print(f"[TEKNOFEST] Hata: {exc}")
    print(f"[TEKNOFEST] {len(results)} başvuruya açık teknoloji yarışması bulundu.")
    return results


# ---------------------------------------------------------------------------
# 8. Public Telegram Channels (t.me/s/ — Zero-Auth, Incremental, FormProbe)
# ---------------------------------------------------------------------------
def _extract_best_link(msg_el: Any, fallback_url: str) -> str:
    links: list[str] = []
    for a in msg_el.select("a[href]"):
        href = str(a.get("href") or "").strip()
        if not href.startswith(("http://", "https://")):
            continue
        low = href.lower()
        if "t.me/" in low or "telegram.me/" in low:
            continue
        links.append(href)
    for href in links:
        if any(dom in href.lower() for dom in PREFERRED_APPLY_DOMAINS):
            return href
    return links[0] if links else fallback_url


def fetch_public_telegram_channels() -> list[dict[str, Any]]:
    """
    Zero-auth incremental public Telegram channel scraper using https://t.me/s/<channel>.
    Extracts outbound registration URLs, poster images, timestamps, and runs FormProbe.
    """
    results: list[dict[str, Any]] = []
    if not PUBLIC_TELEGRAM_CHANNELS:
        return results

    state = _load_scraper_state()
    last_ids: dict[str, int] = state.setdefault("telegram_last_ids", {})
    state_changed = False

    with httpx.Client(timeout=15.0, follow_redirects=True) as client:
        for ch in PUBLIC_TELEGRAM_CHANNELS:
            try:
                prev_id = int(last_ids.get(ch, 0))
                url = f"https://t.me/s/{ch}?after={prev_id}" if prev_id > 0 else f"https://t.me/s/{ch}"
                res = client.get(url, headers=HEADERS)
                if res.status_code != 200:
                    continue
                soup = BeautifulSoup(res.text, "html.parser")
                wraps = soup.select(".tgme_widget_message")
                if not wraps:
                    continue

                # Only examine the last 10 messages on cold start, or all newer messages incrementally
                target_wraps = wraps[-10:] if prev_id == 0 else wraps
                max_seen_id = prev_id
                ch_candidates = 0

                for wrap in target_wraps:
                    data_post = str(wrap.get("data-post") or "")
                    msg_num = 0
                    if "/" in data_post:
                        try:
                            msg_num = int(data_post.split("/")[-1])
                        except ValueError:
                            msg_num = 0
                    if msg_num > max_seen_id:
                        max_seen_id = msg_num
                    if prev_id > 0 and msg_num <= prev_id:
                        continue

                    text_el = wrap.select_one(".tgme_widget_message_text")
                    if not text_el:
                        continue
                    text = text_el.get_text("\n", strip=True)
                    if not passes_regex_pre_filter(text):
                        continue

                    ch_candidates += 1
                    msg_url = f"https://t.me/{data_post}" if data_post else f"https://t.me/s/{ch}"
                    apply_url = _extract_best_link(text_el, msg_url)

                    # Live FormProbe verification if message contains a form/platform URL
                    probe_hint = ""
                    if apply_url != msg_url:
                        probe = probe_registration_url(apply_url, client=client)
                        if probe.status == "CLOSED":
                            print(f"[Telegram FormProbe RED] @{ch} kapalı form atlandı: {apply_url[:70]}")
                            continue
                        apply_url = probe.final_url or apply_url
                        probe_hint = probe.text_hint

                    # Extract poster image from background-image style if present
                    image_url = None
                    photo_el = wrap.select_one(".tgme_widget_message_photo_wrap")
                    if photo_el and photo_el.get("style"):
                        m_img = re.search(r"url\(['\"]?(https?://[^'\")]+)['\"]?\)", str(photo_el["style"]))
                        if m_img:
                            image_url = m_img.group(1)

                    time_el = wrap.select_one("time[datetime]")
                    pub_iso = str(time_el.get("datetime") or "")[:10] if time_el else None

                    caption_full = f"{text}\n\nForm Bilgisi: {probe_hint}" if probe_hint else text
                    parsed = parse_with_gemini_free(
                        caption=caption_full,
                        image_url=image_url,
                        default_city="Online",
                        published_at=pub_iso,
                        source_url=apply_url,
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
                            "applyUrl": apply_url,
                            "sourcePlatform": "telegram",
                            "sourceHandle": f"@{ch}",
                            "sourceUrl": msg_url,
                            "description": parsed.get("description", text[:180]),
                            "isVerified": True,
                            "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                        }
                    )

                if max_seen_id > prev_id:
                    last_ids[ch] = max_seen_id
                    state_changed = True
                print(f"[Telegram] @{ch}: {ch_candidates} aday incelendi.")
            except Exception as exc:
                print(f"[Telegram-{ch}] Hata: {exc}")

    if state_changed:
        _save_scraper_state(state)
    print(f"[Telegram] Toplam {len(results)} gerçek yarışma çıkarıldı.")
    return results


# ---------------------------------------------------------------------------
# 9. Google News TR RSS (when:3d — Zero-Auth, University & National Press)
# ---------------------------------------------------------------------------
def fetch_google_news_rss(limit: int = 8) -> list[dict[str, Any]]:
    """
    Fetch fresh Turkish competition announcements from Google News RSS (when:3d).
    Resolves canonical URLs so news.google.com redirect links never enter events.json.
    """
    q = quote_plus('(hackathon OR ideathon OR datathon OR "game jam" OR ctf) (başvuru OR yarışma) when:3d')
    url = f"https://news.google.com/rss/search?q={q}&hl=tr&gl=TR&ceid=TR:tr"
    results: list[dict[str, Any]] = []
    try:
        with httpx.Client(timeout=15.0, follow_redirects=True) as client:
            res = client.get(url, headers=HEADERS)
            if res.status_code != 200:
                return []
            root = ET.fromstring(res.text)
            items = root.findall(".//item")[:limit]
            for item in items:
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                desc = BeautifulSoup(item.findtext("description") or "", "html.parser").get_text(" ", strip=True)
                if not title or not link:
                    continue
                if not passes_regex_pre_filter(f"{title}\n{desc}"):
                    continue
                ctx = fetch_page_context(link, fallback_text=f"{title}\n{desc}")
                final_url = ctx["final_url"]
                # Google News sometimes keeps news.google.com/rss/articles/... without JS redirect
                if "news.google.com" in urlparse(final_url).netloc.lower():
                    continue
                ok_url, _ = is_valid_event_url(final_url)
                if not ok_url:
                    continue
                parsed = parse_with_gemini_free(
                    caption=ctx["text"],
                    default_city="Online",
                    published_at=ctx["published_at"],
                    source_url=final_url,
                )
                if not parsed or not parsed.get("applicationDeadline"):
                    continue
                deadline = parsed["applicationDeadline"]
                start_date = parsed.get("eventStartDate") or deadline
                end_date = parsed.get("eventEndDate") or start_date
                slug = re.sub(r"[^a-z0-9]+", "-", f"gnews-{parsed['title'][:34]}".lower()).strip("-")
                results.append(
                    {
                        "id": slug,
                        "title": parsed["title"],
                        "organizer": parsed.get("organizer") or "Türkiye Basın / Duyuru",
                        "type": parsed.get("type", "hackathon"),
                        "format": parsed.get("format", "in_person"),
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
                        "applyUrl": final_url,
                        "sourcePlatform": "google_news",
                        "sourceHandle": "Google News TR",
                        "sourceUrl": final_url,
                        "description": parsed.get("description", desc[:180]),
                        "isVerified": True,
                        "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                    }
                )
    except Exception as exc:
        print(f"[Google News RSS] Hata: {exc}")
    print(f"[Google News RSS] {len(results)} yeni doğrulanmış yarışma bulundu.")
    return results
