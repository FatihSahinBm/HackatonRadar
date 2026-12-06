"""
Multi-Provider $0/month Instagram Collector with Bright Data Delta-Gating:
1. Bright Data Free Tier (5,000 free profile records/mo, no credit card):
   Scans clubs' profile metadata (posts_count + external_url) and identifies ONLY
   the clubs whose posts_count increased since the last run (delta-gating).
   Also refreshes clubs' bioUrl automatically for Link-in-Bio watcher!
2. Apify Free Tier ($5/mo credit ≈ 1,850 IG posts/mo):
   - When Bright Data token is present: ONLY fetches the delta-gated clubs (3.7x capacity!)
   - When Bright Data token is absent: uses budget-safe 3-day rotation with
     onlyPostsNewerThan='4 days' & resultsLimit=4 (keeps monthly spend safely under $5!).
3. Serper.dev Free Tier (2,500 free Google queries): Turkish IG & platform discovery.
4. Automatic @mention & collab handle harvesting into discovered_clubs_queue.json.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import time
from pathlib import Path
from typing import Any

import httpx
from bs4 import BeautifulSoup

from form_probe import fetch_via_jina_reader, probe_registration_url
from vlm_parser import (
    fetch_page_context,
    is_valid_event_url,
    parse_with_gemini_free,
    passes_regex_pre_filter,
)

DATA_DIR = Path(__file__).resolve().parent.parent / "src" / "data"
CLUBS_FILE = DATA_DIR / "instagram_clubs.json"
DISCOVERED_QUEUE_FILE = DATA_DIR / "discovered_clubs_queue.json"

APPLY_DOMAINS = (
    "docs.google.com/forms",
    "forms.gle",
    "typeform.com",
    "tally.so",
    "jotform.com",
    "lu.ma",
    "luma.com",
    "kommunity.com",
    "eventbrite.com",
    "coderspace.io",
    "techcareer.net",
)

CLUB_HANDLE_SIGNAL_RE = re.compile(
    r"(ieee|gdg|gdsc|hsd|acm|siber|cyber|yazilim|bilisim|game|oyun|tech|ai|yz|"
    r"datathon|hackathon|toplulug|kulub|teknopark|girisim|blockchain|ceng|compec|skylab)",
    re.IGNORECASE,
)


def _record_discovered_handles(handles: set[str], known_handles: set[str]) -> None:
    """Persist newly spotted Turkish tech club @mentions / collabs for weekly discovery."""
    candidates = [
        h for h in handles
        if h and len(h) >= 4 and h not in known_handles and CLUB_HANDLE_SIGNAL_RE.search(h)
    ]
    if not candidates:
        return
    queue: dict[str, Any] = {"updatedAt": "", "candidates": {}}
    if DISCOVERED_QUEUE_FILE.exists():
        try:
            queue = json.loads(DISCOVERED_QUEUE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    cmap: dict[str, Any] = queue.setdefault("candidates", {})
    today_iso = dt.date.today().isoformat()
    for h in candidates:
        entry = cmap.get(h, {"handle": h, "mentions": 0, "firstSeen": today_iso})
        entry["mentions"] = int(entry.get("mentions", 0)) + 1
        entry["lastSeen"] = today_iso
        cmap[h] = entry
    queue["updatedAt"] = dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    DISCOVERED_QUEUE_FILE.write_text(json.dumps(queue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _extract_collab_and_mentions(item: dict[str, Any], caption: str) -> set[str]:
    found: set[str] = set()
    for m in re.findall(r"@([a-zA-Z0-9._]{4,30})", caption or ""):
        found.add(m.lower().strip("."))
    for key in ("coauthorProducers", "coauthor_producers", "taggedUsers"):
        arr = item.get(key)
        if isinstance(arr, list):
            for u in arr:
                if isinstance(u, dict) and u.get("username"):
                    found.add(str(u["username"]).lower().lstrip("@"))
    return found


def resolve_bio_apply_link(bio_url: str) -> str:
    """Resolve a club's Linktree / Taplink / website (with Jina Reader fallback) to find active form URL."""
    if not bio_url:
        return ""
    if any(dom in bio_url.lower() for dom in APPLY_DOMAINS):
        return bio_url
    try:
        with httpx.Client(timeout=14.0, follow_redirects=True) as client:
            candidates: list[tuple[int, str]] = []
            use_jina = any(d in bio_url.lower() for d in ("linktr.ee", "beacons.ai"))
            if not use_jina:
                res = client.get(bio_url, headers={"User-Agent": "Mozilla/5.0 HackRadarTR/1.0"})
                if res.status_code == 200 and "just a moment" not in res.text.lower():
                    soup = BeautifulSoup(res.text, "html.parser")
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
            if not candidates:
                md = fetch_via_jina_reader(bio_url, client)
                for m in re.finditer(r"\[([^\]]{2,140})\]\((https?://[^\s\)]+)\)", md):
                    label, href = m.group(1).lower(), m.group(2).strip()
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


