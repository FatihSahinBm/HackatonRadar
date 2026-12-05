"""
4-Stage Cost-Zero Poster, Page & Caption Parser + Anti-Noise Verification Gate.
- Stage 1: Regex pre-filter ($0) drops holiday, member recruitment, semi-final/final
           countdowns, winner/recap posts, closed applications & mentor/jury promos.
- Stage 2: Optional live page context fetcher (resolves redirects, reads og:title,
           og:description & IG/web publish date so SERP snippets can never mislead).
- Stage 3: Gemini 3.5 Flash-Lite Free Tier extraction with TODAY's date, publish date,
           strict registration-status classification & explicit deadline evidence.
- Stage 4: Deterministic Python validation gate (rejects missing/invented deadlines,
           past events, deadline > eventEndDate, non-open posts, generic/redirect URLs).
"""

from __future__ import annotations

import base64
import datetime as dt
import json
import os
import re
import time
from typing import Any
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

NOISE_PATTERNS = re.compile(
    r"(19 mayıs|29 ekim|23 nisan|30 ağustos|10 kasım|bayramınız kutlu|"
    r"hoş geldiniz|yönetim kurulu|tanışma toplantısı|kahve etkinliği|çekiliş)",
    re.IGNORECASE,
)

# Always-reject signals: posts that are clearly NOT open applications
HARD_NON_OPEN_PATTERNS = re.compile(
    r"("
    r"yarı\s*final(?:ine|i\s+için|de|i\s+başlıyor|e\s+sadece|e\s+son)|"
    r"semi[\s-]*final\s+(?:in\s+\d+|is\s+here|starts|countdown)|"
    r"finale\s+(?:sadece|son)\s+\d+|"
    r"finalistler(?:imiz)?\s+(?:belli|açıklandı)|"
    r"kazananlar(?:ımız)?\s+(?:belli|açıklandı)|"
    r"dereceye\s+giren(?:ler)?|"
    r"ödüller\s+sahiplerini\s+buldu|"
    r"geride\s+bıraktık|"
    r"başarıyla\s+tamamladık|"
    r"aftermovie|"
    r"katılan\s+herkese\s+teşekkür|"
    r"başvurular(?:ımız)?\s+(?:sona\s+erdi|kapandı|tamamlandı|bitti)|"
    r"kayıtlar(?:ımız)?\s+(?:sona\s+erdi|kapandı|doldu|tamamlandı)|"
    r"kontenjan(?:ımız)?\s+doldu|"
    r"applications?\s+(?:are\s+)?(?:now\s+)?closed|"
    r"registrations?\s+(?:are\s+)?(?:now\s+)?closed|"
    r"mentorlar[ıi](?:mız)?\s+karşınızda|"
    r"jüri\s+üyelerimiz\s+karşınızda|"
    r"jüri\s+karşınızda"
    r")",
    re.IGNORECASE,
)

# Soft non-open signals: reject unless there is an explicit open-registration call
SOFT_NON_OPEN_PATTERNS = re.compile(
    r"(tebrik\s+ederiz|tebrikler|şampiyon|jüri\s+üyelerimiz|mentorlarımız|"
    r"konuşmacımız|sponsorumuz|destekçimiz|sona\s+erdi|tamamladık|yarın\s+başlıyor|"
    r"heyecanı\s+başladı|başladı!)",
    re.IGNORECASE,
)

OPEN_APPLICATION_SIGNALS = re.compile(
    r"(başvurular\s+(?:açıldı|başladı|devam\s+ediyor|uzatıldı)|"
    r"son\s+başvuru|başvuru\s+tarihi|başvuru\s+linki|hemen\s+başvur|"
    r"takımını\s+kur|ekibini\s+kur|kayıt\s+ol(?:mak)?|formu\s+doldur|"
    r"applications?\s+(?:are\s+)?open|apply\s+now|register\s+now|deadline)",
    re.IGNORECASE,
)

COMPETITION_KEYWORDS = re.compile(
    r"(hackathon|game\s*jam|ideathon|datathon|ctf|capture the flag|"
    r"yarışma|ödül|başvuru|takımını kur|ekibini kur|prototip|maraton)",
    re.IGNORECASE,
)

# Disallowed URL patterns (redirects, aggregator homepages, generic directory pages)
BLOCKED_URL_PATTERNS = (
    "google.com/goto",
    "google.com/url",
    "webcache.googleusercontent.com",
    "translate.google.",
    "l.instagram.com",
    "l.facebook.com",
)

