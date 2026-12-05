"""
Multi-Provider $0/month Instagram Collector:
1. Apify Free Tier (Gmail/GitHub login, $5/mo free credit ≈ 1,850 IG posts/mo -> $0/ay!)
2. Bright Data Free Tier (5,000 free records/mo; requires work/.edu.tr email)
3. Serper.dev Free Tier (Gmail login, 2,500 free Google SERP queries for IG discovery)

71 Turkish university clubs divided into 3 rotation groups -> ~1/3 scanned daily.
Lazy Bio/Linktree Resolver only crawls a club's bio link when a competition is found.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path
from typing import Any

import httpx
from bs4 import BeautifulSoup

from vlm_parser import (
    fetch_page_context,
    is_valid_event_url,
    parse_with_gemini_free,
    passes_regex_pre_filter,
)

CLUBS_FILE = Path(__file__).resolve().parent.parent / "src" / "data" / "instagram_clubs.json"

APPLY_DOMAINS = (
    "docs.google.com/forms",
    "forms.gle",
    "typeform.com",
    "tally.so",
    "jotform.com",
    "lu.ma",
    "kommunity.com",
    "eventbrite.com",
    "coderspace.io",
    "techcareer.net",
)


def resolve_bio_apply_link(bio_url: str) -> str:
    """Lazy crawl a club's Linktree / Taplink / website to find the active form URL."""
    if not bio_url:
        return ""
    if any(dom in bio_url.lower() for dom in APPLY_DOMAINS):
        return bio_url
    try:
        with httpx.Client(timeout=10.0, follow_redirects=True) as client:
            res = client.get(bio_url, headers={"User-Agent": "Mozilla/5.0 HackRadarTR/1.0"})
            if res.status_code != 200:
                return bio_url
            soup = BeautifulSoup(res.text, "html.parser")
            candidates: list[tuple[int, str]] = []
            for a in soup.find_all("a", href=True):
                href = str(a["href"])
                label = a.get_text(" ", strip=True).lower()
                score = 0
                if any(dom in href.lower() for dom in APPLY_DOMAINS):
                    score += 5
                if any(k in label for k in ("hackathon", "game jam", "ideathon", "ctf", "başvur", "kayıt")):
                    score += 4
                if score > 0:
                    candidates.append((score, href))
            if candidates:
                candidates.sort(key=lambda x: x[0], reverse=True)
                return candidates[0][1]
    except Exception:
        pass
    return bio_url


def _get_todays_clubs() -> tuple[list[dict[str, Any]], int]:
    config = json.loads(CLUBS_FILE.read_text(encoding="utf-8"))
    clubs = config["clubs"]
    rotation_groups = int(config.get("rotation_groups", 3))
    posts_per_club = int(config.get("posts_per_club", 2))
    today_group = dt.datetime.now(dt.timezone.utc).timetuple().tm_yday % rotation_groups
    todays_clubs = [c for c in clubs if c.get("group") == today_group]
    return todays_clubs, posts_per_club


