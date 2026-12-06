"""
FormProbe — Live Registration Form & Event Page Open/Closed Verifier ($0/month).

Deterministically probes registration URLs to prevent closed forms, sold-out Luma
pages, over-quota Typeform/Jotform links, and completed Turkish platform announcements
from polluting HackatonRadar:
- Google Forms (docs.google.com/forms, forms.gle)
- Luma (luma.com, lu.ma) via official public JSON URL endpoint
- Typeform (*.typeform.com/to/{id}) via 2-stage API + Jina Reader check
- Tally (tally.so/r/{id})
- Jotform (form.jotform.com/{id})
- Microsoft Forms (forms.office.com, forms.cloud.microsoft)
- Turkish platforms (Coderspace, Techcareer, Kommunity, TEKNOFEST)

Returns structured status: "OPEN" | "CLOSED" | "RESTRICTED_EDU" | "UNKNOWN".
"""

from __future__ import annotations

import datetime as dt
import os
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9,tr;q=0.8",
}

GOOGLE_CLOSED_SIGNALS = (
    "no longer accepting responses",
    "artık yanıt kabul etmiyor",
    "artik yanit kabul etmiyor",
    "form yanıt kabul etmiyor",
    "this form is no longer accepting",
)

TYPEFORM_CLOSED_SIGNALS = (
    "this typeform is now closed",
    "this form is now closed",
    "typeform is closed",
    "isn't accepting new responses",
    "no longer accepting responses",
)

JOTFORM_CLOSED_SIGNALS = (
    "this form is currently unavailable",
    "form over quota",
    "this form is disabled",
    "form not found",
    "form has been disabled",
)

MSFORMS_CLOSED_SIGNALS = (
    "this form is currently not accepting responses",
    "bu form şu anda yanıt kabul etmiyor",
    "bu form su anda yanit kabul etmiyor",
    "the form is closed",
)

PLATFORM_CLOSED_SIGNALS = (
    "this event has ended",
    "başvurular tamamlandı",
    "başvuru tamamlandı",
    "başvurular sona erdi",
    "başvurular kapandı",
    "kayıtlar kapandı",
    "kayıtlar sona erdi",
    "etkinlik sona erdi",
    "event has ended",
    "registrations are closed",
    "applications are closed",
)


@dataclass
class ProbeResult:
    status: str  # "OPEN" | "CLOSED" | "RESTRICTED_EDU" | "UNKNOWN"
    platform: str
    reason: str
    final_url: str
    text_hint: str = ""


def _jina_headers() -> dict[str, str]:
    headers = {"User-Agent": HTTP_HEADERS["User-Agent"], "Accept": "text/plain"}
    jina_key = os.getenv("JINA_API_KEY", "").strip()
    if jina_key:
        headers["Authorization"] = f"Bearer {jina_key}"
    return headers


def fetch_via_jina_reader(url: str, client: httpx.Client, timeout: float = 18.0) -> str:
    """Fetch Cloudflare/SPA-protected page as clean Markdown via free Jina Reader (20 RPM keyless)."""
    try:
        res = client.get(f"https://r.jina.ai/{url}", headers=_jina_headers(), timeout=timeout)
        if res.status_code == 200:
            return res.text
    except Exception:
        pass
    return ""


def _probe_google_form(url: str, client: httpx.Client) -> ProbeResult:
    try:
        res = client.get(url, headers=HTTP_HEADERS, follow_redirects=True, timeout=14.0)
        final_url = str(res.url)
        low_final = final_url.lower()
        if "accounts.google.com" in low_final:
            return ProbeResult("RESTRICTED_EDU", "google_forms", "google_login_required", final_url)
        if res.status_code in (404, 410):
            return ProbeResult("CLOSED", "google_forms", f"http_{res.status_code}", final_url)
        if "/closedform" in low_final:
            return ProbeResult("CLOSED", "google_forms", "redirect_closedform", final_url)

        body = res.text
        low_body = body.lower()
        for sig in GOOGLE_CLOSED_SIGNALS:
            if sig in low_body:
                return ProbeResult("CLOSED", "google_forms", f"closed_text:{sig}", final_url)

        if "FB_PUBLIC_LOAD_DATA_" in body:
            # Extract title + description hint for downstream deadline discovery
            m = re.search(r"<title>(.*?)</title>", body, re.IGNORECASE | re.DOTALL)
            title = re.sub(r"\s+", " ", m.group(1)).strip() if m else ""
            og_m = re.search(r'property="og:description"\s+content="([^"]+)"', body, re.IGNORECASE)
            og_desc = og_m.group(1).strip() if og_m else ""
            hint = f"{title}\n{og_desc}".strip()[:600]
            return ProbeResult("OPEN", "google_forms", "fb_public_load_data_present", final_url, hint)

        return ProbeResult("UNKNOWN", "google_forms", "unrecognized_google_form_html", final_url)
    except Exception as exc:
        return ProbeResult("UNKNOWN", "google_forms", f"error:{type(exc).__name__}", url)