GENERIC_LISTING_PATHS = {
    ("competeradar.com.tr", ""),
    ("competeradar.com.tr", "/"),
    ("www.competeradar.com.tr", ""),
    ("www.competeradar.com.tr", "/"),
    ("itch.io", "/jams"),
    ("itch.io", "/jams/upcoming"),
    ("ctftime.org", "/event/list/upcoming"),
    ("ctftime.org", "/event/list"),
    ("coderspace.io", "/etkinlikler"),
    ("www.coderspace.io", "/etkinlikler"),
    ("techcareer.net", "/hackathon"),
    ("www.techcareer.net", "/hackathon"),
    ("kommunity.com", ""),
    ("kommunity.com", "/"),
    ("gdg.community.dev", ""),
    ("gdg.community.dev", "/"),
}

MONTH_MAP_EN = {
    "january": 1, "february": 2, "march": 3, "april": 4,
    "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
}

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    )
}


def build_extraction_prompt(today_iso: str) -> str:
    return f"""Sen Türkiye'deki hackathon, game jam, ideathon, datathon ve CTF duyurularını doğrulayan SIKI bir moderatör ve veri ayrıştırıcısın.

BUGÜNÜN TARİHİ: {today_iso}

GÖREVİN:
Yalnızca BUGÜN ({today_iso}) itibarıyla YENİ TAKIM/KATILIMCI BAŞVURUSUNA AÇIK olan gerçek teknoloji yarışmalarını kabul et.

KESİN RED KURALLARI (bunlardan biri bile varsa "is_open_for_registration": false döndür):
1. Yarı final, final veya eleme geri sayımı ("yarı finaline 3 gün kaldı", "finale son 2 gün", "finalistler belli oldu") -> RED!
2. Mentor, jüri, konuşmacı veya sponsor tanıtım gönderisi (açık başvuru çağrısı ve gelecek son başvuru tarihi yoksa) -> RED!
3. Kazanan, derece, ödül töreni, teşekkür, aftermovie veya etkinlik özeti -> RED!
4. Başvurular kapandı / sona erdi / kontenjan doldu -> RED!
5. Etkinlik tarihleri BUGÜN ({today_iso}) tarihinden önce bitmiş veya başlamış (ve yeni başvuru kapalı) -> RED!
6. Metinde veya afişte ayrı bir son başvuru tarihi yazmıyorsa `applicationDeadline: null` ve `deadline_explicit: false` döndür; ASLA rastgele tarih uydurma. ANCAK gönderide açık bir kayıt/başvuru çağrısı ("kayıt olmak için formu doldurun", "takımını kur", "başvurular açıldı") VE gelecekte net bir etkinlik tarihi (`eventStartDate` >= {today_iso}) varsa `is_open_for_registration: true`, `post_category: "registration_open"` ve `eventStartDate` alanını tam olarak doldur!
7. Yıl belirtilmeyen tarihlerde gönderi yayın tarihini ve bugünün tarihini ({today_iso}) referans al; son başvuru geçmiş bir tarihe denk geliyorsa (ör. bugün Aralık 2026 iken metin "Son başvuru 26 Kasım" diyorsa `2026-11-26` yaz) ve `is_open_for_registration: false` döndür!
8. KVKK KURALI: Şahsi telefon numarası, bireysel e-posta veya şahsi kişi adı ASLA çıkarma.

SADECE aşağıdaki şemaya uygun geçerli JSON döndür:
{{
  "is_competition": true,
  "is_open_for_registration": true,
  "post_category": "registration_open | countdown_stage | mentor_jury_promo | recap_winners | closed_or_past | other",
  "deadline_explicit": true,
  "deadline_evidence": "Metinden son başvuru veya etkinlik tarihini kanıtlayan birebir kısa alıntı (yoksa boş string)",
  "rejection_reason": null,
  "title": "Yarışma başlığı",
  "organizer": "Düzenleyen kulüp veya kurum",
  "type": "hackathon | game_jam | ideathon | ctf | datathon",
  "format": "online | in_person | hybrid",
  "city": "İstanbul, Ankara, İzmir ... veya Online",
  "applicationDeadline": "YYYY-MM-DD veya null",
  "eventStartDate": "YYYY-MM-DD veya null",
  "eventEndDate": "YYYY-MM-DD veya null",
  "minTeamSize": 1,
  "maxTeamSize": 4,
  "eligibility": "all | university | high_school | professionals",
  "skills": ["ai_ml", "web_mobile", "game_dev", "cyber_ctf", "ideathon_biz", "data_science", "hardware_iot", "web3_fintech"],
  "prizeSummary": "Kısa ödül özeti (belirtilmemişse 'Belirtilmemiş')",
  "prizeTypes": ["cash", "internship", "hardware", "certificate"],
  "requiresBioLink": true,
  "deadlineExtended": false,
  "description": "Maksimum 2 cümlelik net, gerçeğe dayalı özet"
}}"""


