import { neon, NeonQueryFunction } from "@neondatabase/serverless";
import { list, put } from "@vercel/blob";
import seedEvents from "@/data/events.json";
import { decryptSensitiveText, encryptSensitiveText } from "@/lib/adminAuth";
import {
  EventSubmission,
  HackathonEvent,
  SubmissionStatus,
} from "@/types/event";

export type StorageMode = "neon_postgres" | "vercel_blob" | "json_fallback";

const EVENTS_BLOB_PATH = "hackaton-radar/events.json";
const SUBMISSIONS_BLOB_PATH = "hackaton-radar/submissions.json";

let schemaInitialized = false;
// Local dev in-memory fallback when neither Neon nor Vercel Blob token is present
const memorySubmissions: EventSubmission[] = [];

function getDbUrl(): string | null {
  return process.env.DATABASE_URL || process.env.POSTGRES_URL || null;
}

function hasVercelBlob(): boolean {
  return Boolean(process.env.BLOB_READ_WRITE_TOKEN);
}

const HARD_CLOSED_EVENT_REGEX =
  /(yarı\s*final(?:ine|i\s+için|e\s+sadece|e\s+son)|finale\s+(?:sadece|son)\s+\d+|finalistler(?:imiz)?\s+(?:belli|açıklandı)|kazananlar(?:ımız)?\s+(?:belli|açıklandı)|başvurular(?:ımız)?\s+(?:sona\s+erdi|kapandı|tamamlandı)|kontenjan(?:ımız)?\s+doldu|applications?\s+(?:are\s+)?closed|mentorlar[ıi](?:mız)?\s+karşınızda|aftermovie)/i;

function parseIsoDayUtc(iso?: string): number | null {
  if (!iso) return null;
  const parts = iso.slice(0, 10).split("-").map(Number);
  if (parts.length !== 3 || parts.some(Number.isNaN)) return null;
  return Date.UTC(parts[0], parts[1] - 1, parts[2]);
}

function isCommunityApprovedEvent(ev: HackathonEvent): boolean {
  return (
    ev.id.startsWith("sub-") ||
    ev.sourcePlatform === "community_submit" ||
    ev.sourcePlatform === "organizer_portal"
  );
}

function isWithinListingWindow(ev: HackathonEvent): boolean {
  if (!ev.applicationDeadline) return false;

  const trNow = new Date(Date.now() + 3 * 60 * 60 * 1000);
  const todayMidnight = Date.UTC(
    trNow.getUTCFullYear(),
    trNow.getUTCMonth(),
    trNow.getUTCDate()
  );

  const deadlineMs = parseIsoDayUtc(ev.applicationDeadline);
  if (deadlineMs === null) return false;
  const diffDays = Math.round((deadlineMs - todayMidnight) / (1000 * 60 * 60 * 24));
  // Hide completely once more than 2 days have passed after deadline
  if (diffDays < -2) return false;

  // Hide events whose end date already passed (> 2 days ago) or with impossible date order
  const startMs = parseIsoDayUtc(ev.eventStartDate);
  const endMs = parseIsoDayUtc(ev.eventEndDate);
  if (endMs !== null) {
    const endDiffDays = Math.round((endMs - todayMidnight) / (1000 * 60 * 60 * 24));
    if (endDiffDays < -2) return false;
    if (deadlineMs > endMs) return false;
  }
  if (ev.format === "in_person" && startMs !== null && deadlineMs > startMs) {
    return false;
  }

  // Block broken Google redirect URLs and closed/countdown/recap announcements
  const lowUrl = (ev.applyUrl || "").toLowerCase();
  if (lowUrl.includes("google.com/goto") || lowUrl.includes("google.com/url")) {
    return false;
  }
  if (HARD_CLOSED_EVENT_REGEX.test(`${ev.title} ${ev.description}`)) {
    return false;
  }

  return true;
}

function mergeEvents(
  primary: HackathonEvent[],
  seed: HackathonEvent[]
): HackathonEvent[] {
  const map = new Map<string, HackathonEvent>();
  for (const ev of seed) map.set(ev.id, ev);
  for (const ev of primary) map.set(ev.id, ev);
  return Array.from(map.values())
    .filter(isWithinListingWindow)
    .sort((a, b) =>
      (a.applicationDeadline || "9999-12-31").localeCompare(
        b.applicationDeadline || "9999-12-31"
      )
    );
}