def _probe_luma(url: str, client: httpx.Client) -> ProbeResult:
    parsed = urlparse(url)
    slug = parsed.path.strip("/").split("/")[0]
    if not slug:
        return ProbeResult("UNKNOWN", "luma", "missing_slug", url)
    try:
        res = client.get(
            f"https://api.luma.com/url?url={slug}",
            headers={"User-Agent": HTTP_HEADERS["User-Agent"], "Accept": "application/json"},
            timeout=12.0,
        )
        if res.status_code == 404:
            return ProbeResult("CLOSED", "luma", "luma_not_found", url)
        if res.status_code != 200:
            return ProbeResult("UNKNOWN", "luma", f"http_{res.status_code}", url)

        data = res.json()
        inner = data.get("data") or data
        ev = inner.get("event") or {}
        ticket = inner.get("ticket_info") or {}
        if ticket.get("is_sold_out") is True:
            return ProbeResult("CLOSED", "luma", "luma_sold_out", url)

        end_at = str(ev.get("end_at") or ev.get("start_at") or "")
        if end_at:
            try:
                end_dt = dt.datetime.fromisoformat(end_at.replace("Z", "+00:00"))
                if end_dt < dt.datetime.now(dt.timezone.utc):
                    return ProbeResult("CLOSED", "luma", "luma_event_past", url)
            except Exception:
                pass

        name = str(ev.get("name") or "")
        return ProbeResult("OPEN", "luma", "luma_ticket_open", url, name)
    except Exception as exc:
        return ProbeResult("UNKNOWN", "luma", f"error:{type(exc).__name__}", url)


def _probe_typeform(url: str, client: httpx.Client) -> ProbeResult:
    # Stage 1: Public Typeform metadata API
    m = re.search(r"typeform\.com/to/([A-Za-z0-9_-]+)", url)
    if m:
        form_id = m.group(1)
        try:
            api_res = client.get(
                f"https://api.typeform.com/forms/{form_id}",
                headers={"User-Agent": HTTP_HEADERS["User-Agent"]},
                timeout=10.0,
            )
            if api_res.status_code in (403, 404):
                return ProbeResult("CLOSED", "typeform", f"api_http_{api_res.status_code}", url)
            if api_res.status_code == 200:
                txt = api_res.text.lower()
                if "invalid_authorization" in txt or '"is_public":false' in txt:
                    return ProbeResult("CLOSED", "typeform", "api_not_public", url)
        except Exception:
            pass

    # Stage 2: Render check via Jina Reader (catches timer/over-quota closed forms where is_public is still true)
    rendered = fetch_via_jina_reader(url, client)
    if not rendered:
        return ProbeResult("UNKNOWN", "typeform", "render_unavailable", url)
    low = rendered.lower()
    for sig in TYPEFORM_CLOSED_SIGNALS:
        if sig in low:
            return ProbeResult("CLOSED", "typeform", f"closed_text:{sig}", url)
    return ProbeResult("OPEN", "typeform", "typeform_rendered_open", url, rendered[:400])


def _probe_tally(url: str, client: httpx.Client) -> ProbeResult:
    try:
        res = client.get(url, headers=HTTP_HEADERS, follow_redirects=True, timeout=12.0)
        final_url = str(res.url)
        if res.status_code in (404, 410):
            return ProbeResult("CLOSED", "tally", f"http_{res.status_code}", final_url)
        body = res.text
        low = body.lower()
        if '"isclosed":true' in low or "this form is closed" in low or "no longer accepting" in low:
            return ProbeResult("CLOSED", "tally", "tally_closed_flag", final_url)
        if '"isclosed":false' in low:
            return ProbeResult("OPEN", "tally", "tally_open_flag", final_url)
    except Exception:
        pass
    rendered = fetch_via_jina_reader(url, client)
    if rendered:
        low = rendered.lower()
        if "this form is closed" in low or "no longer accepting" in low:
            return ProbeResult("CLOSED", "tally", "tally_jina_closed", url)
        return ProbeResult("OPEN", "tally", "tally_jina_open", url, rendered[:400])
    return ProbeResult("UNKNOWN", "tally", "tally_unverified", url)


def _probe_jotform(url: str, client: httpx.Client) -> ProbeResult:
    try:
        res = client.get(url, headers=HTTP_HEADERS, follow_redirects=True, timeout=12.0)
        final_url = str(res.url)
        if res.status_code in (404, 410):
            return ProbeResult("CLOSED", "jotform", f"http_{res.status_code}", final_url)
        low = res.text.lower()
        for sig in JOTFORM_CLOSED_SIGNALS:
            if sig in low:
                return ProbeResult("CLOSED", "jotform", f"closed_text:{sig}", final_url)
        if "<form" in low:
            return ProbeResult("OPEN", "jotform", "jotform_form_tag_present", final_url)
        return ProbeResult("UNKNOWN", "jotform", "jotform_no_form_tag", final_url)
    except Exception as exc:
        return ProbeResult("UNKNOWN", "jotform", f"error:{type(exc).__name__}", url)