def is_valid_event_url(url: str) -> tuple[bool, str]:
    """Reject redirect wrappers, non-https schemes, and generic directory homepages."""
    if not url or not isinstance(url, str):
        return False, "empty_url"
    u = url.strip()
    low = u.lower()
    if not (low.startswith("https://") or low.startswith("http://")):
        return False, "invalid_scheme"
    if any(bad in low for bad in BLOCKED_URL_PATTERNS):
        return False, "blocked_redirect_url"
    try:
        parsed = urlparse(u)
        host = parsed.netloc.lower()
        path = parsed.path.rstrip("/")
        if (host, path) in GENERIC_LISTING_PATHS or (host, path + "/") in GENERIC_LISTING_PATHS:
            return False, f"generic_listing_page:{host}{path}"
        # Instagram profile root (e.g. instagram.com/ieee_boun) is not a specific event announcement
        if host in ("instagram.com", "www.instagram.com"):
            if not re.match(r"^/(p|reel|tv)/[A-Za-z0-9_-]+", path):
                return False, "ig_profile_not_post"
    except Exception:
        return False, "url_parse_error"
    return True, "ok"


def _extract_ig_published_date(text: str) -> str | None:
    """Parse dates like 'on December 3, 2026:' from Instagram og:description."""
    m = re.search(
        r"\bon\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}),\s+(202\d)\b",
        text,
        re.IGNORECASE,
    )
    if not m:
        return None
    month = MONTH_MAP_EN.get(m.group(1).lower())
    if not month:
        return None
    try:
        return dt.date(int(m.group(3)), month, int(m.group(2))).isoformat()
    except ValueError:
        return None


def fetch_page_context(url: str, fallback_text: str = "") -> dict[str, Any]:
    """
    Fetch real page metadata (title, og:title, og:description, body snippet) so
    Google/SERP snippet mismatches cannot inject wrong titles or closed posts.
    Also resolves redirects to the final canonical URL.
    """
    result: dict[str, Any] = {
        "final_url": url,
        "text": fallback_text,
        "published_at": None,
        "http_status": None,
        "reachable": False,
    }
    try:
        with httpx.Client(timeout=12.0, follow_redirects=True, headers=HTTP_HEADERS) as client:
            res = client.get(url)
            result["http_status"] = res.status_code
            final_url = str(res.url)
            result["final_url"] = final_url
            if res.status_code >= 400:
                return result
            result["reachable"] = True

            soup = BeautifulSoup(res.text, "html.parser")
            parts: list[str] = []
            page_title = (soup.title.string or "").strip() if soup.title else ""
            if page_title and page_title.lower() != "instagram":
                parts.append(f"Sayfa Başlığı: {page_title}")

            og_title = ""
            og_desc = ""
            meta_desc = ""
            for m in soup.find_all("meta"):
                prop = str(m.get("property") or "").lower()
                name = str(m.get("name") or "").lower()
                content = str(m.get("content") or "").strip()
                if not content:
                    continue
                if prop == "og:title":
                    og_title = content
                elif prop == "og:description":
                    og_desc = content
                elif name == "description":
                    meta_desc = content
                elif prop in ("article:published_time", "og:updated_time") and not result["published_at"]:
                    iso_m = re.search(r"(202\d-\d{2}-\d{2})", content)
                    if iso_m:
                        result["published_at"] = iso_m.group(1)

            if og_title:
                parts.append(f"OG Başlık: {og_title}")
            best_desc = og_desc or meta_desc
            if best_desc:
                parts.append(f"Açıklama: {best_desc}")
                if not result["published_at"]:
                    result["published_at"] = _extract_ig_published_date(best_desc)

            # For regular web pages (non-IG/LinkedIn), include main visible text
            low_url = final_url.lower()
            if "instagram.com" not in low_url and "linkedin.com" not in low_url:
                body_text = " ".join(soup.get_text(" ", strip=True).split())
                if len(body_text) > 120:
                    parts.append(f"Sayfa Metni: {body_text[:1800]}")

            combined = "\n".join(parts).strip()
            if len(combined) >= 40:
                result["text"] = combined
    except Exception:
        pass
    return result


