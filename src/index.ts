import voice, { type Env as VoiceEnv } from './voice';
import { contactCSV, registrationRows, RequestError, type Contact } from './registration';

interface Env extends VoiceEnv {
  DB: D1Database;
  EXPORTS: R2Bucket;
  ORGANISER_SECRET: string;
}

const noCache = { 'Cache-Control': 'private, no-store' };
const reply = (data: unknown, status = 200) => Response.json(data, { status, headers: noCache });
const uuid = /^[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12}$/;
const token = () => crypto.randomUUID() + crypto.randomUUID();

async function hash(value: string) {
  const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(value));
  return Array.from(new Uint8Array(bytes), v => v.toString(16).padStart(2,'0')).join('');
}

async function body(request: Request, max: number) {
  if (!request.body) throw new RequestError('A request body is required.');
  const reader = request.body.getReader();
  const decoder = new TextDecoder('utf-8', { fatal: true });
  let text = '';
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    max -= value.byteLength;
    if (max < 0) { await reader.cancel(); throw new RequestError('Body too large', 413); }
    text += decoder.decode(value, { stream: true });
  }
  return text + decoder.decode();
}

async function importGuests(request: Request, db: D1Database, event: string) {
  const rows = registrationRows(await body(request, 2_000_000));
  // One atomic multi-row upsert. A re-import can reduce sharing for issued badges,
  // but must never silently grant new fields or change the identity behind a card.
  const result = await db.prepare(
    "INSERT INTO attendees(id,event,external_id,name,email,phone,linkedin,active,share,accept_incoming) " +
    "SELECT value->>'id', ?, value->>'external', value->>'name', value->>'email', " +
    "value->>'phone', value->>'linkedin', value->>'active', value->>'share', value->>'accept' " +
    "FROM json_each(?) WHERE true ON CONFLICT(event,external_id) DO UPDATE SET " +
    "active=excluded.active, " +
    "share=CASE WHEN assignment IS NULL THEN excluded.share ELSE share & excluded.share END, " +
    "accept_incoming=CASE WHEN assignment IS NULL THEN excluded.accept_incoming ELSE min(accept_incoming,excluded.accept_incoming) END, " +
    "name=CASE WHEN assignment IS NULL THEN excluded.name ELSE name END, " +
    "email=CASE WHEN assignment IS NULL THEN excluded.email ELSE email END, " +
    "phone=CASE WHEN assignment IS NULL THEN excluded.phone ELSE phone END, " +
    "linkedin=CASE WHEN assignment IS NULL THEN excluded.linkedin ELSE linkedin END, " +
    "badge_hash=CASE WHEN excluded.active=0 THEN NULL ELSE badge_hash END, " +
    "owner_hash=CASE WHEN excluded.active=0 THEN NULL ELSE owner_hash END " +
    "RETURNING external_id,id,active"
  ).bind(event, JSON.stringify(rows)).all();
  return reply({ attendees: result.results });
}

async function issue(db: D1Database, event: string, id: string) {
  const badgeToken = token(), ownerToken = token();
  const badge = await db.prepare(
    'UPDATE attendees SET assignment=?,badge_hash=?,owner_hash=? WHERE event=? AND id=? AND active=1 ' +
    'RETURNING event,assignment,name,accept_incoming'
  ).bind(crypto.randomUUID(), await hash(badgeToken), await hash(ownerToken), event, id).first();
  if (!badge) throw new RequestError('No eligible guest',404);
  // Check-in hands these to separate recipients. Never copy the owner token to a badge.
  return reply({ badge: { ...badge, token: badgeToken }, owner: { token: ownerToken } });
}

const merge = (col: 'a_action' | 'b_action') =>
  'CASE WHEN '+col+'=-1 OR excluded.'+col+'=-1 THEN -1 ELSE max('+col+',excluded.'+col+') END';

