"""
Multi-Provider $0/month Web & Social Discovery Load Balancer:
- Tavily AI Free Tier (1,000 free credits/mo, Gmail/GitHub login):
  Deep Turkish hackathon, game jam, ideathon, datathon & CTF web search.
- Exa AI Free Tier ($10/mo free credit ≈ 2,500 searches/mo, Gmail/GitHub login):
  Semantic URL discovery across Luma, Youthall, Coderspace, Techcareer, Kommunity,
  Devpost, Itch.io & Turkish university announcements (including HKÜ, GAÜN, ODTÜ, İTÜ...).
"""

from __future__ import annotations

import datetime as dt
import os
import re
from typing import Any

import httpx

from vlm_parser import (
    fetch_page_context,
    is_valid_event_url,
    parse_with_gemini_free,
    passes_regex_pre_filter,
)


def _infer_platform(url: str, fallback: str) -> tuple[str, str]:
    low = url.lower()
    if "instagram.com" in low:
        return "instagram_brightdata", "Instagram Keşif"
    if "coderspace.io" in low:
        return "coderspace", "Coderspace"
    if "techcareer.net" in low:
        return "techcareer", "Techcareer"
    if "kommunity.com" in low:
        return "kommunity", "Kommunity"
    if "itch.io" in low:
        return "itchio", "Itch.io"
    if "ctftime.org" in low:
        return "ctftime", "CTFtime"
    if "gdg.community.dev" in low:
        return "gdg_bevy", "GDG Türkiye"
    return fallback, fallback


def _to_event(parsed: dict[str, Any], url: str, fallback_title: str, fallback_desc: str, fallback_platform: str) -> dict[str, Any] | None:
    deadline = parsed.get("applicationDeadline")
    if not deadline:
        return None
    start_date = parsed.get("eventStartDate") or deadline
    end_date = parsed.get("eventEndDate") or start_date
    platform, handle = _infer_platform(url, fallback_platform)
    organizer = parsed.get("organizer") or handle
    if handle == fallback_platform and organizer:
        handle = organizer
    title = parsed.get("title") or fallback_title[:72]
    slug_id = re.sub(r"[^a-z0-9]+", "-", f"disc-{title[:38]}".lower()).strip("-")
    return {
        "id": slug_id,
        "title": title,
        "organizer": parsed.get("organizer") or handle,
        "type": parsed.get("type") or "hackathon",
        "format": parsed.get("format") or "online",
        "city": parsed.get("city") or "Online",
        "applicationDeadline": deadline,
        "eventStartDate": start_date,
        "eventEndDate": end_date,
        "minTeamSize": int(parsed.get("minTeamSize") or 1),
        "maxTeamSize": int(parsed.get("maxTeamSize") or 4),
        "eligibility": parsed.get("eligibility") or "all",
        "skills": parsed.get("skills") or ["ai_ml", "web_mobile"],
        "prizeSummary": parsed.get("prizeSummary") or "Duyuruda belirtilmiştir",
        "prizeTypes": parsed.get("prizeTypes") or ["certificate"],
        "applyUrl": url,
        "sourcePlatform": platform,
        "sourceHandle": handle,
        "sourceUrl": url,
        "description": parsed.get("description") or fallback_desc[:180],
        "isVerified": True,
        "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
    }