def passes_regex_pre_filter(caption: str) -> bool:
    """Stage 1: Drop obvious non-competition and non-open posts for $0."""
    if not caption or len(caption.strip()) < 15:
        return False
    if NOISE_PATTERNS.search(caption) and not COMPETITION_KEYWORDS.search(caption):
        return False
    if HARD_NON_OPEN_PATTERNS.search(caption):
        return False
    if SOFT_NON_OPEN_PATTERNS.search(caption) and not OPEN_APPLICATION_SIGNALS.search(caption):
        return False
    return bool(COMPETITION_KEYWORDS.search(caption))


def fetch_image_base64_in_memory(image_url: str, client: httpx.Client) -> tuple[str, str] | None:
    """Download Instagram CDN image in RAM only (never persisted to disk)."""
    try:
        res = client.get(image_url, timeout=12.0, follow_redirects=True)
        if res.status_code != 200 or len(res.content) > 5 * 1024 * 1024:
            return None
        mime = res.headers.get("content-type", "image/jpeg").split(";")[0]
        return base64.b64encode(res.content).decode("utf-8"), mime
    except Exception:
        return None


def _parse_iso_date(val: Any) -> dt.date | None:
    if not val or not isinstance(val, str):
        return None
    m = re.match(r"^\s*(\d{4}-\d{2}-\d{2})", val)
    if not m:
        return None
    try:
        return dt.date.fromisoformat(m.group(1))
    except ValueError:
        return None


def validate_parsed_event(
    parsed: dict[str, Any],
    raw_text: str,
    url: str,
    today: dt.date | None = None,
) -> tuple[bool, str]:
    """
    Stage 4: Strict deterministic guardrail after LLM extraction.
    Rejects closed/countdown/recap/mentor posts, missing/invented deadlines,
    inconsistent dates, past events, and invalid URLs.
    """
    today = today or dt.date.today()

    if not parsed.get("is_competition"):
        return False, "not_competition"

    if parsed.get("is_open_for_registration") is not True:
        reason = parsed.get("rejection_reason") or parsed.get("post_category") or "not_open"
        return False, f"registration_not_open:{reason}"

    category = str(parsed.get("post_category") or "").strip().lower()
    if category and category != "registration_open":
        return False, f"wrong_category:{category}"

    # Check both raw source text and generated description for hard non-open signals
    combined_text = f"{raw_text}\n{parsed.get('title') or ''}\n{parsed.get('description') or ''}"
    if HARD_NON_OPEN_PATTERNS.search(combined_text):
        return False, "hard_non_open_signal_in_text"

    # URL validation
    url_ok, url_reason = is_valid_event_url(url)
    if not url_ok:
        return False, url_reason

    # Deadline check:
    # 1) Explicit deadline is preferred.
    # 2) Turkish university IG clubs frequently post an open registration call
    #    ("kayıt olmak için biodaki formu doldurun", "takımını kur") with a clear
    #    future eventStartDate (>= today) but omit a separate applicationDeadline.
    #    In that verified case ONLY, safely derive deadline = max(today, eventStartDate - 1 day).
    #    NEVER invent a hardcoded/arbitrary date.
    deadline = _parse_iso_date(parsed.get("applicationDeadline"))
    start_date = _parse_iso_date(parsed.get("eventStartDate"))
    end_date = _parse_iso_date(parsed.get("eventEndDate"))

    if deadline is None:
        if (
            start_date is not None
            and start_date >= today
            and start_date <= today + dt.timedelta(days=240)
            and OPEN_APPLICATION_SIGNALS.search(raw_text)
        ):
            derived = max(today, start_date - dt.timedelta(days=1))
            parsed["applicationDeadline"] = derived.isoformat()
            deadline = derived
        else:
            return False, "missing_application_deadline"
    elif parsed.get("deadline_explicit") is not True:
        evidence = str(parsed.get("deadline_evidence") or "").strip()
        if not evidence or not re.search(r"\d", evidence):
            if (
                start_date is not None
                and start_date >= today
                and start_date <= today + dt.timedelta(days=240)
                and OPEN_APPLICATION_SIGNALS.search(raw_text)
            ):
                derived = max(today, start_date - dt.timedelta(days=1))
                parsed["applicationDeadline"] = derived.isoformat()
                deadline = derived
            else:
                return False, "deadline_not_explicit"

    # Reject past deadlines (newly ingested events MUST still be open today)
    if deadline < today:
        return False, f"deadline_past:{deadline.isoformat()}"

    # Reject absurdly far future dates (likely year hallucination)
    if deadline > today + dt.timedelta(days=365):
        return False, f"deadline_too_far:{deadline.isoformat()}"

    if end_date is not None:
        if end_date < today:
            return False, f"event_already_ended:{end_date.isoformat()}"
        if start_date is not None and end_date < start_date:
            return False, f"end_before_start:{start_date.isoformat()}>{end_date.isoformat()}"
        if deadline > end_date:
            return False, f"deadline_after_event_end:{deadline.isoformat()}>{end_date.isoformat()}"

    ev_format = str(parsed.get("format") or "in_person").lower()
    if start_date is not None:
        if end_date is None and start_date < today:
            return False, f"event_already_started:{start_date.isoformat()}"
        # For in-person events, application deadline cannot be after the event starts
        if ev_format == "in_person" and deadline > start_date:
            return False, f"in_person_deadline_after_start:{deadline.isoformat()}>{start_date.isoformat()}"

    title = str(parsed.get("title") or "").strip()
    if len(title) < 4:
        return False, "title_too_short"

    return True, "ok"


