import type { Recipient } from "./payload";
import { render } from "./payload";

export type Mode = "test" | "resend";
export type QueueJob = { id: string };

export interface Env {
  DB: D1Database;
  PRIVATE_EXPORTS: R2Bucket;
  DELIVERIES: Queue<QueueJob>;
  OPERATOR_TOKEN?: string;
  DELIVERY_MODE?: string;
  LIVE_EVENT_ID?: string;
  RESEND_FROM?: string;
  RESEND_API_KEY?: string;
}

interface Job {
  id: string;
  event_id: string;
  payload: string;
  first_attempt_at: number;
  mode: Mode;
  expires_at: number;
}

const safeResendWindow = 23 * 60 * 60 * 1000;
export const csvKey = (id: string) => id + "/contacts.csv";
export const inboxKey = (id: string) => id + "/message.json";

export function allowResend(env: Env, event: string): boolean {
  return env.DELIVERY_MODE === "resend" && env.LIVE_EVENT_ID === event &&
    Boolean(env.RESEND_FROM && env.RESEND_API_KEY);
}

export async function flush(env: Env, event?: string, version?: number): Promise<void> {
  const query = env.DB.prepare(`
    SELECT d.id FROM delivery_jobs d JOIN finalisations f USING (event_id, version)
    WHERE f.expires_at > ?1 AND (
      d.state = 'pending' OR (d.state = 'sending' AND d.lease_until <= ?1)
    ) AND (?2 IS NULL OR (d.event_id = ?2 AND d.version = ?3))
    ORDER BY d.rowid LIMIT ?4
  `);
  const { results } = await query.bind(Date.now(), event ?? null, version ?? null, event ? 500 : 100)
    .all<QueueJob>();
  for (let index = 0; index < results.length; index += 100) {
    const messages = results.slice(index, index + 100).map((body) => ({ body }));
    await env.DELIVERIES.sendBatch(messages);
  }
}

async function sendResend(env: Env, job: Job, recipient: Recipient, html: string, csv: string) {
  const bytes = new TextEncoder().encode(csv);
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  const response = await fetch("https://api.resend.com/emails", {
    method: "POST",
    headers: {
      Authorization: "Bearer " + env.RESEND_API_KEY,
      "Content-Type": "application/json",
      "Idempotency-Key": "edith/" + job.id,
    },
    body: JSON.stringify({
      from: env.RESEND_FROM,
      to: [recipient.delivery_email],
      subject: "Your Edith contacts",
      html,
      attachments: [{ filename: "edith-contacts.csv", content: btoa(binary) }],
    }),
    signal: AbortSignal.timeout(10000),
  });
  if (response.status === 409 || response.status === 429 || response.status >= 500) {
    throw new Error("Provider retry");
  }
  if (!response.ok) return null;
  const result = await response.json() as { id?: string };
  if (typeof result.id !== "string" || !result.id) throw new Error("Provider response incomplete");
  return result.id;
}

export async function consume(env: Env, id: string): Promise<void> {
  const now = Date.now();
  const token = crypto.randomUUID();
  const claimed = await env.DB.prepare(`
    UPDATE delivery_jobs SET state = 'sending', lease_until = ?2, lease_token = ?3,
      first_attempt_at = COALESCE(first_attempt_at, ?4)
    WHERE id = ?1 AND (state = 'pending' OR (state = 'sending' AND lease_until <= ?4))
      AND EXISTS (SELECT 1 FROM finalisations f WHERE f.event_id = delivery_jobs.event_id
        AND f.version = delivery_jobs.version AND f.expires_at > ?4)
    RETURNING id
  `).bind(id, now + 120000, token, now).first();
  if (!claimed) return;

  const job = await env.DB.prepare(`
    SELECT d.id, d.event_id, d.payload, d.first_attempt_at, f.mode, f.expires_at
    FROM delivery_jobs d JOIN finalisations f USING (event_id, version)
    WHERE d.id = ? AND d.lease_token = ?
  `).bind(id, token).first<Job>();
  if (!job) return;

  let state: "sent" | "held" = "held";
  let providerId: string | null = null;
  if (now < job.expires_at && now - job.first_attempt_at < safeResendWindow) {
    if (job.mode === "resend" && !allowResend(env, job.event_id)) {
      throw new Error("Live delivery disabled");
    }
    const recipient = JSON.parse(job.payload) as Recipient;
    const { csv, html } = render(recipient.contacts);
    await env.PRIVATE_EXPORTS.put(csvKey(id), csv, {
      httpMetadata: { contentType: "text/csv; charset=utf-8" },
    });
    if (job.mode === "test") {
      await env.PRIVATE_EXPORTS.put(inboxKey(id), JSON.stringify({
        to: recipient.delivery_email,
        subject: "Your Edith contacts",
        html,
      }), { httpMetadata: { contentType: "application/json; charset=utf-8" } });
      state = "sent";
    } else if (Date.now() - job.first_attempt_at < safeResendWindow) {
      const live = await env.DB.prepare(`
        SELECT d.id FROM delivery_jobs d JOIN finalisations f USING (event_id, version)
        WHERE d.id = ? AND d.lease_token = ? AND f.expires_at > ?
      `).bind(id, token, Date.now()).first<QueueJob>();
      if (live) {
        providerId = await sendResend(env, job, recipient, html, csv);
        if (providerId) state = "sent";
      }
    }
  }
  await env.DB.prepare(`
    UPDATE delivery_jobs SET state = ?, provider_id = ?, payload = NULL,
      lease_until = NULL, lease_token = NULL WHERE id = ? AND lease_token = ?
  `).bind(state, providerId, id, token).run();
}

export async function purge(env: Env, event?: string, version?: number): Promise<void> {
  const now = Date.now();
  const { results } = await env.DB.prepare(`
    SELECT d.id FROM delivery_jobs d JOIN finalisations f USING (event_id, version)
    WHERE f.expires_at <= ?1 AND (d.lease_until IS NULL OR d.lease_until <= ?1)
      AND (?2 IS NULL OR (d.event_id = ?2 AND d.version = ?3))
    ORDER BY f.expires_at LIMIT ?4
  `).bind(now, event ?? null, version ?? null, event ? 500 : 100).all<QueueJob>();
  await env.DB.prepare("UPDATE finalisations SET digest = '' WHERE expires_at <= ? AND digest <> ''")
    .bind(now).run();
  if (!results.length) return;
  await env.PRIVATE_EXPORTS.delete(results.flatMap(({ id }) => [csvKey(id), inboxKey(id)]));
  for (let start = 0; start < results.length; start += 100) {
    await env.DB.batch(results.slice(start, start + 100).map(({ id }) => env.DB.prepare(
      "DELETE FROM delivery_jobs WHERE id = ?",
    ).bind(id)));
  }
}
