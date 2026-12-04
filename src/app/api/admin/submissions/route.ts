import { NextRequest, NextResponse } from "next/server";
import { getVerifiedAdmin, verifySameOrigin } from "@/lib/adminAuth";
import { listSubmissionsFromDb, reviewSubmissionInDb } from "@/lib/db";

export async function GET(req: NextRequest) {
  const admin = await getVerifiedAdmin(req);
  if (!admin) {
    return NextResponse.json(
      { error: "Yetkisiz erişim. Yetkili Google hesabınızla giriş yapın." },
      { status: 401 }
    );
  }

  const { submissions, storageMode } = await listSubmissionsFromDb();
  return NextResponse.json({ submissions, storageMode, admin });
}

export async function PATCH(req: NextRequest) {
  if (!verifySameOrigin(req)) {
    return NextResponse.json({ error: "Geçersiz istek kaynağı." }, { status: 403 });
  }
  const admin = await getVerifiedAdmin(req);
  if (!admin) {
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