def _process_raw_ig_record(
    handle: str,
    caption: str,
    post_url: str,
    image_url: str | None,
    bio_url: str,
    club_map: dict[str, dict[str, Any]],
    source_platform: str,
    published_at: str | None = None,
    extra_image_urls: list[str] | None = None,
) -> dict[str, Any] | None:
    if not passes_regex_pre_filter(caption):
        return None

    url_ok, _ = is_valid_event_url(post_url)
    if not url_ok:
        return None

    club_meta = club_map.get(handle, {})
    default_city = club_meta.get("city", "Online")

    parsed = parse_with_gemini_free(
        caption=caption,
        image_url=image_url,
        default_city=default_city,
        published_at=published_at,
        source_url=post_url,
        extra_image_urls=extra_image_urls,
    )
    if not parsed:
        return None

    deadline = parsed.get("applicationDeadline")
    if not deadline:
        return None
    start_date = parsed.get("eventStartDate") or deadline
    end_date = parsed.get("eventEndDate") or start_date

    apply_url = post_url
    if parsed.get("requiresBioLink") and bio_url:
        resolved = resolve_bio_apply_link(bio_url)
        if resolved and is_valid_event_url(resolved)[0]:
            apply_url = resolved

    slug_id = re.sub(r"[^a-z0-9]+", "-", f"ig-{handle}-{parsed['title'][:32]}".lower()).strip("-")
    return {
        "id": slug_id,
        "title": parsed.get("title") or f"@{handle} Yarışması",
        "organizer": parsed.get("organizer") or f"@{handle}",
        "type": parsed.get("type") or "hackathon",
        "format": parsed.get("format") or "in_person",
        "city": parsed.get("city") or default_city,
        "applicationDeadline": deadline,
        "eventStartDate": start_date,
        "eventEndDate": end_date,
        "minTeamSize": int(parsed.get("minTeamSize") or 1),
        "maxTeamSize": int(parsed.get("maxTeamSize") or 4),
        "eligibility": parsed.get("eligibility") or "university",
        "skills": parsed.get("skills") or ["ai_ml", "web_mobile"],
        "prizeSummary": parsed.get("prizeSummary") or "Duyuruda belirtilmiştir",
        "prizeTypes": parsed.get("prizeTypes") or ["certificate"],
        "applyUrl": apply_url,
        "sourcePlatform": source_platform,
        "sourceHandle": f"@{handle}",
        "sourceUrl": post_url,
        "description": parsed.get("description", caption[:180]),
        "isVerified": True,
        "deadlineExtended": bool(parsed.get("deadlineExtended", False)),
        "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
    }


def _fetch_via_apify(token: str, todays_clubs: list[dict[str, Any]], posts_per_club: int) -> list[dict[str, Any]]:
    """
    Uses Apify Free Tier ($5/mo credit, Gmail/GitHub login supported, no card).
    Uses onlyPostsNewerThan='14 days' with resultsLimit=6 so:
    - Pinned 2015/2023 posts NEVER consume quota or hide fresh announcements
    - Inactive clubs consume 0 dataset items
    - Active clubs' recent announcements (even if followed by 2-3 sponsor/story posts) are captured
    - Carousel childPosts (slide 2/3) are also passed to Gemini Vision for dates/prizes.
    """
    limit_per_club = max(posts_per_club, 6)
    print(
        f"[Apify Free] {len(todays_clubs)} kulüp taranıyor "
        f"(son 14 gün, kulüp başı maks {limit_per_club} yeni gönderi)..."
    )
    direct_urls = [f"https://www.instagram.com/{c['handle']}/" for c in todays_clubs]
    api_url = (
        "https://api.apify.com/v2/acts/apify~instagram-scraper/"
        f"run-sync-get-dataset-items?token={token}"
    )
    club_map = {c["handle"].lower(): c for c in todays_clubs}
    collected: list[dict[str, Any]] = []

    try:
        with httpx.Client(timeout=210.0) as client:
            res = client.post(
                api_url,
                json={
                    "directUrls": direct_urls,
                    "resultsType": "posts",
                    "resultsLimit": limit_per_club,
                    "onlyPostsNewerThan": "14 days",
                },
            )
            if res.status_code not in (200, 201):
                print(f"[Apify] HTTP {res.status_code}: {res.text[:250]}")
                return []
            items = res.json()
            if not isinstance(items, list):
                return []
            passed_filter = 0
            for item in items:
                handle = str(item.get("ownerUsername") or "").lower().lstrip("@")
                caption = str(item.get("caption") or "")
                post_url = str(item.get("url") or f"https://instagram.com/{handle}")
                image_url = item.get("displayUrl")
                extra_imgs: list[str] = []
                child_posts = item.get("childPosts")
                if isinstance(child_posts, list):
                    for cp in child_posts[:2]:
                        if isinstance(cp, dict) and cp.get("displayUrl"):
                            extra_imgs.append(str(cp["displayUrl"]))
                ts_raw = str(item.get("timestamp") or "")[:10] or None
                if passes_regex_pre_filter(caption):
                    passed_filter += 1
                ev = _process_raw_ig_record(
                    handle=handle,
                    caption=caption,
                    post_url=post_url,
                    image_url=image_url,
                    bio_url="",
                    club_map=club_map,
                    source_platform="instagram_brightdata",
                    published_at=ts_raw,
                    extra_image_urls=extra_imgs,
                )
                if ev:
                    collected.append(ev)
            print(
                f"[Apify Free] {len(items)} ham IG gönderisi çekildi -> "
                f"{passed_filter} aday VLM ile incelendi -> {len(collected)} gerçek yarışma çıkarıldı."
            )
    except Exception as exc:
        print(f"[Apify] Hata: {exc}")
    return collected


