import crypto from "crypto";
import { NextRequest, NextResponse } from "next/server";
import { listSubmissionsFromDb, reviewSubmissionInDb } from "@/lib/db";

function isAdminAuthorized(req: NextRequest): boolean {
  const expected = process.env.ADMIN_SECRET?.trim();
  const provided = req.headers.get("x-admin-secret")?.trim() || "";
  if (!expected || !provided) return false;
  const a = Buffer.from(expected);
  const b = Buffer.from(provided);
  if (a.length !== b.length) return false;
  return crypto.timingSafeEqual(a, b);
}

export async function GET(req: NextRequest) {
  if (!isAdminAuthorized(req)) {
    return NextResponse.json(
      { error: "Yetkisiz erişim. Geçerli bir admin anahtarı girin." },
      { status: 401 }
    );
  }

  const { submissions, storageMode } = await listSubmissionsFromDb();
  return NextResponse.json({ submissions, storageMode });
}

export async function PATCH(req: NextRequest) {
  if (!isAdminAuthorized(req)) {
    return NextResponse.json(
      { error: "Yetkisiz erişim." },
      { status: 401 }
    );
  }

  try {
    const body = (await req.json()) as {
      trackingId?: string;
      decision?: "approved" | "rejected";
      reviewNote?: string;
    };

    if (
      !body.trackingId ||
      (body.decision !== "approved" && body.decision !== "rejected")
    ) {
      return NextResponse.json(
        { error: "trackingId ve decision (approved | rejected) gereklidir." },
        { status: 400 }
      );
    }

    const result = await reviewSubmissionInDb(
      body.trackingId,
      body.decision,
      body.reviewNote
    );

    if (!result.submission) {
      return NextResponse.json(
        { error: "Başvuru bulunamadı." },
        { status: 404 }
      );
    }

    return NextResponse.json(result);
  } catch {
    return NextResponse.json(
      { error: "Onay işlemi başarısız oldu." },
      { status: 500 }
    );
  }
}