def parse_with_gemini_free(
    caption: str,
    image_url: str | None = None,
    default_city: str = "Online",
    published_at: str | None = None,
    source_url: str = "",
    extra_image_urls: list[str] | None = None,
) -> dict[str, Any] | None:
    """Call Gemini 3.5 Flash-Lite Free Tier to parse text + optional poster and validate."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None

    today = dt.date.today()
    today_iso = today.isoformat()

    # Reject stale posts older than 75 days before spending an LLM call
    pub_date = _parse_iso_date(published_at)
    if pub_date is not None and (today - pub_date).days > 75:
        print(f"[Filter] Eski gönderi atlandı ({pub_date.isoformat()}): {source_url[:70]}")
        return None

    meta_header = f"Bugünün Tarihi: {today_iso}\nVarsayılan Şehir İpucu: {default_city}"
    if published_at:
        meta_header += f"\nGönderi/Sayfa Yayın Tarihi: {published_at}"
    if source_url:
        meta_header += f"\nKaynak URL: {source_url}"

    parts: list[dict[str, Any]] = [
        {"text": build_extraction_prompt(today_iso)},
        {"text": f"{meta_header}\n\nDuyuru Metni:\n{caption[:3000]}"},
    ]

    with httpx.Client() as client:
        all_images: list[str] = []
        if image_url:
            all_images.append(image_url)
        if extra_image_urls:
            for u in extra_image_urls[:2]:
                if u and u not in all_images:
                    all_images.append(u)
        for img_u in all_images[:3]:
            img = fetch_image_base64_in_memory(img_u, client)
            if img:
                b64, mime = img
                parts.append({"inline_data": {"mime_type": mime, "data": b64}})

        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"gemini-3.5-flash-lite:generateContent?key={api_key}"
        )
        res = None
        for attempt in range(2):
            res = client.post(
                url,
                json={
                    "contents": [{"parts": parts}],
                    "generationConfig": {
                        "responseMimeType": "application/json",
                        "temperature": 0.05,
                    },
                },
                timeout=25.0,
            )
            if res.status_code in (429, 503) and attempt == 0:
                time.sleep(2.5)
                continue
            break
        if res is None or res.status_code != 200:
            code = res.status_code if res is not None else "ERR"
            body = res.text[:200] if res is not None else ""
            print(f"[Gemini] HTTP {code}: {body}")
            return None
        data = res.json()
        raw_text = (
            data.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "")
        )
        if not raw_text:
            return None
        parsed = json.loads(raw_text)

        ok, reason = validate_parsed_event(
            parsed=parsed,
            raw_text=caption,
            url=source_url or "https://instagram.com/p/placeholder",
            today=today,
        )
        if not ok:
            title_hint = str(parsed.get("title") or caption[:45]).replace("\n", " ")
            print(f"[Guardrail RED] '{title_hint[:55]}' -> {reason}")
            return None

        # Normalize missing start/end dates safely using the verified deadline (never hardcoded!)
        if not _parse_iso_date(parsed.get("eventStartDate")):
            parsed["eventStartDate"] = parsed["applicationDeadline"]
        if not _parse_iso_date(parsed.get("eventEndDate")):
            parsed["eventEndDate"] = parsed["eventStartDate"]

        return parsed
