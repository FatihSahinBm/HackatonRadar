import {
  HackathonEvent,
  VerificationCheck,
  VerificationReport,
} from "@/types/event";

const TRUSTED_PLATFORMS = [
  "kommunity.com",
  "coderspace.io",
  "techcareer.net",
  "youthall.com",
  "lu.ma",
  "itch.io",
  "devpost.com",
  "ctftime.org",
  "gdg.community.dev",
  "forms.gle",
  "docs.google.com",
  "typeform.com",
  "tally.so",
  "jotform.com",
  "eventbrite.com",
  "instagram.com",
  "linkedin.com",
  "github.com",
  "teknofest.org",
  "tubitak.gov.tr",
];

const INSTITUTIONAL_EMAIL_SUFFIXES = [
  ".edu.tr",
  ".gov.tr",
  ".org.tr",
  ".bel.tr",
  ".k12.tr",
  ".edu",
];

const FREE_EMAIL_DOMAINS = new Set([
  "gmail.com",
  "hotmail.com",
  "outlook.com",
  "yahoo.com",
  "icloud.com",
  "proton.me",
  "protonmail.com",
  "yandex.com",
  "live.com",
]);

const SPAM_PATTERNS =
  /(bahis|kumar|casino|bonus\s*kazan|bedava\s*coin|airdrop\s*cüzdan|iban['’]?a\s*gönder|katılım\s*ücreti\s*yatır|whatsapp\s*yatırım|kripto\s*katla|escort|viagra)/i;

function parseSafeHttpsUrl(raw: string): URL | null {
  try {
    const trimmed = raw.trim();
    const u = new URL(trimmed);
    // Strict HTTPS only (blocks javascript:, file:, http:// cleartext)
    if (u.protocol !== "https:") return null;
    if (u.username || u.password) return null;
    const host = u.hostname.toLowerCase();
    // SSRF guard: disallow localhost, metadata, private/internal domains and IP literals
    if (
      host === "localhost" ||
      host.endsWith(".local") ||
      host.endsWith(".internal") ||
      host === "metadata.google.internal" ||
      /^\d{1,3}(\.\d{1,3}){3}$/.test(host) ||
      host.includes(":") ||
      !host.includes(".")
    ) {
      return null;
    }
    return u;
  } catch {
    return null;
  }
}

function isTrustedPlatformHost(hostname: string): boolean {
  const h = hostname.toLowerCase();
  return (
    TRUSTED_PLATFORMS.some((dom) => h === dom || h.endsWith(`.${dom}`)) ||
    INSTITUTIONAL_EMAIL_SUFFIXES.some((suf) => h.endsWith(suf))
  );
}

async function checkUrlReachable(initialUrl: string): Promise<{
  ok: boolean;
  status?: number;
}> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 4500);
  try {
    let currentUrl = initialUrl;
    // Follow at most 2 redirects manually, validating every redirect hop against SSRF rules
    for (let hop = 0; hop < 3; hop++) {
      const safe = parseSafeHttpsUrl(currentUrl);
      if (!safe) return { ok: false };

      const res = await fetch(safe.toString(), {
        method: "HEAD",
        redirect: "manual",
        signal: controller.signal,
        headers: { "User-Agent": "HackRadarTR-Verifier/1.0" },
      });

      if (res.status >= 300 && res.status < 400) {
        const loc = res.headers.get("location");
        if (!loc) return { ok: true, status: res.status };
        currentUrl = new URL(loc, safe.toString()).toString();
        continue;
      }

      if (res.status >= 200 && res.status < 300) {
        return { ok: true, status: res.status };
      }

      if (res.status === 405 || res.status === 403) {
        const getRes = await fetch(safe.toString(), {
          method: "GET",
          redirect: "manual",
          signal: controller.signal,
          headers: { "User-Agent": "Mozilla/5.0 HackRadarTR-Verifier/1.0" },
        });
        return {
          ok: getRes.status >= 200 && getRes.status < 400,
          status: getRes.status,
        };
      }

      return { ok: false, status: res.status };
    }
    return { ok: true, status: 302 };
  } catch {
    return { ok: false };
  } finally {
    clearTimeout(timer);
  }
}

