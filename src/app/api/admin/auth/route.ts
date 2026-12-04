import { NextRequest, NextResponse } from "next/server";
import {
  ADMIN_COOKIE_NAME,
  getVerifiedAdmin,
  signAdminSession,
  verifyGoogleIdToken,
} from "@/lib/adminAuth";

export async function GET(req: NextRequest) {
  const admin = await getVerifiedAdmin(req);
  if (!admin) {
    return NextResponse.json({ authenticated: false }, { status: 200 });
  }
  return NextResponse.json({ authenticated: true, user: admin });
}

export async function POST(req: NextRequest) {
  try {
    const body = (await req.json()) as { credential?: string };
    const result = await verifyGoogleIdToken(body.credential || "");

    if (!result.user) {
      return NextResponse.json(
        { error: result.error || "Yetkisiz erişim." },
        { status: result.status || 401 }
      );
    }

    const sessionToken = signAdminSession(result.user);
    const res = NextResponse.json({
      authenticated: true,
      user: result.user,
    });

    res.cookies.set(ADMIN_COOKIE_NAME, sessionToken, {
      httpOnly: true,
      secure: process.env.NODE_ENV === "production",
      sameSite: "lax",
      path: "/",
      maxAge: 60 * 60 * 12, // 12 hours
    });

    return res;
  } catch {
    return NextResponse.json(
      { error: "Oturum açma sırasında hata oluştu." },
      { status: 500 }
    );
  }
}

export async function DELETE() {
  const res = NextResponse.json({ ok: true });
  res.cookies.set(ADMIN_COOKIE_NAME, "", {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax",
    path: "/",
    maxAge: 0,
  });
  return res;
}