async function submit(request: Request, db: D1Database, credential: string, encounter: string) {
  let input;
  try { input = JSON.parse(await body(request, 1024)); }
  catch (error) {
    if (error instanceof RequestError) throw error;
    throw new RequestError('Expected JSON');
  }
  if (!uuid.test(encounter) || typeof input?.peer !== 'string' || !uuid.test(input.peer) ||
      !['tap','accept','undo'].includes(input.action)) throw new RequestError('Invalid exchange');
  const action = input.action === 'tap' ? 2 : input.action === 'accept' ? 1 : -1;

  // A single SQL statement binds the actor to their own token and the peer to a
  // current assignment in the same event. An undo wins even if it arrives first.
  const row = await db.prepare(
    'INSERT INTO exchanges(event,encounter,a,b,a_assignment,b_assignment,a_action,b_action) ' +
    'SELECT me.event,?1,min(me.id,peer.id),max(me.id,peer.id), ' +
    'iif(me.id<peer.id,me.assignment,peer.assignment),iif(me.id<peer.id,peer.assignment,me.assignment), ' +
    'iif(me.id<peer.id,?2,0),iif(me.id>peer.id,?2,0) ' +
    'FROM attendees me JOIN attendees peer ON peer.event=me.event AND peer.id<>me.id ' +
    'WHERE me.badge_hash=?3 AND me.active=1 AND peer.assignment=?4 AND peer.active=1 AND peer.badge_hash IS NOT NULL ' +
    'AND (?2<>1 OR me.accept_incoming=1) ' +
    'ON CONFLICT(event,encounter) DO UPDATE SET a_action='+merge('a_action')+', b_action='+merge('b_action')+' ' +
    'WHERE a_assignment=excluded.a_assignment AND b_assignment=excluded.b_assignment ' +
    'RETURNING connected,a_action,b_action'
  ).bind(encounter, action, credential, input.peer).first<{connected:number;a_action:number;b_action:number}>();
  if (!row) throw new RequestError('No valid pairing or permission',403);
  const status = row.a_action < 0 || row.b_action < 0 ? 'removed' : row.connected ? 'connected' : 'pending';
  return reply({ encounter, status });
}

async function personal(env: Env, credential: string, csv: boolean) {
  const owner = await env.DB.prepare('SELECT id FROM attendees WHERE owner_hash=? AND active=1')
    .bind(credential).first<{id:string}>();
  if (!owner) throw new RequestError('Unauthorised',401);
  // One row per counterpart. Apply field permissions on every read, including downloads.
  const { results } = await env.DB.prepare(
    'SELECT p.name, iif(p.share & 1,p.email,NULL) AS email, '+
    'iif(p.share & 2,p.phone,NULL) AS phone, iif(p.share & 4,p.linkedin,NULL) AS linkedin '+
    'FROM attendees p WHERE p.active=1 AND p.id IN '+
    '(SELECT b FROM exchanges WHERE a=?1 AND connected=1 UNION SELECT a FROM exchanges WHERE b=?1 AND connected=1) '+
    'ORDER BY p.name,p.id'
  ).bind(owner.id).all<Contact>();
  if (!csv) return reply({ contacts: results });
  // Materialise one private export per owner. Always rebuild it before serving.
  const contents = contactCSV(results);
  await env.EXPORTS.put('exports/'+owner.id+'/contacts.csv', contents,
    { httpMetadata: { contentType: 'text/csv; charset=utf-8', cacheControl: 'no-store' } });
  return new Response(contents, { headers: {
    ...noCache, 'Content-Type': 'text/csv; charset=utf-8',
    'Content-Disposition': 'attachment; filename="quipus-contacts.csv"'
  } });
}

async function route(request: Request, env: Env) {
  const path = new URL(request.url).pathname;
  if (path === '/transcribe' || path === '/chat') return voice.fetch(request, env);
  const bearer = /^Bearer ([^\s]+)$/.exec(request.headers.get('authorization') || '')?.[1];
  if (!bearer) throw new RequestError('Unauthorised',401);
  const credential = await hash(bearer);
  const admin = /^\/v1\/events\/([a-zA-Z0-9_-]{1,64})\/(import|issue\/([a-f0-9-]+))$/.exec(path);
  if (admin && request.method === 'POST') {
    if (!env.ORGANISER_SECRET || credential !== await hash(env.ORGANISER_SECRET))
      throw new RequestError('Unauthorised',401);
    return admin[2] === 'import' ? importGuests(request, env.DB, admin[1]) : issue(env.DB, admin[1], admin[3]);
  }
  const exchange = /^\/v1\/exchanges\/([a-f0-9-]+)$/.exec(path);
  if (exchange && request.method === 'PUT') return submit(request, env.DB, credential, exchange[1]);
  if (request.method === 'GET' && (path === '/v1/me/contacts' || path === '/v1/me/contacts.csv'))
    return personal(env, credential, path.endsWith('.csv'));
  throw new RequestError('Not found',404);
}

export default {
  async fetch(request, env) {
    try { return await route(request, env); }
    catch (err) {
      if (err instanceof RequestError) return reply({ error: err.message },err.status);
      return reply({ error: 'Request failed' },500);
    }
  }
} satisfies ExportedHandler<Env>;