function normalizeTitle(title: string): string {
  return title
    .toLocaleLowerCase("tr-TR")
    .replace(/[^a-z0-9ğüşöçı]+/g, "")
    .trim();
}

export interface VerifySubmissionInput {
  event: HackathonEvent;
  proofUrl: string;
  organizerEmail?: string;
  existingEvents: HackathonEvent[];
  aiAuthenticityScore?: number; // optional 0-100 from Gemini poster analysis
  aiFraudFlags?: string[];
  honeypot?: string;
}

export async function verifySubmission(
  input: VerifySubmissionInput
): Promise<VerificationReport> {
  const checks: VerificationCheck[] = [];
  let score = 0;

  // 0. Anti-bot honeypot
  if (input.honeypot && input.honeypot.trim().length > 0) {
    return {
      trustScore: 0,
      riskLevel: "high",
      autoRejected: true,
      rejectReason: "Otomatik bot gönderimi engellendi.",
      checks: [
        {
          code: "honeypot",
          label: "Bot Koruması",
          status: "fail",
          detail: "Honeypot alanı tetiklendi.",
        },
      ],
    };
  }

  const { event, proofUrl, organizerEmail, existingEvents } = input;
  const combinedText = `${event.title} ${event.organizer} ${event.description} ${event.prizeSummary}`;

  // 1. Spam / Scam Content Filter
  if (SPAM_PATTERNS.test(combinedText)) {
    return {
      trustScore: 0,
      riskLevel: "high",
      autoRejected: true,
      rejectReason:
        "İçerikte şüpheli/spam veya ücret toplama ifadeleri tespit edildi.",
      checks: [
        {
          code: "spam_filter",
          label: "Spam & Dolandırıcılık Filtresi",
          status: "fail",
          detail: "Yasaklı veya şüpheli ifadeler içeriyor.",
        },
      ],
    };
  }

  // 2. Date & Team Size Sanity Check
  const todayIso = new Date().toISOString().slice(0, 10);
  if (!event.applicationDeadline || event.applicationDeadline < todayIso) {
    return {
      trustScore: 0,
      riskLevel: "high",
      autoRejected: true,
      rejectReason: "Son başvuru tarihi geçmiş bir etkinlik eklenemez.",
      checks: [
        {
          code: "date_sanity",
          label: "Tarih Tutarlılığı",
          status: "fail",
          detail: `Son başvuru tarihi (${event.applicationDeadline}) geçmiş.`,
        },
      ],
    };
  }
  if (event.eventEndDate && event.eventEndDate < todayIso) {
    return {
      trustScore: 0,
      riskLevel: "high",
      autoRejected: true,
      rejectReason: "Etkinlik bitiş tarihi geçmiş bir yarışma eklenemez.",
      checks: [
        {
          code: "date_sanity",
          label: "Tarih Tutarlılığı",
          status: "fail",
          detail: `Etkinlik bitiş tarihi (${event.eventEndDate}) geçmiş.`,
        },
      ],
    };
  }
  if (event.eventEndDate && event.applicationDeadline > event.eventEndDate) {
    return {
      trustScore: 0,
      riskLevel: "high",
      autoRejected: true,
      rejectReason: "Son başvuru tarihi etkinlik bitiş tarihinden sonra olamaz.",
      checks: [
        {
          code: "date_sanity",
          label: "Tarih Tutarlılığı",
          status: "fail",
          detail: `Son başvuru (${event.applicationDeadline}) > etkinlik bitişi (${event.eventEndDate}).`,
        },
      ],
    };
  }
  if (
    event.format === "in_person" &&
    event.eventStartDate &&
    event.applicationDeadline > event.eventStartDate
  ) {
    return {
      trustScore: 0,
      riskLevel: "high",
      autoRejected: true,
      rejectReason: "Yüz yüze etkinliklerde son başvuru tarihi etkinlik başlangıcından sonra olamaz.",
      checks: [
        {
          code: "date_sanity",
          label: "Tarih Tutarlılığı",
          status: "fail",
          detail: `Yüz yüze etkinlikte son başvuru (${event.applicationDeadline}) > başlangıç (${event.eventStartDate}).`,
        },
      ],
    };
  }
  if (
    /(yarı\s*final(?:ine|i\s+için|e\s+sadece|e\s+son)|kazananlar(?:ımız)?\s+belli|başvurular(?:ımız)?\s+(?:sona\s+erdi|kapandı)|kontenjan\s+doldu|applications?\s+(?:are\s+)?closed|aftermovie)/i.test(
      `${event.title} ${event.description}`
    )
  ) {
    return {
      trustScore: 5,
      riskLevel: "high",
      autoRejected: true,
      rejectReason: "Duyuru metni başvuruya açık bir yarışma yerine yarı final geri sayımı, sonuç veya kapanmış başvuru içeriyor.",
      checks: [
        {
          code: "registration_status",
          label: "Başvuru Açıklık Kontrolü",
          status: "fail",
          detail: "Metinde kapalı başvuru / yarı final / kazanan duyurusu sinyali tespit edildi.",
        },
      ],
    };
  }
  if (event.minTeamSize < 1 || event.maxTeamSize < event.minTeamSize || event.maxTeamSize > 20) {
    return {
      trustScore: 0,
      riskLevel: "high",
      autoRejected: true,
      rejectReason: "Ekip kişi sayısı aralığı geçersiz.",
      checks: [
        {
          code: "team_size",
          label: "Ekip Kuralları",
          status: "fail",
          detail: `${event.minTeamSize}-${event.maxTeamSize} geçersiz aralık.`,
        },
      ],
    };
  }
  score += 10;
  checks.push({
    code: "sanity",
    label: "Tarih & Format Tutarlılığı",
    status: "pass",
    detail: `Son başvuru ${event.applicationDeadline}, ekip ${event.minTeamSize}-${event.maxTeamSize} kişi.`,
  });

  // 3. Duplicate Check
  const normNewTitle = normalizeTitle(event.title);
  const duplicate = existingEvents.find(
    (ex) => normalizeTitle(ex.title) === normNewTitle
  );
  if (duplicate) {
    return {
      trustScore: 10,
      riskLevel: "high",
      autoRejected: true,
      rejectReason: `Bu yarışma zaten yayında görünüyor: "${duplicate.title}"`,
      checks: [
        {
          code: "duplicate",
          label: "Mükerrer Kayıt Kontrolü",
          status: "fail",
          detail: `Mevcut kayıt ile aynı başlık: ${duplicate.id}`,
        },
      ],
    };
  }

  // 4. Apply URL Validation + Live Reachability + Trusted Platform
  const applyParsed = parseSafeHttpsUrl(event.applyUrl);
  if (!applyParsed) {
    return {
      trustScore: 0,
      riskLevel: "high",
      autoRejected: true,
      rejectReason: "Geçerli ve güvenli bir başvuru linki (https://...) girilmelidir.",
      checks: [
        {
          code: "apply_url",
          label: "Başvuru Linki",
          status: "fail",
          detail: "Geçersiz veya güvensiz URL.",
        },
      ],
    };
  }

  const applyTrusted = isTrustedPlatformHost(applyParsed.hostname);
  if (applyTrusted) {
    score += 15;
    checks.push({
      code: "apply_domain",
      label: "Güvenilir Başvuru Platformu",
      status: "pass",
      detail: `${applyParsed.hostname} tanınan etkinlik/form veya kurumsal alan adı.`,
    });
  } else {
    score += 5;
    checks.push({
      code: "apply_domain",
      label: "Başvuru Alan Adı",
      status: "warn",
      detail: `${applyParsed.hostname} özel alan adı — moderatör tarafından kontrol edilecek.`,
    });
  }

  const applyLive = await checkUrlReachable(applyParsed.toString());
  if (applyLive.ok) {
    score += 15;
    checks.push({
      code: "apply_reachable",
      label: "Canlı Link Erişimi",
      status: "pass",
      detail: `Başvuru sayfası erişilebilir (HTTP ${applyLive.status}).`,
    });
  } else {
    checks.push({
      code: "apply_reachable",
      label: "Canlı Link Erişimi",
      status: "warn",
      detail:
        "Başvuru linki otomatik doğrulamaya yanıt vermedi (bot koruması veya kırık link olabilir).",
    });
  }

  // 5. Proof URL Check (Official Instagram post / University or Company announcement)
  const proofParsed = parseSafeHttpsUrl(proofUrl);
  if (proofParsed) {
    const proofTrusted = isTrustedPlatformHost(proofParsed.hostname);
    score += proofTrusted ? 20 : 12;
    checks.push({
      code: "proof_url",
      label: "Resmi Duyuru Kanıtı",
      status: proofTrusted ? "pass" : "warn",
      detail: `Kanıt bağlantısı eklendi (${proofParsed.hostname}).`,
    });
  } else {
    checks.push({
      code: "proof_url",
      label: "Resmi Duyuru Kanıtı",
      status: "warn",
      detail: "Resmi Instagram/web duyuru kanıt linki verilmedi.",
    });
  }

  // 6. Organizer Email Institutional Check
  if (organizerEmail && organizerEmail.includes("@")) {
    const emailDomain = organizerEmail.split("@")[1]?.toLowerCase().trim() || "";
    const isInstitutional = INSTITUTIONAL_EMAIL_SUFFIXES.some((suf) =>
      emailDomain.endsWith(suf)
    );
    const isFreeMail = FREE_EMAIL_DOMAINS.has(emailDomain);
    const matchesApplyHost =
      applyParsed.hostname.toLowerCase().endsWith(emailDomain) && !isFreeMail;

    if (isInstitutional || matchesApplyHost) {
      score += 25;
      checks.push({
        code: "organizer_email",
        label: "Kurumsal / Üniversite E-postası",
        status: "pass",
        detail: `${emailDomain} kurumsal/üniversite alan adı doğrulandı.`,
      });
    } else if (!isFreeMail && emailDomain.includes(".")) {
      score += 15;
      checks.push({
        code: "organizer_email",
        label: "Şirket / Kulüp E-postası",
        status: "pass",
        detail: `Özel alan adlı e-posta (${emailDomain}).`,
      });
    } else {
      score += 5;
      checks.push({
        code: "organizer_email",
        label: "Organizatör E-postası",
        status: "warn",
        detail: `Kişisel e-posta (${emailDomain}) kullanıldı; resmi duyuru linkiyle çapraz kontrol gerekir.`,
      });
    }
  } else {
    checks.push({
      code: "organizer_email",
      label: "Organizatör E-postası",
      status: "warn",
      detail: "Kurumsal iletişim e-postası girilmedi (Topluluk gönderimi).",
    });
  }

  // 7. AI Authenticity Score & Fraud Flags (when coming from AI Poster flow)
  if (typeof input.aiAuthenticityScore === "number") {
    const flags = input.aiFraudFlags || [];
    if (flags.length > 0 || input.aiAuthenticityScore < 45) {
      checks.push({
        code: "ai_authenticity",
        label: "AI Afiş Gerçeklik Kontrolü",
        status: "warn",
        detail:
          flags.length > 0
            ? `AI uyarıları: ${flags.join(", ")}`
            : `Düşük gerçeklik skoru (${input.aiAuthenticityScore}/100).`,
      });
      score += Math.round((input.aiAuthenticityScore / 100) * 15);
    } else {
      score += 15;
      checks.push({
        code: "ai_authenticity",
        label: "AI Afiş Gerçeklik Kontrolü",
        status: "pass",
        detail: `Gemini doğrulama skoru: ${input.aiAuthenticityScore}/100 (şüpheli bulgu yok).`,
      });
    }
  } else {
    score += 10;
  }

  const finalScore = Math.max(0, Math.min(100, score));
  const riskLevel =
    finalScore >= 75 ? "low" : finalScore >= 45 ? "medium" : "high";

  return {
    trustScore: finalScore,
    riskLevel,
    autoRejected: false,
    checks,
  };
}
