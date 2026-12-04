import { NextRequest, NextResponse } from "next/server";
import { signAiVerdict } from "@/lib/adminAuth";
import { checkRateLimit, getClientIp } from "@/lib/rateLimit";

const ALLOWED_IMAGE_MIMES = new Set(["image/png", "image/jpeg", "image/webp"]);
const MAX_IMAGE_BASE64_CHARS = 6_000_000; // ~4.5 MB raw image
const MAX_TEXT_CHARS = 4000;

const GEMINI_PROMPT = `Sen Türkiye'deki hackathon, game jam, ideathon, datathon ve CTF yarışmalarını doğrulayan ve ayrıştıran bir veri mühendisisin.
Sana verilen duyuru metninden veya afiş görselinden SADECE geçerli JSON döndür.

ÖNEMLİ SAHTE/SPAM KONTROLÜ:
- Eğer içerik gerçek bir teknoloji yarışması (hackathon, game jam, ideathon, datathon, CTF) DEĞİLSE "isCompetition": false yap.
- Eğer katılımcılardan şüpheli para/IBAN/kripto talep ediliyorsa, bahis/kumar/dolandırıcılık sinyali varsa veya tamamen uydurma/anlamsızsa "fraudFlags" dizisine Türkçe neden yaz ve "authenticityScore" değerini düşür (0-40).
- KVKK KURALI: Afişte veya metinde geçen şahsi telefon numaralarını, bireysel isimleri veya kişisel e-posta adreslerini ASLA çıkarma.

JSON şeması:
{
  "isCompetition": true,
  "authenticityScore": 85,
  "fraudFlags": [],
  "title": "Yarışma adı",
  "organizer": "Düzenleyen kulüp veya kurum",
  "type": "hackathon | game_jam | ideathon | ctf | datathon",
  "format": "online | in_person | hybrid",
  "city": "İstanbul, Ankara, İzmir, Gaziantep veya Online",
  "applicationDeadline": "YYYY-MM-DD",
  "eventStartDate": "YYYY-MM-DD",
  "eventEndDate": "YYYY-MM-DD",
  "minTeamSize": 1,
  "maxTeamSize": 4,
  "eligibility": "all | university | high_school | professionals",
  "skills": ["ai_ml", "web_mobile", "game_dev", "cyber_ctf", "ideathon_biz", "data_science", "hardware_iot", "web3_fintech"],
  "prizeSummary": "Kısa ödül özeti",
  "prizeTypes": ["cash", "internship", "hardware", "certificate"],
  "applyUrl": "Varsa başvuru linki yoksa boş string",
  "description": "Maksimum 2 cümlelik özet"
}`;