def _probe_msforms(url: str, client: httpx.Client) -> ProbeResult:
    try:
        res = client.get(url, headers=HTTP_HEADERS, follow_redirects=True, timeout=12.0)
        final_url = str(res.url)
        if "login.microsoftonline.com" in final_url.lower():
            return ProbeResult("RESTRICTED_EDU", "ms_forms", "ms_login_required", final_url)
    except Exception:
        pass
    rendered = fetch_via_jina_reader(url, client)
    if not rendered:
        return ProbeResult("UNKNOWN", "ms_forms", "render_unavailable", url)
    low = rendered.lower()
    if "sign in" in low and "microsoft" in low and len(rendered) < 900:
        return ProbeResult("RESTRICTED_EDU", "ms_forms", "ms_signin_gate", url)
    for sig in MSFORMS_CLOSED_SIGNALS:
        if sig in low:
            return ProbeResult("CLOSED", "ms_forms", f"closed_text:{sig}", url)
    return ProbeResult("OPEN", "ms_forms", "ms_forms_rendered_open", url, rendered[:400])


def _probe_tr_platform(url: str, platform: str, client: httpx.Client) -> ProbeResult:
    text = ""
    final_url = url
    try:
        res = client.get(url, headers=HTTP_HEADERS, follow_redirects=True, timeout=12.0)
        final_url = str(res.url)
        if res.status_code in (404, 410):
            return ProbeResult("CLOSED", platform, f"http_{res.status_code}", final_url)
        if res.status_code == 200 and len(res.text) > 1500:
            text = res.text
    except Exception:
        pass

    if not text or "cloudflare" in text.lower() or "just a moment" in text.lower():
        text = fetch_via_jina_reader(url, client)

    if not text:
        return ProbeResult("UNKNOWN", platform, "unreachable", final_url)

    low = text.lower()
    for sig in PLATFORM_CLOSED_SIGNALS:
        if sig in low:
            return ProbeResult("CLOSED", platform, f"closed_text:{sig}", final_url)

    return ProbeResult("OPEN", platform, "platform_page_active", final_url, text[:400])


def probe_registration_url(url: str, client: httpx.Client | None = None) -> ProbeResult:
    """
    Live probe a registration form or event page URL.
    Returns ProbeResult(status='OPEN'|'CLOSED'|'RESTRICTED_EDU'|'UNKNOWN', ...).
    """
    if not url or not url.startswith(("http://", "https://")):
        return ProbeResult("UNKNOWN", "other", "invalid_url", url)

    low = url.lower()
    own_client = client is None
    active_client = client or httpx.Client(timeout=15.0, follow_redirects=True)
    try:
        if "docs.google.com/forms" in low or "forms.gle/" in low:
            return _probe_google_form(url, active_client)
        if "lu.ma/" in low or "luma.com/" in low:
            return _probe_luma(url, active_client)
        if "typeform.com/to/" in low:
            return _probe_typeform(url, active_client)
        if "tally.so/r/" in low:
            return _probe_tally(url, active_client)
        if "jotform.com/" in low:
            return _probe_jotform(url, active_client)
        if "forms.office.com" in low or "forms.cloud.microsoft" in low:
            return _probe_msforms(url, active_client)
        if "coderspace.io/" in low:
            return _probe_tr_platform(url, "coderspace", active_client)
        if "techcareer.net/" in low:
            return _probe_tr_platform(url, "techcareer", active_client)
        if "kommunity.com/" in low:
            return _probe_tr_platform(url, "kommunity", active_client)
        if "teknofest.org/" in low:
            return _probe_tr_platform(url, "teknofest", active_client)
        return ProbeResult("UNKNOWN", "generic", "non_probed_domain", url)
    finally:
        if own_client:
            active_client.close()


def verify_live_events_with_form_probe(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Re-probe currently listed events whose applyUrl belongs to a supported form/platform.
    Automatically archives any event whose live registration form is CLOSED.
    """
    kept: list[dict[str, Any]] = []
    closed_count = 0
    probed_count = 0
    with httpx.Client(timeout=15.0, follow_redirects=True) as client:
        for ev in events:
            apply_url = str(ev.get("applyUrl") or "")
            res = probe_registration_url(apply_url, client=client)
            if res.platform != "generic":
                probed_count += 1
            if res.status == "CLOSED":
                closed_count += 1
                print(
                    f"[FormProbe KAPALI] Yayından kaldırıldı ({res.platform}:{res.reason}): "
                    f"{ev.get('title')} -> {apply_url[:70]}"
                )
                continue
            kept.append(ev)
    print(f"[FormProbe Yaşam Döngüsü] {probed_count} canlı form yoklandı -> {closed_count} kapanmış etkinlik temizlendi.")
    return kept
