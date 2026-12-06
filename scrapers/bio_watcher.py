"""
Link-in-Bio Diff Watcher ($0/month, Zero Instagram Requests!).

Monitors Turkish student clubs' bio pages (Linktree, Taplink, Beacons, Google Forms,
Luma, Kommunity, club websites) WITHOUT touching Instagram servers:
- Tier 1: Direct httpx GET (0 external quota) for Taplink, Google Forms, Luma, club sites.
- Tier 2: Jina Reader (https://r.jina.ai/{url}, 20 RPM keyless or 500 RPM with JINA_API_KEY)
          for Cloudflare-protected Linktree & Beacons pages.

Compares extracted links against src/data/bio_snapshots.json.
Whenever a NEW competition/registration link appears:
1. Verifies it live with FormProbe (drops CLOSED forms immediately).
2. Extracts structured event metadata via Luma API or Gemini Flash-Lite.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from form_probe import fetch_via_jina_reader, probe_registration_url
from vlm_parser import (
    HARD_NON_OPEN_PATTERNS,
    fetch_page_context,
    is_valid_event_url,
    parse_with_gemini_free,
    passes_regex_pre_filter,
)

DATA_DIR = Path(__file__).resolve().parent.parent / "src" / "data"
CLUBS_FILE = DATA_DIR / "instagram_clubs.json"
BIO_SNAPSHOTS_FILE = DATA_DIR / "bio_snapshots.json"

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8",
}

CLOUDFLARE_BIO_DOMAINS = (
    "linktr.ee",
    "beacons.ai",
    "bio.site",
    "lnk.bio",
)

FORM_OR_EVENT_DOMAINS = (
    "docs.google.com/forms",
    "forms.gle/",
    "lu.ma/",
    "luma.com/",
    "typeform.com/to/",
    "tally.so/r/",
    "jotform.com/",
    "kommunity.com/",
    "forms.office.com",
    "forms.cloud.microsoft",
    "coderspace.io/",
    "techcareer.net/",
    "itch.io/jam/",
    "devpost.com",
    "ctftime.org/event/",
)

IGNORED_SOCIAL_DOMAINS = (
    "instagram.com",
    "twitter.com",
    "x.com",
    "linkedin.com",
    "youtube.com",
    "youtu.be",
    "tiktok.com",
    "facebook.com",
    "spotify.com",
    "discord.gg",
    "discord.com",
    "whatsapp.com",
    "chat.whatsapp.com",
    "t.me",
    "github.com",
    "medium.com",
    "linktr.ee",
    "cookiepedia",
    "privacy",
)

STRICT_COMPETITION_RE = re.compile(
    r"(hackathon|game\s*jam|gamejam|ideathon|datathon|ctf|capture\s+the\s+flag|buildathon|yarışma|yarisma)",
    re.IGNORECASE,
)

COMPETITION_LINK_RE = re.compile(
    r"(hackathon|game\s*jam|gamejam|ideathon|datathon|ctf|capture\s+the\s+flag|"
    r"yarışma|yarisma|buildathon|maraton|challenge)",
    re.IGNORECASE,
)

# Direct bio links that are ALREADY a registration form or event page themselves
DIRECT_EVENT_BIO_DOMAINS = (
    "docs.google.com/forms",
    "forms.gle/",
    "lu.ma/",
    "luma.com/",
    "typeform.com/to/",
    "tally.so/r/",
    "jotform.com/",
    "kommunity.com/",
    "forms.office.com",
    "forms.cloud.microsoft",
)


def _normalize_link(href: str) -> str:
    try:
        p = urlparse(href.strip())
        # Strip tracking query params except form/id params
        clean = f"{p.scheme}://{p.netloc.lower()}{p.path.rstrip('/')}"
        if p.query and any(k in p.netloc.lower() for k in ("google.com", "office.com", "microsoft")):
            clean += f"?{p.query}"
        return clean
    except Exception:
        return href.strip()


def _extract_links_from_markdown(md: str) -> list[tuple[str, str]]:
    """Extract (label, url) pairs from Jina Reader Markdown output."""
    links: list[tuple[str, str]] = []
    seen: set[str] = set()
    # Match Markdown links: [Label](https://...)
    for m in re.finditer(r"\[([^\]]{2,140})\]\((https?://[^\s\)]+)\)", md):
        label = re.sub(r"\s+", " ", m.group(1)).strip()
        href = m.group(2).strip().rstrip(".,;)")
        low = href.lower()
        if any(ign in low for ign in IGNORED_SOCIAL_DOMAINS):
            continue
        if any(ext in low for ext in (".png", ".jpg", ".jpeg", ".svg", ".webp", ".ico", ".css", ".js")):
            continue
        norm = _normalize_link(href)
        if norm not in seen:
            seen.add(norm)
            links.append((label, href))
    return links


def _extract_links_from_html(html: str, base_url: str) -> list[tuple[str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    links: list[tuple[str, str]] = []
    seen: set[str] = set()
    for a in soup.select("a[href]"):
        raw = str(a.get("href") or "").strip()
        if not raw or raw.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        href = urljoin(base_url, raw)
        low = href.lower()
        if any(ign in low for ign in IGNORED_SOCIAL_DOMAINS):
            continue
        label = a.get_text(" ", strip=True)[:120]
        norm = _normalize_link(href)
        if norm not in seen:
            seen.add(norm)
            links.append((label, href))
    return links


def _fetch_bio_links(bio_url: str, client: httpx.Client) -> list[tuple[str, str]]:
    """2-tier fetch: Direct HTTP -> Jina Reader fallback (or direct Jina for Cloudflare Linktree)."""
    low = bio_url.lower()
    if any(dom in low for dom in DIRECT_EVENT_BIO_DOMAINS):
        return [("Bio Başvuru Bağlantısı", bio_url)]

    use_jina_first = any(dom in low for dom in CLOUDFLARE_BIO_DOMAINS)
    if not use_jina_first:
        try:
            res = client.get(bio_url, headers=HTTP_HEADERS, follow_redirects=True, timeout=12.0)
            if res.status_code == 200 and "just a moment" not in res.text.lower():
                extracted = _extract_links_from_html(res.text, str(res.url))
                if extracted:
                    return extracted
        except Exception:
            pass

    # Tier 2: Jina Reader (free 20 RPM keyless; brief throttle to stay polite)
    md = fetch_via_jina_reader(bio_url, client, timeout=10.0)
    time.sleep(0.2)
    if md:
        return _extract_links_from_markdown(md)
    return []


def _is_candidate_competition_link(label: str, href: str) -> bool:
    low_href = href.lower()
    is_form_domain = any(dom in low_href for dom in FORM_OR_EVENT_DOMAINS)
    has_comp_label = bool(COMPETITION_LINK_RE.search(f"{label} {href}"))
    if HARD_NON_OPEN_PATTERNS.search(label):
        return False
    # Strongly relevant: either explicit competition keyword OR a direct form/event link with a non-generic label
    if has_comp_label:
        return True
    if is_form_domain and any(
        k in label.lower() for k in ("hackathon", "jam", "ideathon", "datathon", "ctf", "yarış", "yaris", "maraton", "challenge")
    ):
        return True
    return False


def _load_snapshots() -> dict[str, Any]:
    if BIO_SNAPSHOTS_FILE.exists():
        try:
            return json.loads(BIO_SNAPSHOTS_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"updatedAt": "", "clubs": {}}


def _save_snapshots(data: dict[str, Any]) -> None:
    data["updatedAt"] = dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    BIO_SNAPSHOTS_FILE.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def watch_clubs_link_in_bio(
    tier_filter: str | None = None,
    max_clubs: int = 30,
    max_duration_sec: float = 55.0,
    max_llm_calls: int = 8,
) -> list[dict[str, Any]]:
    """
    Poll clubs' bioUrl pages, diff against bio_snapshots.json, verify new competition
    links via FormProbe, and parse open registrations into HackathonEvent dicts.

    - tier_filter='A' -> hourly fast mode (most active clubs + linktree/form bios)
    - tier_filter=None -> deep mode (all clubs with link-in-bio / form / event bios)
    """
    if not CLUBS_FILE.exists():
        return []

    cfg = json.loads(CLUBS_FILE.read_text(encoding="utf-8"))
    clubs = cfg.get("clubs", [])
    snapshots = _load_snapshots()
    snap_clubs: dict[str, Any] = snapshots.setdefault("clubs", {})

    # Prioritize Linktree / Taplink / direct Form / Luma / Kommunity bio URLs
    target_clubs: list[dict[str, Any]] = []
    for c in clubs:
        bio_url = str(c.get("bioUrl") or "").strip()
        if not bio_url.startswith(("http://", "https://")):
            continue
        if tier_filter and str(c.get("tier") or "B").upper() != tier_filter.upper():
            continue
        low = bio_url.lower()
        is_high_signal_bio = any(
            d in low for d in (*CLOUDFLARE_BIO_DOMAINS, "taplink", "carrd.co", "bento.me", *DIRECT_EVENT_BIO_DOMAINS)
        )
        if tier_filter == "A" and not is_high_signal_bio:
            continue
        target_clubs.append(c)

    target_clubs = target_clubs[:max_clubs]
    print(f"[Link-in-Bio] {len(target_clubs)} kulübün bio bağlantısı kontrol ediliyor (tier={tier_filter or 'ALL'})...")

    collected: list[dict[str, Any]] = []
    new_links_total = 0
    probed_open = 0
    llm_calls = 0
    started_at = time.monotonic()

    with httpx.Client(timeout=12.0, follow_redirects=True) as client:
        for club in target_clubs:
            if time.monotonic() - started_at > max_duration_sec:
                print(f"[Link-in-Bio] Zaman bütçesine ({max_duration_sec:.0f}s) ulaşıldı; kalan kulüpler sonraki tura bırakıldı.")
                break
            handle = str(club["handle"]).lower()
            bio_url = str(club["bioUrl"]).strip()
            city = str(club.get("city") or "Online")
            uni = str(club.get("university") or f"@{handle}")

            current_links = _fetch_bio_links(bio_url, client)
            if not current_links:
                continue

            prev_entry = snap_clubs.get(handle)
            prev_norms = set(prev_entry.get("links", [])) if isinstance(prev_entry, dict) else set()
            is_cold_start = prev_entry is None

            current_norms = [_normalize_link(href) for _, href in current_links]
            snap_clubs[handle] = {
                "bioUrl": bio_url,
                "checkedAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                "links": current_norms[:40],
            }

            # On incremental runs examine only NEW links; on cold start inspect explicit competition links only
            links_to_check: list[tuple[str, str]] = []
            for label, href in current_links:
                norm = _normalize_link(href)
                if not is_cold_start and norm in prev_norms:
                    continue
                if is_cold_start:
                    if STRICT_COMPETITION_RE.search(f"{label} {href}") and not HARD_NON_OPEN_PATTERNS.search(label):
                        links_to_check.append((label, href))
                elif _is_candidate_competition_link(label, href):
                    links_to_check.append((label, href))

            new_links_total += len(links_to_check)
            for label, href in links_to_check[:2]:
                if llm_calls >= max_llm_calls or (time.monotonic() - started_at > max_duration_sec):
                    break
                probe = probe_registration_url(href, client=client)
                if probe.status == "CLOSED":
                    print(f"[Bio FormProbe RED] @{handle} kapalı form atlandı: {label[:40]} -> {href[:60]}")
                    continue

                final_url = probe.final_url or href
                ok_url, _ = is_valid_event_url(final_url)
                if not ok_url:
                    continue

                if probe.status == "OPEN":
                    probed_open += 1

                # Fetch context for Gemini extraction
                ctx = fetch_page_context(final_url, fallback_text=f"{uni} (@{handle})\n{label}\n{probe.text_hint}")
                combined_text = (
                    f"Organizatör: {uni} (@{handle}, Şehir: {city})\n"
                    f"Bio Link Başlığı: {label}\n"
                    f"Form Durumu: {probe.status} ({probe.reason})\n"
                    f"{probe.text_hint}\n{ctx['text']}"
                ).strip()

                if not passes_regex_pre_filter(combined_text):
                    continue

                llm_calls += 1
                parsed = parse_with_gemini_free(
                    caption=combined_text,
                    default_city=city,
                    published_at=dt.date.today().isoformat(),
                    source_url=final_url,
                )
                if not parsed or not parsed.get("applicationDeadline"):
                    continue

                deadline = parsed["applicationDeadline"]
                start_date = parsed.get("eventStartDate") or deadline
                end_date = parsed.get("eventEndDate") or start_date
                slug_id = re.sub(r"[^a-z0-9]+", "-", f"bio-{handle}-{parsed['title'][:28]}".lower()).strip("-")
                collected.append(
                    {
                        "id": slug_id,
                        "title": parsed["title"],
                        "organizer": parsed.get("organizer") or f"{uni} (@{handle})",
                        "type": parsed.get("type") or "hackathon",
                        "format": parsed.get("format") or "in_person",
                        "city": parsed.get("city") or city,
                        "applicationDeadline": deadline,
                        "eventStartDate": start_date,
                        "eventEndDate": end_date,
                        "minTeamSize": int(parsed.get("minTeamSize") or 1),
                        "maxTeamSize": int(parsed.get("maxTeamSize") or 4),
                        "eligibility": parsed.get("eligibility") or "university",
                        "skills": parsed.get("skills") or ["ai_ml", "web_mobile"],
                        "prizeSummary": parsed.get("prizeSummary") or "Duyuruda belirtilmiştir",
                        "prizeTypes": parsed.get("prizeTypes") or ["certificate"],
                        "applyUrl": final_url,
                        "sourcePlatform": "link_in_bio",
                        "sourceHandle": f"@{handle}",
                        "sourceUrl": bio_url,
                        "description": parsed.get("description") or f"{uni} bio bağlantısında yeni açılan yarışma başvurusu.",
                        "isVerified": True,
                        "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                    }
                )

    _save_snapshots(snapshots)
    print(
        f"[Link-in-Bio] {len(target_clubs)} kulüp tarandı -> "
        f"{new_links_total} aday link -> {probed_open} FormProbe OPEN -> {len(collected)} yarışma çıkarıldı."
    )
    return collected
