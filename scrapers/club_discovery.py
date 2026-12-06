"""
Phase 3 Automated Club & Chapter Discovery Pipeline ($0/month, Weekly).

Scales HackatonRadar automatically from 75 clubs toward 200+ without manual curation:
1. GDG & GDG on Campus Türkiye Bevy API Sync -> writes all verified TR chapters to src/data/gdg_chapters.json.
2. SKS / Linktree / Instagram Targeted Discovery via free Serper/Tavily credits (2 queries/week).
3. ÜNİDES Announcements & PDF Lead Scanner (genclikhizmetleri.gov.tr / unidesportal.org).
4. IG @mention & Collab Snowball Promotion: validates candidate handles in discovered_clubs_queue.json
   via Apify profile details (public, active, >=150 followers, posted within 180 days) and appends
   verified clubs with bioUrl & postsCount directly into src/data/instagram_clubs.json.
5. A/B Tier & 3-Group Rotation Rebalancer.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import os
import re
from pathlib import Path
from typing import Any

import httpx

DATA_DIR = Path(__file__).resolve().parent.parent / "src" / "data"
CLUBS_FILE = DATA_DIR / "instagram_clubs.json"
GDG_CHAPTERS_FILE = DATA_DIR / "gdg_chapters.json"
DISCOVERED_QUEUE_FILE = DATA_DIR / "discovered_clubs_queue.json"
UNIDES_LEADS_FILE = DATA_DIR / "unides_leads.json"

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
}

TURKISH_CITIES = (
    "İstanbul", "Ankara", "İzmir", "Gaziantep", "Bursa", "Kocaeli", "Antalya",
    "Konya", "Adana", "Eskişehir", "Kayseri", "Samsun", "Denizli", "Mersin",
    "Trabzon", "Sakarya", "Erzurum", "Diyarbakır", "Malatya", "Elazığ",
    "Manisa", "Balıkesir", "Tekirdağ", "Çanakkale", "Muğla", "Isparta",
    "Sivas", "Van", "Hatay", "Şanlıurfa", "Kahramanmaraş", "Bolu", "Karabük",
)

CITY_ASCII_MAP = {
    "istanbul": "İstanbul",
    "ankara": "Ankara",
    "izmir": "İzmir",
    "gaziantep": "Gaziantep",
    "bursa": "Bursa",
    "kocaeli": "Kocaeli",
    "gebze": "Kocaeli",
    "antalya": "Antalya",
    "konya": "Konya",
    "adana": "Adana",
    "eskisehir": "Eskişehir",
    "eskişehir": "Eskişehir",
    "kayseri": "Kayseri",
    "samsun": "Samsun",
    "denizli": "Denizli",
    "mersin": "Mersin",
    "trabzon": "Trabzon",
    "sakarya": "Sakarya",
    "erzurum": "Erzurum",
    "diyarbakir": "Diyarbakır",
    "diyarbakır": "Diyarbakır",
    "malatya": "Malatya",
    "elazig": "Elazığ",
    "manisa": "Manisa",
    "mugla": "Muğla",
    "muğla": "Muğla",
    "sivas": "Sivas",
    "bolu": "Bolu",
    "karabuk": "Karabük",
    "tekirdag": "Tekirdağ",
    "canakkale": "Çanakkale",
    "isparta": "Isparta",
    "hatay": "Hatay",
}


def _normalize_tr_city(raw_text: str, default: str = "İstanbul") -> str:
    low = (raw_text or "").lower()
    for key, proper in CITY_ASCII_MAP.items():
        if key in low:
            return proper
    for proper in TURKISH_CITIES:
        if proper.lower() in low:
            return proper
    return default


# ---------------------------------------------------------------------------
# 1. GDG & GDG on Campus Türkiye Full Bevy Chapter Sync
# ---------------------------------------------------------------------------
def sync_turkish_gdg_chapters() -> int:
    """
    Sync ALL Turkish GDG & GDG on Campus chapters from Bevy's public search API
    (zero auth, zero LLM) into src/data/gdg_chapters.json.
    """
    chapters_by_id: dict[int, dict[str, Any]] = {
        620: {"id": 620, "slug": "gdg-istanbul", "city": "İstanbul", "name": "GDG İstanbul"},
        622: {"id": 622, "slug": "gdg-ankara", "city": "Ankara", "name": "GDG Ankara"},
        621: {"id": 621, "slug": "gdg-izmir", "city": "İzmir", "name": "GDG İzmir"},
        1344: {"id": 1344, "slug": "gdg-gaziantep", "city": "Gaziantep", "name": "GDG Gaziantep"},
        237: {"id": 237, "slug": "gdg-bursa", "city": "Bursa", "name": "GDG Bursa"},
        806: {"id": 806, "slug": "gdg-eskisehir", "city": "Eskişehir", "name": "GDG Eskişehir"},
    }

    queries = ("Turkiye", "Turkey")
    try:
        with httpx.Client(timeout=15.0, follow_redirects=True) as client:
            for q in queries:
                page = 1
                while page <= 4:
                    res = client.get(
                        "https://gdg.community.dev/api/search/chapter/",
                        params={"q": q, "page_size": 50, "page": page},
                        headers=HTTP_HEADERS,
                    )
                    if res.status_code != 200:
                        break
                    data = res.json()
                    rows = data.get("results") or []
                    if not rows:
                        break
                    for row in rows:
                        cid = row.get("id")
                        title = str(row.get("title") or "").strip()
                        country_raw = str(row.get("country") or "").strip().lower()
                        # Keep only Turkish chapters (Bevy returns 'Türkiye', 'Turkey', or 'TR')
                        if country_raw and country_raw not in ("tr", "turkey", "türkiye", "turkiye"):
                            continue
                        if not country_raw and not any(
                            k in title.lower() for k in ("türkiye", "turkiye", "turkey", "istanbul", "ankara", "izmir", "gaziantep")
                        ):
                            continue
                        if not cid:
                            continue
                        city = _normalize_tr_city(f"{row.get('city') or ''} {title}", default="İstanbul")
                        chapters_by_id[int(cid)] = {
                            "id": int(cid),
                            "slug": str(row.get("slug") or ""),
                            "city": city,
                            "name": title or f"GDG #{cid}",
                        }
                    if not data.get("next"):
                        break
                    page += 1
    except Exception as exc:
        print(f"[GDG Sync] Hata: {exc}")

    sorted_chapters = sorted(chapters_by_id.values(), key=lambda x: (x["city"], x["name"]))
    GDG_CHAPTERS_FILE.write_text(
        json.dumps(
            {
                "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                "count": len(sorted_chapters),
                "chapters": sorted_chapters,
            },
            ensure_ascii=False,
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )
    print(f"[GDG Sync] {len(sorted_chapters)} doğrulanmış Türkiye GDG / GDG on Campus şubesi kaydedildi.")
    return len(sorted_chapters)


# ---------------------------------------------------------------------------
# 2. SKS & Linktree Targeted Club Discovery (Serper / Tavily Free Credits)
# ---------------------------------------------------------------------------
def discover_clubs_via_search() -> int:
    """Discover new Turkish university tech club handles & Linktrees via 2 weekly queries."""
    serper_key = os.getenv("SERPER_API_KEY", "").strip()
    tavily_key = os.getenv("TAVILY_API_KEY", "").strip()
    if not serper_key and not tavily_key:
        print("[Club Discovery] SERPER_API_KEY / TAVILY_API_KEY yok; arama keşfi atlandı.")
        return 0

    cfg = json.loads(CLUBS_FILE.read_text(encoding="utf-8"))
    known = {c["handle"].lower() for c in cfg.get("clubs", [])}

    queue: dict[str, Any] = {"updatedAt": "", "candidates": {}}
    if DISCOVERED_QUEUE_FILE.exists():
        try:
            queue = json.loads(DISCOVERED_QUEUE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    cmap: dict[str, Any] = queue.setdefault("candidates", {})

    found_handles: set[str] = set()
    queries = [
        'site:instagram.com ("topluluğu" OR "kulübü") ("hackathon" OR "game jam" OR "ideathon" OR "ctf") "üniversite"',
        'site:linktr.ee ("ieee" OR "gdg" OR "acm" OR "siber" OR "yazılım") ("hackathon" OR "game jam" OR "ctf")',
    ]

    try:
        with httpx.Client(timeout=20.0) as client:
            for q in queries:
                urls: list[str] = []
                if serper_key:
                    res = client.post(
                        "https://google.serper.dev/search",
                        headers={"X-API-KEY": serper_key, "Content-Type": "application/json"},
                        json={"q": q, "gl": "tr", "hl": "tr", "num": 10},
                    )
                    if res.status_code == 200:
                        urls = [str(o.get("link") or "") for o in res.json().get("organic", [])]
                elif tavily_key:
                    res = client.post(
                        "https://api.tavily.com/search",
                        json={"api_key": tavily_key, "query": q, "search_depth": "basic", "max_results": 8},
                    )
                    if res.status_code == 200:
                        urls = [str(o.get("url") or "") for o in res.json().get("results", [])]

                for u in urls:
                    m_ig = re.match(r"https?://(?:www\.)?instagram\.com/([a-zA-Z0-9._]{4,30})/?$", u.split("?")[0])
                    if m_ig:
                        h = m_ig.group(1).lower()
                        if h not in ("p", "reel", "explore", "stories", "accounts") and h not in known:
                            found_handles.add(h)
                    m_lt = re.match(r"https?://linktr\.ee/([a-zA-Z0-9._-]{4,35})", u)
                    if m_lt:
                        slug = m_lt.group(1).lower().replace("-", "")
                        if slug not in known and len(slug) >= 4:
                            found_handles.add(slug)
    except Exception as exc:
        print(f"[Club Discovery Search] Hata: {exc}")

    today_iso = dt.date.today().isoformat()
    added = 0
    for h in found_handles:
        if h not in cmap:
            cmap[h] = {"handle": h, "mentions": 1, "firstSeen": today_iso, "lastSeen": today_iso, "source": "search"}
            added += 1

    queue["updatedAt"] = dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    DISCOVERED_QUEUE_FILE.write_text(json.dumps(queue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[Club Discovery Search] {added} yeni aday kulüp kuyruğa eklendi (toplam kuyruk: {len(cmap)}).")
    return added


# ---------------------------------------------------------------------------
# 3. ÜNİDES Funded Competition & Club Lead Scanner
# ---------------------------------------------------------------------------
def scan_unides_leads() -> int:
    """
    Scan Gençlik ve Spor Bakanlığı ÜNİDES acceptance PDF links (via Serper/Tavily)
    to extract funded university hackathon/game jam/ideathon/CTF projects & clubs.
    """
    serper_key = os.getenv("SERPER_API_KEY", "").strip()
    if not serper_key:
        return 0

    try:
        from pypdf import PdfReader  # Optional dependency
    except ImportError:
        print("[ÜNİDES] pypdf yüklü değil; PDF taraması atlandı.")
        return 0

    leads: list[dict[str, Any]] = []
    comp_re = re.compile(r"(hackathon|game\s*jam|ideathon|datathon|ctf|siber\s+güvenlik|yapay\s+zeka\s+yarış)", re.IGNORECASE)
    try:
        with httpx.Client(timeout=25.0, follow_redirects=True) as client:
            res = client.post(
                "https://google.serper.dev/search",
                headers={"X-API-KEY": serper_key, "Content-Type": "application/json"},
                json={
                    "q": 'site:genclikhizmetleri.gov.tr ÜNİDES filetype:pdf',
                    "gl": "tr",
                    "hl": "tr",
                    "num": 4,
                },
            )
            if res.status_code != 200:
                return 0
            for item in res.json().get("organic", [])[:2]:
                pdf_url = str(item.get("link") or "")
                if not pdf_url.lower().endswith(".pdf"):
                    continue
                pdf_res = client.get(pdf_url, headers=HTTP_HEADERS)
                if pdf_res.status_code != 200 or len(pdf_res.content) > 15 * 1024 * 1024:
                    continue
                reader = PdfReader(io.BytesIO(pdf_res.content))
                for page in reader.pages[:60]:
                    txt = page.extract_text() or ""
                    for line in txt.splitlines():
                        clean = " ".join(line.split())
                        if len(clean) >= 15 and comp_re.search(clean):
                            leads.append({"sourcePdf": pdf_url, "line": clean[:240]})
    except Exception as exc:
        print(f"[ÜNİDES] Hata: {exc}")

    if leads:
        UNIDES_LEADS_FILE.write_text(
            json.dumps(
                {
                    "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                    "count": len(leads),
                    "leads": leads[:200],
                },
                ensure_ascii=False,
                indent=2,
            ) + "\n",
            encoding="utf-8",
        )
        print(f"[ÜNİDES] {len(leads)} hibe almış öğrenci yarışma/kulüp kaydı çıkarıldı.")
    return len(leads)


# ---------------------------------------------------------------------------
# 4. Promote Verified Candidate Handles to instagram_clubs.json (Apify Details)
# ---------------------------------------------------------------------------
def promote_discovered_clubs(max_batch: int = 12) -> int:
    """
    Validate top candidate handles in discovered_clubs_queue.json via Apify details
    and append verified, public, active Turkish tech clubs into instagram_clubs.json.
    """
    apify_token = os.getenv("APIFY_API_TOKEN", "").strip()
    if not apify_token or not DISCOVERED_QUEUE_FILE.exists():
        return 0

    queue = json.loads(DISCOVERED_QUEUE_FILE.read_text(encoding="utf-8"))
    cmap: dict[str, Any] = queue.get("candidates", {})
    cfg = json.loads(CLUBS_FILE.read_text(encoding="utf-8"))
    known = {c["handle"].lower() for c in cfg.get("clubs", [])}

    unverified = [
        v for h, v in cmap.items()
        if h not in known and not v.get("checked")
    ]
    unverified.sort(key=lambda x: int(x.get("mentions", 1)), reverse=True)
    batch = unverified[:max_batch]
    if not batch:
        return 0

    urls = [f"https://www.instagram.com/{b['handle']}/" for b in batch]
    api_url = (
        "https://api.apify.com/v2/acts/apify~instagram-scraper/"
        f"run-sync-get-dataset-items?token={apify_token}"
    )
    promoted = 0
    today = dt.date.today()

    try:
        with httpx.Client(timeout=180.0) as client:
            res = client.post(
                api_url,
                json={"directUrls": urls, "resultsType": "details", "resultsLimit": 1},
            )
            if res.status_code not in (200, 201):
                print(f"[Club Promote] Apify HTTP {res.status_code}")
                return 0
            items = res.json() if isinstance(res.json(), list) else []
            by_handle = {str(x.get("username") or "").lower(): x for x in items}

            for b in batch:
                h = b["handle"].lower()
                cmap[h]["checked"] = True
                info = by_handle.get(h)
                if not info:
                    continue
                if info.get("private"):
                    continue
                followers = int(info.get("followersCount") or 0)
                posts_cnt = int(info.get("postsCount") or 0)
                if followers < 150 or posts_cnt < 5:
                    continue

                bio = str(info.get("biography") or "")
                full_name = str(info.get("fullName") or h)
                bio_url = str(info.get("externalUrl") or "").strip()

                latest_posts = info.get("latestPosts") or []
                latest_iso = ""
                if latest_posts and isinstance(latest_posts[0], dict):
                    latest_iso = str(latest_posts[0].get("timestamp") or "")[:10]
                if latest_iso:
                    try:
                        if (today - dt.date.fromisoformat(latest_iso)).days > 180:
                            continue
                    except ValueError:
                        pass

                city = _normalize_tr_city(f"{full_name} {bio}", default="İstanbul")
                tier = "A" if latest_iso and (today - dt.date.fromisoformat(latest_iso)).days <= 45 else "B"
                cfg["clubs"].append(
                    {
                        "handle": h,
                        "city": city,
                        "university": full_name[:32],
                        "group": len(cfg["clubs"]) % 3,
                        "tier": tier,
                        "bioUrl": bio_url,
                        "postsCount": posts_cnt,
                        "lastPostDate": latest_iso,
                    }
                )
                known.add(h)
                promoted += 1
    except Exception as exc:
        print(f"[Club Promote] Hata: {exc}")

    # Rebalance rotation groups cleanly
    for idx, c in enumerate(cfg["clubs"]):
        c["group"] = idx % int(cfg.get("rotation_groups", 3))

    CLUBS_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    DISCOVERED_QUEUE_FILE.write_text(json.dumps(queue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[Club Promote] {len(batch)} aday doğrulandı -> {promoted} yeni aktif kulüp eklendi (toplam: {len(cfg['clubs'])}).")
    return promoted


def run_weekly_discovery() -> None:
    """Run all Phase 3 weekly discovery jobs."""
    print("[Discovery] Haftalık kulüp ve şube keşfi başlatılıyor...")
    sync_turkish_gdg_chapters()
    discover_clubs_via_search()
    scan_unides_leads()
    promote_discovered_clubs(max_batch=12)
    print("[Discovery] Haftalık keşif tamamlandı.")


if __name__ == "__main__":
    run_weekly_discovery()