async function ensureSchemaAndSeed(sql: NeonQueryFunction<false, false>) {
  if (schemaInitialized) return;

  await sql`
    CREATE TABLE IF NOT EXISTS events (
      id TEXT PRIMARY KEY,
      payload JSONB NOT NULL,
      application_deadline TEXT NOT NULL,
      updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )
  `;

  await sql`
    CREATE TABLE IF NOT EXISTS submissions (
      tracking_id TEXT PRIMARY KEY,
      status TEXT NOT NULL DEFAULT 'pending',
      payload JSONB NOT NULL,
      submitted_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )
  `;

  const items = seedEvents as HackathonEvent[];
  for (const ev of items) {
    await sql`
      INSERT INTO events (id, payload, application_deadline, updated_at)
      VALUES (${ev.id}, ${JSON.stringify(ev)}::jsonb, ${ev.applicationDeadline}, NOW())
      ON CONFLICT (id) DO NOTHING
    `;
  }

  schemaInitialized = true;
}

async function readJsonBlob<T>(blobPath: string, fallback: T): Promise<T> {
  const { blobs } = await list({ prefix: blobPath, limit: 5 });
  const target = blobs.find((b) => b.pathname === blobPath) || blobs[0];
  if (!target) {
    return fallback;
  }
  const res = await fetch(`${target.url}?t=${Date.now()}`, {
    cache: "no-store",
  });
  if (!res.ok) return fallback;
  return (await res.json()) as T;
}

async function writeJsonBlob<T>(blobPath: string, data: T): Promise<void> {
  await put(blobPath, JSON.stringify(data, null, 2), {
    access: "public",
    addRandomSuffix: false,
    allowOverwrite: true,
    contentType: "application/json",
  });
}

async function readEventsFromVercelBlob(): Promise<HackathonEvent[]> {
  const stored = await readJsonBlob<HackathonEvent[] | null>(
    EVENTS_BLOB_PATH,
    null
  );
  // Treat src/data/events.json as source of truth for automated/scraped events;
  // only merge admin-approved community submissions from Blob so stale scraped
  // entries deleted from events.json never resurrect.
  const communityApproved = (stored || []).filter(isCommunityApprovedEvent);
  return mergeEvents(communityApproved, seedEvents as HackathonEvent[]);
}

export async function listEventsFromDb(): Promise<{
  events: HackathonEvent[];
  storageMode: StorageMode;
}> {
  const url = getDbUrl();
  if (url) {
    try {
      const sql = neon(url);
      await ensureSchemaAndSeed(sql);
      const rows = (await sql`
        SELECT payload
        FROM events
        ORDER BY application_deadline ASC
        LIMIT 250
      `) as Array<{ payload: HackathonEvent }>;

      return {
        events: rows.map((r) => r.payload).filter(isWithinListingWindow),
        storageMode: "neon_postgres",
      };
    } catch (err) {
      console.error("[NeonDB] Falling back:", err);
    }
  }

  if (hasVercelBlob()) {
    try {
      const events = await readEventsFromVercelBlob();
      return { events, storageMode: "vercel_blob" };
    } catch (err) {
      console.error("[VercelBlob] Falling back:", err);
    }
  }

  return {
    events: (seedEvents as HackathonEvent[]).filter(isWithinListingWindow),
    storageMode: "json_fallback",
  };
}

export async function saveEventToDb(
  event: HackathonEvent
): Promise<{ persisted: boolean; storageMode: StorageMode }> {
  const url = getDbUrl();
  if (url) {
    try {
      const sql = neon(url);
      await ensureSchemaAndSeed(sql);
      await sql`
        INSERT INTO events (id, payload, application_deadline, updated_at)
        VALUES (${event.id}, ${JSON.stringify(event)}::jsonb, ${event.applicationDeadline}, NOW())
        ON CONFLICT (id) DO UPDATE SET
          payload = EXCLUDED.payload,
          application_deadline = EXCLUDED.application_deadline,
          updated_at = NOW()
      `;
      return { persisted: true, storageMode: "neon_postgres" };
    } catch (err) {
      console.error("[NeonDB] Save failed:", err);
    }
  }

  if (hasVercelBlob()) {
    try {
      const stored = await readJsonBlob<HackathonEvent[]>(EVENTS_BLOB_PATH, []);
      const communityOnly = stored.filter(
        (item) => isCommunityApprovedEvent(item) && item.id !== event.id
      );
      communityOnly.unshift(event);
      await writeJsonBlob(EVENTS_BLOB_PATH, communityOnly);
      return { persisted: true, storageMode: "vercel_blob" };
    } catch (err) {
      console.error("[VercelBlob] Save failed:", err);
    }
  }

  return { persisted: false, storageMode: "json_fallback" };
}

