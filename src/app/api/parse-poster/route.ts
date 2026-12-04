import { NextRequest, NextResponse } from "next/server";

const GEMINI_PROMPT = `Sen Türkiye'deki hackathon, game jam, ideathon, datathon ve CTF yarışmalarını ayrıştıran bir veri mühendisisin.
Sana verilen duyuru metninden veya afiş görselinden SADECE geçerli JSON döndür.
ÖNEMLİ KVKK KURALI: Afişte veya metinde geçen şahsi telefon numaralarını, bireysel isimleri veya kişisel e-posta adreslerini ASLA çıkarma.

JSON şeması:
{
  "title": "Yarışma adı",
  "organizer": "Düzenleyen kulüp veya kurum",
  "type": "hackathon | game_jam | ideathon | ctf | datathon",
  "format": "online | in_person | hybrid",
  "city": "İstanbul, Ankara, İzmir veya Online",
  "applicationDeadline": "YYYY-MM-DD",
  "eventStartDate": "YYYY-MM-DD",
  "eventEndDate": "YYYY-MM-DD",
  "minTeamSize": 1,
  "maxTeamSize": 4,
  "eligibility": "all | university | high_school | professionals",
  "skills": ["ai_ml", "web_mobile", "game_dev", "cyber_ctf", "ideathon_biz", "data_science", "hardware_iot", "web3_fintech"],
  "prizeSummary": "Kısa ödül özeti",
  "prizeTypes": ["cash", "internship", "hardware", "certificate"],
  "applyUrl": "Başvuru linki veya https://instagram.com",
  "description": "Maksimum 2 cümlelik özet"
}`;

export async function POST(req: NextRequest) {
  try {
    const body = await req.json();
    const { text, imageBase64, mimeType } = body as {
      text?: string;
      imageBase64?: string;
      mimeType?: string;
    };

    if (!text && !imageBase64) {
      return NextResponse.json(
        { error: "Lütfen bir duyuru metni veya afiş görseli ekleyin." },
        { status: 400 }
      );
    }

    const apiKey = process.env.GEMINI_API_KEY;

    // Free-tier Gemini 2.5 Flash-Lite live extraction if key is configured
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
        return NextResponse.json({
          mode: "gemini_live",
          event: parsed,
        });
      }
    }

    // Zero-config local heuristic fallback so users can test immediately without an API key
    const lower = (text || "").toLowerCase();
    const detectedType = lower.includes("game jam") || lower.includes("oyun")
      ? "game_jam"
      : lower.includes("ctf") || lower.includes("siber")
      ? "ctf"
      : lower.includes("ideathon") || lower.includes("fikir")
      ? "ideathon"
      : lower.includes("datathon") || lower.includes("veri")
      ? "datathon"
      : "hackathon";

    const detectedCity = lower.includes("ankara")
      ? "Ankara"
      : lower.includes("izmir")
      ? "İzmir"
      : lower.includes("istanbul")
      ? "İstanbul"
      : "Online";

    const detectedSkills: string[] = [];
    if (lower.includes("yapay zeka") || lower.includes("ai") || lower.includes("llm"))
      detectedSkills.push("ai_ml");
    if (lower.includes("oyun") || lower.includes("unity") || lower.includes("godot"))
      detectedSkills.push("game_dev");
    if (lower.includes("ctf") || lower.includes("siber"))
      detectedSkills.push("cyber_ctf");
    if (lower.includes("web") || lower.includes("mobil") || lower.includes("app"))
      detectedSkills.push("web_mobile");
    if (detectedSkills.length === 0) detectedSkills.push("ai_ml", "web_mobile");

    return NextResponse.json({
      mode: "local_preview",
      event: {
        title: text
          ? text.split("\n")[0].slice(0, 68)
          : "Topluluk Afişi Yarışması (Önizleme)",
        organizer: "Topluluk Gönderimi",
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
        applyUrl: "https://instagram.com",
        description:
          text?.slice(0, 180) ||
          "Afişten otomatik çıkarılan topluluk duyurusu. GEMINI_API_KEY eklendiğinde Gemini 2.5 Flash-Lite görselin tamamını okur.",
      },
    });
  } catch {
    return NextResponse.json(
      { error: "Ayrıştırma sırasında beklenmedik bir hata oluştu." },
      { status: 500 }
    );
  }
}
