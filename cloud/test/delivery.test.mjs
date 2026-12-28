import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import { setTimeout } from "node:timers/promises";
import { build } from "esbuild";
import { convertV4MiniflareOptions, Log, LogLevel, Miniflare } from "miniflare";

const token = "only-for-automated-local-tests";
const headers = { authorization: "Bearer " + token, "content-type": "application/json" };
const bundle = await build({
  stdin: {
    contents: `
      import worker from "./src/index";
      export default {
        ...worker,
        fetch(request, env, ctx) {
          if (request.headers.get("x-test-queue-failure")) {
            env = { ...env, DELIVERIES: { sendBatch() { throw new Error("test outage"); } } };
          }
          return worker.fetch(request, env, ctx);
        }
      };
    `,
    resolveDir: process.cwd(),
  },
  bundle: true,
  format: "esm",
  write: false,
});

const migration = await readFile(new URL("../migrations/0001_delivery.sql", import.meta.url), "utf8");
const exported = {
  event_id: "rehearsal",
  version: 1,
  recipients: [
    {
      assignment_id: "a",
      delivery_email: "first@example.test",
      contacts: [{ name: "<b>First contact</b>", company: '=VALUE("bad")', phone: null }],
    },
    { assignment_id: "b", delivery_email: "second@example.test", contacts: [{ name: "Second contact" }] },
  ],
};

async function worker(t, mode = "test") {
  const mf = new Miniflare(convertV4MiniflareOptions({
    log: new Log(LogLevel.NONE),
    workers: [{
      name: "test-delivery",
      modules: [{ type: "ESModule", path: "index.js", contents: bundle.outputFiles[0].text }],
      compatibilityDate: "2025-09-01",
      bindings: { DELIVERY_MODE: mode, OPERATOR_TOKEN: token },
      d1Databases: ["DB"],
      r2Buckets: ["PRIVATE_EXPORTS"],
      queueProducers: { DELIVERIES: "deliveries" },
      queueConsumers: { deliveries: { maxBatchSize: 5, maxBatchTimeout: 1 } },
    }],
  }));
  t.after(() => mf.dispose());
  const db = await mf.getD1Database("DB");
  await db.batch(migration.trim().split(/;\r?\n\r?\n/).map((sql) => db.prepare(sql)));
  return {
    mf,
    db,
    finalise: (payload, options = headers) => mf.dispatchFetch(
      "http://localhost/v1/events/rehearsal/finalise",
      { method: "POST", headers: options, body: JSON.stringify(payload) },
    ),
    request: (path, options = headers) => mf.dispatchFetch("http://localhost" + path, { headers: options }),
  };
}

async function eventually(check) {
  for (let attempt = 0; attempt < 100; attempt += 1) {
    if (await check()) return;
    await setTimeout(50);
  }
  assert.fail("Expected asynchronous delivery within five seconds");
}