def _fetch_via_brightdata(token: str, todays_clubs: list[dict[str, Any]], posts_per_club: int) -> list[dict[str, Any]]:
    dataset_id = os.getenv("BRIGHTDATA_IG_DATASET_ID", "gd_lk5ns7kz21pck8jpis").strip()
    print(f"[BrightData] {len(todays_clubs)} kulüp x {posts_per_club} gönderi taranıyor...")
    payload = [
        {"url": f"https://www.instagram.com/{c['handle']}/", "num_of_posts": posts_per_club}
        for c in todays_clubs
    ]
    api_url = (
        f"https://api.brightdata.com/datasets/v3/scrape"
        f"?dataset_id={dataset_id}&format=json&include_errors=false"
    )
    club_map = {c["handle"].lower(): c for c in todays_clubs}
    collected: list[dict[str, Any]] = []

    try:
        with httpx.Client(timeout=120.0) as client:
            res = client.post(
                api_url,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json=payload,
            )
            if res.status_code not in (200, 202):
                print(f"[BrightData] HTTP {res.status_code}: {res.text[:250]}")
                return []
            records = res.json() if res.status_code == 200 else []
            if not isinstance(records, list):
                return []
            for rec in records:
                handle = str(rec.get("user_posted") or rec.get("account") or "").lower().lstrip("@")
                caption = str(rec.get("description") or rec.get("caption") or "")
                post_url = str(rec.get("url") or f"https://instagram.com/{handle}")
                image_url = rec.get("photos", [None])[0] if isinstance(rec.get("photos"), list) else rec.get("thumbnail")
                bio_url = str(rec.get("external_url") or "")
                ts_raw = str(rec.get("date_posted") or rec.get("timestamp") or "")[:10] or None
                ev = _process_raw_ig_record(
                    handle=handle,
                    caption=caption,
                    post_url=post_url,
                    image_url=image_url,
                    bio_url=bio_url,
                    club_map=club_map,
                    source_platform="instagram_brightdata",
                    published_at=ts_raw,
                )
                if ev:
                    collected.append(ev)
    except Exception as exc:
        print(f"[BrightData] Hata: {exc}")
    return collected


