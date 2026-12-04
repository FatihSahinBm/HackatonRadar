"""
3-Stage Cost-Zero Poster & Caption Parser using Gemini 2.5 Flash-Lite Free Tier.
- Stage 1: Regex pre-filter ($0) drops holiday / member recruitment noise.
- Stage 2: Downloads IG poster image in RAM (never saved to disk -> FSEK safe,
           avoids 24h IG CDN expiry) and extracts strict JSON via Gemini Free Tier.
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
from typing import Any

import httpx

NOISE_PATTERNS = re.compile(
    r"(19 mayıs|29 ekim|23 nisan|30 ağustos|10 kasım|bayramınız kutlu|"
    r"hoş geldiniz|yönetim kurulu|tanışma toplantısı|kahve etkinliği|çekiliş)",
    re.IGNORECASE,
)

COMPETITION_KEYWORDS = re.compile(
    r"(hackathon|game\s*jam|ideathon|datathon|ctf|capture the flag|"
    r"yarışma|ödül|başvuru|takımını kur|ekibini kur|prototip|maraton)",
    re.IGNORECASE,
)

EXTRACTION_PROMPT = """Sen Türkiye'deki hackathon, game jam, ideathon, datathon ve CTF duyurularını analiz eden bir veri ayrıştırıcısın.
Eğer içerik gerçek bir teknoloji yarışması (hackathon, game jam, ideathon, datathon, CTF) DEĞİLSE sadece {"is_competition": false} döndür.
Eğer gerçek bir yarışmaysa SADECE aşağıdaki şemaya uygun geçerli JSON döndür.
KVKK KURALI: Şahsi telefon numarası, bireysel e-posta veya kişi adı ASLA çıkarma.

{
  "is_competition": true,
  "title": "Yarışma başlığı",
  "organizer": "Düzenleyen kulüp veya kurum",
  "type": "hackathon | game_jam | ideathon | ctf | datathon",
  "format": "online | in_person | hybrid",
  "city": "İstanbul, Ankara, İzmir ... veya Online",
  "applicationDeadline": "YYYY-MM-DD",
  "eventStartDate": "YYYY-MM-DD",
  "eventEndDate": "YYYY-MM-DD",
  "minTeamSize": 1,
  "maxTeamSize": 4,
  "eligibility": "all | university | high_school | professionals",
  "skills": ["ai_ml", "web_mobile", "game_dev", "cyber_ctf", "ideathon_biz", "data_science", "hardware_iot", "web3_fintech"],
  "prizeSummary": "Kısa ödül özeti",
  "prizeTypes": ["cash", "internship", "hardware", "certificate"],
  "requiresBioLink": true,
  "deadlineExtended": false,
  "description": "Maksimum 2 cümlelik net özet"
}"""


def passes_regex_pre_filter(caption: str) -> bool:
    """Stage 1: Drop obvious non-competition posts for $0."""
    if not caption or len(caption.strip()) < 15:
        return False
    if NOISE_PATTERNS.search(caption) and not COMPETITION_KEYWORDS.search(caption):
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


def parse_with_gemini_free(
    caption: str,
    image_url: str | None = None,
    default_city: str = "Online",
) -> dict[str, Any] | None:
    """Call Gemini 2.5 Flash-Lite Free Tier to parse text + optional poster."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None

    parts: list[dict[str, Any]] = [
        {"text": EXTRACTION_PROMPT},
        {"text": f"Varsayılan Şehir İpucu: {default_city}\nDuyuru Metni:\n{caption[:2500]}"},
    ]

    with httpx.Client() as client:
        if image_url:
            img = fetch_image_base64_in_memory(image_url, client)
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
                        "temperature": 0.1,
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
        if not parsed.get("is_competition"):
            return None
        return parsed
