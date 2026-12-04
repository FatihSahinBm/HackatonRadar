import crypto from "crypto";
import { NextRequest, NextResponse } from "next/server";
import { verifyAiVerdict } from "@/lib/adminAuth";
import {
  listEventsFromDb,
  listSubmissionsFromDb,
  saveSubmissionToDb,
} from "@/lib/db";
import { checkRateLimit, getClientIp } from "@/lib/rateLimit";
import { verifySubmission } from "@/lib/verification";
import {
  EventSubmission,
  HackathonEvent,
  SubmissionChannel,
} from "@/types/event";

export async function GET(req: NextRequest) {
  const trackingId = req.nextUrl.searchParams.get("trackingId")?.trim().toUpperCase();
  if (!trackingId) {
    return NextResponse.json(
      { error: "trackingId parametresi gereklidir." },
      { status: 400 }
    );
  }

  const { submissions } = await listSubmissionsFromDb();
  const found = submissions.find((s) => s.trackingId === trackingId);
  if (!found) {
    return NextResponse.json(
      { error: "Bu takip koduna ait bir başvuru bulunamadı." },
      { status: 404 }
    );
  }

  // Publicly safe status response (never leaks organizerEmail)
  return NextResponse.json({
    trackingId: found.trackingId,
    status: found.status,
    title: found.event.title,
    organizer: found.event.organizer,
    trustScore: found.verification.trustScore,
    riskLevel: found.verification.riskLevel,
    submittedAt: found.submittedAt,
    reviewedAt: found.reviewedAt,
    reviewNote: found.reviewNote,
  });
}

export async function POST(req: NextRequest) {
  const ip = getClientIp(req.headers);
  const rl = checkRateLimit(`submit:${ip}`, 5, 60_000);
  if (!rl.allowed) {
    return NextResponse.json(
      { error: `Çok fazla başvuru gönderildi. Lütfen ${rl.retryAfterSec} saniye sonra tekrar deneyin.` },
      { status: 429 }
    );
  }

  try {
    const body = (await req.json()) as {
      channel?: SubmissionChannel;
      organizerEmail?: string;
      organizerRole?: string;
      proofUrl?: string;
      honeypot?: string;
      aiVerdictToken?: string;
      event?: Partial<HackathonEvent>;
    };

    const ev = body.event;
    if (!ev?.title?.trim() || !ev?.organizer?.trim() || !ev?.applyUrl?.trim()) {
      return NextResponse.json(
        {
          error:
            "Yarışma adı, düzenleyen kurum/kulüp ve geçerli bir başvuru linki zorunludur.",
        },
        { status: 400 }
      );
    }

    const proofUrl = (body.proofUrl || "").trim();
    if (!proofUrl) {
      return NextResponse.json(
        {
          error:
            "Sahte yarışmaları önlemek için resmi duyuru kanıt linki (Instagram gönderisi, üniversite/kulüp duyurusu veya resmi web sayfası) zorunludur.",
        },
        { status: 400 }
      );
    }

    const channel: SubmissionChannel =
      body.channel === "ai_poster" ? "ai_poster" : "organizer_form";

    const slug = ev.title
      .toLocaleLowerCase("tr-TR")
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 36);
    const shortRand = crypto.randomBytes(2).toString("hex").toUpperCase();
    const trackingId = `HR-${shortRand}${Math.floor(10 + Math.random() * 89)}`;

    const normalizedEvent: HackathonEvent = {
      id: `${channel === "organizer_form" ? "org" : "comm"}-${slug || "event"}-${shortRand.toLowerCase()}`,
      title: ev.title.trim().slice(0, 120),
      organizer: ev.organizer.trim().slice(0, 100),
      type: ev.type || "hackathon",
      format: ev.format || "online",
      city: (ev.city || "Online").trim(),
      applicationDeadline: ev.applicationDeadline || "",
      eventStartDate: ev.eventStartDate || ev.applicationDeadline || "",
      eventEndDate: ev.eventEndDate || ev.eventStartDate || ev.applicationDeadline || "",
      minTeamSize: Number(ev.minTeamSize || 1),
      maxTeamSize: Number(ev.maxTeamSize || 4),
      eligibility: ev.eligibility || "all",
      skills: ev.skills?.length ? ev.skills : ["ai_ml", "web_mobile"],
      prizeSummary: (ev.prizeSummary || "Ödül bilgisi duyuruda yer almaktadır")
        .trim()
        .slice(0, 140),
      prizeTypes: ev.prizeTypes?.length ? ev.prizeTypes : ["certificate"],
      applyUrl: ev.applyUrl.trim(),
      sourcePlatform:
        channel === "organizer_form" ? "organizer_portal" : "community_submit",
      sourceHandle:
        body.organizerRole?.trim() ||
        (channel === "organizer_form" ? "Organizatör" : "Topluluk AI"),
      sourceUrl: proofUrl,
      description: (ev.description || "").trim().slice(0, 320),
      isVerified: false, // Becomes true ONLY after admin approval
      updatedAt: new Date().toISOString(),
    };

    // Only trust cryptographically server-signed AI verdicts (never raw client scores)
    const verifiedAi = verifyAiVerdict(body.aiVerdictToken);

    const { events: existingEvents } = await listEventsFromDb();
    const verification = await verifySubmission({
      event: normalizedEvent,
      proofUrl,
      organizerEmail: body.organizerEmail?.trim(),
      existingEvents,
      aiAuthenticityScore: verifiedAi?.authenticityScore,
      aiFraudFlags: verifiedAi?.fraudFlags,
      honeypot: body.honeypot,
    });

    if (verification.autoRejected) {
      return NextResponse.json(
        {
          error:
            verification.rejectReason ||
            "Gönderim otomatik doğrulama güvenlik kontrollerinden geçemedi.",
          verification,
        },
        { status: 422 }
      );
    }

    const submission: EventSubmission = {
      trackingId,
      status: "pending",
      channel,
      organizerEmail: body.organizerEmail?.trim() || undefined,
      organizerRole: body.organizerRole?.trim() || undefined,
      proofUrl,
      event: normalizedEvent,
      verification,
      submittedAt: new Date().toISOString(),
    };

    const saved = await saveSubmissionToDb(submission);

    return NextResponse.json(
      {
        trackingId,
        status: "pending",
        persisted: saved.persisted,
        verification,
        message:
          "Başvurunuz güvenlik kontrollerinden geçti ve doğrulama kuyruğuna alındı. Onaylandığında 'Doğrulanmış' rozetiyle yayına alınacaktır.",
      },
      { status: 201 }
    );
  } catch {
    return NextResponse.json(
      { error: "Başvuru işlenirken beklenmedik bir hata oluştu." },
      { status: 500 }
    );
  }
}