// ---------- Moderation Queue (Submissions) ----------

export async function listSubmissionsFromDb(): Promise<{
  submissions: EventSubmission[];
  storageMode: StorageMode;
}> {
  const url = getDbUrl();
  if (url) {
    try {
      const sql = neon(url);
      await ensureSchemaAndSeed(sql);
      const rows = (await sql`
        SELECT payload
        FROM submissions
        ORDER BY submitted_at DESC
        LIMIT 200
      `) as Array<{ payload: EventSubmission }>;
      return {
        submissions: rows.map((r) => r.payload),
        storageMode: "neon_postgres",
      };
    } catch (err) {
      console.error("[NeonDB] List submissions failed:", err);
    }
  }

  if (hasVercelBlob()) {
    try {
      const items = await readJsonBlob<EventSubmission[]>(
        SUBMISSIONS_BLOB_PATH,
        []
      );
      return {
        submissions: items
          .map((s) => ({
            ...s,
            organizerEmail: decryptSensitiveText(s.organizerEmail),
          }))
          .sort((a, b) => b.submittedAt.localeCompare(a.submittedAt)),
        storageMode: "vercel_blob",
      };
    } catch (err) {
      console.error("[VercelBlob] List submissions failed:", err);
    }
  }

  return {
    submissions: [...memorySubmissions].sort((a, b) =>
      b.submittedAt.localeCompare(a.submittedAt)
    ),
    storageMode: "json_fallback",
  };
}

export async function saveSubmissionToDb(
  submission: EventSubmission
): Promise<{ persisted: boolean; storageMode: StorageMode }> {
  const url = getDbUrl();
  if (url) {
    try {
      const sql = neon(url);
      await ensureSchemaAndSeed(sql);
      await sql`
        INSERT INTO submissions (tracking_id, status, payload, submitted_at)
        VALUES (${submission.trackingId}, ${submission.status}, ${JSON.stringify(submission)}::jsonb, NOW())
        ON CONFLICT (tracking_id) DO UPDATE SET
          status = EXCLUDED.status,
          payload = EXCLUDED.payload
      `;
      return { persisted: true, storageMode: "neon_postgres" };
    } catch (err) {
      console.error("[NeonDB] Save submission failed:", err);
    }
  }

  if (hasVercelBlob()) {
    try {
      const current = await readJsonBlob<EventSubmission[]>(
        SUBMISSIONS_BLOB_PATH,
        []
      );
      const encryptedSubmission: EventSubmission = {
        ...submission,
        organizerEmail: encryptSensitiveText(submission.organizerEmail),
      };
      const filtered = current.filter(
        (s) => s.trackingId !== submission.trackingId
      );
      filtered.unshift(encryptedSubmission);
      await writeJsonBlob(SUBMISSIONS_BLOB_PATH, filtered.slice(0, 200));
      return { persisted: true, storageMode: "vercel_blob" };
    } catch (err) {
      console.error("[VercelBlob] Save submission failed:", err);
    }
  }

  const idx = memorySubmissions.findIndex(
    (s) => s.trackingId === submission.trackingId
  );
  if (idx >= 0) memorySubmissions[idx] = submission;
  else memorySubmissions.unshift(submission);
  return { persisted: false, storageMode: "json_fallback" };
}

export async function reviewSubmissionInDb(
  trackingId: string,
  decision: "approved" | "rejected",
  reviewNote?: string
): Promise<{
  submission: EventSubmission | null;
  published: boolean;
}> {
  const { submissions } = await listSubmissionsFromDb();
  const target = submissions.find((s) => s.trackingId === trackingId);
  if (!target) {
    return { submission: null, published: false };
  }

  const updated: EventSubmission = {
    ...target,
    status: decision as SubmissionStatus,
    reviewedAt: new Date().toISOString(),
    reviewNote: reviewNote || undefined,
    event: {
      ...target.event,
      isVerified: decision === "approved",
      updatedAt: new Date().toISOString(),
    },
  };

  await saveSubmissionToDb(updated);

  let published = false;
  if (decision === "approved") {
    const res = await saveEventToDb(updated.event);
    published = res.persisted;
  }

  return { submission: updated, published };
}
