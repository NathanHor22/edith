import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { once } from "node:events";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const root = new URL("../", import.meta.url);
const cloud = new URL("cloud/", root);
const require = createRequire(new URL("package.json", cloud));
const { build } = require("esbuild");
const { convertV4MiniflareOptions, Log, LogLevel, Miniflare } = require("miniflare");
const token = randomBytes(32).toString("hex");

const bundle = await build({
  entryPoints: [fileURLToPath(new URL("src/index.ts", cloud))],
  bundle: true,
  format: "esm",
  write: false,
});
const worker = new Miniflare(convertV4MiniflareOptions({
  host: "127.0.0.1",
  port: 0,
  log: new Log(LogLevel.WARN),
  workers: [{
    name: "edith-integration",
    modules: [{ type: "ESModule", path: "index.js", contents: bundle.outputFiles[0].text }],
    compatibilityDate: "2025-09-01",
    bindings: { DELIVERY_MODE: "test", OPERATOR_TOKEN: token },
    d1Databases: ["DB"],
    r2Buckets: ["PRIVATE_EXPORTS"],
    queueProducers: { DELIVERIES: "deliveries" },
    queueConsumers: { deliveries: { maxBatchSize: 5, maxBatchTimeout: 1 } },
  }],
}));

try {
  const db = await worker.getD1Database("DB");
  const migration = await readFile(new URL("migrations/0001_delivery.sql", cloud), "utf8");
  await db.batch(migration.trim().split(/;\r?\n\r?\n/).map((sql) => db.prepare(sql)));
  const address = await worker.ready;
  assert.equal(address.hostname, "127.0.0.1");

  const command = process.argv.slice(2);
  const [executable, ...args] = command.length > 0 ? command : ["python"];
  const rehearsal = spawn(executable, [...args, "-B", "-m", "integration.rehearse"], {
    cwd: root,
    stdio: "inherit",
    env: { ...process.env, EDITH_REHEARSAL_WORKER: address.origin, EDITH_REHEARSAL_TOKEN: token },
  });
  const [code, signal] = await once(rehearsal, "exit");
  assert.equal(code, 0, signal ?? "Venue and Worker rehearsal failed");

  const rows = await db.prepare("SELECT mode, recipient_count FROM finalisations").all();
  assert.deepEqual(rows.results, [{ mode: "test", recipient_count: 2 }]);
  const ledger = await db.prepare("SELECT state, payload FROM delivery_jobs").all();
  assert.deepEqual(ledger.results, Array.from({ length: 2 }, () => ({ state: "sent", payload: null })));
  const bucket = await worker.getR2Bucket("PRIVATE_EXPORTS");
  const objects = (await bucket.list()).objects;
  assert.equal(objects.length, 4);
  assert.equal(objects.filter(({ key }) => key.endsWith("/contacts.csv")).length, 2);
  assert.equal(objects.filter(({ key }) => key.endsWith("/message.json")).length, 2);
  console.log("D1 and R2 contain exactly two simulated deliveries and two private CSVs.");
  const event = await db.prepare("SELECT event_id FROM finalisations").first();
  const statusPath = `${address.origin}/v1/events/${event.event_id}/finalisations/1`;
  const headers = { Authorization: "Bearer " + token };
  assert.equal((await fetch(statusPath, { method: "DELETE", headers })).status, 204);
  assert.equal((await fetch(statusPath, { headers })).status, 410);
  assert.equal((await bucket.list()).objects.length, 0);
  assert.equal((await db.prepare("SELECT COUNT(*) n FROM delivery_jobs").first()).n, 0);
  console.log("Retirement removed all simulated inbox artifacts and delivery jobs.");
} finally {
  await worker.dispose();
}
