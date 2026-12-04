import { neon, NeonQueryFunction } from "@neondatabase/serverless";
import { list, put } from "@vercel/blob";
import seedEvents from "@/data/events.json";
import { HackathonEvent } from "@/types/event";

export type StorageMode = "neon_postgres" | "vercel_blob" | "json_fallback";

const BLOB_PATH = "hackaton-radar/events.json";
let schemaInitialized = false;

function getDbUrl(): string | null {
  return process.env.DATABASE_URL || process.env.POSTGRES_URL || null;
}

function hasVercelBlob(): boolean {
  return Boolean(process.env.BLOB_READ_WRITE_TOKEN);
}

function mergeEvents(
  primary: HackathonEvent[],
  seed: HackathonEvent[]
): HackathonEvent[] {
  const map = new Map<string, HackathonEvent>();
  for (const ev of seed) map.set(ev.id, ev);
  for (const ev of primary) map.set(ev.id, ev);
  return Array.from(map.values()).sort((a, b) =>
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

async function readFromVercelBlob(): Promise<HackathonEvent[]> {
  const { blobs } = await list({ prefix: BLOB_PATH, limit: 5 });
  const target = blobs.find((b) => b.pathname === BLOB_PATH) || blobs[0];
  if (!target) {
    const initial = seedEvents as HackathonEvent[];
    await put(BLOB_PATH, JSON.stringify(initial, null, 2), {
      access: "public",
      addRandomSuffix: false,
      allowOverwrite: true,
      contentType: "application/json",
    });
    return initial;
  }

  const res = await fetch(`${target.url}?t=${Date.now()}`, {
    cache: "no-store",
  });
  if (!res.ok) return seedEvents as HackathonEvent[];
  const stored = (await res.json()) as HackathonEvent[];
  return mergeEvents(stored, seedEvents as HackathonEvent[]);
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
        events: rows.map((r) => r.payload),
        storageMode: "neon_postgres",
      };
    } catch (err) {
      console.error("[NeonDB] Falling back:", err);
    }
  }

  if (hasVercelBlob()) {
    try {
      const events = await readFromVercelBlob();
      return { events, storageMode: "vercel_blob" };
    } catch (err) {
      console.error("[VercelBlob] Falling back:", err);
    }
  }

  return {
    events: seedEvents as HackathonEvent[],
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
      const current = await readFromVercelBlob();
      const updated = mergeEvents([event], current);
      await put(BLOB_PATH, JSON.stringify(updated, null, 2), {
        access: "public",
        addRandomSuffix: false,
        allowOverwrite: true,
        contentType: "application/json",
      });
      return { persisted: true, storageMode: "vercel_blob" };
    } catch (err) {
      console.error("[VercelBlob] Save failed:", err);
    }
  }

  return { persisted: false, storageMode: "json_fallback" };
}
