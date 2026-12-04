import crypto from "crypto";
import { NextRequest } from "next/server";

export const GOOGLE_CLIENT_ID =
  process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID ||
  "899400296998-7pspum087vdfe6778cp4gtm9lamtakmn.apps.googleusercontent.com";

export const ADMIN_COOKIE_NAME = "hr_admin_session";

export interface AdminUser {
  email: string;
  name: string;
  picture?: string;
}

function getWhitelistEmails(): Set<string> {
  const raw =
    process.env.ADMIN_WHITELIST_EMAILS || "fatihsahinbm@gmail.com";
  return new Set(
    raw
      .split(",")
      .map((e) => e.trim().toLowerCase())
      .filter(Boolean)
  );
}

export function isEmailWhitelisted(email: string): boolean {
  return getWhitelistEmails().has(email.trim().toLowerCase());
}

function getSigningSecret(): string {
  return (
    process.env.ADMIN_SECRET ||
    process.env.BLOB_READ_WRITE_TOKEN ||
    GOOGLE_CLIENT_ID
  );
}

export function signAdminSession(user: AdminUser): string {
  const payloadObj = {
    email: user.email,
    name: user.name,
    picture: user.picture || "",
    exp: Math.floor(Date.now() / 1000) + 60 * 60 * 12, // 12 hours
  };
  const payloadB64 = Buffer.from(JSON.stringify(payloadObj)).toString(
    "base64url"
  );
  const sig = crypto
    .createHmac("sha256", getSigningSecret())
    .update(payloadB64)
    .digest("base64url");
  return `${payloadB64}.${sig}`;
}

export function verifyAdminSessionCookie(token?: string): AdminUser | null {
  if (!token || !token.includes(".")) return null;
  const [payloadB64, sig] = token.split(".", 2);
  if (!payloadB64 || !sig) return null;

  const expectedSig = crypto
    .createHmac("sha256", getSigningSecret())
    .update(payloadB64)
    .digest("base64url");

  const a = Buffer.from(sig);
  const b = Buffer.from(expectedSig);
  if (a.length !== b.length || !crypto.timingSafeEqual(a, b)) {
    return null;
  }

  try {
    const parsed = JSON.parse(
      Buffer.from(payloadB64, "base64url").toString("utf-8")
    ) as { email?: string; name?: string; picture?: string; exp?: number };

    if (!parsed.email || !parsed.exp) return null;
    if (parsed.exp < Math.floor(Date.now() / 1000)) return null;
    if (!isEmailWhitelisted(parsed.email)) return null;

    return {
      email: parsed.email,
      name: parsed.name || parsed.email,
      picture: parsed.picture || undefined,
    };
  } catch {
    return null;
  }
}

export async function verifyGoogleIdToken(idToken: string): Promise<{
  user?: AdminUser;
  error?: string;
  status?: number;
}> {
  if (!idToken || idToken.length < 20) {
    return { error: "Geçersiz Google oturum jetonu.", status: 400 };
  }

  try {
    const res = await fetch(
      `https://oauth2.googleapis.com/tokeninfo?id_token=${encodeURIComponent(idToken)}`,
      { cache: "no-store" }
    );
    if (!res.ok) {
      return {
        error: "Google kimlik doğrulaması başarısız veya süresi dolmuş.",
        status: 401,
      };
    }

    const data = (await res.json()) as {
      aud?: string;
      email?: string;
      email_verified?: string | boolean;
      name?: string;
      picture?: string;
      exp?: string;
    };

    if (data.aud !== GOOGLE_CLIENT_ID) {
      return {
        error: "Google Client ID uyuşmuyor.",
        status: 401,
      };
    }

    const verified =
      data.email_verified === true || data.email_verified === "true";
    if (!data.email || !verified) {
      return {
        error: "Google hesabının e-posta adresi doğrulanmamış.",
        status: 401,
      };
    }

    if (data.exp && Number(data.exp) < Math.floor(Date.now() / 1000)) {
      return {
        error: "Google oturumunun süresi dolmuş, tekrar giriş yapın.",
        status: 401,
      };
    }

    if (!isEmailWhitelisted(data.email)) {
      return {
        error: `Erişim reddedildi: ${data.email} yetkili moderatör listesinde (whitelist) değil.`,
        status: 403,
      };
    }

    return {
      user: {
        email: data.email.toLowerCase(),
        name: data.name || data.email,
        picture: data.picture,
      },
    };
  } catch {
    return {
      error: "Google doğrulama sunucusuna erişilemedi.",
      status: 502,
    };
  }
}

export async function getVerifiedAdmin(
  req: NextRequest
): Promise<AdminUser | null> {
  // 1. Check HttpOnly signed session cookie
  const cookieToken = req.cookies.get(ADMIN_COOKIE_NAME)?.value;
  const fromCookie = verifyAdminSessionCookie(cookieToken);
  if (fromCookie) return fromCookie;

  // 2. Fallback: Check Authorization: Bearer <google_id_token>
  const authHeader = req.headers.get("authorization") || "";
  if (authHeader.toLowerCase().startsWith("bearer ")) {
    const token = authHeader.slice(7).trim();
    const { user } = await verifyGoogleIdToken(token);
    if (user) return user;
  }

  return null;
}