test("venue replay survives producer outage and produces isolated test inboxes", async (t) => {
  const { db, mf, finalise, request } = await worker(t);
  assert.equal((await finalise(exported, {})).status, 401);
  assert.equal((await finalise({ ...exported, event_id: "different" })).status, 400);
  assert.equal((await finalise({
    ...exported, recipients: [exported.recipients[0], { ...exported.recipients[0], assignment_id: "z" }],
  })).status, 400);

  const outage = { ...headers, "x-test-queue-failure": "1" };
  assert.equal((await finalise(exported, outage)).status, 503);
  assert.equal((await db.prepare("SELECT COUNT(*) n FROM delivery_jobs WHERE state = 'pending'").first()).n, 2);

  const conflict = { ...exported, recipients: [] };
  assert.equal((await finalise(conflict)).status, 409);
  const replay = await finalise({ ...exported, recipients: exported.recipients.toReversed() });
  assert.equal(replay.status, 202);
  assert.equal((await replay.json()).replay, true);

  const statusPath = "/v1/events/rehearsal/finalisations/1";
  await eventually(async () => ((await (await request(statusPath)).json()).states.sent === 2));
  assert.equal((await finalise(exported)).status, 202);

  const inbox = "/v1/events/rehearsal/test-inbox/1/";
  assert.equal((await request(inbox + "a/message.json", {})).status, 401);
  assert.equal((await request(inbox + "c/message.json")).status, 404);
  const response = await request(inbox + "a/message.json");
  assert.equal(response.headers.get("cache-control"), "private, no-store");
  assert.equal(response.headers.get("x-content-type-options"), "nosniff");
  const first = await response.json();
  const second = await (await request(inbox + "b/message.json")).json();
  assert.equal(first.to, "first@example.test");
  assert.match(first.html, /&lt;b&gt;First contact&lt;\/b&gt;/);
  assert.doesNotMatch(first.html, /Second contact|<b>/);
  assert.equal(second.to, "second@example.test");
  assert.doesNotMatch(second.html, /First contact/);
  const csv = await (await request(inbox + "a/contacts.csv")).text();
  assert.match(csv, /"'=VALUE\(""bad""\)"/);
  assert.doesNotMatch(csv, /Second contact/);

  const { results } = await db.prepare("SELECT id, payload FROM delivery_jobs").all();
  assert.equal(results.length, 2);
  assert.ok(results.every(({ payload }) => payload === null));
  const queue = await mf.getQueueProducer("DELIVERIES");
  await queue.sendBatch(results.map(({ id }) => ({ body: { id } })));
  const bucket = await mf.getR2Bucket("PRIVATE_EXPORTS");
  assert.equal((await bucket.list()).objects.length, 4);

  await db.prepare("UPDATE finalisations SET expires_at = 0").run();
  assert.equal((await request(inbox + "a/message.json")).status, 404);
  assert.equal((await finalise(exported)).status, 410);
  await (await mf.getWorker()).scheduled();
  assert.equal((await bucket.list()).objects.length, 0);
});

test("live delivery requires an explicitly configured event and provider credentials", async (t) => {
  const { db, finalise } = await worker(t, "resend");
  assert.equal((await finalise(exported)).status, 503);
  assert.equal((await db.prepare("SELECT COUNT(*) n FROM delivery_jobs").first()).n, 0);
});

test("retiring a version blocks pending jobs, replay and previously rendered inboxes", async (t) => {
  const { db, mf, finalise, request } = await worker(t);
  const statusPath = "/v1/events/rehearsal/finalisations/";
  const retire = (version, authorization = headers) => mf.dispatchFetch(
    "http://localhost" + statusPath + version, { method: "DELETE", headers: authorization },
  );
  const inbox = "/v1/events/rehearsal/test-inbox/1/a/message.json";
  assert.equal((await finalise(exported)).status, 202);
  await eventually(async () => (await request(inbox)).status === 200);
  const pending = { ...exported, version: 2 };
  const outage = { ...headers, "x-test-queue-failure": "1" };
  assert.equal((await finalise(pending, outage)).status, 503);
  const ids = (await db.prepare("SELECT id FROM delivery_jobs").all()).results;
  assert.equal(ids.length, 4);
  assert.equal((await retire(1, {})).status, 401);
  assert.equal((await retire(3)).status, 404);
  assert.equal((await retire(1)).status, 204);
  assert.equal((await retire(1)).status, 204);
  assert.equal((await retire(2)).status, 204);
  assert.equal((await request(inbox)).status, 404);
  assert.equal((await request(statusPath + 2)).status, 410);
  assert.equal((await finalise(exported)).status, 410);
  assert.equal((await finalise(pending)).status, 410);

  const queue = await mf.getQueueProducer("DELIVERIES");
  await queue.sendBatch(ids.map(({ id }) => ({ body: { id } })));
  await (await mf.getWorker()).scheduled();
  const bucket = await mf.getR2Bucket("PRIVATE_EXPORTS");
  assert.equal((await bucket.list()).objects.length, 0);
  assert.equal((await db.prepare("SELECT COUNT(*) n FROM delivery_jobs").first()).n, 0);
});
