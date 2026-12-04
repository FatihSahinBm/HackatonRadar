// Lightweight sliding-window in-memory rate limiter per IP + route bucket
const buckets = new Map<string, number[]>();

export function checkRateLimit(
  key: string,
  limit: number,
  windowMs: number
): { allowed: boolean; retryAfterSec: number } {
  const now = Date.now();
  const cutoff = now - windowMs;
  const hits = (buckets.get(key) || []).filter((ts) => ts > cutoff);

  if (hits.length >= limit) {
    const oldest = hits[0];
    const retryAfterSec = Math.max(1, Math.ceil((oldest + windowMs - now) / 1000));
    buckets.set(key, hits);
    return { allowed: false, retryAfterSec };
  }

  hits.push(now);
  buckets.set(key, hits);

  // Prevent unbounded map growth
  if (buckets.size > 2000) {
    for (const [k, v] of buckets.entries()) {
      if (v.every((ts) => ts <= cutoff)) buckets.delete(k);
    }
  }

  return { allowed: true, retryAfterSec: 0 };
}

export function getClientIp(headers: Headers): string {
  const xff = headers.get("x-forwarded-for");
  if (xff) return xff.split(",")[0].trim();
  return headers.get("x-real-ip") || "unknown";
}
