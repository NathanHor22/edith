import { Hono } from "hono";
import { bodyLimit } from "hono/body-limit";
import { finalisation, identifier } from "./payload";
import { allowResend, consume, csvKey, flush, inboxKey, purge } from "./delivery";
import type { Env, QueueJob } from "./delivery";

const app = new Hono<{ Bindings: Env }>();
const retention = 30 * 24 * 60 * 60 * 1000;

async function digest(value: string): Promise<ArrayBuffer> {
  return crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
}

app.use("/v1/*", async (c, next) => {
  c.header("Cache-Control", "private, no-store");
  c.header("X-Content-Type-Options", "nosniff");
  const secret = c.env.OPERATOR_TOKEN;
  const authorization = c.req.header("Authorization") ?? "";
  if (!secret || !crypto.subtle.timingSafeEqual(
    await digest("Bearer " + secret), await digest(authorization),
  )) return c.json({ error: "unauthorized" }, 401);
  await next();
});

app.post("/v1/events/:event/finalise",
  bodyLimit({ maxSize: 512 * 1024, onError: (c) => c.json({ error: "export_too_large" }, 413) }),
  async (c) => {
    const input: unknown = await c.req.json().catch(() => null);
    const result = finalisation.safeParse(input);
    const event = c.req.param("event");
    if (!result.success || result.data.event_id !== event) {
      return c.json({ error: "invalid_export" }, 400);
    }

    const { version, recipients } = result.data;
    recipients.sort((left, right) => left.assignment_id < right.assignment_id ? -1 : 1);
    const payload = JSON.stringify(recipients);
    const hash = Array.from(new Uint8Array(await digest(payload)), (byte) =>
      byte.toString(16).padStart(2, "0")).join("");

    const mode = c.env.DELIVERY_MODE ?? "test";
    if (mode !== "test" && !allowResend(c.env, event)) {
      return c.json({ error: "delivery_configuration_invalid" }, 503);
    }
    const expiresAt = Date.now() + retention;
    const inserted = await c.env.DB.prepare(`
      INSERT INTO finalisations (event_id, version, digest, mode, recipient_count, expires_at, ingest)
      VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (event_id, version) DO NOTHING
    `).bind(event, version, hash, mode, recipients.length, expiresAt, payload).run();
    const stored = await c.env.DB.prepare(
      "SELECT digest, expires_at FROM finalisations WHERE event_id = ? AND version = ?",
    ).bind(event, version).first<{ digest: string; expires_at: number }>();
    if (!stored) return c.json({ error: "export_unavailable" }, 503);
    if (stored.expires_at <= Date.now()) return c.json({ error: "export_expired" }, 410);
    if (stored.digest !== hash) return c.json({ error: "finalisation_conflict" }, 409);

    try {
      await flush(c.env, event, version);
    } catch {
      return c.json({ error: "queue_unavailable" }, 503);
    }
    return c.json({
      event_id: event, version, recipient_count: recipients.length, replay: inserted.meta.changes === 0,
    }, 202);
  },
);

app.get("/v1/events/:event/finalisations/:version", async (c) => {
  const event = c.req.param("event");
  const version = Number(c.req.param("version"));
  if (!Number.isSafeInteger(version) || version < 1) return c.json({ error: "invalid_version" }, 400);
  const ledger = await c.env.DB.prepare(
    "SELECT recipient_count, expires_at, mode FROM finalisations WHERE event_id = ? AND version = ?",
  ).bind(event, version).first<{ recipient_count: number; expires_at: number; mode: string }>();
  if (!ledger) return c.json({ error: "finalisation_missing" }, 404);
  if (ledger.expires_at <= Date.now()) return c.json({ error: "export_expired" }, 410);
  const { results } = await c.env.DB.prepare(`
    SELECT state, COUNT(*) AS count FROM delivery_jobs
    WHERE event_id = ? AND version = ? GROUP BY state
  `).bind(event, version).all<{ state: string; count: number }>();
  return c.json({ ...ledger, states: Object.fromEntries(results.map(({ state, count }) => [state, count])) });
});

app.delete("/v1/events/:event/finalisations/:version", async (c) => {
  const event = c.req.param("event");
  const version = Number(c.req.param("version"));
  if (!Number.isSafeInteger(version) || version < 1) return c.json({ error: "invalid_version" }, 400);
  const retired = await c.env.DB.prepare(`
    UPDATE finalisations SET expires_at = 0, digest = '', ingest = NULL
    WHERE event_id = ? AND version = ? RETURNING version
  `).bind(event, version).first();
  if (!retired) return c.json({ error: "finalisation_missing" }, 404);
  // Expiry immediately gates claims, inbox reads and replay. Cleanup waits
  // for active consumer leases before removing their private artifacts.
  await purge(c.env, event, version);
  return c.body(null, 204);
});

app.get("/v1/events/:event/test-inbox/:version/:assignment/:file", async (c) => {
  const { event, assignment, file } = c.req.param();
  const version = Number(c.req.param("version"));
  if (!Number.isSafeInteger(version) || version < 1) return c.json({ error: "invalid_version" }, 400);
  if (!identifier.safeParse(assignment).success || !["message.json", "contacts.csv"].includes(file)) {
    return c.json({ error: "message_missing" }, 404);
  }
  const job = await c.env.DB.prepare(`
    SELECT d.id FROM delivery_jobs d JOIN finalisations f USING (event_id, version)
    WHERE d.event_id = ? AND d.version = ? AND d.assignment_id = ?
      AND d.state = 'sent' AND f.mode = 'test' AND f.expires_at > ?
  `).bind(event, version, assignment, Date.now()).first<QueueJob>();
  if (!job) return c.json({ error: "message_missing" }, 404);
  const key = file === "contacts.csv" ? csvKey(job.id) : inboxKey(job.id);
  const object = await c.env.PRIVATE_EXPORTS.get(key);
  if (!object) return c.json({ error: "message_missing" }, 404);
  const headers = new Headers(c.res.headers);
  object.writeHttpMetadata(headers);
  headers.set("Content-Disposition", 'attachment; filename="' + file + '"');
  return new Response(object.body, { headers });
});

app.onError((_error, c) => c.json({ error: "service_unavailable" }, 503));

export default {
  fetch: app.fetch,
  async queue(batch, env) {
    for (const message of batch.messages) {
      try {
        if (/^[a-f0-9]{32}$/.test(message.body?.id)) await consume(env, message.body.id);
        message.ack();
      } catch {
        message.retry({ delaySeconds: 120 });
      }
    }
  },
  async scheduled(_controller, env) {
    await Promise.allSettled([flush(env), purge(env)]);
  },
} satisfies ExportedHandler<Env, QueueJob>;
