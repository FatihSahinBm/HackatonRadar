import crypto from "crypto";
import { NextRequest } from "next/server";

export const GOOGLE_CLIENT_ID =
  process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID ||
  "26181784006-8jpjghvn8s7727dqhlks8p1qqrdfs6q2.apps.googleusercontent.com";

export const ADMIN_COOKIE_NAME = "hr_admin_session";

const VALID_GOOGLE_ISSUERS = new Set([
  "https://accounts.google.com",
  "accounts.google.com",
]);

export interface AdminUser {
  email: string;
  name: string;
  picture?: string;
}

function getWhitelistEmails(): Set<string> {
  const raw = process.env.ADMIN_WHITELIST_EMAILS || "fatihsahinbm@gmail.com";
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

/**
 * Fail-closed secret retrieval: NEVER falls back to public values like GOOGLE_CLIENT_ID.
 */
function getSigningSecret(): string | null {
  const secret = process.env.ADMIN_SECRET?.trim();
  if (!secret || secret.length < 16) return null;
  return secret;
}

function deriveAesKey(secret: string): Buffer {
  return crypto.createHash("sha256").update(secret).digest();
}

export function encryptSensitiveText(plain?: string): string | undefined {
  if (!plain) return undefined;
  if (plain.startsWith("enc:v1:")) return plain;
  const secret = getSigningSecret();
  if (!secret) return undefined; // Never store unencrypted PII in public Blob
  const key = deriveAesKey(secret);
  const iv = crypto.randomBytes(12);
  const cipher = crypto.createCipheriv("aes-256-gcm", key, iv);
  const encrypted = Buffer.concat([
    cipher.update(plain, "utf8"),
    cipher.final(),
  ]);
  const tag = cipher.getAuthTag();
  return `enc:v1:${iv.toString("base64url")}.${tag.toString("base64url")}.${encrypted.toString("base64url")}`;
}

export function decryptSensitiveText(value?: string): string | undefined {
  if (!value) return undefined;
  if (!value.startsWith("enc:v1:")) return value;
  const secret = getSigningSecret();
  if (!secret) return undefined;
  try {
    const parts = value.slice("enc:v1:".length).split(".");
    if (parts.length !== 3) return undefined;
    const key = deriveAesKey(secret);
    const iv = Buffer.from(parts[0], "base64url");
    const tag = Buffer.from(parts[1], "base64url");
    const data = Buffer.from(parts[2], "base64url");
    const decipher = crypto.createDecipheriv("aes-256-gcm", key, iv);
    decipher.setAuthTag(tag);
    return Buffer.concat([decipher.update(data), decipher.final()]).toString(
      "utf8"
    );
  } catch {
    return undefined;
  }
}

export function signAiVerdict(payload: {
  authenticityScore: number;
  fraudFlags: string[];
}): string | null {
  const secret = getSigningSecret();
  if (!secret) return null;
  const body = Buffer.from(
    JSON.stringify({
      authenticityScore: payload.authenticityScore,
      fraudFlags: payload.fraudFlags.slice(0, 5),
      exp: Math.floor(Date.now() / 1000) + 60 * 30, // 30 minutes
    })
  ).toString("base64url");
  const sig = crypto
    .createHmac("sha256", secret)
    .update(`ai:${body}`)
    .digest("base64url");
  return `${body}.${sig}`;
}

export function verifyAiVerdict(token?: string): {
  authenticityScore: number;
  fraudFlags: string[];
} | null {
  const secret = getSigningSecret();
  if (!secret || !token || !token.includes(".")) return null;
  const [body, sig] = token.split(".", 2);
  if (!body || !sig) return null;
  const expected = crypto
    .createHmac("sha256", secret)
    .update(`ai:${body}`)
    .digest("base64url");
  const a = Buffer.from(sig);
  const b = Buffer.from(expected);
  if (a.length !== b.length || !crypto.timingSafeEqual(a, b)) return null;
  try {
    const parsed = JSON.parse(
      Buffer.from(body, "base64url").toString("utf8")
    ) as { authenticityScore?: number; fraudFlags?: string[]; exp?: number };
    if (!parsed.exp || parsed.exp < Math.floor(Date.now() / 1000)) return null;
    if (typeof parsed.authenticityScore !== "number") return null;
    return {
      authenticityScore: Math.max(0, Math.min(100, parsed.authenticityScore)),
      fraudFlags: Array.isArray(parsed.fraudFlags) ? parsed.fraudFlags : [],
    };
  } catch {
    return null;
  }
}

export function signAdminSession(user: AdminUser): string | null {
  const secret = getSigningSecret();
  if (!secret) return null;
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
    .createHmac("sha256", secret)
    .update(payloadB64)
    .digest("base64url");
  return `${payloadB64}.${sig}`;
}

export function verifyAdminSessionCookie(token?: string): AdminUser | null {
  const secret = getSigningSecret();
  if (!secret || !token || !token.includes(".")) return null;
  const [payloadB64, sig] = token.split(".", 2);
  if (!payloadB64 || !sig) return null;

  const expectedSig = crypto
    .createHmac("sha256", secret)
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

export function verifySameOrigin(req: NextRequest): boolean {
  const origin = req.headers.get("origin");
  if (!origin) return true; // Non-browser or same-origin navigation without Origin header
  try {
    const originHost = new URL(origin).host.toLowerCase();
    const requestHost = (
      req.headers.get("x-forwarded-host") ||
      req.headers.get("host") ||
      ""
    ).toLowerCase();
    return Boolean(requestHost && originHost === requestHost);
  } catch {
    return false;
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
      iss?: string;
      aud?: string;
      email?: string;
      email_verified?: string | boolean;
      name?: string;
      picture?: string;
      exp?: string;
    };

    if (!data.iss || !VALID_GOOGLE_ISSUERS.has(data.iss)) {
      return {
        error: "Geçersiz kimlik sağlayıcı (issuer).",
        status: 401,
      };
    }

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

    if (!data.exp || Number(data.exp) < Math.floor(Date.now() / 1000)) {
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
  const cookieToken = req.cookies.get(ADMIN_COOKIE_NAME)?.value;
  const fromCookie = verifyAdminSessionCookie(cookieToken);
  if (fromCookie) return fromCookie;

  const authHeader = req.headers.get("authorization") || "";
  if (authHeader.toLowerCase().startsWith("bearer ")) {
    const token = authHeader.slice(7).trim();
    const { user } = await verifyGoogleIdToken(token);
    if (user) return user;
  }

  return null;
}
