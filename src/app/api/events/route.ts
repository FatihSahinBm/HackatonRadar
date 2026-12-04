import { NextRequest, NextResponse } from "next/server";
import { getVerifiedAdmin, verifySameOrigin } from "@/lib/adminAuth";
import { listEventsFromDb, saveEventToDb } from "@/lib/db";
import { HackathonEvent } from "@/types/event";

export async function GET() {
  const { events, storageMode } = await listEventsFromDb();
  return NextResponse.json({ events, storageMode });
}

export async function POST(req: NextRequest) {
  if (!verifySameOrigin(req)) {
    return NextResponse.json({ error: "Geçersiz istek kaynağı." }, { status: 403 });
  }
  const admin = await getVerifiedAdmin(req);
  if (!admin) {
    return NextResponse.json(
      {
        error:
          "Doğrudan yayınlama yalnızca yetkili moderatörlere açıktır. Lütfen /api/submissions doğrulama akışını kullanın.",
      },
      { status: 403 }
    );
  }

  try {
    const body = (await req.json()) as Partial<HackathonEvent>;
    if (!body.title || !body.id) {
      return NextResponse.json(
        { error: "Geçersiz etkinlik verisi." },
        { status: 400 }
      );
    }

    const event: HackathonEvent = {
      id: body.id,
      title: body.title,
      organizer: body.organizer || "Organizatör",
      type: body.type || "hackathon",
      format: body.format || "online",
      city: body.city || "Online",
      applicationDeadline: body.applicationDeadline || "2026-12-30",
      eventStartDate: body.eventStartDate || "2027-01-10",
      eventEndDate: body.eventEndDate || "2027-01-11",
      minTeamSize: Number(body.minTeamSize || 1),
      maxTeamSize: Number(body.maxTeamSize || 4),
      eligibility: body.eligibility || "all",
      skills: body.skills?.length ? body.skills : ["ai_ml", "web_mobile"],
      prizeSummary: body.prizeSummary || "Duyuruda belirtilmiştir",
      prizeTypes: body.prizeTypes?.length ? body.prizeTypes : ["certificate"],
      applyUrl: body.applyUrl || "https://instagram.com",
      sourcePlatform: body.sourcePlatform || "organizer_portal",
      sourceHandle: body.sourceHandle || "Organizatör",
      sourceUrl: body.sourceUrl || body.applyUrl || "https://instagram.com",
      description: body.description || "Doğrulanmış etkinlik.",
      isVerified: true,
      updatedAt: new Date().toISOString(),
    };

    const result = await saveEventToDb(event);
    return NextResponse.json({ event, ...result }, { status: 201 });
  } catch {
    return NextResponse.json(
      { error: "Etkinlik kaydedilemedi." },
      { status: 500 }
    );
  }
}
