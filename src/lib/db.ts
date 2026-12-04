import { neon, NeonQueryFunction } from "@neondatabase/serverless";
import seedEvents from "@/data/events.json";
import { HackathonEvent } from "@/types/event";

let schemaInitialized = false;

function getDbUrl(): string | null {
  return (
    process.env.DATABASE_URL ||
    process.env.POSTGRES_URL ||
    null
  );
}

export function isDatabaseConfigured(): boolean {
  return Boolean(getDbUrl());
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

  // Sync any newly scraped events from events.json into Neon without overwriting user edits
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

export async function listEventsFromDb(): Promise<{
  events: HackathonEvent[];
  storageMode: "neon_postgres" | "json_fallback";
}> {
  const url = getDbUrl();
  if (!url) {
    return {
      events: seedEvents as HackathonEvent[],
      storageMode: "json_fallback",
    };
  }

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
    console.error("[NeonDB] Fallback to events.json:", err);
    return {
      events: seedEvents as HackathonEvent[],
      storageMode: "json_fallback",
    };
  }
}

export async function saveEventToDb(
  event: HackathonEvent
): Promise<{ persisted: boolean; storageMode: "neon_postgres" | "json_fallback" }> {
  const url = getDbUrl();
  if (!url) {
    return { persisted: false, storageMode: "json_fallback" };
  }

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
    return { persisted: false, storageMode: "json_fallback" };
  }
}