def fetch_via_tavily() -> list[dict[str, Any]]:
    """Use Tavily AI Free Tier (1,000 credits/mo) for fresh Turkish competition discovery."""
    api_key = os.getenv("TAVILY_API_KEY", "").strip()
    if not api_key:
        print("[Tavily] TAVILY_API_KEY tanımlı değil; atlandı.")
        return []

    queries = [
        "Türkiye hackathon 2026 2027 başvuru ödül son başvuru",
        "Türkiye game jam ideathon datathon 2026 2027 başvuru",
        "Gaziantep Hasan Kalyoncu GAÜN GİBTÜ üniversite hackathon game jam ideathon 2026 2027",
    ]
    collected: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    try:
        with httpx.Client(timeout=25.0) as client:
            for q in queries:
                res = client.post(
                    "https://api.tavily.com/search",
                    json={
                        "api_key": api_key,
                        "query": q,
                        "search_depth": "basic",
                        "max_results": 6,
                        "days": 45,
                    },
                )
                if res.status_code != 200:
                    print(f"[Tavily] HTTP {res.status_code}: {res.text[:150]}")
                    continue
                results = res.json().get("results", [])
                print(f"[Tavily] '{q[:42]}...' -> {len(results)} sonuç.")
                for item in results:
                    url = str(item.get("url") or "")
                    if not url or url in seen_urls:
                        continue
                    seen_urls.add(url)
                    title = str(item.get("title") or "")
                    content = str(item.get("content") or "")
                    ctx = fetch_page_context(url, fallback_text=f"{title}\n{content}")
                    final_url = ctx["final_url"]
                    url_ok, url_reason = is_valid_event_url(final_url)
                    if not url_ok:
                        print(f"[Tavily RED] Geçersiz URL ({url_reason}): {final_url[:80]}")
                        continue
                    text = ctx["text"]
                    if not passes_regex_pre_filter(text):
                        continue
                    parsed = parse_with_gemini_free(
                        caption=text,
                        default_city="Online",
                        published_at=ctx["published_at"] or (str(item.get("published_date") or "")[:10] or None),
                        source_url=final_url,
                    )
                    if parsed:
                        ev = _to_event(parsed, final_url, title, content, "kommunity")
                        if ev:
                            collected.append(ev)
    except Exception as exc:
        print(f"[Tavily] Hata: {exc}")

    print(f"[Tavily] Toplam {len(collected)} yarışma ayrıştırıldı.")
    return collected


def fetch_via_exa() -> list[dict[str, Any]]:
    """Use Exa AI Free Tier ($10/mo free credit) for neural Turkish hackathon URL discovery."""
    api_key = os.getenv("EXA_API_KEY", "").strip()
    if not api_key:
        print("[Exa] EXA_API_KEY tanımlı değil; atlandı.")
        return []

    start_published = (dt.date.today() - dt.timedelta(days=45)).isoformat()
    queries = [
        "Turkey university hackathon ideathon registration 2026 2027 Istanbul Ankara Izmir Gaziantep",
        "Türkiye hackathon game jam datathon CTF başvuruları açık 2026 2027",
    ]
    collected: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    try:
        with httpx.Client(timeout=25.0) as client:
            for q in queries:
                res = client.post(
                    "https://api.exa.ai/search",
                    headers={
                        "x-api-key": api_key,
                        "Content-Type": "application/json",
                    },
                    json={
                        "query": q,
                        "numResults": 6,
                        "startPublishedDate": f"{start_published}T00:00:00.000Z",
                        "contents": {"text": {"maxCharacters": 800}},
                    },
                )
                if res.status_code != 200:
                    print(f"[Exa] HTTP {res.status_code}: {res.text[:150]}")
                    continue
                results = res.json().get("results", [])
                print(f"[Exa] '{q[:42]}...' -> {len(results)} sonuç.")
                for item in results:
                    url = str(item.get("url") or "")
                    if not url or url in seen_urls:
                        continue
                    seen_urls.add(url)
                    title = str(item.get("title") or "")
                    content = str(item.get("text") or "")
                    ctx = fetch_page_context(url, fallback_text=f"{title}\n{content}")
                    final_url = ctx["final_url"]
                    url_ok, url_reason = is_valid_event_url(final_url)
                    if not url_ok:
                        print(f"[Exa RED] Geçersiz URL ({url_reason}): {final_url[:80]}")
                        continue
                    text = ctx["text"]
                    if not passes_regex_pre_filter(text):
                        continue
                    pub_date = ctx["published_at"] or (str(item.get("publishedDate") or "")[:10] or None)
                    parsed = parse_with_gemini_free(
                        caption=text,
                        default_city="Online",
                        published_at=pub_date,
                        source_url=final_url,
                    )
                    if parsed:
                        ev = _to_event(parsed, final_url, title, content, "coderspace")
                        if ev:
                            collected.append(ev)
    except Exception as exc:
        print(f"[Exa] Hata: {exc}")

    print(f"[Exa] Toplam {len(collected)} yarışma ayrıştırıldı.")
    return collected
