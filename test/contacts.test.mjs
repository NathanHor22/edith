import { before, after, test } from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { build } from 'esbuild';
import { Miniflare, convertV4MiniflareOptions } from 'miniflare';

const admin = crypto.randomUUID(), watch = crypto.randomUUID();
const head = 'Guest ID,Name,Email,Phone Number,LinkedIn,Approval Status,Share email,Share phone,Share LinkedIn,Accept incoming';
const guestN = 'n,"Example, Guest N",n@example.org,+12025550101,/in/example-guest-n,approved,Yes,No,No,No';
const guestD = 'd,Guest D,d@example.org,+12025550102,https://www.linkedin.com/in/example-guest-d/,approved,No,No,Yes,Yes';
const other = 'o,Other,other@example.org,,,approved,No,No,No,No';
let mf, db;
before(async () => {
  const bundle = await build({ entryPoints:['src/index.ts'], bundle:true, format:'esm', write:false });
  mf = new Miniflare(convertV4MiniflareOptions({
    modules:true, script:bundle.outputFiles[0].text, compatibilityDate:'2026-12-01',
    d1Databases:['DB'], r2Buckets:['EXPORTS'], bindings:{ORGANISER_SECRET:admin, WATCH_SECRET:watch}
  }));
  db = await mf.getD1Database('DB');
  const migration = await readFile('migrations/0001_contacts.sql','utf8');
  await db.batch(migration.split(';').map(s=>s.trim()).filter(Boolean).map(s=>db.prepare(s)));
});
after(async () => { await mf?.dispose(); });

async function send(path, key, body, code=200, method=body===undefined?'GET':'POST') {
  const res=await mf.dispatchFetch('http://local'+path,{method,body,headers:{Authorization:'Bearer '+key}});
  const raw=await res.text();
  assert.equal(res.status,code, path+' '+res.status+' '+raw.slice(0,120));
  return res.headers.get('content-type')?.includes('csv')?raw:JSON.parse(raw);
}
const upload=(event,rows,code=200)=>send('/v1/events/'+event+'/import',admin,[head,...rows].join('\n'),code);
const issue=(event,id,code)=>send('/v1/events/'+event+'/issue/'+id,admin,'',code);
const book=(p)=>send('/v1/me/contacts',p.owner.token);
const vote=(id,who,peer,action,code)=>send('/v1/exchanges/'+id,who.badge.token,JSON.stringify({peer:peer.badge.assignment,action}),code,'PUT');
async function prepare(event, rows=[guestN,guestD]){
  const {attendees}=await upload(event,rows);
  return Promise.all(rows.map(s=>issue(event,attendees.find(a=>a.external_id===s.split(',')[0]).id)));
}

test('one tap + opted-in peer receipt, either order, filtered contacts and private R2 export',async()=>{
  const [n,d]=await prepare('pilot');
  const id=crypto.randomUUID();
  assert.equal((await vote(id,d,n,'accept')).status,'pending');
  assert.deepEqual((await book(n)).contacts,[]);
  assert.equal((await vote(id,n,d,'tap')).status,'connected');
  assert.equal((await vote(id,n,d,'tap')).status,'connected');
  assert.deepEqual((await book(n)).contacts,[{name:'Guest D',email:null,phone:null,linkedin:'https://www.linkedin.com/in/example-guest-d/'}]);
  assert.deepEqual((await book(d)).contacts,[{name:'Example, Guest N',email:'n@example.org',phone:null,linkedin:null}]);
  await send('/v1/me/contacts.csv',n.badge.token,undefined,401);
  const csv=await send('/v1/me/contacts.csv',n.owner.token);
  assert.match(csv,/example-guest-d/);assert.doesNotMatch(csv,/example.org|202555/);
  const bucket=await mf.getR2Bucket('EXPORTS');
  const items=await bucket.list();
  assert.equal(items.objects.length,1);
  assert.equal(await (await bucket.get(items.objects[0].key)).text(),csv);
  await upload('pilot',[guestD.replace('No,No,Yes,Yes','No,No,No,No')]);
  assert.equal((await book(n)).contacts[0].linkedin,null);
  assert.doesNotMatch(await send('/v1/me/contacts.csv',n.owner.token),/example-guest-d/);
});

test('two explicit taps, opt-in enforced, terminal undo even before an upload',async()=>{
  const [n,d]=await prepare('manual',[guestN,other]);
  const id=crypto.randomUUID();
  await vote(id,d,n,'accept',403);
  assert.equal((await vote(id,n,d,'tap')).status,'pending');
  assert.deepEqual((await book(d)).contacts,[]);
  assert.equal((await vote(id,d,n,'tap')).status,'connected');
  assert.equal((await vote(id,d,n,'undo')).status,'removed');
  assert.equal((await vote(id,d,n,'tap')).status,'removed');
  const late=crypto.randomUUID();
  await vote(late,n,d,'undo');
  await vote(late,d,n,'tap');
  assert.equal((await vote(late,n,d,'tap')).status,'removed');
  assert.deepEqual((await book(n)).contacts,[]);
});

test('no two automatic acknowledgements can connect anyone, no peer swap or cross-event taps',async()=>{
  const [n,d,o]=await prepare('isolated',[guestN.replace('No,No,No','No,No,Yes'),guestD,other]);
  const [stranger]=await prepare('elsewhere',[other]);
  const id=crypto.randomUUID();
  await vote(id,d,n,'accept');
  assert.equal((await vote(id,n,d,'accept')).status,'pending');
  await vote(id,n,o,'tap',403);
  await vote(id,n,n,'tap',403);
  await vote(id,d,stranger,'tap',403);
  assert.deepEqual((await book(n)).contacts,[]);
});

test('CSV group duplicates, revoked assignments, token isolation and malformed rows', async()=>{
  const {attendees}=await upload('guest',[guestD,guestD,guestN.replace('approved','pending')]);
  assert.equal(attendees.length,2);
  await issue('guest',attendees.find(a=>!a.active).id,404);
  const id=attendees.find(a=>a.active).id;
  const old=await issue('guest',id);
  const fresh=await issue('guest',id);
  await send('/v1/me/contacts',old.owner.token,undefined,401);
  await send('/v1/events/guest/import',fresh.badge.token,head+'\n'+guestN,401);
  await send('/v1/me/contacts',watch,undefined,401);
  await send('/chat',fresh.badge.token,'',401);
  await send('/transcribe',watch,'',503);
  await send('/chat',watch,'',503);
  await upload('guest',[guestD.replace('approved','declined')]);
  await send('/v1/me/contacts',fresh.owner.token,undefined,401);
  await upload('guest',[guestD,guestD.replace('Guest D','Updated D')],400);
  await upload('guest',[guestD.replace('www.linkedin.com','www.invalid.org')],400);
  await upload('guest',[guestD.replace('Guest D','Bad\u0085Name')],400);
});

test('500 unique registrations in one import, retries reuse identities',async()=>{
  const entries=Array.from({length:500},(_,i)=>'p'+i+',Person '+i+',p'+i+'@example.org,,,approved,Yes,No,No,No');
  const {attendees}=await upload('conference',entries);
  assert.equal(attendees.length,500);
  const retry=await upload('conference',entries);
  assert.deepEqual(new Set(retry.attendees.map(a=>a.id)),new Set(attendees.map(a=>a.id)));
});