export async function POST(req: NextRequest) {
  const ip = getClientIp(req.headers);
  const rl = checkRateLimit(`parse:${ip}`, 10, 60_000);
  if (!rl.allowed) {
    return NextResponse.json(
      { error: `Çok fazla AI isteği. Lütfen ${rl.retryAfterSec} saniye sonra tekrar deneyin.` },
      { status: 429 }
    );
  }

  try {
    const body = (await req.json()) as {
      text?: string;
      imageBase64?: string;
      mimeType?: string;
    };
    const { text, imageBase64, mimeType } = body;

    if (!text && !imageBase64) {
      return NextResponse.json(
        { error: "Lütfen bir duyuru metni veya afiş görseli ekleyin." },
        { status: 400 }
      );
    }

    if (text && text.length > MAX_TEXT_CHARS) {
      return NextResponse.json(
        { error: "Duyuru metni en fazla 4.000 karakter olabilir." },
        { status: 413 }
      );
    }

    if (imageBase64) {
      if (imageBase64.length > MAX_IMAGE_BASE64_CHARS) {
        return NextResponse.json(
          { error: "Afiş görseli en fazla 4 MB olabilir." },
          { status: 413 }
        );
      }
      if (!mimeType || !ALLOWED_IMAGE_MIMES.has(mimeType)) {
        return NextResponse.json(
          { error: "Yalnızca PNG, JPG veya WEBP görseller desteklenir." },
          { status: 400 }
        );
      }
    }

    const apiKey = process.env.GEMINI_API_KEY;

    if (apiKey) {
      const parts: Array<Record<string, unknown>> = [{ text: GEMINI_PROMPT }];
      if (text) {
        parts.push({ text: `Duyuru Metni:\n${text}` });
      }
      if (imageBase64 && mimeType) {
        parts.push({
          inline_data: {
            mime_type: mimeType,
            data: imageBase64,
          },
        });
      }

      const geminiRes = await fetch(
        `https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent?key=${apiKey}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            contents: [{ parts }],
            generationConfig: {
              responseMimeType: "application/json",
              temperature: 0.1,
            },
          }),
        }
      );

      if (geminiRes.ok) {
        const data = await geminiRes.json();
        const rawText =
          data?.candidates?.[0]?.content?.parts?.[0]?.text ?? "{}";
        const parsed = JSON.parse(rawText);

        if (parsed.isCompetition === false) {
          return NextResponse.json(
            {
              error:
                "AI doğrulaması bu içeriğin gerçek bir hackathon, game jam, ideathon veya CTF duyurusu olmadığını tespit etti.",
              fraudFlags: parsed.fraudFlags || ["Teknoloji yarışması tespit edilemedi"],
            },
            { status: 422 }
          );
        }

        const authScore =
          typeof parsed.authenticityScore === "number"
            ? Math.max(0, Math.min(100, parsed.authenticityScore))
            : 80;
        const flags = Array.isArray(parsed.fraudFlags) ? parsed.fraudFlags : [];
        const aiVerdictToken = signAiVerdict({
          authenticityScore: authScore,
          fraudFlags: flags,
        });

        return NextResponse.json({
          mode: "gemini_live",
          authenticityScore: authScore,
          fraudFlags: flags,
          aiVerdictToken,
          event: parsed,
        });
      }
    }

    // Local heuristic fallback when GEMINI_API_KEY is missing or temporarily unavailable
    const lower = (text || "").toLowerCase();
    const looksLikeCompetition =
      !text ||
      /(hackathon|game\s*jam|ideathon|datathon|ctf|yarışma|maraton|ödül|başvuru)/i.test(
        lower
      );

    if (!looksLikeCompetition) {
      return NextResponse.json(
        {
          error:
            "Gönderilen metinde hackathon, game jam, ideathon veya CTF duyurusu tespit edilemedi.",
        },
        { status: 422 }
      );
    }

    const detectedType =
      lower.includes("game jam") || lower.includes("oyun")
        ? "game_jam"
        : lower.includes("ctf") || lower.includes("siber")
        ? "ctf"
        : lower.includes("ideathon") || lower.includes("fikir")
        ? "ideathon"
        : lower.includes("datathon") || lower.includes("veri")
        ? "datathon"
        : "hackathon";

    const detectedCity = lower.includes("gaziantep")
      ? "Gaziantep"
      : lower.includes("ankara")
      ? "Ankara"
      : lower.includes("izmir")
      ? "İzmir"
      : lower.includes("istanbul")
      ? "İstanbul"
      : "Online";

    const detectedSkills: string[] = [];
    if (
      lower.includes("yapay zeka") ||
      lower.includes("ai") ||
      lower.includes("llm")
    )
      detectedSkills.push("ai_ml");
    if (
      lower.includes("oyun") ||
      lower.includes("unity") ||
      lower.includes("godot")
    )
      detectedSkills.push("game_dev");
    if (lower.includes("ctf") || lower.includes("siber"))
      detectedSkills.push("cyber_ctf");
    if (
      lower.includes("web") ||
      lower.includes("mobil") ||
      lower.includes("app")
    )
      detectedSkills.push("web_mobile");
    if (detectedSkills.length === 0) detectedSkills.push("ai_ml", "web_mobile");

    return NextResponse.json({
      mode: "local_preview",
      authenticityScore: 65,
      fraudFlags: [],
      event: {
        title: text
          ? text.split("\n")[0].slice(0, 68)
          : "Afişten Okunan Yarışma",
        organizer: "",
        type: detectedType,
        format: detectedCity === "Online" ? "online" : "in_person",
        city: detectedCity,
        applicationDeadline: "2026-12-29",
        eventStartDate: "2027-01-10",
        eventEndDate: "2027-01-11",
        minTeamSize: 2,
        maxTeamSize: 4,
        eligibility: "all",
        skills: detectedSkills,
        prizeSummary: "Ödül detayları duyuruda belirtilmiştir",
        prizeTypes: ["cash", "certificate"],
        applyUrl: "",
        description: text?.slice(0, 180) || "",
      },
    });
  } catch {
    return NextResponse.json(
      { error: "Ayrıştırma sırasında beklenmedik bir hata oluştu." },
      { status: 500 }
    );
  }
}