def _fetch_via_serper_discovery(api_key: str) -> list[dict[str, Any]]:
    """
    Gmail-friendly Serper.dev Free Tier (2,500 free Google queries, no card).
    Discovers fresh Turkish Instagram, Coderspace, Techcareer & Kommunity competitions.
    """
    queries = [
        ('site:instagram.com/p/ ("hackathon" OR "ideathon") ("başvuru" OR "ödül") ("türkiye" OR "istanbul" OR "ankara" OR "gaziantep" OR "izmir")', "instagram_brightdata", "Instagram Keşif"),
        ('site:instagram.com/p/ ("game jam" OR "ctf") ("başvuru" OR "kayıt") ("türkiye" OR "üniversite")', "instagram_brightdata", "Instagram Keşif"),
        ('(site:coderspace.io OR site:techcareer.net OR site:kommunity.com) ("hackathon" OR "ideathon" OR "datathon") "başvur"', "coderspace", "TR Platform Keşfi"),
    ]
    collected: list[dict[str, Any]] = []
    try:
        with httpx.Client(timeout=20.0) as client:
            for q, platform, handle_label in queries:
                res = client.post(
                    "https://google.serper.dev/search",
                    headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
                    json={"q": q, "gl": "tr", "hl": "tr", "tbs": "qdr:m", "num": 8},
                )
                if res.status_code != 200:
                    print(f"[Serper] HTTP {res.status_code}: {res.text[:150]}")
                    continue
                organic = res.json().get("organic", [])
                print(f"[Serper] '{handle_label}' -> {len(organic)} Google sonucu bulundu.")
                for item in organic:
                    title = str(item.get("title") or "")
                    snippet = str(item.get("snippet") or "")
                    link = str(item.get("link") or "")
                    # Verify real page content & canonical URL (prevents SERP snippet mismatch & redirect URLs)
                    ctx = fetch_page_context(link, fallback_text=f"{title}\n{snippet}")
                    final_link = ctx["final_url"]
                    url_ok, url_reason = is_valid_event_url(final_link)
                    if not url_ok:
                        print(f"[Serper RED] Geçersiz URL ({url_reason}): {final_link[:80]}")
                        continue
                    text = ctx["text"]
                    if not passes_regex_pre_filter(text):
                        continue
                    parsed = parse_with_gemini_free(
                        caption=text,
                        default_city="Online",
                        published_at=ctx["published_at"],
                        source_url=final_link,
                    )
                    if not parsed or not parsed.get("applicationDeadline"):
                        continue
                    deadline = parsed["applicationDeadline"]
                    start_date = parsed.get("eventStartDate") or deadline
                    end_date = parsed.get("eventEndDate") or start_date
                    slug_id = re.sub(r"[^a-z0-9]+", "-", f"serp-{parsed['title'][:36]}".lower()).strip("-")
                    detected_platform = platform
                    if "techcareer.net" in final_link:
                        detected_platform = "techcareer"
                    elif "kommunity.com" in final_link:
                        detected_platform = "kommunity"
                    elif "coderspace.io" in final_link:
                        detected_platform = "coderspace"
                    collected.append(
                        {
                            "id": slug_id,
                            "title": parsed.get("title") or title[:65],
                            "organizer": parsed.get("organizer") or handle_label,
                            "type": parsed.get("type") or "hackathon",
                            "format": parsed.get("format") or "in_person",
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
                            "applyUrl": final_link,
                            "sourcePlatform": detected_platform,
                            "sourceHandle": handle_label,
                            "sourceUrl": final_link,
                            "description": parsed.get("description") or snippet[:180],
                            "isVerified": True,
                            "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                        }
                    )
    except Exception as exc:
        print(f"[Serper] Hata: {exc}")
    print(f"[Serper] Toplam {len(collected)} yeni gerçek yarışma ayrıştırıldı.")
    return collected


TURKISH_RELEVANCE_REGEX = re.compile(
    r"([ğüşöçıİĞÜŞÖÇ]|türkiye|üniversite|başvuru|kayıt|ödül|takım|"
    r"topluluğu|kulübü|teknopark|istanbul|ankara|izmir|gaziantep|kocaeli|bursa|eskişehir)",
    re.IGNORECASE,
)

ROTATING_HASHTAGS = [
    "hackathontürkiye",
    "ideathon",
    "gamejam",
    "datathon",
    "siberctf",
    "hackathon",
]


def _fetch_via_apify_hashtags(token: str) -> list[dict[str, Any]]:
    """
    Scan 2 rotating Turkish/competition hashtags per run via Apify Instagram Hashtag Scraper
    so events posted by university clubs NOT yet in instagram_clubs.json are still discovered.
    """
    day_idx = dt.datetime.now(dt.timezone.utc).timetuple().tm_yday
    tags = [
        ROTATING_HASHTAGS[(day_idx * 2) % len(ROTATING_HASHTAGS)],
        ROTATING_HASHTAGS[(day_idx * 2 + 1) % len(ROTATING_HASHTAGS)],
    ]
    print(f"[Apify Hashtag Radar] Etiketler taranıyor: {', '.join('#' + t for t in tags)}")
    api_url = (
        "https://api.apify.com/v2/acts/apify~instagram-hashtag-scraper/"
        f"run-sync-get-dataset-items?token={token}"
    )
    collected: list[dict[str, Any]] = []
    try:
        with httpx.Client(timeout=180.0) as client:
            res = client.post(
                api_url,
                json={
                    "hashtags": tags,
                    "resultsLimit": 10,
                },
            )
            if res.status_code not in (200, 201):
                print(f"[Apify Hashtag] HTTP {res.status_code}: {res.text[:200]}")
                return []
            items = res.json()
            if not isinstance(items, list):
                return []
            tr_candidates = 0
            for item in items:
                caption = str(item.get("caption") or "")
                if not TURKISH_RELEVANCE_REGEX.search(caption):
                    continue
                if not passes_regex_pre_filter(caption):
                    continue
                tr_candidates += 1
                handle = str(item.get("ownerUsername") or "instagram").lower().lstrip("@")
                post_url = str(item.get("url") or f"https://instagram.com/{handle}")
                image_url = item.get("displayUrl")
                extra_imgs: list[str] = []
                child_posts = item.get("childPosts")
                if isinstance(child_posts, list):
                    for cp in child_posts[:2]:
                        if isinstance(cp, dict) and cp.get("displayUrl"):
                            extra_imgs.append(str(cp["displayUrl"]))
                ts_raw = str(item.get("timestamp") or "")[:10] or None
                ev = _process_raw_ig_record(
                    handle=handle,
                    caption=caption,
                    post_url=post_url,
                    image_url=image_url,
                    bio_url="",
                    club_map={},
                    source_platform="instagram_brightdata",
                    published_at=ts_raw,
                    extra_image_urls=extra_imgs,
                )
                if ev:
                    collected.append(ev)
            print(
                f"[Apify Hashtag] {len(items)} gönderi -> {tr_candidates} TR adayı -> "
                f"{len(collected)} gerçek yarışma eklendi."
            )
    except Exception as exc:
        print(f"[Apify Hashtag] Hata: {exc}")
    return collected


def fetch_todays_clubs_via_brightdata() -> list[dict[str, Any]]:
    """
    Automatically picks the configured free Instagram provider:
    1. APIFY_API_TOKEN (Gmail/GitHub login, $5/mo free credit - RECOMMENDED)
    2. BRIGHTDATA_API_TOKEN (5,000 free records/mo, needs business/.edu.tr email)
    3. SERPER_API_KEY (Gmail login, 2,500 free queries for IG discovery)
    """
    apify_token = os.getenv("APIFY_API_TOKEN", "").strip()
    brightdata_token = os.getenv("BRIGHTDATA_API_TOKEN", "").strip()
    serper_key = os.getenv("SERPER_API_KEY", "").strip()

    todays_clubs, posts_per_club = _get_todays_clubs()
    results: list[dict[str, Any]] = []

    if apify_token:
        results.extend(_fetch_via_apify(apify_token, todays_clubs, posts_per_club))
        results.extend(_fetch_via_apify_hashtags(apify_token))
    elif brightdata_token:
        results.extend(_fetch_via_brightdata(brightdata_token, todays_clubs, posts_per_club))
    else:
        print("[IG] APIFY_API_TOKEN veya BRIGHTDATA_API_TOKEN tanımlı değil; kulüp taraması atlandı.")

    if serper_key:
        results.extend(_fetch_via_serper_discovery(serper_key))

    return results