def _load_clubs_config() -> dict[str, Any]:
    return json.loads(CLUBS_FILE.read_text(encoding="utf-8"))


def _save_clubs_config(cfg: dict[str, Any]) -> None:
    CLUBS_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _get_todays_clubs(cfg: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
    clubs = cfg["clubs"]
    rotation_groups = int(cfg.get("rotation_groups", 3))
    posts_per_club = int(cfg.get("posts_per_club", 4))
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
    effective_bio = bio_url or str(club_meta.get("bioUrl") or "")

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
    if parsed.get("requiresBioLink") and effective_bio:
        resolved = resolve_bio_apply_link(effective_bio)
        if resolved and is_valid_event_url(resolved)[0]:
            probe = probe_registration_url(resolved)
            if probe.status == "CLOSED":
                print(f"[IG FormProbe RED] @{handle} bio formu kapalı -> gönderi reddedildi: {resolved[:65]}")
                return None
            apply_url = probe.final_url or resolved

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


def _trigger_brightdata_snapshot(
    client: httpx.Client,
    token: str,
    dataset_id: str,
    payload: list[dict[str, Any]],
    max_wait_sec: int = 180,
) -> list[dict[str, Any]] | None:
    """
    Use Bright Data's Free-Tier-compatible async flow:
    POST /datasets/v3/trigger -> poll /datasets/v3/progress/{id} -> GET /datasets/v3/snapshot/{id}?format=json.
    (The sync /scrape endpoint returns HTTP 400 on Free Tier accounts, whereas /trigger works cleanly!)
    """
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    trigger_url = (
        f"https://api.brightdata.com/datasets/v3/trigger"
        f"?dataset_id={dataset_id}&include_errors=false"
    )
    res = client.post(trigger_url, headers=headers, json=payload, timeout=45.0)
    if res.status_code not in (200, 201, 202):
        print(f"[BrightData Trigger] HTTP {res.status_code}: {res.text[:220]}")
        return None

    data = res.json()
    snapshot_id = data.get("snapshot_id") if isinstance(data, dict) else None
    if not snapshot_id:
        return data if isinstance(data, list) else None

    print(f"[BrightData] Snapshot oluşturuldu: {snapshot_id} ({len(payload)} profil) — bekleniyor...")
    deadline_t = time.monotonic() + max_wait_sec
    while time.monotonic() < deadline_t:
        prog = client.get(
            f"https://api.brightdata.com/datasets/v3/progress/{snapshot_id}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=15.0,
        )
        if prog.status_code == 200:
            status = str(prog.json().get("status") or "").lower()
            if status == "ready":
                break
            if status in ("failed", "canceled", "cancelled"):
                print(f"[BrightData] Snapshot başarısız: {prog.text[:200]}")
                return None
        time.sleep(4)
    else:
        print(f"[BrightData] Snapshot zaman aşımı ({max_wait_sec}s): {snapshot_id}")
        return None

    snap = client.get(
        f"https://api.brightdata.com/datasets/v3/snapshot/{snapshot_id}?format=json",
        headers={"Authorization": f"Bearer {token}"},
        timeout=60.0,
    )
    if snap.status_code != 200:
        print(f"[BrightData Snapshot] HTTP {snap.status_code}: {snap.text[:200]}")
        return None
    records = snap.json()
    return records if isinstance(records, list) else None


def _fetch_via_brightdata_profiles(
    token: str,
    cfg: dict[str, Any],
    known_handles: set[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]] | None:
    """
    Phase 3 Bright Data Free Tier Engine (5,000 free profile records/month, no card).
    Each profile record (gd_l1vikfch901nx3by4) returns:
      - posts_count, external_url, biography, followers
      - posts[] array containing the club's 12 latest posts (caption, datetime, image_url, url)!
    Budget math: 75 clubs x 2 runs/day x 30 days = 4,500 records/mo (< 5,000 FREE/mo!).
    When >80 clubs, scans A-tier daily + B-tier every 2 days to stay strictly <= 160/day.
    Returns (extracted_events, delta_clubs_for_apify_carousel) or None on API failure.
    """
    dataset_id = os.getenv("BRIGHTDATA_IG_PROFILE_DATASET_ID", "gd_l1vikfch901nx3by4").strip()
    day_num = dt.datetime.now(dt.timezone.utc).timetuple().tm_yday
    clubs = cfg.get("clubs", [])
    if len(clubs) <= 80:
        target_clubs = list(clubs)
    else:
        target_clubs = [
            c for idx, c in enumerate(clubs)
            if str(c.get("tier") or "B").upper() == "A" or (idx % 2 == day_num % 2)
        ][:80]

    if not target_clubs:
        return [], []

    print(f"[BrightData Profiles] {len(target_clubs)} kulüp profili + son 12 gönderi çekiliyor...")
    payload = [{"url": f"https://www.instagram.com/{c['handle']}/"} for c in target_clubs]
    club_by_handle = {c["handle"].lower(): c for c in clubs}
    collected: list[dict[str, Any]] = []
    delta_clubs: list[dict[str, Any]] = []
    discovered_handles: set[str] = set()
    updated_meta = False
    today = dt.date.today()

    try:
        with httpx.Client(timeout=180.0) as client:
            records = _trigger_brightdata_snapshot(client, token, dataset_id, payload)
            if records is None:
                return None

            recent_posts_checked = 0
            candidates_passed = 0
            for rec in records:
                handle = str(rec.get("account") or rec.get("username") or "").lower().lstrip("@")
                if handle not in club_by_handle:
                    continue
                club = club_by_handle[handle]
                new_posts_cnt = int(rec.get("posts_count") or rec.get("media_count") or 0)
                old_posts_cnt = int(club.get("postsCount") or 0)
                new_bio = str(rec.get("external_url") or "").strip()

                if new_bio and new_bio != club.get("bioUrl"):
                    club["bioUrl"] = new_bio
                    updated_meta = True

                posts_increased = new_posts_cnt > old_posts_cnt and old_posts_cnt > 0
                if new_posts_cnt > 0 and new_posts_cnt != old_posts_cnt:
                    club["postsCount"] = new_posts_cnt
                    updated_meta = True

                embedded_posts = rec.get("posts") or []
                newest_date_str = str(club.get("lastPostDate") or "")
                found_in_embedded = False

                for p in embedded_posts:
                    if not isinstance(p, dict):
                        continue
                    caption = str(p.get("caption") or "")
                    post_url = str(p.get("url") or f"https://www.instagram.com/{handle}/")
                    image_url = p.get("image_url") or p.get("thumbnail")
                    ts_raw = str(p.get("datetime") or p.get("timestamp") or "")[:10] or None

                    if ts_raw and ts_raw > newest_date_str:
                        newest_date_str = ts_raw

                    discovered_handles.update(_extract_collab_and_mentions(p, caption))

                    # Skip pinned/old posts older than 14 days
                    if ts_raw:
                        try:
                            if (today - dt.date.fromisoformat(ts_raw)).days > 14:
                                continue
                        except ValueError:
                            pass

                    recent_posts_checked += 1
                    if not passes_regex_pre_filter(caption):
                        continue

                    candidates_passed += 1
                    ev = _process_raw_ig_record(
                        handle=handle,
                        caption=caption,
                        post_url=post_url,
                        image_url=image_url,
                        bio_url=new_bio or str(club.get("bioUrl") or ""),
                        club_map=club_by_handle,
                        source_platform="instagram_brightdata",
                        published_at=ts_raw,
                    )
                    if ev:
                        collected.append(ev)
                        found_in_embedded = True

                if newest_date_str and newest_date_str != club.get("lastPostDate"):
                    club["lastPostDate"] = newest_date_str
                    try:
                        club["tier"] = "A" if (today - dt.date.fromisoformat(newest_date_str)).days <= 45 else "B"
                    except ValueError:
                        pass
                    updated_meta = True

                # Only ask Apify to inspect carousel slides if posts_count increased & embedded single image wasn't enough
                if posts_increased and not found_in_embedded:
                    has_recent_carousel = any(
                        isinstance(p, dict)
                        and str(p.get("content_type") or "").lower() == "carousel"
                        and passes_regex_pre_filter(str(p.get("caption") or ""))
                        for p in embedded_posts
                    )
                    if has_recent_carousel:
                        delta_clubs.append(club)

        if updated_meta:
            _save_clubs_config(cfg)
        if discovered_handles:
            _record_discovered_handles(discovered_handles, known_handles)

        print(
            f"[BrightData Profiles] {len(records)} profil -> {recent_posts_checked} son 14 gün gönderisi -> "
            f"{candidates_passed} aday VLM ile incelendi -> {len(collected)} yarışma bulundu "
            f"({len(delta_clubs)} karusel Apify'a devredildi)."
        )
        return collected, delta_clubs
    except Exception as exc:
        print(f"[BrightData Profiles] Hata: {exc}")
        return None


def _fetch_via_apify(
    token: str,
    target_clubs: list[dict[str, Any]],
    posts_per_club: int,
    newer_than: str = "4 days",
    known_handles: set[str] | None = None,
) -> list[dict[str, Any]]:
    """
    Uses Apify Free Tier ($5/mo credit ≈ 1,850 results/mo, no card).
    - Default window tightened to '4 days' & limit=4 (prevents mid-month $5 budget exhaustion!).
    - When called via Bright Data delta-gating, only scrapes clubs that posted new content.
    - Also harvests @mentions & coauthor handles for Phase 3 automatic club discovery.
    """
    if not target_clubs:
        return []
    limit_per_club = max(2, min(posts_per_club, 5))
    print(
        f"[Apify Free] {len(target_clubs)} kulüp taranıyor "
        f"(son {newer_than}, kulüp başı maks {limit_per_club} gönderi)..."
    )
    direct_urls = [f"https://www.instagram.com/{c['handle']}/" for c in target_clubs]
    api_url = (
        "https://api.apify.com/v2/acts/apify~instagram-scraper/"
        f"run-sync-get-dataset-items?token={token}"
    )
    club_map = {c["handle"].lower(): c for c in target_clubs}
    collected: list[dict[str, Any]] = []
    discovered_handles: set[str] = set()

    try:
        with httpx.Client(timeout=210.0) as client:
            res = client.post(
                api_url,
                json={
                    "directUrls": direct_urls,
                    "resultsType": "posts",
                    "resultsLimit": limit_per_club,
                    "onlyPostsNewerThan": newer_than,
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

                # Harvest @mentions & collab accounts for weekly club expansion
                discovered_handles.update(_extract_collab_and_mentions(item, caption))

                if passes_regex_pre_filter(caption):
                    passed_filter += 1
                ev = _process_raw_ig_record(
                    handle=handle,
                    caption=caption,
                    post_url=post_url,
                    image_url=image_url,
                    bio_url=str(club_map.get(handle, {}).get("bioUrl") or ""),
                    club_map=club_map,
                    source_platform="instagram_brightdata",
                    published_at=ts_raw,
                    extra_image_urls=extra_imgs,
                )
                if ev:
                    collected.append(ev)

            if discovered_handles and known_handles is not None:
                _record_discovered_handles(discovered_handles, known_handles)

            print(
                f"[Apify Free] {len(items)} ham IG gönderisi çekildi -> "
                f"{passed_filter} aday VLM ile incelendi -> {len(collected)} gerçek yarışma çıkarıldı."
            )
    except Exception as exc:
        print(f"[Apify] Hata: {exc}")
    return collected


def _fetch_via_brightdata_posts(
    token: str,
    todays_clubs: list[dict[str, Any]],
    posts_per_club: int,
    known_handles: set[str],
) -> list[dict[str, Any]]:
    """Fallback when ONLY Bright Data token is configured (without Apify)."""
    dataset_id = os.getenv("BRIGHTDATA_IG_DATASET_ID", "gd_lk5ns7kz21pck8jpis").strip()
    print(f"[BrightData Posts] {len(todays_clubs)} kulüp x {posts_per_club} gönderi taranıyor...")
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
    discovered_handles: set[str] = set()

    try:
        with httpx.Client(timeout=120.0) as client:
            res = client.post(
                api_url,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json=payload,
            )
            if res.status_code not in (200, 202):
                print(f"[BrightData Posts] HTTP {res.status_code}: {res.text[:250]}")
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
                discovered_handles.update(_extract_collab_and_mentions(rec, caption))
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
        if discovered_handles:
            _record_discovered_handles(discovered_handles, known_handles)
    except Exception as exc:
        print(f"[BrightData Posts] Hata: {exc}")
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
                    ctx = fetch_page_context(link, fallback_text=f"{title}\n{snippet}")
                    final_link = ctx["final_url"]
                    url_ok, url_reason = is_valid_event_url(final_link)
                    if not url_ok:
                        print(f"[Serper RED] Geçersiz URL ({url_reason}): {final_link[:80]}")
                        continue
                    probe = probe_registration_url(final_link, client=client)
                    if probe.status == "CLOSED":
                        print(f"[Serper FormProbe RED] Kapalı sayfa atlandı: {final_link[:70]}")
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


def _fetch_via_apify_hashtags(token: str, known_handles: set[str]) -> list[dict[str, Any]]:
    """
    Scan 1 rotating Turkish competition hashtag per run (budget-safe: 8 items/day ≈ 240/mo)
    to discover unknown university clubs & competitions.
    """
    day_idx = dt.datetime.now(dt.timezone.utc).timetuple().tm_yday
    tag = ROTATING_HASHTAGS[day_idx % len(ROTATING_HASHTAGS)]
    print(f"[Apify Hashtag Radar] Etiket taranıyor: #{tag}")
    api_url = (
        "https://api.apify.com/v2/acts/apify~instagram-hashtag-scraper/"
        f"run-sync-get-dataset-items?token={token}"
    )
    collected: list[dict[str, Any]] = []
    discovered_handles: set[str] = set()
    try:
        with httpx.Client(timeout=180.0) as client:
            res = client.post(
                api_url,
                json={"hashtags": [tag], "resultsLimit": 8},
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
                handle = str(item.get("ownerUsername") or "").lower().lstrip("@")
                if handle:
                    discovered_handles.add(handle)
                discovered_handles.update(_extract_collab_and_mentions(item, caption))
                if not passes_regex_pre_filter(caption):
                    continue
                tr_candidates += 1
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
                    handle=handle or "instagram",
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
            if discovered_handles:
                _record_discovered_handles(discovered_handles, known_handles)
            print(
                f"[Apify Hashtag] #{tag}: {len(items)} gönderi -> {tr_candidates} TR adayı -> "
                f"{len(collected)} gerçek yarışma eklendi."
            )
    except Exception as exc:
        print(f"[Apify Hashtag] Hata: {exc}")
    return collected


def fetch_todays_clubs_via_brightdata() -> list[dict[str, Any]]:
    """
    Hybrid $0/month Instagram Engine:
    - Best Mode (BRIGHTDATA_API_TOKEN + APIFY_API_TOKEN):
      Bright Data scans up to 155 profiles/day (5,000 free/mo) -> ONLY delta-changed clubs
      go to Apify ($5/mo free) -> 3.7x capacity, zero wasted Apify credits!
    - Apify-Only Mode:
      Budget-safe 3-day rotation with onlyPostsNewerThan='4 days' & limit=4 (~50 items/day <= 1,850/mo).
    - BrightData-Only Mode:
      Direct Bright Data Posts dataset on today's rotation group.
    - Plus Serper.dev Turkish IG & platform discovery whenever SERPER_API_KEY is present.
    """
    apify_token = os.getenv("APIFY_API_TOKEN", "").strip()
    brightdata_token = os.getenv("BRIGHTDATA_API_TOKEN", "").strip()
    serper_key = os.getenv("SERPER_API_KEY", "").strip()

    cfg = _load_clubs_config()
    known_handles = {c["handle"].lower() for c in cfg.get("clubs", [])}
    todays_clubs, posts_per_club = _get_todays_clubs(cfg)
    results: list[dict[str, Any]] = []

    if brightdata_token:
        bd_res = _fetch_via_brightdata_profiles(brightdata_token, cfg, known_handles)
        if bd_res is not None:
            bd_events, carousel_delta_clubs = bd_res
            results.extend(bd_events)
            if apify_token:
                if carousel_delta_clubs:
                    results.extend(
                        _fetch_via_apify(
                            apify_token,
                            carousel_delta_clubs,
                            posts_per_club=3,
                            newer_than="4 days",
                            known_handles=known_handles,
                        )
                    )
                else:
                    print("[Delta-Gating] Bright Data tüm gönderileri okudu -> Apify profil kotası 0 harcandı!")
                results.extend(_fetch_via_apify_hashtags(apify_token, known_handles))
        elif apify_token:
            # Graceful fallback if Bright Data temporarily fails
            results.extend(
                _fetch_via_apify(apify_token, todays_clubs, posts_per_club, "4 days", known_handles)
            )
            results.extend(_fetch_via_apify_hashtags(apify_token, known_handles))
    elif apify_token:
        results.extend(
            _fetch_via_apify(apify_token, todays_clubs, posts_per_club, "4 days", known_handles)
        )
        results.extend(_fetch_via_apify_hashtags(apify_token, known_handles))
    else:
        print("[IG] APIFY_API_TOKEN veya BRIGHTDATA_API_TOKEN tanımlı değil; kulüp taraması atlandı.")

    if serper_key:
        results.extend(_fetch_via_serper_discovery(serper_key))

    return results
