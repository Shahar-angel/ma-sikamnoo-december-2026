// Applies the real migrations to an embedded Postgres and attacks them as each role.
// shortcut: auth/storage are minimal stubs, rerun against a real Supabase project once one is available.
import { test, before } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { randomUUID, createHash } from 'node:crypto'
import { PGlite } from '@electric-sql/pglite'

const A = '00000000-0000-4000-8000-00000000000a'
const B = '00000000-0000-4000-8000-00000000000b'
const db = new PGlite()
let custA, woA, woB

const as = async (role, uid, sql, params = []) => {
  await db.exec(`set request.uid = '${uid ?? ''}'; set role ${role}`)
  try { return (await db.query(sql, params)).rows } finally { await db.exec('reset role') }
}
const pro = (uid, sql, p) => as('authenticated', uid, sql, p)
const svc = (sql, p) => as('service_role', null, sql, p)
const denied = (promise, re) => assert.rejects(promise, re)

const newChange = async (amount, status = 'pending') =>
  (await pro(A, `insert into change_requests (owner_id, work_order_id, description, additional_amount, status)
    values ($1,$2,'ברז ניל',$3,$4) returning id`, [A, woA, amount, status]))[0].id
// what the portal shows and hashes: the approval must carry it (M1)
const shown = async wo => (await svc(`select jsonb_build_object(
    'work_order', jsonb_build_object('title', w.title, 'description', w.description, 'address', w.address),
    'customer', jsonb_build_object('full_name', c.full_name, 'phone', c.phone, 'address', c.address),
    'agreed_total', round(coalesce((select total_amount from work_agreements where work_order_id = w.id and status = 'approved'), 0)
      + coalesce((select sum(additional_amount) from change_requests where work_order_id = w.id and status in ('approved','pre_approved')), 0), 2)::text) s
  from work_orders w join customers c on c.id = w.customer_id where w.id = $1`, [wo]))[0].s
const approve = async (owner, wo, col, id, type, decision, version, snap) =>
  svc(`insert into approvals (owner_id, work_order_id, ${col}, approval_type, decision, customer_identity_reference, request_version, snapshot)
    values ($1,$2,$3,$4,$5,'t',$6,$7::jsonb)`, [owner, wo, id, type, decision, version, JSON.stringify(snap === undefined ? await shown(wo) : snap)])
const decide = (id, version, decision = 'approved', snap) => approve(A, woA, 'change_request_id', id, 'change_request', decision, version, snap)
const change = async id => (await svc('select status, version from change_requests where id=$1', [id]))[0]

before(async () => {
  await db.exec(`
    create role anon; create role authenticated; create role service_role bypassrls;
    create schema auth; create schema storage;
    create table auth.users (id uuid primary key, email text, email_confirmed_at timestamptz);
    create function auth.uid() returns uuid language sql stable as $$ select nullif(current_setting('request.uid', true),'')::uuid $$;
    grant usage on schema auth, storage to authenticated, service_role, anon;
    create table storage.buckets (id text primary key, name text, public boolean, file_size_limit bigint, allowed_mime_types text[]);
    create table storage.objects (id uuid primary key default gen_random_uuid(), bucket_id text, name text);
    alter table storage.objects enable row level security;
    grant select, insert on storage.objects to authenticated, anon;
    create function storage.foldername(name text) returns text[] language sql immutable as $$
      select (string_to_array(name,'/'))[1:cardinality(string_to_array(name,'/'))-1] $$;
    insert into auth.users values ('${A}','dev@example.test', now()), ('${B}','b@example.test', now());
  `)
  // Supabase grants everything on new objects in public to these roles by default; the migrations must take it back
  await db.exec(`alter default privileges in schema public grant all on tables to anon, authenticated, service_role;
    alter default privileges in schema public grant all on functions to anon, authenticated, service_role;
    alter default privileges in schema public grant all on sequences to anon, authenticated, service_role;`)
  const dir = new URL('../migrations/', import.meta.url)
  for (const f of readdirSync(dir).sort()) await db.exec(readFileSync(new URL(f, dir), 'utf8'))
  const seed = readFileSync(new URL('../seed.sql', import.meta.url), 'utf8')
  await db.exec(seed)
  await db.exec(seed) // re-running must be a no-op
  await pro(B, `insert into profiles (id, full_name) values ($1,'ב')`, [B])
  custA = (await pro(A, 'select id from customers'))[0].id
  woA = (await pro(A, 'select id from work_orders'))[0].id
  const c = (await pro(B, `insert into customers (owner_id, full_name, phone, address) values ($1,'ב','1','ב') returning id`, [B]))[0].id
  woB = (await pro(B, `insert into work_orders (owner_id, customer_id, title) values ($1,$2,'ב') returning id`, [B, c]))[0].id
})

test('every public table has RLS on', async () => {
  const r = await db.query(`select relname from pg_class where relnamespace='public'::regnamespace and relkind='r' and not relrowsecurity`)
  assert.deepEqual(r.rows, [])
  const n = await db.query(`select count(*)::int n from pg_class where relnamespace='public'::regnamespace and relkind='r'`)
  assert.equal(n.rows[0].n, 32) // customer app: customer_push_subscriptions; voice agent: voice_usage; owner notes 18.12: news_seen, push_subscriptions; round 4: calendar_connections, calendar_oauth_states, calendar_jobs; Grok batch 2: usage_counters, terms_acceptances
})

test('seed ran once', async () => assert.equal((await pro(A, 'select id from customers')).length, 1))

test('anon reads nothing, professional cannot read token hashes', async () => {
  for (const t of ['work_orders', 'approvals', 'portal_tokens', 'customers']) await denied(as('anon', null, `select * from ${t}`), /permission denied/)
  await denied(pro(A, 'select * from portal_tokens'), /permission denied/)
})

test('owners are isolated', async () => {
  assert.equal((await pro(B, 'select * from work_orders where id=$1', [woA])).length, 0)
  assert.equal((await pro(B, `update work_orders set title='x' where id=$1 returning id`, [woA])).length, 0)
  await denied(pro(B, `insert into work_orders (owner_id, customer_id, title) values ($1,$2,'x')`, [A, custA]), /row-level security/)
  // no WHERE clause: only the update policy protects the other owner's rows
  await pro(B, `update customers set phone='hacked'`)
  assert.equal((await pro(A, 'select phone from customers where id=$1', [custA]))[0].phone, '050-000-0001')
  // own owner_id, but someone else's parent
  await denied(pro(B, `insert into work_orders (owner_id, customer_id, title) values ($1,$2,'x')`, [B, custA]), /foreign key/)
  await denied(pro(B, `insert into change_requests (owner_id, work_order_id, description) values ($1,$2,'x')`, [B, woA]), /foreign key/)
  await denied(pro(A, `update work_orders set owner_id=$1 where id=$2`, [B, woA]), /row-level security|foreign key|permission denied/)
})

test('professional cannot forge approvals or binding statuses', async () => {
  await denied(pro(A, `insert into approvals (owner_id, work_order_id, approval_type, decision, customer_identity_reference, request_version) values ($1,$2,'agreement','approved','x',1)`, [A, woA]), /permission denied/)
  await denied(newChange(10, 'approved'), /only the customer portal/)
  const id = await newChange(10)
  await denied(pro(A, `update change_requests set status='approved' where id=$1`, [id]), /only the customer portal/)
  await denied(pro(A, `update work_agreements set status='approved' where work_order_id=$1`, [woA]), /only the customer portal/)
  await denied(pro(A, `update permissions set status='approved' where work_order_id=$1`, [woA]), /only the customer portal/)
  await denied(pro(A, `update permissions set maximum_amount=9999 where work_order_id=$1`, [woA]), /frozen/)
  await denied(pro(A, `insert into work_events (owner_id, work_order_id, event_type, description, source_type, created_by) values ($1,$2,'approval','x','professional_confirmed',$1)`, [A, woA]), /row-level security/)
  await denied(pro(A, `select apply_preapproved_change($1,$1,1)`, [id]), /permission denied/)
})

test('timeline is append-only and business events cannot be hidden', async () => {
  const [{ id }] = await pro(A, `insert into work_events (owner_id, work_order_id, event_type, description, source_type, created_by) values ($1,$2,'new_finding','רטיבות','original',$1) returning id`, [A, woA])
  await denied(pro(A, `update work_events set description='x' where id=$1`, [id]), /permission denied/)
  await denied(svc(`update work_events set description='x' where id=$1`, [id]), /append-only/)
  await denied(svc('delete from work_events where id=$1', [id]), /permission denied|append-only/)
  await denied(pro(A, `insert into work_events (owner_id, work_order_id, event_type, description, source_type, created_by, visibility) values ($1,$2,'change','x','original',$1,'internal')`, [A, woA]), /check constraint/)
})

test('G-13: a file event can be internal (an upload is not shown to the customer by default); business events still cannot', async () => {
  const [{ id }] = await pro(A, `insert into work_events (owner_id, work_order_id, event_type, description, source_type, created_by, visibility) values ($1,$2,'file','הועלה קובץ: x.png','original',$1,'internal') returning id`, [A, woA])
  assert.ok(id)
  for (const t of ['change', 'approval', 'new_finding', 'completion_summary'])
    await denied(svc(`insert into work_events (owner_id, work_order_id, event_type, description, source_type, visibility) values ($1,$2,$3,'x','original','internal')`, [A, woA, t]), /check constraint/)
})

test('G-17: a newer migration never carries a literal tab or carriage return (a CRLF and an LF checkout must build the same database)', async () => {
  const dir = new URL('../migrations/', import.meta.url)
  const bad = readdirSync(dir).filter(f => f > '20261130150000_money.sql' && /[\t\r]/.test(readFileSync(new URL(f, dir), 'utf8')))  // the old literal is replaced by 20261213090000
  assert.deepEqual(bad, [])
  const [{ ok }] = (await db.query(`select length(btrim(E'\t\r\n ', E' \t\r\n')) = 0 as ok`)).rows
  assert.equal(ok, true)
})

test('approval binds to the exact version, and editing a pending request voids it', async () => {
  const done = await newChange(50)
  await decide(done, 1)
  assert.deepEqual(await change(done), { status: 'approved', version: 1 })
  await denied(decide(done, 1), /not awaiting/)
  await denied(pro(A, 'update change_requests set additional_amount=80 where id=$1', [done]), /decided request/)
  assert.deepEqual(await change(done), { status: 'approved', version: 1 })
  const id = await newChange(50)
  await pro(A, 'update change_requests set additional_amount=80 where id=$1', [id])
  assert.deepEqual(await change(id), { status: 'draft', version: 2 })
  await pro(A, `update change_requests set status='pending' where id=$1`, [id])
  await denied(decide(id, 1), /changed since/)
  await decide(id, 2, 'rejected')
  assert.equal((await change(id)).status, 'rejected')
  const ev = await pro(A, `select description from work_events where event_type='approval' and work_order_id=$1`, [woA])
  assert.equal(ev.length, 2)
})

test('approval cannot cross work orders', async () => {
  const id = await newChange(5)
  await denied(approve(B, woB, 'change_request_id', id, 'change_request', 'approved', 1), /foreign key/)
  assert.equal((await change(id)).status, 'pending')
})

test('a new approved agreement supersedes the old one', async () => {
  const approve = (id, v) => approveAgr(woA, id, v)
  const [{ id: v1 }] = await pro(A, 'select id from work_agreements where work_order_id=$1', [woA])
  await approve(v1, 1)
  await denied(pro(A, 'update work_agreements set total_amount=1 where id=$1', [v1]), /frozen/)
  const [{ id: v2 }] = await pro(A, `insert into work_agreements (owner_id, work_order_id, total_amount, terms, status) values ($1,$2,500,'חדש','pending') returning id`, [A, woA])
  await approve(v2, 2)
  assert.deepEqual((await pro(A, 'select status from work_agreements where work_order_id=$1 order by version', [woA])).map(r => r.status), ['superseded', 'approved'])
})

test('pre-approved cap is cumulative and edits cannot release it', async () => {
  const [{ id: p }] = await pro(A, 'select id from permissions where work_order_id=$1', [woA])
  const apply = async (c, v = 1) => (await svc('select apply_preapproved_change($1,$2,$3) ok', [c, p, v]))[0].ok
  const c1 = await newChange(200, 'draft')
  assert.equal(await apply(c1), false) // customer has not approved the permission yet
  await approve(A, woA, 'permission_id', p, 'permission', 'approved', 1)
  assert.equal(await apply(c1), true)
  const c2 = await newChange(150, 'draft')
  assert.equal(await apply(c2), false) // 200 + 150 > 300
  const c3 = await newChange(100, 'draft')
  assert.equal(await apply(c3), true) // exactly 300
  await denied(pro(A, 'update change_requests set additional_amount=50 where id=$1', [c1]), /decided request/)
  // only the backend can release coverage, by cancelling the request
  await svc(`update change_requests set status='cancelled', covered_by_permission_id=null where id=$1`, [c1])
  assert.equal(await apply(c2), true) // 100 + 150, after c1 was released
  await denied(apply(c1, 1), /applicable state/) // cancelled
  await pro(A, `update permissions set status='revoked' where id=$1`, [p])
  assert.equal(await apply(await newChange(1, 'draft')), false)
})

test('expired permission is refused', async () => {
  const [{ id: p }] = await pro(A, `insert into permissions (owner_id, work_order_id, maximum_amount, permitted_scope, valid_until, status) values ($1,$2,100,'x',now() - interval '1 day','pending') returning id`, [A, woA])
  await approve(A, woA, 'permission_id', p, 'permission', 'approved', 1)
  const c = await newChange(1, 'draft')
  assert.equal((await svc('select apply_preapproved_change($1,$2,1) ok', [c, p]))[0].ok, false)
})

test('storage is private per owner and work order', async () => {
  assert.equal((await db.query(`select public from storage.buckets`)).rows[0].public, false)
  const put = (uid, name) => pro(uid, `insert into storage.objects (bucket_id, name) values ('work-files',$1)`, [name])
  await put(A, `${A}/${woA}/${randomUUID()}`)
  await denied(put(B, `${A}/${woA}/${randomUUID()}`), /row-level security/)
  await denied(put(B, `${B}/${woA}/${randomUUID()}`), /row-level security/)
  assert.equal((await pro(B, 'select * from storage.objects')).length, 0)
  assert.equal((await as('anon', null, 'select * from storage.objects')).length, 0)
})

// ---- hardening regressions (B1-B6, N) ----
const newWO = async (status) => (await pro(A, `insert into work_orders (owner_id, customer_id, title${status ? ', status' : ''}) values ($1,$2,'t'${status ? ',$3' : ''}) returning id`,
  status ? [A, custA, status] : [A, custA]))[0].id
const newAgreement = async (wo, status = 'pending') => (await pro(A, `insert into work_agreements (owner_id, work_order_id, total_amount, terms, status) values ($1,$2,100,'x',$3) returning id, version`, [A, wo, status]))[0]
const approveAgr = (wo, id, v) => approve(A, wo, 'agreement_id', id, 'agreement', 'approved', v)
const agrStatuses = async wo => (await svc('select status from work_agreements where work_order_id=$1 order by version', [wo])).map(r => r.status)

test('B1: ids cannot be swapped or chosen', async () => {
  const id = await newChange(10)
  await denied(pro(A, 'update change_requests set id=$1 where id=$2', [randomUUID(), id]), /permission denied/)
  await denied(pro(A, `insert into change_requests (id, owner_id, work_order_id, description) values ($1,$2,$3,'x')`, [randomUUID(), A, woA]), /permission denied/)
  await denied(pro(A, `insert into work_events (id, owner_id, work_order_id, event_type, description, source_type, created_by) values ($1,$2,$3,'new_finding','x','original',$2)`, [randomUUID(), A, woA]), /permission denied/)
})

test('B2: decided requests are frozen and the amount is recorded', async () => {
  const id = await newChange(50)
  await decide(id, 1)
  for (const col of ['additional_amount=1', `description='x'`, `additional_time='1d'`])
    await denied(pro(A, `update change_requests set ${col} where id=$1`, [id]), /decided request/)
  await denied(svc('update change_requests set additional_amount=1 where id=$1', [id]), /decided request/)
  assert.deepEqual(await change(id), { status: 'approved', version: 1 })
  const [ap] = await svc('select snapshot from approvals where change_request_id=$1', [id])
  assert.equal(Number(ap.snapshot.target.additional_amount), 50)
  const ev = await svc(`select description from work_events where source_reference='change_request v1' and description like '%50.00%'`)
  assert.ok(ev.length >= 1)
  // pre_approved
  const [{ id: p }] = await pro(A, `insert into permissions (owner_id, work_order_id, maximum_amount, permitted_scope, status) values ($1,$2,300,'x','pending') returning id`, [A, woA])
  await approve(A, woA, 'permission_id', p, 'permission', 'approved', 1)
  const c = await newChange(123, 'draft')
  assert.equal((await svc('select apply_preapproved_change($1,$2,1) ok', [c, p]))[0].ok, true)
  await denied(pro(A, 'update change_requests set additional_amount=1 where id=$1', [c]), /decided request/)
  assert.equal((await change(c)).status, 'pre_approved')
  const pe = await svc(`select description from work_events where source_reference=$1`, ['permission ' + p])
  assert.match(pe[0].description, /123\.00/)
  const [pa] = await svc('select snapshot from approvals where permission_id=$1', [p])
  assert.equal(Number(pa.snapshot.target.maximum_amount), 300)
})

test('B3: customer cannot be swapped, snapshot keeps what the customer saw', async () => {
  const c2 = (await pro(A, `insert into customers (owner_id, full_name, phone, address) values ($1,'אחר','2','x') returning id`, [A]))[0].id
  await denied(pro(A, 'update work_orders set customer_id=$1 where id=$2', [c2, woA]), /permission denied/)
  const id = await newChange(5)
  await decide(id, 1)
  await pro(A, `update customers set phone='999', address='חדש' where id=$1`, [custA])
  const [{ snapshot: s }] = await svc('select snapshot from approvals where change_request_id=$1', [id])
  assert.equal(s.customer.phone, '050-000-0001')
  assert.equal(s.customer.address, 'רחוב הדוגמה 1, עיר בדויה')
  assert.equal(s.work_order.title, 'נזילה מתחת לכיור')
})

test('B4: timestamps are set by the database only', async () => {
  for (const col of ['created_at', 'opened_at', 'completed_at'])
    await denied(pro(A, `insert into work_orders (owner_id, customer_id, title, ${col}) values ($1,$2,'t',now())`, [A, custA]), /permission denied/)
  await denied(pro(A, `insert into work_events (owner_id, work_order_id, event_type, description, source_type, created_by, created_at) values ($1,$2,'new_finding','x','original',$1,'2020-01-01')`, [A, woA]), /permission denied/)
  for (const col of ['created_at', 'updated_at', 'opened_at', 'completed_at'])
    await denied(pro(A, `update work_orders set ${col}='2020-01-01' where id=$1`, [woA]), /permission denied/)
  await denied(pro(A, `update customers set created_at='2020-01-01'`), /permission denied/)
  const seeded = (await svc('select opened_at from work_orders where id=$1', [woA]))[0].opened_at
  assert.ok(seeded) // seed passed it
  await pro(A, `update work_orders set status='in_progress' where id=$1`, [woA])
  assert.deepEqual((await svc('select opened_at from work_orders where id=$1', [woA]))[0].opened_at, seeded)
  const wo = await newWO()
  const get = async () => (await svc('select opened_at o, completed_at c from work_orders where id=$1', [wo]))[0]
  assert.deepEqual(await get(), { o: null, c: null })
  await pro(A, `update work_orders set status='open' where id=$1`, [wo])
  const { o } = await get()
  assert.ok(o)
  await pro(A, `update work_orders set status='completed' where id=$1`, [wo])
  const { o: o2, c } = await get()
  assert.deepEqual(o2, o)
  assert.ok(c)
  await pro(A, `update work_orders set status='closed' where id=$1`, [wo])
  assert.deepEqual((await get()).c, c)
  assert.ok((await svc('select opened_at from work_orders where id=$1', [await newWO('open')]))[0].opened_at)
})

test('B5: attachments cannot be repointed, transcription once, no path tricks', async () => {
  const [{ id: ev }] = await pro(A, `insert into work_events (owner_id, work_order_id, event_type, description, source_type, created_by) values ($1,$2,'file','x','original',$1) returning id`, [A, woA])
  const path = `${A}/${woA}/${randomUUID()}.jpg`
  const [{ id }] = await pro(A, `insert into attachments (owner_id, work_order_id, event_id, file_name, file_type, storage_path) values ($1,$2,$3,'a.jpg','image/jpeg',$4) returning id`, [A, woA, ev, path])
  for (const set of [`storage_path='${A}/${woA}/${randomUUID()}'`, `event_id=null`, `file_name='b'`, `created_at=now()`, `owner_id='${B}'`])
    await denied(pro(A, `update attachments set ${set} where id=$1`, [id]), /permission denied/)
  await pro(A, `update attachments set transcription_text='שלום' where id=$1`, [id])
  await pro(A, `update attachments set transcription_text='שלום' where id=$1`, [id]) // unchanged is fine
  await denied(pro(A, `update attachments set transcription_text='אחר' where id=$1`, [id]), /only once/)
  for (const bad of [`${A}/${woA}/../x`, `${A}/${woA}/${randomUUID()}/../x`, `${A}/${woA}/${randomUUID()}.JPG`, `${A}/${woA}/${randomUUID()}.toolong`, `${A}/${woA}/f1`])
    await denied(pro(A, `insert into attachments (owner_id, work_order_id, file_name, file_type, storage_path) values ($1,$2,'a','b',$3)`, [A, woA, bad]), /check constraint/)
  const put = name => pro(A, `insert into storage.objects (bucket_id, name) values ('work-files',$1)`, [name])
  await denied(put(`${A}/${woA}/../x`), /row-level security/)
  await denied(put(`${A}/${woA}/${randomUUID()}/extra`), /row-level security/)
  await denied(put(`${A}/${woA}/f1`), /row-level security/)
  await put(`${A}/${woA}/${randomUUID()}.pdf`)
})

test('B6: stale agreements, supersession, withdrawal, versions', async () => {
  const wo = await newWO()
  const a1 = await newAgreement(wo, 'draft'), a2 = await newAgreement(wo)
  assert.deepEqual([a1.version, a2.version], [1, 2])
  await approveAgr(wo, a2.id, 2)
  await pro(A, `update work_agreements set status='pending' where id=$1`, [a1.id])
  await denied(approveAgr(wo, a1.id, 1), /newer agreement/)
  assert.deepEqual(await agrStatuses(wo), ['pending', 'approved'])
  // lower pending ones are superseded
  const w2 = await newWO()
  await newAgreement(w2); await newAgreement(w2)
  const b3 = await newAgreement(w2)
  await approveAgr(w2, b3.id, 3)
  assert.deepEqual(await agrStatuses(w2), ['superseded', 'superseded', 'approved'])
  // withdraw
  const w3 = await newWO()
  const c1 = await newAgreement(w3), d = await newAgreement(w3, 'draft')
  await pro(A, `update work_agreements set status='superseded' where id=$1`, [c1.id])
  await denied(pro(A, `update work_agreements set status='superseded' where id=$1`, [d.id]), /only the customer portal/)
  await denied(approveAgr(w3, c1.id, 1), /not awaiting/)
  // client cannot choose or change the version
  await denied(pro(A, `insert into work_agreements (owner_id, work_order_id, total_amount, terms, version) values ($1,$2,1,'x',9)`, [A, w3]), /permission denied/)
  await denied(pro(A, `update work_agreements set version=9 where id=$1`, [d.id]), /permission denied/)
})

test('N: NaN amounts are refused', async () => {
  await denied(pro(A, `insert into work_agreements (owner_id, work_order_id, total_amount, terms) values ($1,$2,'NaN','x')`, [A, await newWO()]), /check constraint/)
  await denied(pro(A, `insert into permissions (owner_id, work_order_id, maximum_amount, permitted_scope) values ($1,$2,'NaN','x')`, [A, woA]), /check constraint/)
  await denied(newChange('NaN'), /check constraint/)
})

test('M1: the approval must carry exactly what was shown', async () => {
  const wo = await newWO()
  const mkChange = async amount => (await pro(A, `insert into change_requests (owner_id, work_order_id, description, additional_amount, status) values ($1,$2,'x',$3,'pending') returning id`, [A, wo, amount]))[0].id
  const go = (id, snap) => approve(A, wo, 'change_request_id', id, 'change_request', 'approved', 1, snap)
  const id = await mkChange(50)
  const good = await shown(wo)
  assert.equal(good.agreed_total, '0.00')
  for (const bad of [
    { ...good, work_order: { ...good.work_order, title: 'אחר' } }, { ...good, work_order: { ...good.work_order, description: 'אחר' } },
    { ...good, work_order: { ...good.work_order, address: 'אחר' } }, { ...good, customer: { ...good.customer, full_name: 'אחר' } },
    { ...good, customer: { ...good.customer, phone: '1' } }, { ...good, customer: { ...good.customer, address: 'אחר' } },
    { ...good, agreed_total: '1.00' }, { ...good, agreed_total: 0 }, { ...good, agreed_total: '0' },
    { ...good, work_order: { ...good.work_order, extra: 1 } },
    { work_order: good.work_order, customer: good.customer }, { customer: good.customer, agreed_total: good.agreed_total },
    { work_order: good.work_order, agreed_total: good.agreed_total }, {}, [], null,
  ]) await denied(go(id, bad), /differs from the current record/)
  await denied(svc(`insert into approvals (owner_id, work_order_id, change_request_id, approval_type, decision, customer_identity_reference, request_version)
    values ($1,$2,$3,'change_request','approved','t',1)`, [A, wo, id]), /differs from the current record/) // snapshot omitted
  assert.equal((await change(id)).status, 'pending')
  // an edit between the read and the insert is refused, then a fresh read passes
  await pro(A, `update customers set address = 'כתובת שהשתנתה' where id = $1`, [custA])
  await denied(go(id, good), /differs/)
  await pro(A, `update work_orders set description = 'תיאור שהשתנה' where id = $1`, [wo])
  await denied(go(id, await (async () => ({ ...good, customer: (await shown(wo)).customer }))()), /differs/)
  assert.equal((await change(id)).status, 'pending')
  await go(id, await shown(wo))
  assert.equal((await change(id)).status, 'approved')
  // the stored snapshot is built from the locked rows and carries the agreed total; the total follows the approved changes
  const [{ snapshot }] = await svc('select snapshot from approvals where change_request_id=$1', [id])
  assert.deepEqual(Object.keys(snapshot).sort(), ['agreed_total', 'customer', 'target', 'work_order'])
  assert.equal(snapshot.agreed_total, '0.00')
  const a = await newAgreement(wo)
  await approveAgr(wo, a.id, a.version)
  const c2 = await mkChange(25.5)
  assert.equal((await shown(wo)).agreed_total, '150.00')
  await denied(approve(A, wo, 'change_request_id', c2, 'change_request', 'approved', 1, { ...(await shown(wo)), agreed_total: '100.00' }), /differs/)
  await approve(A, wo, 'change_request_id', c2, 'change_request', 'approved', 1)
  assert.equal((await svc('select snapshot->>\'agreed_total\' t from approvals where change_request_id=$1', [c2]))[0].t, '150.00')
  assert.equal((await shown(wo)).agreed_total, '175.50')
})

test('professional cannot mimic the pre-approval event', async () => {
  const ins = ref => pro(A, `insert into work_events (owner_id, work_order_id, event_type, description, source_type, source_reference, created_by) values ($1,$2,'change','x','professional_confirmed',$3,$1)`, [A, woA, ref])
  await denied(ins('permission abc'), /row-level security/)
  await denied(ins('Permission abc'), /row-level security/)
  await ins('invoice 1')
  await ins(null)
})

test('meta: authenticated has no write privilege on protected columns', async () => {
  const rows = (await db.query(`select table_name t, column_name c, privilege_type p from information_schema.column_privileges
    where grantee='authenticated' and table_schema='public' and privilege_type in ('INSERT','UPDATE')`)).rows
  assert.ok(rows.length > 50)
  const protectedCols = ['id', 'created_at', 'updated_at', 'version', 'approved_at', 'opened_at', 'completed_at', 'covered_by_permission_id']
  const bad = rows.filter(r => protectedCols.includes(r.c) && !(r.t === 'profiles' && r.c === 'id' && r.p === 'INSERT'))
  assert.deepEqual(bad, [])
  assert.deepEqual(rows.filter(r => r.p === 'UPDATE' && ['owner_id', 'customer_id', 'storage_path'].includes(r.c)), [])
  assert.deepEqual(rows.filter(r => r.t === 'work_events' && r.p === 'UPDATE'), [])
})

test('profile website: http(s) with a dotted host, at most 200 characters (a linear pattern, 20261217090000)', async () => {
  for (const ok of ['https://example.co.il', 'http://a.b.c.co:8080/x?y=1#z']) await pro(B, `update profiles set website=$2 where id=$1`, [B, ok])
  for (const bad of ['javascript:alert(1)', 'https://a b.co', 'https://nodot', 'https://a..co', 'https://.a.co', 'https://x.co/<b>', 'https://a.co/' + 'x'.repeat(200)]) await denied(pro(B, `update profiles set website=$2 where id=$1`, [B, bad]), /check constraint/)
  await pro(B, `update profiles set website=null where id=$1`, [B])
})

test('the customer-news index exists (work_events: owner, newest first, customer-made only)', async () => {
  const [r] = (await db.query(`select indexdef from pg_indexes where indexname='work_events_customer_news_idx'`)).rows
  assert.match(r.indexdef, /\(owner_id, created_at DESC\) WHERE \(created_by IS NULL\)/)
})

test('profile vat_mode: default add, only add/exempt, the owner can change it', async () => {
  assert.equal((await pro(B, 'select vat_mode from profiles where id=$1', [B]))[0].vat_mode, 'add')
  await denied(pro(B, `update profiles set vat_mode='other' where id=$1`, [B]), /check constraint/)
  await pro(B, `update profiles set vat_mode='exempt' where id=$1`, [B])
  assert.equal((await pro(B, 'select vat_mode from profiles where id=$1', [B]))[0].vat_mode, 'exempt')
  await pro(B, `update profiles set vat_mode='add' where id=$1`, [B])
})

test('profile diagnosis_enabled: default false (since 2.1.2027), boolean, the owner can switch it', async () => {
  assert.equal((await pro(B, 'select diagnosis_enabled from profiles where id=$1', [B]))[0].diagnosis_enabled, false)
  await denied(pro(B, `update profiles set diagnosis_enabled=null where id=$1`, [B]), /null value/)
  await pro(B, `update profiles set diagnosis_enabled=true where id=$1`, [B])
  assert.equal((await pro(B, 'select diagnosis_enabled from profiles where id=$1', [B]))[0].diagnosis_enabled, true)
})

test('profile a11y contact: nullable, the owner can set it, length is bounded', async () => {
  assert.equal((await pro(B, 'select a11y_contact_name from profiles where id=$1', [B]))[0].a11y_contact_name, null)
  await pro(B, `update profiles set a11y_contact_name='רכז בדוי', a11y_contact_phone='050-0000000', a11y_contact_email='a11y@example.test' where id=$1`, [B])
  assert.equal((await pro(B, 'select a11y_contact_email from profiles where id=$1', [B]))[0].a11y_contact_email, 'a11y@example.test')
  await denied(pro(B, `update profiles set a11y_contact_name=$2 where id=$1`, [B, 'x'.repeat(121)]), /check constraint/)
  await pro(B, `update profiles set a11y_contact_name=null, a11y_contact_phone=null, a11y_contact_email=null where id=$1`, [B])
})

test('positive path: every normal professional action still works', async () => {
  await pro(A, `update profiles set full_name='ישראל', phone='1', business_name='ב', vat_mode='exempt' where id=$1`, [A])
  const [{ id: c }] = await pro(A, `insert into customers (owner_id, full_name, phone, email, address) values ($1,'ל','1','a@b.c','כתובת') returning id`, [A])
  await pro(A, `update customers set full_name='ל2', phone='2', email='d@e.f', address='x' where id=$1`, [c])
  const [{ id: w }] = await pro(A, `insert into work_orders (owner_id, customer_id, title, description, address, status) values ($1,$2,'t','d','a','draft') returning id`, [A, c])
  await pro(A, `update work_orders set title='t2', description='d2', address='a2', status='open' where id=$1`, [w])
  const [{ id: ag }] = await pro(A, `insert into work_agreements (owner_id, work_order_id, total_amount, currency, terms, status) values ($1,$2,10,'ILS','x','draft') returning id`, [A, w])
  await pro(A, `update work_agreements set total_amount=20, currency='USD', terms='y', status='pending' where id=$1`, [ag])
  const [{ id: pm }] = await pro(A, `insert into permissions (owner_id, work_order_id, permission_type, maximum_amount, permitted_scope, conditions, valid_until, status) values ($1,$2,'additional_work',5,'s','c',now() + interval '1 day','draft') returning id`, [A, w])
  await pro(A, `update permissions set maximum_amount=6, permitted_scope='s2', conditions='c2', valid_until=null, status='pending' where id=$1`, [pm])
  const [{ id: cr }] = await pro(A, `insert into change_requests (owner_id, work_order_id, description, additional_amount, additional_time, status) values ($1,$2,'d',1,'1d','draft') returning id`, [A, w])
  await pro(A, `update change_requests set description='d2', additional_amount=2, additional_time='2d', status='pending' where id=$1`, [cr])
  const [{ id: ev }] = await pro(A, `insert into work_events (owner_id, work_order_id, event_type, description, source_type, source_reference, visibility, created_by) values ($1,$2,'new_finding','x','original','r','customer',$1) returning id`, [A, w])
  await pro(A, `insert into work_events (owner_id, work_order_id, event_type, description, source_type, created_by, corrects_event_id) values ($1,$2,'correction','fix','professional_confirmed',$1,$3)`, [A, w, ev])
  const [{ id: at }] = await pro(A, `insert into attachments (owner_id, work_order_id, event_id, file_name, file_type, storage_path) values ($1,$2,$3,'a','image/png',$4) returning id`, [A, w, ev, `${A}/${w}/${randomUUID()}`])
  await pro(A, `update attachments set transcription_text='t' where id=$1`, [at])
  const [{ id: ai }] = await pro(A, `insert into ai_tasks (owner_id, work_order_id, task_type, input_reference, result, confidence, status) values ($1,null,'extract','r','{"a":1}'::jsonb,0.5,'pending') returning id`, [A])
  await pro(A, `update ai_tasks set work_order_id=$2, result='{"a":2}'::jsonb, confidence=0.9, status='confirmed' where id=$1`, [ai, w])
  const [{ id: nt }] = await pro(A, `insert into notifications (owner_id, work_order_id, notification_type, destination, status, sent_at) values ($1,$2,'link','x','pending',null) returning id`, [A, w])
  await pro(A, `update notifications set status='sent', sent_at=now() where id=$1`, [nt])
})

test('anon can execute no public function; authenticated only search_customers; service_role only the backend functions', async () => {
  const q = role => db.query(
    `select p.proname from pg_proc p where p.pronamespace = 'public'::regnamespace and has_function_privilege('${role}', p.oid, 'EXECUTE') order by 1`)
  assert.ok((await db.query(`select 1 from pg_proc where pronamespace = 'public'::regnamespace`)).rows.length > 5)
  assert.deepEqual((await q('anon')).rows, [])
  assert.deepEqual((await q('authenticated')).rows.map(r => r.proname), CLIENT_FNS) // round 4b: the one client-executable function
  assert.deepEqual((await q('service_role')).rows.map(r => r.proname), SERVICE_FNS)
  await assert.rejects(pro(A, 'select public.set_updated_at()'), /permission denied/)
})

// ---- P4b round 1: money ----
const ins = async (table, obj) => {
  const ks = Object.keys(obj)
  return (await pro(A, `insert into ${table} (${ks.join(',')}) values (${ks.map((_, i) => `$${i + 1}`).join(',')}) returning *`, ks.map(k => obj[k])))[0]
}
const J = JSON.stringify
const SERVICE_FNS = ['anonymise_customer', 'answer_request', 'apply_preapproved_change', 'claim_calendar_jobs', 'claim_reminders', 'consume_calendar_state', 'create_calendar_state', 'disconnect_calendar',
  'finish_calendar_job', 'finish_reminder', 'get_calendar_connection', 'message_gate', 'message_housekeeping', 'message_key_check', 'reminder_calendar', 'response_pushed', 'save_calendar_connection', 'set_calendar_state', 'unsubscribe', 'usage_hit', 'voice_seconds'] // voice agent: voice_seconds (monthly voice cap); Grok batch 2: anonymise_customer, usage_hit; round 3: two reminder functions; round 4: eight calendar functions
const CLIENT_FNS = ['accept_terms', 'search_customers'] // Grok batch 2: accept_terms (the caller's own acceptance); round 4b: SECURITY INVOKER, executable by authenticated only
const line = (amount, kind = 'part', description = 'פריט') => ({ kind, description, amount })
const mkAgr = (wo, extra = {}) => ins('work_agreements', { owner_id: A, work_order_id: wo, terms: 'x', status: 'pending', ...extra })
const mkCh = (wo, extra = {}) => ins('change_requests', { owner_id: A, work_order_id: wo, description: 'תוספת', status: 'pending', ...extra })
const apply = async (c, p, v = 1) => (await svc('select apply_preapproved_change($1,$2,$3) ok', [c, p, v]))[0].ok
const permOf = async agr => (await svc('select * from permissions where agreement_id=$1', [agr]))[0]
const num = x => Number(x)
const code = c => e => e.code === c
const bad = p => assert.rejects(p, code('23514'))
const agreed = async wo => (await shown(wo)).agreed_total
const decideCh = (wo, id, v = 1, d = 'approved') => approve(A, wo, 'change_request_id', id, 'change_request', d, v)

test('money story: 354 / 413 / 590 come from the database, the cap refuses 177', async () => {
  const wo = await newWO('open')
  const ag = await mkAgr(wo, { items: J([line('100.00'), line('200', 'labor', 'עבודה')]), add_vat: true, overrun_cap: 100, total_amount: 1 })
  assert.deepEqual([num(ag.subtotal), num(ag.vat_amount), num(ag.total_amount), num(ag.vat_rate), ag.has_unknown], [300, 54, 354, 18, false])
  assert.equal((await permOf(ag.id)), undefined) // nothing before the customer approves
  await approveAgr(wo, ag.id, ag.version)
  const p = await permOf(ag.id)
  assert.deepEqual([num(p.maximum_amount), p.status, p.permitted_scope], [100, 'approved', 'חריגה שסוכמה בהערכה'])
  assert.equal(await agreed(wo), '354.00')
  assert.match((await svc(`select description from work_events where source_reference='agreement v1' and work_order_id=$1`, [wo]))[0].description, /כולל חריגה מוסכמת עד 100\.00/)
  const c1 = await mkCh(wo, { items: J([line('50')]), add_vat: true })
  assert.equal(num(c1.additional_amount), 59)
  assert.equal(await apply(c1.id, p.id), true)
  assert.equal(await agreed(wo), '413.00')
  assert.equal((await change(c1.id)).status, 'pre_approved')
  const used = num((await svc(`select sum(additional_amount) s from change_requests where covered_by_permission_id=$1`, [p.id]))[0].s)
  assert.equal(num(p.maximum_amount) - used, 41)
  const c2 = await mkCh(wo, { items: J([line('150')]), add_vat: true })
  assert.equal(num(c2.additional_amount), 177)
  assert.equal(await apply(c2.id, p.id), false) // 59 + 177 > 100
  assert.equal((await change(c2.id)).status, 'pending')
  const c3 = await mkCh(wo, { net_amount: 10 })
  await decideCh(wo, c3.id, 1, 'rejected')
  assert.equal(await agreed(wo), '413.00')
  await decideCh(wo, c2.id)
  assert.equal(await agreed(wo), '590.00')
  // customer update: exactly one, for the pre-approved change only
  assert.deepEqual((await svc('select change_request_id from customer_updates where work_order_id=$1', [wo])).map(r => r.change_request_id), [c1.id])
})

test('overrun cap: exact boundary, cumulative over a replacement, none after an agreement without cap', async () => {
  const wo = await newWO('open')
  const a1 = await mkAgr(wo, { net_amount: 1000, overrun_cap: 100 })
  await approveAgr(wo, a1.id, a1.version)
  const p1 = await permOf(a1.id)
  const x = await mkCh(wo, { net_amount: 99.99 }), y = await mkCh(wo, { net_amount: 0.01 }), z = await mkCh(wo, { net_amount: 0.01 })
  assert.equal(await apply(x.id, p1.id), true)
  assert.equal(await apply(y.id, p1.id), true) // exactly the cap
  assert.equal(await apply(z.id, p1.id), false) // +0.01
  // replacement: the old permission ends, usage still counts for the work order
  const a2 = await mkAgr(wo, { net_amount: 1200, overrun_cap: 150 })
  await approveAgr(wo, a2.id, a2.version)
  assert.equal((await svc('select status from permissions where id=$1', [p1.id]))[0].status, 'revoked')
  const p2 = await permOf(a2.id)
  assert.equal(await apply(z.id, p1.id), false) // revoked
  const big = await mkCh(wo, { net_amount: 50.01 })
  assert.equal(await apply(big.id, p2.id), false) // 100 used + 50.01 > 150
  const fit = await mkCh(wo, { net_amount: 50 })
  assert.equal(await apply(fit.id, p2.id), true)
  // no cap: the previous overrun is gone and nothing replaces it
  const a3 = await mkAgr(wo, { net_amount: 1300 })
  await approveAgr(wo, a3.id, a3.version)
  assert.equal((await svc(`select count(*)::int n from permissions where work_order_id=$1 and agreement_id is not null and status='approved'`, [wo]))[0].n, 0)
  assert.equal(await apply((await mkCh(wo, { net_amount: 1 })).id, p2.id), false)
  // a manual permission is untouched by agreements
  const wo2 = await newWO('open')
  const manual = await ins('permissions', { owner_id: A, work_order_id: wo2, maximum_amount: 5, permitted_scope: 'x', status: 'pending' })
  await approve(A, wo2, 'permission_id', manual.id, 'permission', 'approved', 1)
  const b1 = await mkAgr(wo2, { net_amount: 10, overrun_cap: 5 })
  await approveAgr(wo2, b1.id, b1.version)
  assert.equal((await svc('select status from permissions where id=$1', [manual.id]))[0].status, 'approved')
})

test('rejected agreement creates no permission, an agreement cannot be approved twice', async () => {
  const wo = await newWO('open')
  const a = await mkAgr(wo, { net_amount: 10, overrun_cap: 5 })
  await approve(A, wo, 'agreement_id', a.id, 'agreement', 'rejected', a.version)
  assert.equal((await svc('select count(*)::int n from permissions where agreement_id=$1', [a.id]))[0].n, 0)
  const b = await mkAgr(wo, { net_amount: 10, overrun_cap: 5 })
  await approveAgr(wo, b.id, b.version)
  await denied(approveAgr(wo, b.id, b.version), /not awaiting/)
  assert.equal((await svc('select count(*)::int n from permissions where agreement_id=$1', [b.id]))[0].n, 1)
})

test('cap rules: ILS only, positive, one permission per agreement, agreement_id not client-writable', async () => {
  const wo = await newWO('open')
  await bad(mkAgr(wo, { net_amount: 10, overrun_cap: 5, currency: 'USD' }))
  await bad(mkAgr(wo, { net_amount: 10, overrun_cap: 0 }))
  await bad(mkAgr(wo, { net_amount: 10, overrun_cap: 'NaN' }))
  const a = await mkAgr(wo, { net_amount: 10, overrun_cap: 5 })
  await approveAgr(wo, a.id, a.version)
  const p = await permOf(a.id)
  await denied(svc(`insert into permissions (owner_id, work_order_id, agreement_id, maximum_amount, permitted_scope) values ($1,$2,$3,1,'x')`, [A, wo, a.id]), /duplicate key/)
  await denied(ins('permissions', { owner_id: A, work_order_id: wo, agreement_id: a.id, maximum_amount: 1, permitted_scope: 'x' }), /permission denied/)
  await denied(pro(A, `update permissions set agreement_id=$1 where id=$2`, [a.id, p.id]), /permission denied/)
  await denied(svc(`insert into permissions (owner_id, work_order_id, agreement_id, maximum_amount, permitted_scope) values ($1,$2,$3,1,'x')`, [B, woB, (await mkAgr(wo, { net_amount: 1 })).id]), /foreign key/)
})

test('VAT rate: operator only, history is append-only, existing rows never move', async () => {
  assert.equal((await pro(A, 'select vat_rate from app_settings'))[0].vat_rate, '18.00')
  await denied(as('anon', null, 'select * from app_settings'), /permission denied/)
  for (const sql of [`update app_settings set vat_rate=0`, `insert into app_settings (id) values (false)`, 'delete from app_settings', 'select * from app_settings_history'])
    await denied(pro(A, sql), /permission denied/)
  const wo = await newWO('open')
  const draft = await mkAgr(wo, { items: J([line('100')]), add_vat: true, status: 'draft' })
  const pend = await mkAgr(wo, { items: J([line('100')]), add_vat: true })
  const chg = await mkCh(wo, { net_amount: 100, add_vat: true })
  await svc('update app_settings set vat_rate=20')
  try {
    // edits and status changes of rows that already carry a rate keep it
    await pro(A, `update work_agreements set items=$2 where id=$1`, [draft.id, J([line('200')])])
    await pro(A, `update work_agreements set status='pending' where id=$1`, [draft.id])
    const d2 = (await svc('select vat_rate, total_amount from work_agreements where id=$1', [draft.id]))[0]
    assert.deepEqual([num(d2.vat_rate), num(d2.total_amount)], [18, 236])
    await pro(A, `update change_requests set net_amount=200 where id=$1`, [chg.id])
    const c2 = (await svc('select vat_rate, additional_amount from change_requests where id=$1', [chg.id]))[0]
    assert.deepEqual([num(c2.vat_rate), num(c2.additional_amount)], [18, 236])
    await approveAgr(wo, pend.id, pend.version)
    const ap = (await svc('select vat_rate, vat_amount, total_amount from work_agreements where id=$1', [pend.id]))[0]
    assert.deepEqual([num(ap.vat_rate), num(ap.vat_amount), num(ap.total_amount)], [18, 18, 118])
    // a new row takes the new rate
    const fresh = await mkAgr(wo, { net_amount: 100, add_vat: true })
    assert.deepEqual([num(fresh.vat_rate), num(fresh.total_amount)], [20, 120])
  } finally { await svc('update app_settings set vat_rate=18') }
  const h = await svc('select old_rate, new_rate, changed_by from app_settings_history order by changed_at, id')
  assert.deepEqual(h.map(r => [num(r.old_rate), num(r.new_rate), r.changed_by]), [[18, 20, 'service_role'], [20, 18, 'service_role']])
  await denied(svc(`update app_settings_history set new_rate=1`), /append-only|permission denied/)
  await denied(svc('delete from app_settings_history'), /permission denied|append-only/)
  await denied(svc(`update app_settings set vat_rate=101`), /check constraint/)
  await denied(svc(`update app_settings set vat_rate='NaN'`), /check constraint/)
  await svc('update app_settings set vat_rate=18') // unchanged: no history row
  assert.equal((await svc('select count(*)::int n from app_settings_history'))[0].n, 2)
})

test('professional cannot supply computed money fields', async () => {
  const wo = await newWO('open')
  for (const col of ['vat_rate', 'subtotal', 'vat_amount', 'has_unknown'])
    await denied(ins('work_agreements', { owner_id: A, work_order_id: wo, terms: 'x', net_amount: 1, [col]: col === 'has_unknown' ? true : 1 }), /permission denied/)
  for (const col of ['vat_rate', 'subtotal', 'vat_amount'])
    await denied(ins('change_requests', { owner_id: A, work_order_id: wo, description: 'x', net_amount: 1, [col]: 1 }), /permission denied/)
  await denied(pro(A, 'update change_requests set vat_rate=0 where owner_id=$1', [A]), /permission denied/)
  const a = await mkAgr(wo, { items: J([line('10')]), total_amount: 1, add_vat: true, status: 'draft' }) // total ignored
  assert.equal(num(a.total_amount), 11.8)
  const u = (await pro(A, `update work_agreements set total_amount=5 where id=$1 returning total_amount`, [a.id]))[0]
  assert.equal(num(u.total_amount), 11.8) // items win over a client total
})

test('items matrix: everything outside the format is refused', async () => {
  const wo = await newWO('open')
  const many = n => J(Array.from({ length: n }, () => line('1')))
  const cases = ['{"a":1}', '"x"', '5', 'null', '[]', many(51), J(['x']), J([{ ...line('1'), extra: 1 }]), J([{ kind: 'part', description: 'x' }]),
    J([{ kind: 'part', amount: '1' }]), J([line(5)]), J([line('-1')]), J([line('1.234')]), J([line('NaN')]), J([line('1e3')]), J([line('.5')]), J([line('12345678901')]),
    J([line('1', 'part', '  ')]), J([line('1', 'part', 'x'.repeat(201))]), J([line('1', 'x')]), J([{ kind: 1, description: 'x', amount: '1' }]),
    J([{ kind: 'part', description: 7, amount: '1' }]), J([line(null)]), J([line(true)])]
  for (const items of cases) {
    await bad(mkAgr(wo, { items }))
    await bad(mkCh(wo, { items }))
  }
  await mkAgr(wo, { items: many(50) })
  await bad(mkAgr(wo, { items: J([line('1')]), net_amount: 1 }))
  await bad(mkCh(wo, { items: J([line('1')]), net_amount: 1 }))
  await bad(mkAgr(wo, { total_amount: 10, add_vat: true }))
  await bad(mkCh(wo, { additional_amount: 10, add_vat: true }))
  await bad(mkAgr(wo, { net_amount: -1 }))
  await bad(mkCh(wo, { net_amount: 'NaN' }))
  await assert.rejects(mkAgr(wo, { items: J([line('9999999999.99'), line('9999999999.99')]) }), code('22003'))
  // unknown amount: only in an estimate
  const est = await mkAgr(wo, { items: J([line('100'), line(null, 'part', 'חלק לא ידוע')]), is_estimate: true, add_vat: true })
  assert.deepEqual([est.has_unknown, num(est.subtotal), num(est.total_amount)], [true, 100, 118])
  const known = await mkAgr(wo, { items: J([line('100')]), is_estimate: true })
  assert.equal(known.has_unknown, false)
  assert.equal((await mkAgr(wo, { items: J([line('1', 'other', 'א'), line('2', 'labor', 'ב')]) })).has_unknown, false)
})

test('rounding is half away from zero on the VAT amount', async () => {
  const wo = await newWO('open')
  const a = await mkAgr(wo, { items: J([line('0.03')]), add_vat: true })
  assert.deepEqual([num(a.vat_amount), num(a.total_amount)], [0.01, 0.04])
  const b = await mkCh(wo, { net_amount: 10.25, add_vat: true })
  assert.deepEqual([num(b.vat_amount), num(b.additional_amount)], [1.85, 12.1])
  const z = await mkCh(wo, { net_amount: 0, add_vat: true })
  assert.equal(num(z.additional_amount), 0)
})

test('editing lines voids a pending change, freezes pending and approved agreements, stale version refused', async () => {
  const wo = await newWO('open')
  const c = await mkCh(wo, { items: J([line('50')]) })
  await pro(A, `update change_requests set items=$2 where id=$1`, [c.id, J([line('60')])])
  assert.deepEqual(await change(c.id), { status: 'draft', version: 2 })
  assert.equal(num((await svc('select additional_amount a from change_requests where id=$1', [c.id]))[0].a), 60)
  await pro(A, `update change_requests set status='pending' where id=$1`, [c.id])
  await denied(decideCh(wo, c.id, 1), /changed since/)
  await pro(A, `update change_requests set items=$2 where id=$1`, [c.id, J([line('20'), line('40')])]) // same total, other lines: still an edit
  assert.equal((await change(c.id)).version, 3)
  await pro(A, `update change_requests set status='pending' where id=$1`, [c.id])
  await pro(A, `update change_requests set add_vat=true where id=$1`, [c.id]) // VAT toggle is an edit as well
  assert.equal((await change(c.id)).version, 4)
  const a = await mkAgr(wo, { items: J([line('10')]) })
  await denied(pro(A, `update work_agreements set items=$2 where id=$1`, [a.id, J([line('11')])]), /frozen/)
  await denied(pro(A, `update work_agreements set add_vat=true where id=$1`, [a.id]), /frozen/)
  await denied(pro(A, `update work_agreements set overrun_cap=5 where id=$1`, [a.id]), /frozen/)
  await approveAgr(wo, a.id, a.version)
  await denied(pro(A, `update work_agreements set items=$2 where id=$1`, [a.id, J([line('11')])]), /frozen/)
  const d = await mkCh(wo, { net_amount: 5 })
  await decideCh(wo, d.id)
  for (const set of ['net_amount=6', 'add_vat=true']) await denied(pro(A, `update change_requests set ${set} where id=$1`, [d.id]), /decided request/)
  await denied(pro(A, `update change_requests set items=$2 where id=$1`, [d.id, J([line('1')])]), /decided request|exclusive/)
  assert.deepEqual(await change(d.id), { status: 'approved', version: 1 })
  // switching modes on a draft is well defined: total = subtotal + vat
  const m = await mkAgr(wo, { net_amount: 100, add_vat: true, status: 'draft' })
  const m2 = (await pro(A, `update work_agreements set net_amount=null, items=$2 where id=$1 returning *`, [m.id, J([line('10')])]))[0]
  assert.deepEqual([num(m2.subtotal), num(m2.vat_amount), num(m2.total_amount), num(m2.vat_rate)], [10, 1.8, 11.8, 18])
  await bad(pro(A, `update work_agreements set net_amount=5 where id=$1`, [m.id])) // items still set
  const m3 = (await pro(A, `update work_agreements set items=null, add_vat=false, total_amount=40 where id=$1 returning *`, [m.id]))[0]
  assert.deepEqual([num(m3.subtotal), num(m3.vat_amount), num(m3.total_amount), m3.vat_rate], [40, 0, 40, null])
})

test('legacy single sums behave as before and are backfilled', async () => {
  const wo = await newWO('open')
  const a = await ins('work_agreements', { owner_id: A, work_order_id: wo, total_amount: 77.5, terms: 'x', status: 'pending' })
  assert.deepEqual([num(a.total_amount), num(a.subtotal), num(a.vat_amount), a.vat_rate, a.items, a.add_vat], [77.5, 77.5, 0, null, null, false])
  const c = await ins('change_requests', { owner_id: A, work_order_id: wo, description: 'x', additional_amount: 12 })
  assert.deepEqual([num(c.additional_amount), num(c.subtotal), num(c.vat_amount)], [12, 12, 0])
  assert.equal(num((await ins('change_requests', { owner_id: A, work_order_id: wo, description: 'y' })).additional_amount), 0)
})

test('customer updates: written once, never an approval, isolated, no client writes', async () => {
  const wo = await newWO('open')
  const a = await mkAgr(wo, { net_amount: 1000, overrun_cap: 100 })
  await approveAgr(wo, a.id, a.version)
  const p = await permOf(a.id)
  const c = await mkCh(wo, { net_amount: 10, status: 'draft' })
  assert.equal(await apply(c.id, p.id), true)
  const [u] = await svc('select * from customer_updates where change_request_id=$1', [c.id])
  assert.deepEqual([u.owner_id, u.work_order_id, u.seen_at, u.question], [A, wo, null, null])
  assert.equal((await pro(A, 'select id from customer_updates where id=$1', [u.id])).length, 1)
  assert.equal((await pro(B, 'select id from customer_updates')).length, 0)
  await denied(as('anon', null, 'select * from customer_updates'), /permission denied/)
  await denied(pro(A, `update customer_updates set seen_at=now() where id=$1`, [u.id]), /permission denied/)
  await denied(pro(A, `insert into customer_updates (owner_id, work_order_id, change_request_id) values ($1,$2,$3)`, [A, wo, c.id]), /permission denied/)
  await denied(svc(`insert into customer_updates (owner_id, work_order_id, change_request_id) values ($1,$2,$3)`, [A, wo, c.id]), /duplicate key/)
  await denied(svc('delete from customer_updates where id=$1', [u.id]), /permission denied/)
  await denied(svc(`update customer_updates set change_request_id=$2 where id=$1`, [u.id, c.id]), /permission denied/)
  const state = () => svc('select (select status from change_requests where id=$1) c, (select count(*)::int from approvals where work_order_id=$2) n', [c.id, wo])
  const before = await state()
  await svc(`update customer_updates set seen_at='2020-01-01' where id=$1`, [u.id])
  const s1 = (await svc('select seen_at from customer_updates where id=$1', [u.id]))[0].seen_at
  assert.ok(new Date(s1).getFullYear() >= 2026) // the database clock, not the caller's
  await denied(svc(`update customer_updates set seen_at=now() + interval '1 day' where id=$1`, [u.id]), /written once/)
  await svc(`update customer_updates set seen_at=seen_at where id=$1`, [u.id]) // unchanged is fine
  await denied(svc(`update customer_updates set question='  ' where id=$1`, [u.id]), /check constraint/)
  await denied(svc(`update customer_updates set question=$2 where id=$1`, [u.id, 'x'.repeat(1001)]), /check constraint/)
  const q = '<b>מה זה?</b> & "שאלה"'
  await svc(`update customer_updates set question=$2, question_at='2020-01-01' where id=$1`, [u.id, q])
  const [u2] = await svc('select * from customer_updates where id=$1', [u.id])
  assert.equal(u2.question, q)
  assert.ok(new Date(u2.question_at).getFullYear() >= 2026)
  assert.equal(String(u2.seen_at), String(s1))
  await denied(svc(`update customer_updates set question='אחרת' where id=$1`, [u.id]), /written once/)
  await denied(svc(`update customer_updates set question=null where id=$1`, [u.id]), /written once/)
  const ev = await svc(`select description, visibility, source_type, created_by, event_type from work_events where event_type='customer_communication' and work_order_id=$1`, [wo])
  assert.deepEqual(ev, [{ description: 'שאלת לקוח על עדכון: ' + q, visibility: 'customer', source_type: 'original', created_by: null, event_type: 'customer_communication' }])
  const after = await state()
  assert.deepEqual(after, before)
  assert.equal(after[0].c, 'pre_approved')
})

test('no client-executable function after round 1, except search_customers for authenticated', async () => {
  assert.deepEqual((await db.query(`select p.proname from pg_proc p where p.pronamespace='public'::regnamespace
    and ((has_function_privilege('authenticated', p.oid, 'EXECUTE') and p.proname <> all ($2::text[])) or has_function_privilege('anon', p.oid, 'EXECUTE')
      or (has_function_privilege('service_role', p.oid, 'EXECUTE') and p.proname <> all ($1::text[])))`, [SERVICE_FNS, CLIENT_FNS])).rows, [])
  await denied(pro(A, 'select public.money_rules()'), /permission denied/)
})

test('default privileges: no client function, service_role only the RPC, no delete/truncate, anon has no table access', async () => {
  const fn = async role => (await db.query(`select p.proname from pg_proc p where p.pronamespace='public'::regnamespace
    and has_function_privilege('${role}', p.oid, 'EXECUTE') order by 1`)).rows.map(r => r.proname)
  assert.deepEqual(await fn('anon'), [])
  assert.deepEqual(await fn('authenticated'), CLIENT_FNS)
  assert.deepEqual(await fn('service_role'), SERVICE_FNS)
  const tables = (await db.query(`select oid, relname from pg_class where relnamespace='public'::regnamespace and relkind='r'`)).rows
  assert.ok(tables.length >= 16)
  const has = async (role, t, privs) => (await db.query(`select has_table_privilege('${role}', ${t.oid}, '${privs}') ok`)).rows[0].ok
  for (const t of tables) {
    for (const priv of ['DELETE', 'TRUNCATE']) assert.equal(await has('service_role', t, priv), false, `service_role ${priv} ${t.relname}`)
    for (const priv of ['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER']) assert.equal(await has('anon', t, priv), false, `anon ${priv} ${t.relname}`)
    for (const priv of ['DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER']) assert.equal(await has('authenticated', t, priv), false, `authenticated ${priv} ${t.relname}`)
    assert.equal(await has('service_role', t, 'REFERENCES'), false, `service_role REFERENCES ${t.relname}`)
    assert.equal(await has('service_role', t, 'TRIGGER'), false, `service_role TRIGGER ${t.relname}`)
  }
  assert.equal((await db.query(`select count(*)::int n from pg_class where relnamespace='public'::regnamespace and relkind='S'`)).rows[0].n, 0)
  // triggers still run for both roles although neither can execute any function
  const wo = await newWO('open')
  await mkAgr(wo, { net_amount: 5, add_vat: true })
  await svc('update app_settings set vat_rate=18')
  await denied(svc('truncate app_settings_history'), /permission denied/)
  await denied(svc('truncate work_events'), /permission denied/)
})

test('app_settings_history: service_role inserts only the rates', async () => {
  const cols = (await db.query(`select column_name c from information_schema.column_privileges where grantee='service_role' and table_name='app_settings_history' and privilege_type='INSERT' order by 1`)).rows.map(r => r.c)
  assert.deepEqual(cols, ['new_rate', 'old_rate'])
  await denied(svc(`insert into app_settings_history (old_rate, new_rate, changed_by) values (1,2,'x')`), /permission denied/)
})

test('approval event says when the estimate is partial', async () => {
  const wo = await newWO('open')
  const a = await mkAgr(wo, { items: J([line('100'), line(null, 'part', 'לא ידוע')]), is_estimate: true })
  await approveAgr(wo, a.id, a.version)
  assert.match((await svc(`select description from work_events where source_reference='agreement v'||$2 and work_order_id=$1`, [wo, a.version]))[0].description, / \(הערכה חלקית, יש פריט שמחירו עוד לא ידוע\)/)
  const b = await mkAgr(wo, { items: J([line('100')]), is_estimate: true })
  await approveAgr(wo, b.id, b.version)
  assert.doesNotMatch((await svc(`select description from work_events where source_reference='agreement v'||$2 and work_order_id=$1`, [wo, b.version]))[0].description, /חלקית/)
})

test('a question made only of newlines and tabs is refused', async () => {
  const wo = await newWO('open')
  const a = await mkAgr(wo, { net_amount: 1000, overrun_cap: 100 })
  await approveAgr(wo, a.id, a.version)
  const c = await mkCh(wo, { net_amount: 1, status: 'draft' })
  assert.equal(await apply(c.id, (await permOf(a.id)).id), true)
  const id = (await svc('select id from customer_updates where change_request_id=$1', [c.id]))[0].id
  for (const q of ['\n', '\t\r\n ', ' \n\n '])
    await denied(svc(`update customer_updates set question=$2 where id=$1`, [id, q]), /check constraint/)
})

// ---- P4b round 2: appointments ----
const MIN = 60e3, DAY = 864e5
const T = ms => new Date(Math.ceil((Date.now() + ms) / MIN) * MIN).toISOString() // whole minutes only
const mkAp = (wo, extra = {}) => ins('appointments', { owner_id: A, work_order_id: wo, kind: 'work', starts_at: T(5 * DAY), ...extra })
const apRow = async id => (await svc('select * from appointments where id=$1', [id]))[0]
const respond = (id, status, { req = null, note = null, by = 'tok-1' } = {}) =>
  svc('update appointments set status=$2, requested_starts_at=$3, response_note=$4, responded_by=$5 where id=$1 returning *', [id, status, req, note, by])
const move = (id, ts) => pro(A, 'update appointments set starts_at=$2 where id=$1 returning *', [id, ts])
const cancelAp = id => pro(A, `update appointments set status='cancelled' where id=$1 returning *`, [id])
const confirmedAp = async (wo, at = T(5 * DAY)) => { const a = await mkAp(wo, { starts_at: at }); await respond(a.id, 'confirmed'); return apRow(a.id) }
const ms = x => new Date(x).getTime()
const plus = (x, d) => new Date(ms(x) + d).toISOString()
const apEvents = id => svc('select version, actor, action, previous_starts_at, customer_identity_reference from appointment_events where appointment_id=$1 order by version', [id])
const timeline = wo => svc(`select description, source_type, created_by, visibility from work_events where work_order_id=$1 and event_type='appointment' order by source_reference`, [wo])
const evInsert = `insert into appointment_events (appointment_id, owner_id, work_order_id, version, actor, action, starts_at, snapshot) values ($1,$2,$3,99,'customer','confirmed',now(),'{}')`

test('appointment: created as proposed, computed fields come from the database, location copied', async () => {
  const wo = await newWO('open')
  const a = await mkAp(wo, { kind: 'diagnosis', note: 'הערה', duration_minutes: 90 })
  assert.deepEqual([a.status, a.version, a.last_actor, a.confirmed_starts_at, a.fee_total, a.vat_rate, a.duration_minutes],
    ['proposed', 1, 'professional', null, null, null, 90])
  assert.equal(a.location, (await pro(A, 'select address from customers where id=$1', [custA]))[0].address) // the work order has no address
  await pro(A, `update work_orders set address='רחוב אחר 5' where id=$1`, [wo])
  assert.equal((await mkAp(wo)).location, 'רחוב אחר 5')
  for (const col of ['status', 'version', 'fee_total', 'vat_rate', 'location', 'last_actor', 'confirmed_starts_at', 'requested_starts_at', 'response_note', 'responded_by', 'id', 'created_at'])
    await denied(pro(A, `insert into appointments (owner_id, work_order_id, kind, starts_at, ${col}) values ($1,$2,'work',$3,null)`, [A, wo, T(DAY)]), /permission denied/)
  for (const set of [`location='x'`, 'version=9', `fee_total=1`, `last_actor='customer'`, 'confirmed_starts_at=now()', `responded_by='x'`, 'net_amount=1', 'kind=1', 'duration_minutes=30', `note='x'`])
    await denied(pro(A, `update appointments set ${set} where id=$1`, [a.id]), /permission denied/)
  assert.deepEqual(await apRow(a.id).then(r => [r.status, r.version]), ['proposed', 1])
})

test('appointment: the work order must be open, times in the future and within 2 years', async () => {
  await denied(mkAp(await newWO('draft')), /not open/)
  for (const s of ['awaiting_customer_approval', 'awaiting_action', 'in_progress']) await mkAp(await newWO(s))
  const done = await newWO('open')
  await pro(A, `update work_orders set status='completed' where id=$1`, [done])
  await denied(mkAp(done), /not open/)
  await pro(A, `update work_orders set status='closed' where id=$1`, [done])
  await denied(mkAp(done), /not open/)
  const wo = await newWO('open')
  for (const ts of [T(-MIN), T(-DAY), 'infinity', '-infinity', T(2 * 366 * DAY + DAY)])
    await denied(mkAp(wo, { starts_at: ts }), /future|check constraint/)
  await mkAp(wo, { starts_at: T(MIN) })
  await mkAp(wo, { starts_at: T(2 * 365 * DAY) })
  for (const d of [14, 721, 0, -5]) await bad(mkAp(wo, { duration_minutes: d }))
  await mkAp(wo, { duration_minutes: 15 }); await mkAp(wo, { duration_minutes: 720 })
  for (const n of ['', '   ', 'x'.repeat(301)]) await bad(mkAp(wo, { note: n }))
  await mkAp(wo, { note: 'x'.repeat(300) })
  await bad(mkAp(wo, { kind: 'other' }))
  await denied(pro(A, `insert into appointments (owner_id, work_order_id, kind) values ($1,$2,'work')`, [A, wo]), /null value/)
  // another owner's work order, and another owner_id
  await denied(pro(B, `insert into appointments (owner_id, work_order_id, kind, starts_at) values ($1,$2,'work',$3)`, [B, woA, T(DAY)]), /foreign key/)
  await denied(pro(B, `insert into appointments (owner_id, work_order_id, kind, starts_at) values ($1,$2,'work',$3)`, [A, woA, T(DAY)]), /row-level security/)
})

test('appointment fee: 100 + 18% = 118, fixed at creation, diagnosis only, never in an agreed total', async () => {
  const wo = await newWO('open')
  await svc('update app_settings set vat_rate=18')
  const a = await mkAp(wo, { kind: 'diagnosis', net_amount: '100', add_vat: true })
  assert.deepEqual([num(a.net_amount), num(a.vat_rate), num(a.fee_total)], [100, 18, 118])
  const free = await mkAp(wo, { kind: 'diagnosis' })
  assert.deepEqual([free.net_amount, free.fee_total, free.vat_rate], [null, null, null])
  const novat = await mkAp(wo, { kind: 'diagnosis', net_amount: '100' })
  assert.deepEqual([num(novat.fee_total), novat.vat_rate], [100, null])
  await bad(mkAp(wo, { kind: 'work', net_amount: '100' }))
  await bad(mkAp(wo, { kind: 'work', net_amount: '100', add_vat: true }))
  await bad(mkAp(wo, { kind: 'work', add_vat: true }))
  await bad(mkAp(wo, { kind: 'diagnosis', add_vat: true }))
  for (const n of ['0', '-1', 'NaN']) await bad(mkAp(wo, { kind: 'diagnosis', net_amount: n }))
  await assert.rejects(mkAp(wo, { kind: 'diagnosis', net_amount: '9999999999.99', add_vat: true }), code('22003'))
  // the rate is read once: a new operator rate and later changes never move the stored fee
  await svc('update app_settings set vat_rate=20')
  await move(a.id, T(6 * DAY)); await respond(a.id, 'confirmed')
  const after = await apRow(a.id)
  assert.deepEqual([num(after.vat_rate), num(after.fee_total)], [18, 118])
  assert.equal(num((await mkAp(wo, { kind: 'diagnosis', net_amount: '100', add_vat: true })).fee_total), 120)
  await svc('update app_settings set vat_rate=18')
  // the agreed total and the approval snapshot never contain the fee
  const w2 = await newWO('open')
  await mkAp(w2, { kind: 'diagnosis', net_amount: '100', add_vat: true })
  const ag = await mkAgr(w2, { net_amount: 1000 })
  await approveAgr(w2, ag.id, ag.version)
  assert.equal(await agreed(w2), '1000.00')
  assert.equal((await svc(`select snapshot->>'agreed_total' t from approvals where agreement_id=$1`, [ag.id]))[0].t, '0.00')
  const c = await mkCh(w2, { net_amount: 10 })
  await decideCh(w2, c.id)
  assert.equal((await svc(`select snapshot->>'agreed_total' t from approvals where change_request_id=$1`, [c.id]))[0].t, '1000.00')
  assert.equal(await agreed(w2), '1010.00')
})

test('appointment transitions: the professional moves or cancels, only the customer responds', async () => {
  const wo = await newWO('open')
  const a = await mkAp(wo)
  // a professional can never set a customer status, alone or with a new time
  for (const st of ['confirmed', 'declined', 'change_requested'])
    await denied(pro(A, `update appointments set status=$2 where id=$1`, [a.id, st]), /only the customer/)
  await denied(pro(A, `update appointments set status='confirmed', starts_at=$2 where id=$1`, [a.id, T(6 * DAY)]), /only the customer/)
  await denied(pro(A, `update appointments set status='cancelled', starts_at=$2 where id=$1`, [a.id, T(6 * DAY)]), /only the customer/)
  assert.deepEqual(await apRow(a.id).then(r => [r.status, r.version]), ['proposed', 1])
  // the portal: columns and states
  await denied(svc('update appointments set starts_at=$2 where id=$1', [a.id, T(6 * DAY)]), /permission denied/)
  await denied(db.exec(`update appointments set starts_at=now() + interval '9 days' where id='${a.id}'`), /cannot move/) // the trigger holds for any non-professional role
  await denied(svc(`update appointments set status='cancelled', responded_by='t' where id=$1`, [a.id]), /not allowed/)
  await denied(svc(`update appointments set status='proposed', responded_by='t' where id=$1`, [a.id]), /not allowed/)
  for (const set of ['fee_total=1', 'version=5', `location='x'`, 'net_amount=1', 'confirmed_starts_at=now()', `last_actor='professional'`])
    await denied(svc(`update appointments set ${set} where id=$1`, [a.id]), /permission denied/)
  await denied(svc(`insert into appointments (owner_id, work_order_id, kind, starts_at) values ($1,$2,'work',$3)`, [A, wo, T(DAY)]), /permission denied/)
  await denied(svc('delete from appointments where id=$1', [a.id]), /permission denied/)
  await denied(respond(a.id, 'confirmed', { by: null }), /portal link/)
  await denied(respond(a.id, 'confirmed', { by: '  ' }), /portal link/)
  await denied(respond(a.id, 'confirmed', { req: T(7 * DAY) }), /invalid requested/)
  await denied(respond(a.id, 'declined', { req: T(7 * DAY) }), /invalid requested/)
  await denied(respond(a.id, 'change_requested'), /time or a note/)
  await denied(respond(a.id, 'change_requested', { req: T(-DAY) }), /invalid requested/)
  await denied(respond(a.id, 'change_requested', { req: 'infinity' }), /invalid requested|check constraint/)
  await denied(respond(a.id, 'change_requested', { req: T(3 * 366 * DAY) }), /invalid requested/)
  await denied(respond(a.id, 'declined', { note: 'x'.repeat(501) }), /check constraint/)
  await denied(respond(a.id, 'declined', { note: ' ' }), /check constraint/)
  assert.equal((await apRow(a.id)).version, 1)
  // confirm: from proposed only, records the confirmed time, bumps the version
  const [c] = await respond(a.id, 'confirmed', { note: 'מתאים' })
  assert.deepEqual([c.status, c.version, c.last_actor, c.responded_by, c.response_note], ['confirmed', 2, 'customer', 'tok-1', 'מתאים'])
  assert.equal(ms(c.confirmed_starts_at), ms(c.starts_at))
  await denied(pro(A, `update appointments set status='proposed' where id=$1`, [a.id]), /only the customer/)
  await denied(respond(a.id, 'confirmed'), /not allowed/) // not twice
  const [d] = await respond(a.id, 'declined') // confirmed -> declined is allowed
  assert.deepEqual([d.status, d.version, d.confirmed_starts_at], ['declined', 3, null])
  for (const st of ['confirmed', 'declined', 'change_requested']) await denied(respond(a.id, st, { note: 'n' }), /not allowed/)
  // declined: the professional moves it again, it returns to proposed and the response is cleared
  const [r] = await move(a.id, T(6 * DAY))
  assert.deepEqual([r.status, r.version, r.last_actor, r.responded_by, r.response_note], ['proposed', 4, 'professional', null, null])
  const [q] = await respond(a.id, 'change_requested', { req: T(8 * DAY), note: 'מאוחר יותר?' })
  assert.deepEqual([q.status, q.version, q.responded_by], ['change_requested', 5, 'tok-1'])
  await denied(respond(a.id, 'change_requested', { note: 'x' }), /not allowed/)
  const [m2] = await move(a.id, q.requested_starts_at)
  assert.deepEqual([m2.status, m2.requested_starts_at, m2.response_note, m2.version], ['proposed', null, null, 6])
  // confirmed -> change_requested; the customer's note alone is enough
  await respond(a.id, 'confirmed')
  const [n] = await respond(a.id, 'change_requested', { note: 'רק הערה' })
  assert.deepEqual([n.status, n.confirmed_starts_at, n.requested_starts_at], ['change_requested', null, null])
  // cancel: from any non-cancelled state, terminal, the time stays
  const [x] = await cancelAp(a.id)
  assert.deepEqual([x.status, x.version, x.last_actor, ms(x.starts_at)], ['cancelled', n.version + 1, 'professional', ms(n.starts_at)])
  assert.equal((await cancelAp(a.id))[0].version, x.version) // cancelling twice is a no-op
  await denied(move(a.id, T(9 * DAY)), /final/)
  for (const st of ['confirmed', 'declined', 'change_requested']) await denied(respond(a.id, st, { note: 'n' }), /final/)
  // every non-cancelled state can be cancelled
  for (const prep of [async id => id, async id => { await respond(id, 'confirmed'); return id }, async id => { await respond(id, 'declined'); return id },
                      async id => { await respond(id, 'change_requested', { note: 'x' }); return id }]) {
    const id = await prep((await mkAp(wo)).id)
    assert.equal((await cancelAp(id))[0].status, 'cancelled')
  }
})

test('appointment: a no-op update does not bump the version and writes no history', async () => {
  const wo = await newWO('open')
  const a = await mkAp(wo)
  const before = (await timeline(wo)).length
  await pro(A, 'update appointments set starts_at=$2, status=$3 where id=$1', [a.id, a.starts_at, 'proposed'])
  await pro(A, `update appointments set status='proposed' where id=$1`, [a.id])
  assert.equal((await apRow(a.id)).version, 1)
  assert.equal((await timeline(wo)).length, before)
  assert.equal((await apEvents(a.id)).length, 1)
})

test('appointment: a delay up to 30 minutes from the confirmed time stays confirmed, cumulatively', async () => {
  const wo = await newWO('open')
  // exactly +30 minutes is fine, 31 is not (whole minutes only, so 30m01s cannot even be written)
  const a = await confirmedAp(wo)
  assert.equal((await move(a.id, plus(a.confirmed_starts_at, 30 * MIN)))[0].status, 'confirmed')
  assert.equal((await move(a.id, plus(a.confirmed_starts_at, 31 * MIN)))[0].status, 'proposed')
  // three cumulative +15: the third passes the 30 minutes since the confirmation
  const b = await confirmedAp(wo, T(6 * DAY))
  const out = []
  for (const m of [15, 30, 45]) { const [r] = await move(b.id, plus(b.confirmed_starts_at, m * MIN)); out.push([r.status, r.confirmed_starts_at && ms(r.confirmed_starts_at)]) }
  assert.deepEqual(out.map(o => o[0]), ['confirmed', 'confirmed', 'proposed'])
  assert.equal(out[0][1], ms(b.confirmed_starts_at)) // the confirmed time never moves with a delay
  assert.equal(out[1][1], ms(b.confirmed_starts_at))
  assert.equal(out[2][1], null)
  // earlier than what was confirmed needs a new approval, even by one minute
  const e = await confirmedAp(wo, T(7 * DAY))
  assert.equal((await move(e.id, plus(e.confirmed_starts_at, -MIN)))[0].status, 'proposed')
  // after a delay, moving back earlier but not before the confirmed time stays confirmed
  const f = await confirmedAp(wo, T(8 * DAY))
  await move(f.id, plus(f.confirmed_starts_at, 25 * MIN))
  assert.equal((await move(f.id, plus(f.confirmed_starts_at, 10 * MIN)))[0].status, 'confirmed')
  assert.equal((await move(f.id, f.confirmed_starts_at))[0].status, 'confirmed') // back to exactly the confirmed time
  assert.equal((await move(f.id, plus(f.confirmed_starts_at, -MIN)))[0].status, 'proposed')
  // a change of day is never a delay
  const h = await confirmedAp(wo, T(9 * DAY))
  assert.equal((await move(h.id, plus(h.confirmed_starts_at, DAY)))[0].status, 'proposed')
  // proposed stays proposed
  const p = await mkAp(wo)
  assert.equal((await move(p.id, plus(p.starts_at, 5 * MIN)))[0].status, 'proposed')
  // the new time must be in the future and within 2 years
  const k = await confirmedAp(wo, T(DAY))
  for (const t of [T(-MIN), 'infinity', '-infinity', T(2 * 366 * DAY + DAY)]) await denied(move(k.id, t), /future|check constraint/)
  assert.equal((await apRow(k.id)).version, 2)
})

test('appointment: stale versions match nothing, the history is complete and unforgeable', async () => {
  const wo = await newWO('open')
  const a = await mkAp(wo, { kind: 'diagnosis', net_amount: '100', add_vat: true })
  await respond(a.id, 'confirmed', { by: 'tok-9' })
  // the page showed version 1; the customer has answered since
  assert.equal((await pro(A, 'update appointments set starts_at=$3 where id=$1 and version=$2 returning id', [a.id, 1, T(6 * DAY)])).length, 0)
  assert.equal((await pro(A, 'update appointments set starts_at=$3 where id=$1 and version=$2 returning id', [a.id, 2, plus((await apRow(a.id)).starts_at, 10 * MIN)])).length, 1)
  assert.equal((await svc(`update appointments set status='declined', responded_by='t' where id=$1 and version=$2 returning id`, [a.id, 2])).length, 0)
  await move(a.id, T(9 * DAY)) // proposed again
  await respond(a.id, 'change_requested', { req: T(10 * DAY), by: 'tok-9' })
  await cancelAp(a.id)
  const ev = await apEvents(a.id)
  assert.deepEqual(ev.map(e => [e.version, e.actor, e.action]), [[1, 'professional', 'created'], [2, 'customer', 'confirmed'], [3, 'professional', 'delayed'],
    [4, 'professional', 'rescheduled'], [5, 'customer', 'change_requested'], [6, 'professional', 'cancelled']])
  assert.deepEqual(ev.map(e => e.customer_identity_reference), [null, 'tok-9', null, null, 'tok-9', null])
  assert.equal(ev[0].previous_starts_at, null)
  assert.notEqual(ev[2].previous_starts_at, null)
  const [s] = await svc(`select snapshot from appointment_events where appointment_id=$1 and version=1`, [a.id])
  assert.deepEqual([s.snapshot.kind, s.snapshot.duration_minutes, num(s.snapshot.fee.total), num(s.snapshot.fee.net_amount), num(s.snapshot.fee.vat_rate)], ['diagnosis', 60, 118, 100, 18])
  const tl = await timeline(wo)
  assert.equal(tl.length, 6)
  assert.ok(tl.every(e => e.created_by === null && e.visibility === 'customer'))
  assert.deepEqual(tl.map(e => e.source_type), ['professional_confirmed', 'customer_approved', 'professional_confirmed', 'professional_confirmed', 'original', 'professional_confirmed'])
  assert.match(tl[0].description, /^נקבע ביקור אבחון ל-\d\d\.\d\d\.\d{4} \d\d:\d\d \(ממתין לאישור הלקוח\)\. עלות ביקור 118\.00 כולל מע"מ, לא מקוזזת ממחיר העבודה$/)
  assert.match(tl[1].description, /^הלקוח אישר ביקור אבחון ל-/)
  assert.match(tl[2].description, /התעכב מ-.* ל-.*בתוך חצי שעה/)
  assert.match(tl[3].description, /עודכן מ-.* ל-.*ממתין לאישור הלקוח/)
  assert.match(tl[4].description, /ביקש מועד אחר.*מועד מבוקש: /)
  assert.match(tl[5].description, /ביטל את ביקור אבחון/)
  // the history cannot be written, changed or deleted by anyone
  await denied(pro(A, evInsert, [a.id, A, wo]), /permission denied/)
  await denied(svc(evInsert, [a.id, A, wo]), /permission denied/)
  for (const sql of [`update appointment_events set note='x'`, 'delete from appointment_events', 'truncate appointment_events']) {
    await denied(pro(A, sql), /permission denied/)
    await denied(svc(sql), /permission denied/)
  }
  await denied(db.exec(`update appointment_events set note='x'`), /append-only/) // even the owner of the tables
  await denied(db.exec('delete from appointment_events'), /append-only/)
  // the timeline event type is the database's: not by a professional, not through another route
  for (const src of ['original', 'professional_confirmed'])
    await denied(pro(A, `insert into work_events (owner_id, work_order_id, event_type, description, source_type, created_by) values ($1,$2,'appointment','x',$3,$1)`, [A, wo, src]), /row-level security/)
  await denied(pro(A, `update work_events set description='x' where event_type='appointment'`), /permission denied/)
  await denied(svc(`update work_events set description='x' where event_type='appointment'`), /append-only/)
  for (const fn of ['appointment_log', 'appointment_rules']) {
    await denied(pro(A, `select public.${fn}()`), /permission denied/)
    await denied(svc(`select public.${fn}()`), /permission denied/)
  }
  await pro(A, `insert into work_events (owner_id, work_order_id, event_type, description, source_type, created_by) values ($1,$2,'new_finding','x','original',$1)`, [A, wo]) // others still work
})

test('appointment: a finished work order takes no reschedule and no response, cancel still works', async () => {
  const wo = await newWO('open')
  const a = await mkAp(wo)
  const b = await confirmedAp(wo)
  const c = await mkAp(wo)
  await pro(A, `update work_orders set status='completed' where id=$1`, [wo])
  await denied(move(a.id, T(7 * DAY)), /not open/)
  await denied(move(b.id, plus(b.confirmed_starts_at, 10 * MIN)), /not open/)
  await denied(respond(a.id, 'confirmed'), /not open/)
  await denied(respond(c.id, 'change_requested', { note: 'x' }), /not open/)
  assert.equal((await cancelAp(a.id))[0].status, 'cancelled')
  await pro(A, `update work_orders set status='closed' where id=$1`, [wo])
  await denied(respond(c.id, 'declined'), /not open/)
  assert.equal((await cancelAp(b.id))[0].status, 'cancelled')
})

test('appointment: the portal cannot respond once the appointment has started', async () => {
  const wo = await newWO('open')
  const a = await mkAp(wo, { starts_at: T(5 * MIN) })
  await db.exec('alter table appointments disable trigger appointment_rules')
  await db.exec(`update appointments set starts_at = now() - interval '1 minute' where id = '${a.id}'`)
  await db.exec('alter table appointments enable trigger appointment_rules')
  await denied(respond(a.id, 'confirmed'), /already started/)
  await denied(respond(a.id, 'change_requested', { note: 'x' }), /already started/)
  assert.equal((await apRow(a.id)).version, 1)
})

test('appointment text uses Israel local time on both sides of the DST switches', async () => {
  const wo = await newWO('open')
  const Y = new Date().getUTCFullYear() + 1
  const lastSunday = m => { const d = new Date(Date.UTC(Y, m + 1, 0)); d.setUTCDate(d.getUTCDate() - d.getUTCDay()); return d }
  const mar = lastSunday(2), oct = lastSunday(9)
  const at = (d, off) => { const x = new Date(d); x.setUTCDate(x.getUTCDate() + off); x.setUTCHours(10, 0, 0, 0); return x.toISOString() }
  // Israel moves the clock on the Friday before the last Sunday of March and on the last Sunday of October (02:00)
  for (const [iso, hhmm] of [[at(mar, -4), '12:00'], [at(mar, -1), '13:00'], [at(oct, -1), '13:00'], [at(oct, 1), '12:00']]) {
    const a = await mkAp(wo, { starts_at: iso })
    const p2 = n => String(n).padStart(2, '0')
    const day = new Date(iso)
    const want = `${p2(day.getUTCDate())}.${p2(day.getUTCMonth() + 1)}.${Y} ${hhmm}`
    const row = (await svc(`select description from work_events where source_reference=$1`, [`appointment ${a.id} v1`]))[0]
    assert.ok(row.description.includes('ל-' + want), `${row.description} should contain ${want}`)
  }
})

test('appointments are isolated per owner and invisible to anon', async () => {
  const wo = await newWO('open')
  const a = await mkAp(wo)
  assert.equal((await pro(B, 'select * from appointments')).length, 0)
  assert.equal((await pro(B, 'select * from appointment_events')).length, 0)
  assert.equal((await pro(B, `update appointments set starts_at=$2 where id=$1 returning id`, [a.id, T(6 * DAY)])).length, 0)
  assert.equal((await pro(B, `update appointments set status='cancelled' returning id`)).length, 0) // no WHERE: only the policy protects it
  assert.equal((await apRow(a.id)).status, 'proposed')
  await denied(pro(B, 'delete from appointments'), /permission denied/)
  for (const t of ['appointments', 'appointment_events']) await denied(as('anon', null, `select * from ${t}`), /permission denied/)
  await denied(as('anon', null, `insert into appointments (owner_id, work_order_id, kind, starts_at) values ($1,$2,'work',$3)`, [A, wo, T(DAY)]), /permission denied/)
  assert.equal((await pro(A, 'select * from appointment_events where appointment_id=$1', [a.id])).length, 1)
  assert.equal((await pro(B, `select * from work_events where event_type='appointment'`)).length, 0)
})

test('appointments: exact column privileges, and the only definer function is not executable', async () => {
  const cols = (role, priv) => db.query(`select column_name c from information_schema.column_privileges where grantee='${role}' and table_name='appointments' and privilege_type='${priv}' order by 1`).then(r => r.rows.map(x => x.c))
  assert.deepEqual(await cols('authenticated', 'INSERT'), ['add_vat', 'duration_minutes', 'kind', 'net_amount', 'note', 'owner_id', 'starts_at', 'work_order_id'])
  assert.deepEqual(await cols('authenticated', 'UPDATE'), ['starts_at', 'status'])
  assert.deepEqual(await cols('service_role', 'UPDATE'), ['requested_starts_at', 'responded_by', 'response_note', 'status'])
  assert.deepEqual(await cols('service_role', 'INSERT'), [])
  assert.deepEqual(await cols('anon', 'SELECT'), [])
  const defs = (await db.query(`select proname from pg_proc where pronamespace='public'::regnamespace and prosecdef`)).rows.map(r => r.proname)
  assert.deepEqual(defs.sort(), ['accept_terms', 'appointment_invite', 'appointment_log', 'appointment_reminders', 'appointment_sync_calendar', 'calendar_backfill', 'calendar_enqueue', 'calendar_prefs_sync', 'drop_customer_push', 'end_member_tokens', 'phone_revokes_links', ...SERVICE_FNS.filter(f => f !== 'apply_preapproved_change' && f !== 'answer_request') /* both invoker */, 'reminder_prefs_apply', 'reminders_enqueue_times'].sort())
  assert.equal((await db.query(`select has_function_privilege('public', 'public.appointment_log()', 'EXECUTE') ok`)).rows[0].ok, false)
})

// ---- round 2 review fixes ----
test('appointment: seconds and fractions are refused (the text and the value always match)', async () => {
  const wo = await newWO('open')
  const base = T(5 * DAY)
  for (const d of [1, 1000, 30000, 59999]) await bad(mkAp(wo, { starts_at: plus(base, d) }))
  const a = await mkAp(wo, { starts_at: base })
  for (const d of [1, 30000]) await bad(move(a.id, plus(base, 2 * MIN + d)))
  await respond(a.id, 'confirmed')
  await bad(move(a.id, plus(base, 10 * MIN + 1000)))
  const b = await mkAp(wo)
  for (const d of [1, 30000]) await bad(respond(b.id, 'change_requested', { req: plus(T(7 * DAY), d) }))
  assert.equal((await respond(b.id, 'change_requested', { req: T(7 * DAY) }))[0].status, 'change_requested')
})

test('appointment: wording of delayed, earlier-in-window and confirmed events, no customer note in the timeline', async () => {
  const wo = await newWO('open')
  const a = await mkAp(wo, { kind: 'diagnosis', net_amount: '100', add_vat: true })
  await respond(a.id, 'confirmed', { note: 'הערה פרטית' })
  const c = (await apRow(a.id)).confirmed_starts_at
  await move(a.id, plus(c, 20 * MIN))
  await move(a.id, plus(c, 10 * MIN))
  await move(a.id, plus(c, 45 * MIN))
  const ev = await apEvents(a.id)
  assert.deepEqual(ev.map(e => e.action), ['created', 'confirmed', 'delayed', 'rescheduled', 'rescheduled'])
  const tl = (await timeline(wo)).map(e => e.description)
  assert.match(tl[1], /^הלקוח אישר ביקור אבחון ל-.*\. עלות ביקור 118\.00 כולל מע"מ, לא מקוזזת ממחיר העבודה$/)
  assert.match(tl[2], /התעכב מ-/)
  assert.match(tl[3], /^מועד ביקור אבחון עודכן מ-.* ל-.* \(בתוך חצי שעה מהמועד שאושר, ללא אישור חדש\)$/)
  assert.match(tl[4], /עודכן מ-.* \(ממתין לאישור הלקוח\)$/)
  assert.ok(!tl.join().includes('הערה פרטית'))
  assert.equal((await svc('select note from appointment_events where appointment_id=$1 and version=2', [a.id]))[0].note, 'הערה פרטית')
  assert.equal((await apRow(a.id)).version, 5)
})

test('appointment: source_reference "appointment ..." is reserved for the database', async () => {
  const wo = await newWO('open')
  for (const r of ['appointment x', 'Appointment 1', 'APPOINTMENT 2'])
    await denied(pro(A, `insert into work_events (owner_id, work_order_id, event_type, description, source_type, source_reference, created_by) values ($1,$2,'new_finding','x','original',$3,$1)`, [A, wo, r]), /row-level security/)
  await pro(A, `insert into work_events (owner_id, work_order_id, event_type, description, source_type, source_reference, created_by) values ($1,$2,'new_finding','x','original','appointments soon',$1)`, [A, wo])
})

test('appointment_log is not hijackable through pg_temp (search_path ends with pg_temp)', async () => {
  const wo = await newWO('open')
  assert.match((await db.query(`select array_to_string(proconfig, ',') c from pg_proc where proname='appointment_log'`)).rows[0].c, /search_path=pg_catalog, pg_temp/)
  // a temp domain called text, whose check fails for the words the definer function assigns
  await pro(A, `create function pg_temp.f(t pg_catalog.text) returns boolean language sql as $$ select t <> 'פגישת אבחון' $$`)
  await pro(A, `create domain pg_temp.text as pg_catalog.text check (pg_temp.f(value))`)
  try {
    const a = await ins('appointments', { owner_id: A, work_order_id: wo, kind: 'diagnosis', starts_at: T(5 * DAY) })
    assert.equal((await timeline(wo)).length, 1)
    assert.equal((await apEvents(a.id)).length, 1)
  } finally {
    await pro(A, 'drop domain pg_temp.text')
    await pro(A, 'drop function pg_temp.f(pg_catalog.text)')
  }
})

// ---- P4b round 3: reminders ----
// shortcut: PGlite is a single connection. Two sessions claiming at once (skip locked, the live unique index under a real
// race, lock waits between the prefs and appointment triggers) are NOT exercised here; they need the DEV project.
const HOUR = 36e5
const Y = new Date().getUTCFullYear() + 1
const q = async (sql, p) => (await db.query(sql, p)).rows
const loc = async s => (await q(`select ($1::timestamp at time zone 'Asia/Jerusalem') t`, [s]))[0].t.toISOString() // Israel wall clock -> instant
const iso = d => new Date(d).toISOString()
const rems = id => q(`select id, audience, channel, kind, send_at, status, appointment_version v, error_code, attempts from reminders where appointment_id=$1
  order by appointment_version, kind, audience, channel`, [id])
const liveOf = async (id, kinds) => (await rems(id)).filter(r => r.status !== 'cancelled' && (!kinds || kinds.includes(r.kind)))
const TIME = ['day_before', 'hours_before']
const sendTimes = rows => [...new Set(rows.map(r => iso(r.send_at)))].sort()
const setPrefs = (id, wo, day = true, hrs = 3) => pro(A, `insert into appointment_reminder_prefs (appointment_id, owner_id, work_order_id, day_before, hours_before) values ($1,$2,$3,$4,$5)`, [id, A, wo, day, hrs])
const quietNow = async () => (await q('select reminder_is_quiet(now()) q'))[0].q
const claim = n => svc('select * from claim_reminders($1)', [n])
const finish = (id, result, c = null, prov = null, sim = true) => svc('select finish_reminder($1,$2,$3,$4,$5) ok', [id, result, c, prov, sim]).then(r => r[0].ok)
const drain = async () => { for (;;) { const r = await claim(100); if (!r.length) return; for (const x of r) await finish(x.id, 'sent', null, 'x') } }
const raw = async sql => { await db.exec('set session_replication_role = replica'); try { await db.exec(sql) } finally { await db.exec('reset session_replication_role') } }
const due = (where, p) => q(`update reminders set send_at = now() - interval '1 minute' where ${where} returning id`, p)
const confirmedAt = async (wo, local) => { const a = await mkAp(wo, { starts_at: await loc(local) }); await respond(a.id, 'confirmed'); return a.id }

test('reminders: creation sends nothing; confirming queues exactly 8 time rows (day before, 3 hours before, both sides, both channels) and tells the professional', async () => {
  const wo = await newWO('open')
  const a = await mkAp(wo, { starts_at: await loc(`${Y}-06-15 10:00`) })
  assert.deepEqual(await rems(a.id), [])
  await respond(a.id, 'confirmed')
  const rows = await rems(a.id)
  assert.equal(rows.length, 11) // 8 time rows, 2 to the professional, the customer's calendar e-mail
  const time = rows.filter(r => TIME.includes(r.kind))
  assert.equal(time.every(r => r.status === 'pending' && r.v === 2), true)
  assert.equal(new Set(time.map(r => `${r.audience}/${r.channel}/${r.kind}`)).size, 8)
  assert.deepEqual(sendTimes(time.filter(r => r.kind === 'day_before')), [await loc(`${Y}-06-14 10:00`)])
  assert.deepEqual(sendTimes(time.filter(r => r.kind === 'hours_before')), [await loc(`${Y}-06-15 07:00`)])
  assert.deepEqual(rows.filter(r => r.kind === 'response').map(r => [r.audience, r.channel]).sort(), [['professional', 'email'], ['professional', 'sms']])
  assert.equal(rows.filter(r => r.kind === 'response').every(r => r.status === 'pending'), true)
})

test('reminders: the day before keeps the wall-clock time across the March and October clock changes', async () => {
  const wo = await newWO('open')
  const lastSunday = m => { const d = new Date(Date.UTC(Y, m + 1, 0)); d.setUTCDate(d.getUTCDate() - d.getUTCDay()); return d }
  const shift = (d, n) => new Date(d.getTime() + n * DAY)
  const ymd = d => d.toISOString().slice(0, 10)
  const fri = shift(lastSunday(2), -2) // clocks go forward at 02:00 that Friday: the day before is 23 hours earlier
  const a = await confirmedAt(wo, `${ymd(fri)} 10:00`)
  assert.deepEqual(sendTimes(await liveOf(a, ['day_before'])), [new Date(Date.UTC(Y, fri.getUTCMonth(), fri.getUTCDate() - 1, 8, 0)).toISOString()]) // Thu 10:00 at UTC+2
  assert.deepEqual(sendTimes(await liveOf(a, ['hours_before'])), [new Date(Date.UTC(Y, fri.getUTCMonth(), fri.getUTCDate(), 4, 0)).toISOString()]) // Fri 07:00 at UTC+3
  const sun = lastSunday(9) // clocks go back at 02:00 that Sunday: the day before is 25 hours earlier
  const b = await confirmedAt(wo, `${ymd(sun)} 10:00`)
  assert.deepEqual(sendTimes(await liveOf(b, ['day_before'])), [new Date(Date.UTC(Y, 9, sun.getUTCDate() - 1, 7, 0)).toISOString()]) // Sat 10:00 at UTC+3
  assert.deepEqual(sendTimes(await liveOf(b, ['hours_before'])), [new Date(Date.UTC(Y, 9, sun.getUTCDate(), 5, 0)).toISOString()]) // Sun 07:00 at UTC+2
})

test('reminders: quiet hours 21:00-07:00 move to 20:00 the evening before, boundaries 20:59 / 21:00 / 06:59 / 07:00', async () => {
  const wo = await newWO('open')
  // [start, hours_before, day_before, expected send time of the remaining kind]
  const cases = [
    ['06-15 21:59', 1, false, '06-15 20:59'], ['06-15 22:00', 1, false, '06-15 20:00'],
    ['06-15 07:59', 1, false, '06-14 20:00'], ['06-15 08:00', 1, false, '06-15 07:00'],
    ['06-15 23:59', 1, false, '06-15 20:00'], ['06-15 00:30', 1, false, '06-14 20:00'],
    ['06-15 22:00', null, true, '06-14 20:00'], ['06-15 06:00', null, true, '06-13 20:00'], ['06-15 10:00', null, true, '06-14 10:00'],
  ]
  for (const [start, hrs, day, want] of cases) {
    const a = await mkAp(wo, { starts_at: await loc(`${Y}-${start}`) })
    await setPrefs(a.id, wo, day, hrs)
    await respond(a.id, 'confirmed')
    const rows = await liveOf(a.id, TIME)
    assert.equal(rows.length, 4, start)
    assert.deepEqual(sendTimes(rows), [await loc(`${Y}-${want}`)], `${start} h=${hrs} d=${day}`)
  }
  for (const [t, quiet] of [['20:59', false], ['21:00', true], ['06:59', true], ['07:00', false], ['00:00', true], ['12:00', false]])
    assert.equal((await q(`select reminder_is_quiet($1) q`, [await loc(`${Y}-06-15 ${t}`)]))[0].q, quiet, t)
})

test('reminders: a time already past is not created, equal times keep only hours_before', async () => {
  const wo = await newWO('open')
  const soon = await mkAp(wo, { starts_at: T(2 * HOUR) })
  await respond(soon.id, 'confirmed')
  assert.deepEqual(await liveOf(soon.id, TIME), [])
  const a = await mkAp(wo, { starts_at: await loc(`${Y}-06-15 02:00`) }) // day before 02:00 and 23 hours before 02:00 both land on 20:00 of 13.6
  await setPrefs(a.id, wo, true, 23)
  await respond(a.id, 'confirmed')
  const rows = await liveOf(a.id, TIME)
  assert.deepEqual(rows.map(r => r.kind), ['hours_before', 'hours_before', 'hours_before', 'hours_before'])
  assert.deepEqual(sendTimes(rows), [await loc(`${Y}-06-13 20:00`)])
})

const keys = rows => rows.map(r => `${r.v}/${r.audience}/${r.channel}/${r.kind}`)
test('reminders: reschedule, delay, cancel, decline and change request cancel the old pending rows and queue the right notices', async () => {
  const wo = await newWO('open')
  const start = await loc(`${Y}-06-15 10:00`)
  const a = await mkAp(wo, { starts_at: start })
  await respond(a.id, 'confirmed') // v2
  await move(a.id, plus(start, DAY)) // v3: needs approval again
  let rows = await rems(a.id)
  assert.equal(rows.filter(r => r.status !== 'cancelled' && r.v < 3).length, 0) // incl. the pending response to the professional
  assert.deepEqual(keys(rows.filter(r => r.v === 3)), ['3/customer/email/changed', '3/customer/sms/changed'])
  assert.equal(rows.filter(r => r.v === 3).every(r => r.status === 'pending' && Math.abs(ms(r.send_at) - Date.now()) < 60e3), true) // now, not quiet-hour bound
  await respond(a.id, 'confirmed') // v4
  assert.equal((await liveOf(a.id, TIME)).length, 8)
  const c = (await apRow(a.id)).confirmed_starts_at
  await move(a.id, plus(c, 20 * MIN)) // v5: a delay inside the window stays confirmed
  rows = await rems(a.id)
  assert.equal(rows.filter(r => TIME.includes(r.kind) && r.status !== 'cancelled' && r.v < 5).length, 0)
  assert.equal(rows.filter(r => TIME.includes(r.kind) && r.v === 5).length, 8)
  assert.equal(rows.filter(r => r.kind === 'changed' && r.v === 5).length, 2)
  await cancelAp(a.id) // v6
  rows = await rems(a.id)
  assert.equal(rows.filter(r => TIME.includes(r.kind) && r.status !== 'cancelled').length, 0)
  assert.deepEqual(keys(rows.filter(r => r.v === 6)), ['6/customer/email/cancelled', '6/customer/sms/cancelled'])
  assert.equal(rows.filter(r => r.status === 'pending' && r.v < 6).length, 0)
  for (const status of ['declined', 'change_requested']) {
    const b = await confirmedAp(wo, await loc(`${Y}-06-16 10:00`))
    assert.equal((await liveOf(b.id, TIME)).length, 8)
    await respond(b.id, status, { note: 'x' })
    const r = await rems(b.id)
    assert.equal(r.filter(x => TIME.includes(x.kind) && x.status !== 'cancelled').length, 0, status)
    assert.equal(r.filter(x => x.v === 3 && x.kind === 'response' && x.audience === 'professional').length, 2)
    assert.equal(r.filter(x => x.v === 3 && x.kind !== 'response').length, 0)
  }
})

test('reminders: prefs on/off/hours, defaults without a row, a sent kind is never queued again', async () => {
  const wo = await newWO('open')
  const a = await confirmedAt(wo, `${Y}-06-15 14:00`)
  assert.equal((await q('select count(*)::int n from appointment_reminder_prefs where appointment_id=$1', [a]))[0].n, 0)
  assert.equal((await liveOf(a, TIME)).length, 8)
  await setPrefs(a, wo, false, 5)
  assert.deepEqual(sendTimes(await liveOf(a, TIME)), [await loc(`${Y}-06-15 09:00`)])
  assert.equal((await liveOf(a, TIME)).length, 4)
  await pro(A, 'update appointment_reminder_prefs set hours_before=null where appointment_id=$1', [a])
  assert.equal((await liveOf(a, TIME)).length, 0)
  await pro(A, 'update appointment_reminder_prefs set day_before=true, hours_before=3 where appointment_id=$1', [a])
  assert.equal((await liveOf(a, TIME)).length, 8)
  const ids = (await liveOf(a, TIME)).map(r => r.id).sort()
  await pro(A, 'update appointment_reminder_prefs set day_before=true, hours_before=3 where appointment_id=$1', [a]) // same values: nothing moves
  assert.deepEqual((await liveOf(a, TIME)).map(r => r.id).sort(), ids)
  const sent = (await liveOf(a, ['hours_before'])).find(r => r.audience === 'customer' && r.channel === 'sms')
  await q(`update reminders set status='sent' where id=$1`, [sent.id])
  await pro(A, 'update appointment_reminder_prefs set hours_before=5 where appointment_id=$1', [a])
  const hb = (await liveOf(a, ['hours_before'])).map(r => `${r.audience}/${r.channel}/${r.status}/${iso(r.send_at)}`).sort()
  assert.deepEqual(hb, [`customer/email/pending/${await loc(`${Y}-06-15 09:00`)}`, `customer/sms/sent/${await loc(`${Y}-06-15 11:00`)}`,
    `professional/email/pending/${await loc(`${Y}-06-15 09:00`)}`, `professional/sms/pending/${await loc(`${Y}-06-15 09:00`)}`])
  // prefs on a proposed appointment queue nothing until it is confirmed
  const p = await mkAp(wo, { starts_at: await loc(`${Y}-06-20 14:00`) })
  await setPrefs(p.id, wo, true, 2)
  assert.deepEqual(await rems(p.id), [])
  await respond(p.id, 'confirmed')
  assert.deepEqual(sendTimes(await liveOf(p.id, ['hours_before'])), [await loc(`${Y}-06-20 12:00`)])
  for (const h of [0, 24]) await bad(pro(A, 'update appointment_reminder_prefs set hours_before=$2 where appointment_id=$1', [p.id, h]))
  await assert.rejects(pro(A, 'update appointment_reminder_prefs set day_before=null where appointment_id=$1', [p.id]), code('23502'))
})

test('reminders: isolation, anon, and no direct write by any client role (service_role included)', async () => {
  const wo = await newWO('open')
  const a = await confirmedAt(wo, `${Y}-06-15 14:00`)
  await setPrefs(a, wo, true, 4)
  assert.ok((await pro(A, 'select * from reminders where appointment_id=$1', [a])).length >= 8)
  assert.equal((await pro(B, 'select * from reminders')).length, 0)
  assert.equal((await pro(B, 'select * from appointment_reminder_prefs')).length, 0)
  assert.equal((await pro(B, `update appointment_reminder_prefs set hours_before=9 where appointment_id=$1 returning 1`, [a])).length, 0)
  assert.equal((await q('select hours_before h from appointment_reminder_prefs where appointment_id=$1', [a]))[0].h, 4)
  const woB2 = (await pro(B, `insert into work_orders (owner_id, customer_id, title) values ($1,(select id from customers where owner_id=$1),'ב') returning id`, [B]))[0].id
  await denied(pro(B, 'insert into appointment_reminder_prefs (appointment_id, owner_id, work_order_id) values ($1,$2,$3)', [a, A, wo]), /row-level security/)
  const a2 = (await mkAp(wo)).id
  await assert.rejects(pro(B, 'insert into appointment_reminder_prefs (appointment_id, owner_id, work_order_id) values ($1,$2,$3)', [a2, B, woB2]), code('23503'))
  for (const [role, uid] of [['authenticated', A], ['service_role', null], ['anon', null]]) {
    for (const t of ['reminders', 'appointment_reminder_prefs']) {
      if (role !== 'authenticated') await denied(as(role, uid, `select * from ${t}`), /permission denied/)
      await denied(as(role, uid, `delete from ${t}`), /permission denied/)
      await denied(as(role, uid, `truncate ${t}`), /permission denied/)
    }
    await denied(as(role, uid, `update reminders set status='sent'`), /permission denied/)
    await denied(as(role, uid, `insert into reminders (owner_id, work_order_id, appointment_id, appointment_version, audience, channel, kind, send_at) values ($1,$2,$3,9,'customer','sms','changed',now())`, [A, wo, a]), /permission denied/)
  }
  await denied(svc(`insert into appointment_reminder_prefs (appointment_id, owner_id, work_order_id) values ($1,$2,$3)`, [a, A, wo]), /permission denied/)
  await denied(svc(`update appointment_reminder_prefs set hours_before=1`), /permission denied/)
  const cols = (role, priv, t) => q(`select column_name c from information_schema.column_privileges where grantee='${role}' and table_name='${t}' and privilege_type='${priv}' order by 1`).then(r => r.map(x => x.c))
  assert.deepEqual(await cols('authenticated', 'INSERT', 'appointment_reminder_prefs'), ['appointment_id', 'day_before', 'hours_before', 'owner_id', 'work_order_id'])
  assert.deepEqual(await cols('authenticated', 'UPDATE', 'appointment_reminder_prefs'), ['day_before', 'hours_before'])
  for (const priv of ['INSERT', 'UPDATE']) assert.deepEqual(await cols('authenticated', priv, 'reminders'), [])
  for (const t of ['reminders', 'appointment_reminder_prefs']) for (const priv of ['SELECT', 'INSERT', 'UPDATE']) {
    assert.deepEqual(await cols('service_role', priv, t), [], `service_role ${priv} ${t}`)
    assert.deepEqual(await cols('anon', priv, t), [], `anon ${priv} ${t}`)
  }
  await denied(pro(A, `update appointment_reminder_prefs set owner_id=$2 where appointment_id=$1`, [a, B]), /permission denied/)
  // no destination, name or text is stored
  assert.deepEqual((await q(`select column_name c from information_schema.columns where table_name='reminders' order by 1`)).map(r => r.c),
    ['appointment_id', 'appointment_version', 'attempts', 'audience', 'channel', 'claimed_at', 'created_at', 'error_code', 'finished_at', 'id', 'kind',
     'owner_id', 'provider_message_id', 'send_at', 'simulated', 'starts_at', 'status', 'work_order_id'])
  await assert.rejects(q(`insert into reminders (owner_id, work_order_id, appointment_id, appointment_version, starts_at, audience, channel, kind, send_at, error_code) values ($1,$2,$3,9,now(),'customer','sms','changed',now(),'Bad Code!')`, [A, wo, a]), code('23514'))
})

test('reminders: claim returns the data to send, only once; a missing e-mail skips only that channel', async () => {
  await drain()
  const wo = await newWO('open')
  const start = await loc(`${Y}-06-15 10:00`)
  const a = await confirmedAp(wo, start)
  await move(a.id, plus(start, DAY)) // v3 proposed: the customer is told
  const first = await claim(10)
  const mine = first.filter(r => r.kind === 'changed')
  assert.equal(mine.length, 1) // the customer has no e-mail
  const [cu] = await q('select phone, full_name from customers where id=$1', [custA]) // earlier tests changed the seed data
  const [pr] = await q('select phone, full_name, coalesce(business_name, full_name) b from profiles where id=$1', [A])
  assert.equal(mine[0].professional_name, pr.full_name) // the message names the professional as well as the business (20261217090000)
  assert.deepEqual([mine[0].audience, mine[0].channel, mine[0].appointment_kind, mine[0].appointment_status, mine[0].destination, mine[0].business_name,
    mine[0].professional_phone, mine[0].customer_name, mine[0].attempts],
    ['customer', 'sms', 'work', 'proposed', cu.phone, pr.b, pr.phone, cu.full_name, 1])
  assert.equal(mine[0].local_starts_at, `16.06.${Y} 10:00`)
  const email = (await rems(a.id)).find(r => r.kind === 'changed' && r.channel === 'email')
  assert.deepEqual([email.status, email.error_code], ['skipped', 'no_destination'])
  assert.deepEqual(await claim(10), [])
  assert.equal((await rems(a.id)).find(r => r.id === mine[0].id).status, 'sending')
  for (const x of first) await finish(x.id, 'sent', null, 'x')
})

test('reminders: claim re-checks the version, age of notices, lost sends and the limit', async () => {
  await drain()
  const wo = await newWO('open')
  const start = await loc(`${Y}-06-15 10:00`)
  // stale: the appointment moved on without this row being cancelled (a race the claim must still catch)
  const s = await confirmedAp(wo, start)
  await move(s.id, plus(start, DAY))
  await raw(`update appointments set version = version + 1 where id = '${s.id}'`)
  // late: 13 hours old is dropped, 11 hours old is sent
  const l1 = await confirmedAp(wo, start); await move(l1.id, plus(start, DAY))
  const l2 = await confirmedAp(wo, start); await move(l2.id, plus(start, DAY))
  await q(`update reminders set send_at = now() - interval '13 hours' where appointment_id=$1 and channel='sms'`, [l1.id])
  await q(`update reminders set send_at = now() - interval '11 hours' where appointment_id=$1 and channel='sms'`, [l2.id])
  // a cancel notice is for the current version
  const c = await confirmedAp(wo, start); await cancelAp(c.id)
  const got = await claim(100)
  const st = async id => (await rems(id)).filter(r => r.kind !== 'response' && r.channel === 'sms' && !TIME.includes(r.kind))[0]
  assert.deepEqual([(await st(s.id)).status, (await st(s.id)).error_code], ['skipped', 'stale'])
  assert.deepEqual([(await st(l1.id)).status, (await st(l1.id)).error_code], ['skipped', 'late'])
  assert.equal((await st(l2.id)).status, 'sending')
  assert.equal((await st(c.id)).status, 'sending')
  const cid = (await st(c.id)).id
  assert.equal(got.find(r => r.id === cid).kind, 'cancelled')
  assert.equal(got.find(r => r.id === cid).appointment_status, 'cancelled')
  for (const x of got) await finish(x.id, 'sent', null, 'x')
  // lost: 'sending' for over 10 minutes becomes unknown and is never sent again; 9 minutes is still in flight
  const a = await confirmedAp(wo, start); await move(a.id, plus(start, DAY))
  const b = await confirmedAp(wo, start); await move(b.id, plus(start, DAY))
  const [ra, rb] = [await st(a.id), await st(b.id)]
  await q(`update reminders set status='sending', attempts=1, claimed_at = now() - interval '11 minutes' where id=$1`, [ra.id])
  await q(`update reminders set status='sending', attempts=1, claimed_at = now() - interval '9 minutes' where id=$1`, [rb.id])
  assert.equal((await claim(100)).filter(r => r.id === ra.id || r.id === rb.id).length, 0)
  assert.deepEqual([(await st(a.id)).status, (await st(a.id)).error_code], ['unknown', 'lost'])
  assert.equal((await st(b.id)).status, 'sending')
  assert.equal(await finish(ra.id, 'sent'), false) // a result for a lost send cannot make it sent
  assert.deepEqual(await claim(100), [])
  await finish(rb.id, 'sent')
  // limit: clamped to 1..100; 60 appointments x 2 professional destinations = 120 due rows
  await raw(`insert into appointments (owner_id, work_order_id, kind, starts_at)
    select '${A}', '${wo}', 'work', date_trunc('minute', now()) + interval '10 days' + g * interval '1 minute' from generate_series(1, 60) g`)
  await raw(`insert into reminders (owner_id, work_order_id, appointment_id, appointment_version, starts_at, audience, channel, kind, send_at)
    select a.owner_id, a.work_order_id, a.id, 1, a.starts_at, 'professional', ch, 'changed', now() from appointments a, unnest(array['sms','email']) ch
    where a.work_order_id = '${wo}' and a.starts_at > now() + interval '9 days 23 hours' and not exists (select 1 from reminders r where r.appointment_id = a.id)`)
  assert.equal((await claim(0)).length, 1)
  assert.equal((await claim(-7)).length, 1)
  assert.equal((await claim(null)).length, 1)
  assert.equal((await claim(1000)).length, 100)
  assert.equal((await claim(1000)).length, 120 - 103)
  assert.deepEqual(await claim(1000), [])
  await q(`update reminders set status='sent' where status='sending'`)
})

test('reminders: time reminders are held in quiet hours and skipped for a started appointment, a closed work order or a changed state', async () => {
  await drain()
  const quiet = await quietNow() // the real clock decides which branch can run; both assert something
  const wo = await newWO('open')
  const mk = async () => { const a = await confirmedAt(wo, `${Y}-06-15 10:00`); await due('appointment_id=$1 and kind=$2 and channel=$3 and audience=$4', [a, 'hours_before', 'sms', 'customer']); return a }
  const one = async id => (await rems(id)).find(r => r.kind === 'hours_before' && r.channel === 'sms' && r.audience === 'customer')
  const ok = await mk(), started = await mk(), closed = await mk(), proposed = await mk(), stale = await mk()
  await raw(`update appointments set starts_at = now() - interval '1 hour' where id = '${started}'`)
  await raw(`update appointments set status = 'proposed', confirmed_starts_at = null where id = '${proposed}'`)
  await raw(`update appointments set version = version + 1 where id = '${stale}'`)
  const got = await claim(100)
  if (quiet) {
    assert.deepEqual(got.filter(r => r.kind === 'hours_before'), [])
    for (const id of [ok, started, closed, proposed, stale]) assert.equal((await one(id)).status, 'pending')
  } else {
    for (const [id, c] of [[started, 'started'], [proposed, 'not_confirmed'], [stale, 'stale']]) assert.deepEqual([(await one(id)).status, (await one(id)).error_code], ['skipped', c], c)
    assert.deepEqual(got.filter(r => r.kind === 'hours_before').map(r => r.id).sort(), [(await one(ok)).id, (await one(closed)).id].sort())
    assert.equal(got.find(r => r.kind === 'hours_before').local_starts_at, `15.06.${Y} 10:00`)
    for (const x of got) await finish(x.id, 'sent', null, 'x')
    // a closed work order: pending time reminders are skipped at claim, no trigger needed
    const c2 = await confirmedAt(wo, `${Y}-06-15 10:00`)
    await due('appointment_id=$1 and kind=$2 and channel=$3 and audience=$4', [c2, 'hours_before', 'sms', 'customer'])
    await pro(A, `update work_orders set status='completed' where id=$1`, [wo])
    assert.deepEqual((await claim(100)).filter(r => r.kind === 'hours_before'), [])
    assert.deepEqual([(await one(c2)).status, (await one(c2)).error_code], ['skipped', 'work_order_closed'])
  }
  await raw(`update work_orders set status='open' where id = '${wo}'`)
  await q(`update reminders set status='sent' where status='sending'`)
})

test('reminders: finish only from sending, retry with backoff, three attempts, unknown is final, forged calls do nothing', async () => {
  await drain()
  const wo = await newWO('open')
  const start = await loc(`${Y}-06-15 10:00`)
  const a = await confirmedAp(wo, start); await move(a.id, plus(start, DAY))
  const row = async () => (await rems(a.id)).find(r => r.kind === 'changed' && r.channel === 'sms')
  const id = (await row()).id
  assert.equal(await finish(id, 'sent'), false) // pending: not claimed yet
  assert.equal(await finish('00000000-0000-4000-8000-0000000000ff', 'sent'), false)
  for (const n of [1, 2]) {
    const got = (await claim(100)).filter(r => r.id === id)
    assert.equal(got.length, 1); assert.equal(got[0].attempts, n)
    assert.equal(await finish(id, 'retry', 'timeout', null, true), true)
    const r = await row()
    assert.equal(r.status, 'pending')
    assert.ok(Math.abs(ms(r.send_at) - (Date.now() + n * 5 * MIN)) < 30e3, `backoff ${n * 5} minutes`)
    assert.deepEqual((await claim(100)).filter(x => x.id === id), []) // not due yet
    await q('update reminders set send_at = now() where id=$1', [id])
  }
  assert.equal((await claim(100)).filter(r => r.id === id)[0].attempts, 3)
  assert.equal(await finish(id, 'retry', 'timeout'), true) // the third attempt is the last
  const f = await row()
  assert.deepEqual([f.status, f.error_code, f.attempts], ['failed', 'timeout', 3])
  assert.equal(await finish(id, 'sent'), false)
  assert.deepEqual((await claim(100)).filter(x => x.id === id), [])
  // sent (with the simulated flag and the provider id), unknown, failed
  const rows = []
  for (const res of ['sent', 'unknown', 'failed']) {
    const x = await confirmedAp(wo, start); await move(x.id, plus(start, DAY))
    rows.push([(await rems(x.id)).find(y => y.kind === 'changed' && y.channel === 'sms').id, res])
  }
  const got = await claim(100)
  for (const [rid, res] of rows) {
    assert.ok(got.some(g => g.id === rid))
    assert.equal(await finish(rid, res, res === 'sent' ? null : 'boom', res === 'sent' ? 'sim-1' : null, true), true)
    assert.equal(await finish(rid, res, null, null, true), false) // once
  }
  const done = await q('select status, provider_message_id p, simulated s, error_code c, finished_at f from reminders where id = any($1)', [rows.map(r => r[0])])
  assert.deepEqual(done.map(d => [d.status, d.p, d.s, d.c, d.f !== null]).sort(), [['failed', null, true, 'boom', true], ['sent', 'sim-1', true, null, true], ['unknown', null, true, 'boom', true]])
  assert.deepEqual(await claim(100), []) // unknown is never sent again
  await assert.rejects(finish(id, 'bogus'), /unknown result/)
  await assert.rejects(finish(id, null), /unknown result/)
  await denied(pro(A, `select finish_reminder($1,'sent',null,null,true)`, [id]), /permission denied/)
  await denied(pro(A, 'select claim_reminders(5)'), /permission denied/)
  await denied(as('anon', null, 'select claim_reminders(5)'), /permission denied/)
  await denied(as('anon', null, `select finish_reminder($1,'sent',null,null,true)`, [id]), /permission denied/)
  await denied(pro(A, 'select reminders_enqueue_times($1)', [a.id]), /permission denied/)
})

test('reminders: definer functions pin search_path, and a pg_temp type or function cannot hijack the triggers', async () => {
  const defs = await q(`select proname, array_to_string(proconfig, ',') c from pg_proc where pronamespace='public'::regnamespace and prosecdef order by 1`)
  assert.equal(defs.length, 32) // customer sync: end_member_tokens; customer app: drop_customer_push, phone_revokes_links; voice_seconds; round 4 added 12 definer functions; Grok batch 2: accept_terms, anonymise_customer, usage_hit; messaging: message_gate, unsubscribe, response_pushed, message_housekeeping, message_key_check; appointment mail: appointment_invite, reminder_calendar
  for (const d of defs) assert.match(d.c, /search_path=pg_catalog, pg_temp$/, d.proname)
  const wo = await newWO('open')
  await pro(A, `create function pg_temp.f(t pg_catalog.text) returns boolean language sql as $$ select t not in ('customer','sms','hours_before','changed') $$`)
  await pro(A, `create domain pg_temp.text as pg_catalog.text check (pg_temp.f(value))`)
  try {
    const a = await confirmedAt(wo, `${Y}-06-15 10:00`)
    assert.equal((await liveOf(a, TIME)).length, 8)
    await move(a, plus(await loc(`${Y}-06-15 10:00`), DAY))
    assert.equal((await liveOf(a, ['changed'])).length, 2)
    await drain()
  } finally {
    await pro(A, 'drop domain pg_temp.text')
    await pro(A, 'drop function pg_temp.f(pg_catalog.text)')
  }
})

test('reminders: the trigger fires after appointment_log, deterministically', async () => {
  const names = (await q(`select tgname from pg_trigger where tgrelid='public.appointments'::regclass and not tgisinternal and tgtype & 2 = 0 order by tgname`)).map(r => r.tgname)
  assert.ok(names.indexOf('appointment_log') >= 0 && names.indexOf('appointment_reminders') === names.indexOf('appointment_log') + 1, names.join())
})

test('reminders fuzz: random appointment history never leaves two live rows for a key or a pending row of an old version', async () => {
  let s = 20261130
  const rnd = () => (s = (Math.imul(s, 1664525) + 1013904223) >>> 0) / 2 ** 32
  const pick = xs => xs[Math.floor(rnd() * xs.length)]
  const wo = await newWO('open')
  const ids = []
  for (let i = 0; i < 4; i++) ids.push((await mkAp(wo, { starts_at: plus(T(10 * DAY), i * HOUR) })).id)
  const check = async step => {
    assert.deepEqual(await q(`select appointment_id, appointment_version, audience, channel, kind, count(*) from reminders where status <> 'cancelled' and work_order_id = $1 group by 1,2,3,4,5 having count(*) > 1`, [wo]), [], `step ${step}`)
    assert.deepEqual(await q(`select r.id from reminders r join appointments a on a.id = r.appointment_id where r.status = 'pending' and r.appointment_version < a.version and a.work_order_id = $1`, [wo]), [], `step ${step}`)
  }
  let acted = 0
  for (let step = 0; step < 90; step++) {
    const id = pick(ids)
    try {
      const a = await apRow(id)
      switch (Math.floor(rnd() * 9)) {
        case 0: await move(id, T((3 + Math.floor(rnd() * 40)) * DAY + Math.floor(rnd() * 24) * HOUR)); break
        case 1: if (a.confirmed_starts_at) await move(id, plus(a.confirmed_starts_at, Math.floor(rnd() * 31) * MIN)); break
        case 2: if (rnd() < 0.15) await cancelAp(id); break
        case 3: case 4: await respond(id, pick(['confirmed', 'confirmed', 'declined', 'change_requested']), { note: 'x' }); break
        case 5: {
          const h = pick([null, 1, 3, 12, 23]), d = rnd() < 0.5
          if ((await q('select 1 from appointment_reminder_prefs where appointment_id=$1', [id])).length) await pro(A, 'update appointment_reminder_prefs set day_before=$2, hours_before=$3 where appointment_id=$1', [id, d, h])
          else await setPrefs(id, wo, d, h)
          break
        }
        case 6: await q(`update reminders set send_at = now() - interval '1 minute' where status = 'pending' and appointment_id = $1`, [id]); break
        default: for (const x of await claim(pick([1, 3, 10]))) await finish(x.id, pick(['sent', 'retry', 'failed', 'unknown']), 'c', null, true)
      }
      acted++
    } catch (e) { if (!e.code && !/permission|row-level/.test(String(e))) throw e } // a refused move is part of the game
    await check(step)
  }
  assert.ok(acted > 30)
})

// ---- round 3 review fixes ----
test('reminders review: nothing goes to the customer before they answered once; a cancel for a started appointment is skipped', async () => {
  await drain()
  const wo = await newWO('open')
  const start = await loc(`${Y}-06-15 10:00`)
  const silent = await mkAp(wo, { starts_at: start }) // the customer never answered
  await move(silent.id, plus(start, DAY))
  const silent2 = await mkAp(wo, { starts_at: start })
  await cancelAp(silent2.id)
  const answered = await confirmedAp(wo, start)
  await cancelAp(answered.id)
  const past = await confirmedAp(wo, start)
  await cancelAp(past.id)
  await raw(`update appointments set starts_at = now() - interval '1 hour' where id = '${past.id}'`)
  const got = await claim(100)
  const st = async (id, ch = 'sms') => (await rems(id)).find(r => r.kind !== 'response' && !TIME.includes(r.kind) && r.channel === ch)
  for (const id of [silent.id, silent2.id]) assert.deepEqual([(await st(id)).status, (await st(id)).error_code], ['skipped', 'no_contact'])
  assert.equal((await st(answered.id)).status, 'sending')
  assert.deepEqual([(await st(past.id)).status, (await st(past.id)).error_code], ['skipped', 'started'])
  const silentId = (await st(silent.id)).id
  assert.equal(got.some(r => r.id === silentId), false)
  for (const x of got) await finish(x.id, 'sent', null, 'x')
  // the professional hears about the customer's answer whatever happened before
  const resp = (await rems(answered.id)).filter(r => r.kind === 'response')
  assert.equal(resp.length, 2)
})

test('reminders review: the professional e-mail needs a confirmed address', async () => {
  await drain()
  const wo = await newWO('open')
  const a = (await confirmedAp(wo, await loc(`${Y}-06-15 10:00`))).id
  await q(`update auth.users set email_confirmed_at = null where id = $1`, [A])
  try {
    const got = await claim(100)
    const mine = (await rems(a)).filter(r => r.kind === 'response')
    assert.deepEqual(mine.map(r => [r.channel, r.status, r.error_code]).sort(), [['email', 'skipped', 'no_destination'], ['sms', 'sending', null]])
    assert.equal(got.some(r => r.channel === 'email' && r.audience === 'professional'), false)
    for (const x of got) await finish(x.id, 'sent', null, 'x')
  } finally { await q(`update auth.users set email_confirmed_at = now() where id = $1`, [A]) }
  const b = await confirmedAp(wo, await loc(`${Y}-06-15 10:00`))
  const got = await claim(100)
  const e = got.find(r => r.channel === 'email' && r.audience === 'professional')
  assert.equal(e.destination, 'dev@example.test')
  for (const x of got) await finish(x.id, 'sent', null, 'x')
})

test('reminders review: a time already sent is not sent again after a delay and a move back, whatever the hours setting', async () => {
  await drain()
  const wo = await newWO('open')
  const t0 = await loc(`${Y}-06-15 14:00`)
  const a = await mkAp(wo, { starts_at: t0 })
  await setPrefs(a.id, wo, false, 5)
  await respond(a.id, 'confirmed')
  const hb = async () => (await rems(a.id)).filter(r => r.kind === 'hours_before')
  assert.equal((await hb()).length, 4)
  await q(`update reminders set status='sent' where appointment_id=$1 and kind='hours_before'`, [a.id]) // sent at T-5h
  await move(a.id, plus(t0, 10 * MIN)) // delayed, still confirmed
  assert.equal((await hb()).filter(r => r.status === 'pending').length, 4) // a different time: queued
  await move(a.id, t0) // back to the sent time
  assert.equal((await apRow(a.id)).status, 'confirmed')
  assert.equal((await hb()).filter(r => r.status === 'pending').length, 0)
  await pro(A, 'update appointment_reminder_prefs set hours_before=3 where appointment_id=$1', [a.id])
  assert.deepEqual((await hb()).filter(r => r.status !== 'cancelled').map(r => r.status), ['sent', 'sent', 'sent', 'sent'])
  // the claim catches a duplicate that slipped in anyway (a concurrent version): same time, same key, one is already sent
  const dupe = (await rems(a.id)).find(r => r.status === 'sent' && r.audience === 'customer' && r.channel === 'sms' && r.kind === 'hours_before')
  await q(`update reminders set appointment_version = 1 where id = $1`, [dupe.id])
  const cur = (await apRow(a.id)).version
  await q(`insert into reminders (owner_id, work_order_id, appointment_id, appointment_version, starts_at, audience, channel, kind, send_at)
    select owner_id, work_order_id, appointment_id, $2, starts_at, audience, channel, kind, now() - interval '1 minute' from reminders where id = $1`, [dupe.id, cur])
  await claim(100)
  const row = (await rems(a.id)).find(r => r.v === cur && r.kind === 'hours_before' && r.audience === 'customer' && r.channel === 'sms')
  assert.deepEqual([row.status, row.error_code], (await quietNow()) ? ['pending', null] : ['skipped', 'duplicate']) // held, not sent, in quiet hours
  await q(`update reminders set status='sent' where status='sending'`)
})

test('reminders review: a retry for a version that moved on is cancelled, never pending again', async () => {
  await drain()
  const wo = await newWO('open')
  const start = await loc(`${Y}-06-15 10:00`)
  const a = await confirmedAp(wo, start)
  await move(a.id, plus(start, DAY)) // v3: customer notice
  const got = (await claim(100)).find(r => r.audience === 'customer' && r.channel === 'sms')
  assert.ok(got)
  await move(a.id, plus(start, 2 * DAY)) // v4 while it is being sent
  assert.equal(await finish(got.id, 'retry', 'timeout'), true)
  const r = (await rems(a.id)).find(x => x.id === got.id)
  assert.deepEqual([r.status, r.error_code], ['cancelled', 'timeout'])
  assert.equal((await q('select finished_at from reminders where id=$1', [got.id]))[0].finished_at !== null, true)
  await drain()
})

// ---- P4b round 4: Google Calendar ----
// shortcut: PGlite is one connection; two workers claiming at once (skip locked, the unique pending index under a race) need the DEV project.
const TOK = 'gAAAAA' + 'x'.repeat(60) // shaped like Fernet ciphertext; the database never sees a real token
const h256 = s => createHash('sha256').update(s).digest('hex')
const connect = (owner = A, cal = 'cal-1') => svc('select save_calendar_connection($1,$2,$3) ok', [owner, TOK, cal])
const disconnectCal = o => svc('select disconnect_calendar($1) ok', [o]).then(r => r[0].ok)
const cjobs = id => q('select id, action, status, appointment_version v, attempts, error_code from calendar_jobs where appointment_id=$1 order by created_at, appointment_version, id', [id])
const cpending = async id => (await cjobs(id)).filter(j => j.status === 'pending')
const cclaim = n => svc('select * from claim_calendar_jobs($1)', [n])
const cfinish = (id, r, c = null) => svc('select finish_calendar_job($1,$2,$3) ok', [id, r, c]).then(x => x[0].ok)
const dueAll = () => q(`update calendar_jobs set next_attempt_at = now() - interval '1 second' where status = 'pending'`)
const cdrain = async () => { await dueAll(); for (;;) { const r = await cclaim(100); if (!r.length) return; for (const x of r) await cfinish(x.id, 'done') } }
const newState = (c, owner = A) => svc('select create_calendar_state($1,$2,$3) ok', [h256(c), owner, TOK])
const useState = (c, owner = A) => svc('select * from consume_calendar_state($1,$2)', [h256(c), owner])
const ccols = (role, priv, t) => q(`select column_name c from information_schema.column_privileges where grantee='${role}' and table_name='${t}' and privilege_type='${priv}' order by 1`).then(r => r.map(x => x.c))

test('calendar: no connection means no jobs, whatever happens to an appointment', async () => {
  await disconnectCal(A)
  const wo = await newWO('open')
  const a = await confirmedAp(wo)
  await move(a.id, plus(a.starts_at, DAY))
  await cancelAp(a.id)
  assert.deepEqual(await cjobs(a.id), [])
  assert.deepEqual(await cclaim(10), [])
})

test('calendar: privileges. The token column is readable by nobody, the tables are written by definer functions only', async () => {
  await connect(A)
  await denied(as('anon', null, 'select 1 from calendar_connections'), /permission denied/)
  await denied(pro(A, 'select token_encrypted from calendar_connections'), /permission denied/)
  await denied(pro(A, 'select * from calendar_connections'), /permission denied/)
  await denied(pro(A, 'select owner_id, token_encrypted from calendar_connections'), /permission denied/)
  assert.equal((await pro(A, 'select owner_id, status, connected_at, last_error from calendar_connections')).length, 1)
  assert.equal((await pro(B, 'select owner_id, status, connected_at, last_error from calendar_connections')).length, 0)
  assert.deepEqual(await ccols('authenticated', 'SELECT', 'calendar_connections'), ['connected_at', 'last_error', 'owner_id', 'status'])
  for (const t of ['calendar_connections', 'calendar_oauth_states', 'calendar_jobs']) {
    for (const priv of ['INSERT', 'UPDATE']) {
      assert.deepEqual(await ccols('authenticated', priv, t), [], `authenticated ${priv} ${t}`)
      assert.deepEqual(await ccols('service_role', priv, t), [], `service_role ${priv} ${t}`)
    }
    assert.deepEqual(await ccols('anon', 'SELECT', t), [])
    assert.deepEqual(await ccols('service_role', 'SELECT', t), [], `service_role SELECT ${t}`)
    for (const [role, uid] of [['authenticated', A], ['service_role', null], ['anon', null]]) {
      await denied(as(role, uid, `delete from ${t}`), /permission denied/)
      await denied(as(role, uid, `truncate ${t}`), /permission denied/)
      await denied(as(role, uid, `update ${t} set owner_id = owner_id`), /permission denied/)
    }
  }
  await denied(pro(A, 'select * from calendar_oauth_states'), /permission denied/)
  await denied(svc('select * from calendar_connections'), /permission denied/)
  await denied(pro(A, `select save_calendar_connection($1,$2,'x')`, [A, TOK]), /permission denied/)
  await denied(pro(A, 'select * from claim_calendar_jobs(5)'), /permission denied/)
  await denied(as('anon', null, `select disconnect_calendar($1)`, [A]), /permission denied/)
  await assert.rejects(svc('select save_calendar_connection($1,$2,$3)', [A, 'short', 'c']), code('23514'))
  await assert.rejects(svc('select set_calendar_state($1,null,null,$2,null)', [A, 'Bad Code!']), code('23514'))
  await assert.rejects(svc(`select set_calendar_state($1,null,'weird',null,null)`, [A]), code('22023'))
  assert.equal((await q(`select count(*)::int n from pg_class where relname like 'calendar_%' and relkind='r' and relrowsecurity`))[0].n, 3)
})

test('calendar: a state works once, only for its owner, only before it expires, and at most 4 live ones are kept', async () => {
  await newState('s-one')
  assert.deepEqual(await useState('s-one', B), []) // another user's session
  assert.deepEqual(await useState('s-unknown'), [])
  assert.equal((await useState('s-one')).length, 1) // the foreign attempt did not burn it
  assert.deepEqual(await useState('s-one'), []) // replay
  await newState('s-old')
  const [{ s }] = await q(`select (expires_at - created_at) between interval '9 minutes' and interval '10 minutes 1 second' s from calendar_oauth_states where state_hash = $1`, [h256('s-old')])
  assert.equal(s, true) // ten minutes
  await q(`update calendar_oauth_states set expires_at = now() - interval '1 second' where state_hash = $1`, [h256('s-old')])
  assert.deepEqual(await useState('s-old'), []) // expired
  for (let i = 0; i < 7; i++) await newState('s-n' + i)
  assert.equal((await q('select count(*)::int n from calendar_oauth_states where owner_id=$1 and used_at is null and expires_at > now()', [A]))[0].n, 4)
  assert.equal((await useState('s-n0')).length, 0) // the oldest were dropped
  assert.equal((await useState('s-n6')).length, 1)
  await newState('s-last')
  assert.equal((await q(`select count(*)::int n from calendar_oauth_states where owner_id=$1 and (used_at is not null or expires_at <= now())`, [A]))[0].n, 0) // cleaned on insert
  assert.equal((await q(`select count(*)::int n from calendar_oauth_states where state_hash = 's-last'`))[0].n, 0) // only hashes are stored
  await assert.rejects(svc('select create_calendar_state($1,$2,$3)', ['not-a-hash', A, TOK]), code('23514'))
  assert.deepEqual(await useState('s-last', B), [])
})

test('calendar: every appointment transition queues exactly one live job and replaces the pending one', async () => {
  await connect(A)
  await cdrain()
  const wo = await newWO('open')
  const a = await mkAp(wo)
  assert.deepEqual((await cjobs(a.id)).map(j => [j.action, j.status, j.v]), [['upsert', 'pending', 1]])
  await respond(a.id, 'confirmed')
  assert.deepEqual((await cjobs(a.id)).map(j => [j.action, j.status, j.v, j.error_code]), [['upsert', 'superseded', 1, 'stale'], ['upsert', 'pending', 2, null]])
  await move(a.id, plus(a.starts_at, 10 * MIN)) // a delay inside the window stays confirmed: still a new version
  await move(a.id, plus(a.starts_at, DAY)) // a real move: back to proposed
  assert.deepEqual((await cpending(a.id)).map(j => [j.action, j.v]), [['upsert', 4]])
  await respond(a.id, 'change_requested', { note: 'x' })
  assert.deepEqual((await cpending(a.id)).map(j => [j.action, j.v]), [['upsert', 5]])
  await pro(A, `update appointments set starts_at=starts_at where id=$1`, [a.id]) // no change: no version, no job
  assert.equal((await cjobs(a.id)).length, 5)
  await cancelAp(a.id)
  assert.deepEqual((await cpending(a.id)).map(j => [j.action, j.v]), [['delete', 6]])
  const d = await mkAp(wo)
  await respond(d.id, 'declined')
  assert.deepEqual((await cpending(d.id)).map(j => [j.action, j.v]), [['delete', 2]])
  assert.equal((await pro(B, 'select * from calendar_jobs where appointment_id=$1', [a.id])).length, 0)
  assert.ok((await pro(A, 'select * from calendar_jobs where appointment_id=$1', [a.id])).length > 0)
  assert.deepEqual((await q(`select column_name c from information_schema.columns where table_name='calendar_jobs' order by 1`)).map(r => r.c),
    ['action', 'appointment_id', 'appointment_version', 'attempts', 'claimed_at', 'created_at', 'error_code', 'finished_at', 'id', 'next_attempt_at',
     'owner_id', 'status', 'work_order_id']) // no personal data
  await cdrain()
})

test('calendar: claim returns what the event needs, once; one job per appointment runs at a time', async () => {
  await cdrain()
  const wo = await newWO('open')
  const start = T(6 * DAY)
  const a = await confirmedAp(wo, start)
  const [cu] = await q('select full_name, phone from customers where id=$1', [custA])
  const mine = (await cclaim(100)).filter(r => r.appointment_id === a.id)
  assert.equal(mine.length, 1)
  const m = mine[0]
  assert.deepEqual([m.action, m.attempts, m.owner_id, m.appointment_version, m.appointment_kind, m.appointment_status, m.duration_minutes, m.customer_name,
    m.customer_phone, m.day_before, m.hours_before, m.calendar_id, m.token_encrypted],
    ['upsert', 1, A, 2, 'work', 'confirmed', 60, cu.full_name, cu.phone, true, 3, 'cal-1', TOK])
  assert.equal(ms(m.starts_at), ms(start))
  assert.deepEqual(await cclaim(100), []) // handed out once
  await move(a.id, plus(start, DAY)) // a change while it runs: queued, but not started before the first one finished
  assert.deepEqual((await cjobs(a.id)).map(j => j.status), ['superseded', 'running', 'pending'])
  assert.deepEqual((await cclaim(100)).filter(r => r.appointment_id === a.id), [])
  assert.equal(await cfinish(m.id, 'retry', 'timeout'), true) // a retry of an old version is never pending again
  assert.deepEqual((await cjobs(a.id)).map(j => j.status), ['superseded', 'superseded', 'pending'])
  assert.equal(await cfinish(m.id, 'done'), false) // not running any more
  const next = (await cclaim(100)).filter(r => r.appointment_id === a.id)
  assert.equal(next.length, 1)
  assert.equal(next[0].appointment_version, 3)
  await cfinish(next[0].id, 'done')
  await setPrefs(a.id, wo, false, null) // prefs are carried; null hours stay null
  await move(a.id, plus(start, 2 * DAY))
  const withPrefs = (await cclaim(100)).find(r => r.appointment_id === a.id)
  assert.deepEqual([withPrefs.day_before, withPrefs.hours_before], [false, null])
  await cfinish(withPrefs.id, 'done')
  await cdrain()
})

test('calendar: finish only from running, retry with growing delay, five attempts, forged calls do nothing', async () => {
  await cdrain()
  const wo = await newWO('open')
  const a = await mkAp(wo)
  const [pend] = await cpending(a.id)
  assert.equal(await cfinish(pend.id, 'done'), false) // pending is not running
  assert.equal(await cfinish(randomUUID(), 'done'), false)
  await assert.rejects(cfinish(pend.id, 'sent'), code('22023'))
  await assert.rejects(cfinish(pend.id, null), code('22023'))
  const delays = []
  for (let i = 1; i <= 5; i++) {
    const r = (await cclaim(100)).filter(x => x.appointment_id === a.id)
    assert.equal(r.length, 1, `attempt ${i}`)
    assert.equal(r[0].attempts, i)
    await assert.rejects(cfinish(r[0].id, 'retry', 'Bad Code'), code('23514'))
    assert.equal(await cfinish(r[0].id, 'retry', 'server'), true)
    const [j] = await q(`select status, error_code, round(extract(epoch from next_attempt_at - now()) / 60)::int m from calendar_jobs where id=$1`, [r[0].id])
    if (i < 5) { assert.equal(j.status, 'pending'); delays.push(j.m); assert.deepEqual(await cclaim(100), []); await dueAll() }
    else assert.deepEqual([j.status, j.error_code], ['failed', 'server']) // the fifth attempt is the last
  }
  assert.deepEqual(delays, [2, 4, 8, 16])
  assert.equal((await cpending(a.id)).length, 0)
  const b = await mkAp(wo)
  const [r1] = (await cclaim(100)).filter(x => x.appointment_id === b.id)
  await cfinish(r1.id, 'failed', 'rejected')
  assert.deepEqual((await q('select status, error_code from calendar_jobs where id=$1', [r1.id]))[0], { status: 'failed', error_code: 'rejected' })
  await cdrain()
})

test('calendar: a lost running job returns to pending, fails after five attempts, or is superseded; a stale job never runs', async () => {
  await cdrain()
  const wo = await newWO('open')
  const a = await mkAp(wo)
  const [r1] = (await cclaim(100)).filter(x => x.appointment_id === a.id)
  await q(`update calendar_jobs set claimed_at = now() - interval '16 minutes' where id=$1`, [r1.id])
  const [r2] = (await cclaim(100)).filter(x => x.appointment_id === a.id)
  assert.equal(r2.id, r1.id) // pending again and claimed again
  assert.equal(r2.attempts, 2)
  await q(`update calendar_jobs set claimed_at = now() - interval '14 minutes' where id=$1`, [r1.id])
  assert.deepEqual((await cclaim(100)).filter(x => x.appointment_id === a.id), []) // not lost yet
  assert.equal((await cjobs(a.id))[0].status, 'running')
  await q(`update calendar_jobs set claimed_at = now() - interval '16 minutes', attempts = 5 where id=$1`, [r1.id])
  await cclaim(100)
  assert.deepEqual((await q('select status, error_code from calendar_jobs where id=$1', [r1.id]))[0], { status: 'failed', error_code: 'lost' })
  const b = await mkAp(wo) // lost while a newer job waits: superseded
  const [s1] = (await cclaim(100)).filter(x => x.appointment_id === b.id)
  await respond(b.id, 'confirmed')
  await q(`update calendar_jobs set claimed_at = now() - interval '16 minutes' where id=$1`, [s1.id])
  await cclaim(100)
  assert.deepEqual((await q('select status, error_code from calendar_jobs where id=$1', [s1.id]))[0], { status: 'superseded', error_code: 'stale' })
  const c = await mkAp(wo) // a pending job of an old version (forged past the trigger) is superseded at claim, never handed out
  await raw(`update calendar_jobs set appointment_version = 99 where appointment_id = '${c.id}'`)
  assert.deepEqual((await cclaim(100)).filter(x => x.appointment_id === c.id), [])
  assert.deepEqual((await cjobs(c.id)).map(j => [j.status, j.error_code]), [['superseded', 'stale']])
  await cdrain()
})

test('calendar: needs_reconnect stops the queue; reconnecting and a new calendar queue the future ones again', async () => {
  await cdrain()
  const wo = await newWO('open')
  const live = await mkAp(wo, { starts_at: T(20 * DAY) })
  const conf = await confirmedAp(wo, T(21 * DAY))
  const gone = await mkAp(wo, { starts_at: T(22 * DAY) })
  await cancelAp(gone.id)
  await pro(B, `update work_orders set status='open' where id=$1`, [woB])
  const foreign = (await pro(B, `insert into appointments (owner_id, work_order_id, kind, starts_at) values ($1,$2,'work',$3) returning id`, [B, woB, T(23 * DAY)]))[0]
  assert.deepEqual(await cjobs(foreign.id), []) // B is not connected
  const gone2 = await mkAp(wo, { starts_at: T(24 * DAY) })
  assert.equal(await svc(`select set_calendar_state($1,null,'needs_reconnect','invalid_grant',null) ok`, [A]).then(r => r[0].ok), true)
  assert.deepEqual((await cjobs(live.id)).map(j => [j.status, j.error_code]).at(-1), ['skipped', 'reconnect'])
  assert.equal((await cpending(conf.id)).length, 0)
  assert.deepEqual((await pro(A, 'select status, last_error from calendar_connections'))[0], { status: 'needs_reconnect', last_error: 'invalid_grant' })
  await move(live.id, plus(live.starts_at, DAY)) // broken: queued, but claim skips it as 'reconnect'
  assert.deepEqual((await cclaim(100)).filter(x => x.appointment_id === live.id), [])
  assert.deepEqual((await cjobs(live.id)).map(j => [j.status, j.error_code]).at(-1), ['skipped', 'reconnect'])
  await cancelAp(gone2.id) // cancelled while the grant is broken: its delete is skipped too, and found again on reconnect
  await cclaim(100)
  assert.deepEqual((await cjobs(gone2.id)).map(j => [j.status, j.error_code]).at(-1), ['skipped', 'reconnect'])
  assert.equal(await svc(`select set_calendar_state($1,null,'needs_reconnect','x',null) ok`, [randomUUID()]).then(r => r[0].ok), false) // unknown owner
  await connect(A, 'cal-2') // reconnect: only future, own, alive appointments
  assert.deepEqual((await pro(A, 'select status, last_error from calendar_connections'))[0], { status: 'active', last_error: null })
  assert.deepEqual((await cpending(live.id)).map(j => j.action), ['upsert'])
  assert.deepEqual((await cpending(conf.id)).map(j => j.action), ['upsert'])
  assert.deepEqual((await cpending(gone.id)).map(j => j.action), ['delete']) // its delete was pending when the grant broke: skipped, found again
  assert.deepEqual((await cpending(gone2.id)).map(j => j.action), ['delete']) // missed while broken: deleted now
  assert.equal((await cjobs(foreign.id)).length, 0) // someone else's
  let got // the backfill queued every future appointment of the owner: walk the queue until ours comes
  for (;;) {
    const rows = await cclaim(100)
    if (!rows.length) break
    for (const x of rows) { if (x.appointment_id === live.id) got = x; else await cfinish(x.id, 'done') }
  }
  assert.equal(got.calendar_id, 'cal-2')
  await cfinish(got.id, 'done')
  await q(`update calendar_jobs set status='done', finished_at=now() where status in ('pending','running') and appointment_id=$1`, [conf.id])
  assert.equal(await svc(`select set_calendar_state($1,'cal-3','active',null,$2) ok`, [A, TOK + 'new']).then(r => r[0].ok), true) // the calendar was recreated
  assert.deepEqual((await cpending(conf.id)).map(j => j.action), ['upsert'])
  assert.equal((await q('select token_encrypted t from calendar_connections where owner_id=$1', [A]))[0].t, TOK + 'new')
  await svc(`select set_calendar_state($1,null,null,null,null)`, [A]) // nulls keep everything
  assert.equal((await q('select calendar_id c from calendar_connections where owner_id=$1', [A]))[0].c, 'cal-3')
  await cdrain()
  const past = await mkAp(wo) // a past appointment is never queued on connect
  await raw(`update appointments set starts_at = now() - interval '1 hour' where id = '${past.id}'`)
  await q(`update calendar_jobs set status='done' where appointment_id=$1 and status='pending'`, [past.id])
  await connect(A, 'cal-3')
  assert.equal((await cpending(past.id)).length, 0)
  await cdrain()
})

test('calendar: disconnect removes the token and what was waiting, and later changes queue nothing', async () => {
  await connect(A)
  const wo = await newWO('open')
  const a = await mkAp(wo)
  await newState('s-disc')
  assert.equal((await cpending(a.id)).length, 1)
  assert.equal(await disconnectCal(A), true)
  assert.equal((await q('select count(*)::int n from calendar_connections where owner_id=$1', [A]))[0].n, 0)
  assert.equal((await q('select count(*)::int n from calendar_oauth_states where owner_id=$1', [A]))[0].n, 0)
  assert.deepEqual((await cjobs(a.id)).map(j => [j.status, j.error_code]), [['skipped', 'disconnected']])
  assert.deepEqual(await svc('select * from get_calendar_connection($1)', [A]), [])
  await respond(a.id, 'confirmed')
  assert.equal((await cjobs(a.id)).length, 1)
  assert.equal(await disconnectCal(A), false)
  await connect(A)
  assert.equal((await svc('select * from get_calendar_connection($1)', [A]))[0].token_encrypted, TOK)
  await cdrain()
})

test('calendar: a pg_temp type cannot hijack the trigger or the queue; the trigger fires after the reminders', async () => {
  await connect(A)
  const wo = await newWO('open')
  await pro(A, `create function pg_temp.f(t pg_catalog.text) returns boolean language sql as $$ select t not in ('upsert','delete','active','pending','running') $$`)
  await pro(A, `create domain pg_temp.text as pg_catalog.text check (pg_temp.f(value))`)
  try {
    const a = await mkAp(wo)
    await respond(a.id, 'confirmed')
    await cancelAp(a.id)
    assert.equal((await cjobs(a.id)).length, 3)
    await cdrain()
  } finally {
    await pro(A, 'drop domain pg_temp.text')
    await pro(A, 'drop function pg_temp.f(pg_catalog.text)')
  }
  const names = (await q(`select tgname from pg_trigger where tgrelid='public.appointments'::regclass and not tgisinternal and tgtype & 2 = 0 order by tgname`)).map(r => r.tgname)
  assert.ok(names.indexOf('appointment_sync_calendar') > names.indexOf('appointment_reminders'), names.join())
})

test('calendar fuzz: never two pending or two running jobs for an appointment, and a finished latest job is for the last version', async () => {
  await cdrain()
  let s = 20261201
  const rnd = () => (s = (Math.imul(s, 1664525) + 1013904223) >>> 0) / 2 ** 32
  const pick = xs => xs[Math.floor(rnd() * xs.length)]
  const wo = await newWO('open')
  const ids = []
  for (let i = 0; i < 4; i++) ids.push((await mkAp(wo, { starts_at: plus(T(10 * DAY), i * HOUR) })).id)
  const check = async step => {
    assert.deepEqual(await q(`select appointment_id, status, count(*) from calendar_jobs where appointment_id = any($1) and status in ('pending','running') group by 1,2 having count(*) > 1`, [ids]), [], `step ${step}`)
    assert.deepEqual(await q(`select j.id from calendar_jobs j join appointments a on a.id = j.appointment_id where j.status = 'pending' and j.appointment_version < a.version and a.id = any($1)`, [ids]), [], `step ${step}`)
  }
  let acted = 0
  for (let step = 0; step < 100; step++) {
    const id = pick(ids)
    try {
      const a = await apRow(id)
      switch (Math.floor(rnd() * 8)) {
        case 0: await move(id, T((3 + Math.floor(rnd() * 40)) * DAY + Math.floor(rnd() * 24) * HOUR)); break
        case 1: if (a.confirmed_starts_at) await move(id, plus(a.confirmed_starts_at, Math.floor(rnd() * 31) * MIN)); break
        case 2: if (rnd() < 0.15) await cancelAp(id); break
        case 3: case 4: await respond(id, pick(['confirmed', 'confirmed', 'declined', 'change_requested']), { note: 'x' }); break
        case 5: await dueAll(); break
        case 6: await q(`update calendar_jobs set claimed_at = now() - interval '16 minutes' where status = 'running' and appointment_id = $1`, [id]); break
        default: for (const x of await cclaim(pick([1, 3, 10]))) if (rnd() < 0.8) await cfinish(x.id, pick(['done', 'retry', 'failed', 'skipped']), 'c')
      }
      acted++
    } catch (e) { if (!e.code && !/permission|row-level/.test(String(e))) throw e }
    await check(step)
  }
  assert.ok(acted > 40)
  await q(`update calendar_jobs set claimed_at = now() - interval '16 minutes' where status = 'running' and appointment_id = any($1)`, [ids])
  await cdrain()
  for (const id of ids) {
    const a = await apRow(id)
    const last = (await cjobs(id)).at(-1)
    assert.ok(last, 'every appointment has a job')
    assert.notEqual(last.status, 'pending')
    if (['done', 'skipped'].includes(last.status)) assert.equal(last.v, a.version, `appointment ${id}`)
  }
})

test('calendar: a race on the pending job never fails the appointment change; the existing row is updated in place', async () => {
  await connect(A)
  await cdrain()
  const wo = await newWO('open')
  const a = await mkAp(wo)
  // a concurrent writer's pending row that the supersede statement cannot see: simulated by a trigger that swallows the supersede
  await db.exec(`create function pg_temp_hold() returns trigger language plpgsql as $$ begin return null; end $$;
    create trigger hold_supersede before update on calendar_jobs for each row when (new.status = 'superseded') execute function pg_temp_hold()`)
  try {
    await respond(a.id, 'confirmed') // must not raise a unique violation
    const pend = (await cjobs(a.id)).filter(j => j.status === 'pending')
    assert.deepEqual(pend.map(j => [j.action, j.v]), [['upsert', 2]])
    await cancelAp(a.id)
    assert.deepEqual((await cpending(a.id)).map(j => [j.action, j.v]), [['delete', 3]])
  } finally {
    await db.exec('drop trigger hold_supersede on calendar_jobs; drop function pg_temp_hold()')
  }
  // a retry that comes back while a newer job waits is superseded, never a second pending row
  const b = await mkAp(wo)
  const [r] = (await cclaim(100)).filter(x => x.appointment_id === b.id)
  await move(b.id, plus(b.starts_at, DAY))
  assert.equal(await cfinish(r.id, 'retry', 'server'), true)
  assert.deepEqual((await cjobs(b.id)).map(j => j.status), ['superseded', 'pending'])
  assert.equal((await cpending(b.id)).length, 1)
  await cdrain()
})

test('calendar: changing the reminder settings queues an upsert, a no-op does not, a cancelled appointment is left alone', async () => {
  await connect(A)
  await cdrain()
  const wo = await newWO('open')
  const a = await confirmedAp(wo)
  await cdrain()
  await setPrefs(a.id, wo, true, 5)
  assert.deepEqual((await cpending(a.id)).map(j => [j.action, j.v]), [['upsert', 2]])
  await cdrain()
  await pro(A, 'update appointment_reminder_prefs set hours_before=5 where appointment_id=$1', [a.id])
  assert.equal((await cpending(a.id)).length, 0)
  await pro(A, 'update appointment_reminder_prefs set hours_before=6 where appointment_id=$1', [a.id])
  assert.equal((await cpending(a.id)).length, 1)
  await cdrain()
  await cancelAp(a.id)
  await cdrain()
  await pro(A, 'update appointment_reminder_prefs set hours_before=7 where appointment_id=$1', [a.id]).catch(() => {})
  assert.equal((await cpending(a.id)).length, 0)
})

// ---- P4b round 4b: search_customers ----
test('search_customers: security invoker, fixed search path, executable by authenticated only', async () => {
  const [f] = (await db.query(`select prosecdef, provolatile, proconfig, pg_get_function_identity_arguments(oid) a from pg_proc where proname='search_customers'`)).rows
  assert.equal(f.prosecdef, false) // invoker: RLS applies as the caller
  assert.equal(f.provolatile, 's')
  assert.deepEqual(f.proconfig, ['search_path=""'])
  assert.equal(f.a, 'p_q text')
  for (const role of ['anon', 'service_role', 'public']) assert.equal((await db.query(`select has_function_privilege('${role}', 'public.search_customers(text)', 'EXECUTE') ok`)).rows[0].ok, false, role)
  assert.equal((await db.query(`select has_function_privilege('authenticated', 'public.search_customers(text)', 'EXECUTE') ok`)).rows[0].ok, true)
  await denied(as('anon', null, `select * from search_customers('דנה')`), /permission denied/)
  await denied(svc(`select * from search_customers('דנה')`), /permission denied/)
})

const cust = (owner, name, phone = '050-111-2222', address = 'רחוב 1') =>
  pro(owner, `insert into customers (owner_id, full_name, phone, address) values ($1,$2,$3,$4) returning id`, [owner, name, phone, address]).then(r => r[0].id)
const find = async (owner, q) => (await pro(owner, 'select * from search_customers($1)', [q])).map(r => r.full_name)

test('search_customers: matches name, address and phone in any format, ignores case, and is exact about literals', async () => {
  await cust(A, 'דנה כהן SEARCHX', '050-123-4567', 'הרצל 12 SEARCHX')
  await cust(A, '100% SEARCHX', '03-555-1234')
  await cust(A, 'a_b SEARCHX', '03-555-1235'); await cust(A, 'axb SEARCHX', '03-555-1236')
  await cust(A, 'p\\q SEARCHX', '03-555-1237'); await cust(A, 'pxq SEARCHX', '03-555-1238')
  assert.deepEqual(await find(A, 'דנה כהן S'), ['דנה כהן SEARCHX'])
  assert.deepEqual(await find(A, 'searchx דנה'), []) // not a token search
  assert.deepEqual(await find(A, 'הרצל 12'), ['דנה כהן SEARCHX'])
  assert.equal((await find(A, 'SeArChX')).length, 6) // case-insensitive
  for (const q of ['0501234', '050-123', '050 123 45', '(050)1234567', '+050-123-4567', '50-123-45']) assert.ok((await find(A, q)).includes('דנה כהן SEARCHX'), q)
  assert.deepEqual(await find(A, '0%'), ['100% SEARCHX']) // % is a literal
  assert.deepEqual(await find(A, '%%'), [])
  assert.deepEqual(await find(A, 'a_'), ['a_b SEARCHX']) // _ is a literal
  assert.deepEqual(await find(A, '__'), [])
  assert.deepEqual(await find(A, 'p\\'), ['p\\q SEARCHX']) // so is a backslash
  assert.deepEqual(await find(A, '\\\\'), [])
  assert.deepEqual(await find(A, '\\%'), [])
  for (const q of ['a,b', 'or=(id.eq.1)', '))', '**', "x'; drop table customers;--", '<b>דנה</b>', 'id=eq.1&select=*']) assert.deepEqual(await find(A, q), [], q)
})

test('search_customers: the length rule is in the function too (2..60 after trimming) and null finds nothing', async () => {
  for (const q of ['', ' ', 'd', ' d ', 'x'.repeat(61)]) assert.deepEqual(await find(A, q), [], JSON.stringify(q))
  assert.deepEqual(await pro(A, 'select * from search_customers(null)'), [])
  assert.equal((await find(A, ' SEARCHX ')).length, 6) // trimmed
})

test('search_customers: runs under RLS as the caller, another owner\'s identical names are never seen', async () => {
  const mine = await cust(A, 'כפול ISOLATE', '050-777-0000'), theirs = await cust(B, 'כפול ISOLATE', '050-777-0000')
  assert.equal((await db.query(`select count(*)::int n from customers where full_name like '%ISOLATE%'`)).rows[0].n, 2) // both exist
  assert.deepEqual((await pro(A, `select id from search_customers('ISOLATE')`)).map(r => r.id), [mine])
  assert.deepEqual((await pro(B, `select id from search_customers('ISOLATE')`)).map(r => r.id), [theirs])
  assert.deepEqual((await pro(B, `select id from search_customers('050-777')`)).map(r => r.id), [theirs])
  assert.deepEqual(await pro('00000000-0000-4000-8000-0000000000ff', `select id from search_customers('ISOLATE')`), []) // a stranger
  const w = (await pro(B, `insert into work_orders (owner_id, customer_id, title, status) values ($1,$2,'עבודה של ב','open') returning id`, [B, theirs]))[0].id
  assert.equal((await pro(A, `select * from search_customers('ISOLATE')`))[0].wo_id, null) // B's job is not A's
  assert.equal((await pro(B, `select * from search_customers('ISOLATE')`))[0].wo_id, w)
})

test('search_customers: active work first, then the most recent activity, at most 10, the newest unfinished job is the active one', async () => {
  const ids = []
  for (let i = 0; i < 12; i++) ids.push(await cust(A, `סדר ORDERX ${String(i).padStart(2, '0')}`))
  // the customers can share a millisecond with the jobs below: make them clearly older (the trigger would reset updated_at)
  await db.exec(`set session_replication_role = replica`)
  try { await db.query(`update customers set updated_at = updated_at - interval '1 hour' where id = any($1::uuid[])`, [ids]) }
  finally { await db.exec(`set session_replication_role = default`) }
  const mk =async (c, status, title) => (await pro(A, `insert into work_orders (owner_id, customer_id, title, status) values ($1,$2,$3,$4) returning id`, [A, c, title, status]))[0].id
  await mk(ids[3], 'completed', 'גמור'); await mk(ids[3], 'closed', 'סגור')
  const older = await mk(ids[7], 'open', 'ישן'); const newer = await mk(ids[7], 'in_progress', 'חדש')
  // both can land in the same millisecond: make "older" really older, or the tie is broken by the random id
  await db.query(`update work_orders set created_at = created_at - interval '1 minute' where id = $1`, [older])
  await mk(ids[9], 'draft', 'טיוטה') // a draft is neither completed nor closed
  const rows = await pro(A, `select * from search_customers('ORDERX')`)
  assert.equal(rows.length, 10)
  assert.deepEqual(rows.slice(0, 2).map(r => r.id).sort(), [ids[7], ids[9]].sort()) // active first
  const seven = rows.find(r => r.id === ids[7])
  assert.deepEqual([seven.wo_id, seven.wo_status], [newer, 'in_progress'])
  assert.equal(rows[2].id, ids[3]) // then the latest activity: a finished job
  assert.equal(rows[2].wo_id, null)
  assert.ok(rows.slice(3).every(r => r.wo_id === null))
})

// ---- flow focus: the "seen" mark on the profile, and one customer feedback per job ----
test('flow focus: a professional marks only their own news as seen; the portal writes one feedback event per job', async () => {
  const t = new Date().toISOString()
  assert.equal((await pro(A, `update profiles set news_seen_at = $2 where id = $1 returning id`, [A, t])).length, 1)
  assert.equal((await pro(B, `update profiles set news_seen_at = $2 where id = $1 returning id`, [A, t])).length, 0) // RLS: not another's profile
  await denied(pro(A, `update profiles set full_name = full_name, created_at = now() where id = $1`, [A]), /permission denied/) // the grant is per column
  await svc(`insert into work_events (owner_id, work_order_id, event_type, description, source_type, source_reference)
    values ($1,$2,'customer_communication','משוב הלקוח: מצוין','original','feedback')`, [A, woA])
  await denied(svc(`insert into work_events (owner_id, work_order_id, event_type, description, source_type, source_reference)
    values ($1,$2,'customer_communication','משוב הלקוח: שוב','original','feedback')`, [A, woA]), /work_events_one_feedback|duplicate key/)
  const mine = await pro(A, `select count(*)::int n from work_events where source_reference = 'feedback' and created_by is null`)
  assert.equal(mine[0].n, 1)
  assert.equal((await pro(B, `select count(*)::int n from work_events where source_reference = 'feedback'`))[0].n, 0) // never visible to another professional
})

// ---- Grok review batch 2 ----
test('G-12: usage_hit counts per scope and day, is atomic in one statement, and only the service role may call it', async () => {
  const hit = async (s, l) => (await svc('select usage_hit($1, $2) ok', [s, l]))[0].ok
  assert.deepEqual([await hit('t:a', 2), await hit('t:a', 2), await hit('t:a', 2), await hit('t:a', 2)], [true, true, false, false])
  assert.equal(await hit('t:b', 2), true) // another scope has its own count
  await denied(svc('select usage_hit($1, 0)', ['t:c']), /invalid usage/)
  await denied(svc(`select usage_hit('', 1)`), /invalid usage/)
  await denied(pro(A, `select usage_hit('t:a', 5)`), /permission denied/)
  await denied(as('anon', null, `select usage_hit('t:a', 5)`), /permission denied/)
  await denied(pro(A, 'select * from usage_counters'), /permission denied/)
  await denied(svc('select * from usage_counters'), /permission denied/) // the function is the only way in
  assert.equal((await db.query(`select n from usage_counters where scope = 't:a' and day = (now() at time zone 'Asia/Jerusalem')::date`)).rows[0].n, 4)
})

test('G-02: a professional records the acceptance of the terms once per version, for themselves only, with the database clock', async () => {
  assert.equal((await pro(A, `select accept_terms('2026-12-13') ok`))[0].ok, true)
  const at1 = (await pro(A, `select accepted_at from terms_acceptances where version = '2026-12-13'`))[0].accepted_at
  assert.equal((await pro(A, `select accept_terms('2026-12-13') ok`))[0].ok, true)
  assert.equal(String((await pro(A, `select accepted_at from terms_acceptances where version = '2026-12-13'`))[0].accepted_at), String(at1)) // the first time stands
  assert.equal((await pro(A, 'select * from terms_acceptances')).length, 1)
  assert.equal((await pro(B, 'select * from terms_acceptances')).length, 0) // never another professional's
  await pro(A, `select accept_terms('2027-01-01')`)
  assert.equal((await pro(A, 'select * from terms_acceptances')).length, 2) // a new version is a new row
  await denied(pro(A, `insert into terms_acceptances (owner_id, version) values ($1,'x')`, [A]), /permission denied/)
  await denied(pro(A, `update terms_acceptances set accepted_at = now()`), /permission denied/)
  await denied(as('anon', null, `select accept_terms('x')`), /permission denied/)
  await denied(svc(`select accept_terms('x')`), /permission denied/)
  await denied(pro(A, `select accept_terms('')`), /not allowed/)
})

test('G-03: anonymise_customer blanks the personal details, keeps every total and signed approval, audits, and is service-only', async () => {
  const c = await cust(A, 'מוחקים מוחקים', '050-555-0000', 'רחוב המחיקה 9')
  const wo = (await pro(A, `insert into work_orders (owner_id, customer_id, title, description, address, status) values ($1,$2,'עבודה','הלקוח אמר 050-555-0000',$3,'open') returning id`, [A, c, 'רחוב המחיקה 9']))[0].id
  const ch = (await pro(A, `insert into change_requests (owner_id, work_order_id, description, additional_amount, status) values ($1,$2,'ברז',250,'pending') returning id, version`, [A, wo]))[0]
  const snap = await shown(wo)
  await approve(A, wo, 'change_request_id', ch.id, 'change_request', 'approved', ch.version, snap)
  await svc(`insert into portal_tokens (owner_id, work_order_id, token_hash, expires_at) values ($1,$2,$3, now() + interval '5 days')`, [A, wo, 'a'.repeat(64)])
  const before = (await svc(`select count(*)::int n, min(snapshot::text) s from approvals where work_order_id = $1`, [wo]))[0]
  const total = async () => (await shown(wo)).agreed_total
  assert.equal(await total(), '250.00')

  for (const run of [() => pro(A, 'select anonymise_customer($1,$2)', [A, c]), () => as('anon', null, 'select anonymise_customer($1,$2)', [A, c])]) await denied(run(), /permission denied/)
  assert.equal((await svc('select anonymise_customer($1,$2) ok', [B, c]))[0].ok, false) // not that owner's customer: nothing happens
  assert.equal((await db.query(`select full_name from customers where id = $1`, [c])).rows[0].full_name, 'מוחקים מוחקים')
  assert.equal((await svc('select anonymise_customer($1,$2) ok', [A, c]))[0].ok, true)

  const row = (await db.query(`select c.full_name, c.phone, c.email, c.address, w.description, w.address wa from customers c join work_orders w on w.customer_id = c.id where c.id = $1`, [c])).rows[0]
  assert.deepEqual([row.phone, row.email, row.address, row.description, row.wa], ['-', null, '-', null, null])
  assert.ok(!JSON.stringify(row).includes('050-555-0000') && row.full_name !== 'מוחקים מוחקים')
  const after = (await svc(`select count(*)::int n, min(snapshot::text) s from approvals where work_order_id = $1`, [wo]))[0]
  assert.deepEqual(after, before) // the approval and what the customer saw are untouched
  assert.equal(await total(), '250.00') // totals unchanged
  assert.equal((await svc(`select status from change_requests where id = $1`, [ch.id]))[0].status, 'approved')
  assert.ok((await svc(`select revoked_at from portal_tokens where work_order_id = $1`, [wo]))[0].revoked_at) // the portal link is dead
  const audit = await db.query(`select actor, details from audit_log where action = 'customer_anonymised' and owner_id = $1`, [A])
  assert.equal(audit.rows.length, 1)
  assert.equal(audit.rows[0].actor, 'system')
  assert.ok(!JSON.stringify(audit.rows[0].details).includes('מוחקים')) // the audit row never carries the name
})

test('G-03: only the service role marks an attachment purged', async () => {
  const w = woA
  const ev = (await pro(A, `insert into work_events (owner_id, work_order_id, event_type, description, source_type, created_by, visibility) values ($1,$2,'file','x','original',$1,'internal') returning id`, [A, w]))[0].id
  const at = (await pro(A, `insert into attachments (owner_id, work_order_id, event_id, file_name, file_type, storage_path) values ($1,$2,$3,'p.jpg','image/jpeg',$4) returning id`, [A, w, ev, `${A}/${w}/${randomUUID()}`]))[0].id
  await denied(pro(A, `update attachments set purged_at = now() where id = $1`, [at]), /permission denied/)
  assert.equal((await svc(`update attachments set purged_at = now() where id = $1 returning id`, [at])).length, 1)
  await denied(db.query(`update attachments set purged_at = null where id = $1`, [at]), /only the purge job/) // not the table owner either
})

// ---- Owner notes 18.12.2026 ----
test('owner notes: news_seen is the professional\'s own, only for an event of theirs, once per event', async () => {
  const ev = (await svc(`insert into work_events (owner_id, work_order_id, event_type, description, source_type)
    values ($1,$2,'customer_communication','שאלה','original') returning id`, [A, woA]))[0].id
  const evB = (await svc(`insert into work_events (owner_id, work_order_id, event_type, description, source_type)
    values ($1,$2,'customer_communication','שאלה','original') returning id`, [B, woB]))[0].id
  await pro(A, `insert into news_seen (owner_id, event_id) values ($1,$2)`, [A, ev])
  await denied(pro(A, `insert into news_seen (owner_id, event_id) values ($1,$2)`, [A, ev]), /duplicate key/) // once per event
  await denied(pro(A, `insert into news_seen (owner_id, event_id) values ($1,$2)`, [A, evB]), /row-level security/) // another professional's event
  await denied(pro(A, `insert into news_seen (owner_id, event_id) values ($1,$2)`, [B, ev]), /row-level security/) // for someone else
  await denied(pro(A, `insert into news_seen (owner_id, event_id) values ($1,$2)`, [A, randomUUID()]), /row-level security/) // an event that does not exist
  assert.equal((await pro(A, 'select * from news_seen')).length, 1)
  assert.equal((await pro(B, 'select * from news_seen')).length, 0)
  await denied(pro(A, `update news_seen set seen_at = now()`), /permission denied/)
  await denied(pro(A, `delete from news_seen`), /permission denied/)
  await denied(as('anon', null, 'select * from news_seen'), /permission denied/)
  await denied(svc('select * from news_seen'), /permission denied/) // the backend writes with the user's JWT only
})

test('owner notes: push_subscriptions are the owner\'s, https only, one per device; turning off only sets disabled_at, nothing is deleted', async () => {
  const p256dh = 'B'.repeat(87), auth = 'a'.repeat(22), sha = (ep) => createHash('sha256').update(ep).digest('hex'), hash = h256('https://fcm.googleapis.com/fcm/send/abc123456789')
  const ins = (uid, ep, h = h256(ep), owner = uid) => pro(uid, `insert into push_subscriptions (owner_id, endpoint, endpoint_hash, p256dh, auth) values ($1,$2,$3,$4,$5)`, [owner, ep, h, p256dh, auth])
  await ins(A, 'https://fcm.googleapis.com/fcm/send/abc123456789')
  await denied(ins(B, 'https://fcm.googleapis.com/fcm/send/abc123456789'), /duplicate key/) // one row per device
  await denied(ins(A, 'http://fcm.googleapis.com/fcm/send/xyz123456789', 'b'.repeat(64)), /check constraint/)
  await denied(ins(A, 'https://x', 'c'.repeat(64)), /check constraint/)
  await denied(ins(A, 'https://fcm.googleapis.com/fcm/send/xyz123456789', 'NOTHEX'), /check constraint/)
  await denied(pro(A, `insert into push_subscriptions (owner_id, endpoint, endpoint_hash, p256dh, auth) values ($1,'https://fcm.googleapis.com/fcm/send/q1234567890',$2,'short',$3)`, [A, 'd'.repeat(64), auth]), /check constraint/)
  await denied(ins(B, 'https://fcm.googleapis.com/fcm/send/o2345678901', undefined, A), /row-level security/) // not for someone else
  // security review 18.12: a direct REST insert gets the backend's checks too
  await denied(ins(A, 'https://internal.example:8443/x1234567890'), /check constraint/) // not a push service
  await denied(ins(A, 'https://u@fcm.googleapis.com/fcm/send/x1234567890'), /check constraint/)
  await denied(ins(A, 'https://fcm.googleapis.com/fcm/send/h1234567890', 'f'.repeat(64)), /check constraint/) // the hash must be the endpoint's
  assert.equal((await pro(A, 'select * from push_subscriptions')).length, 1)
  assert.equal((await pro(B, 'select * from push_subscriptions')).length, 0)
  assert.equal((await pro(B, `update push_subscriptions set disabled_at = now() returning id`)).length, 0) // not another's
  await denied(pro(A, `update push_subscriptions set auth = auth`), /permission denied/) // only disabled_at
  await denied(pro(A, `delete from push_subscriptions`), /permission denied/)
  await denied(as('anon', null, 'select * from push_subscriptions'), /permission denied/)
  await denied(svc(`insert into push_subscriptions (owner_id, endpoint, endpoint_hash, p256dh, auth) values ($1,'https://fcm.googleapis.com/fcm/send/s1234567890',$2,$3,$4)`, [A, '1'.repeat(64), p256dh, auth]), /permission denied/)
  await denied(svc(`update push_subscriptions set endpoint = 'https://evil.example/xxxxxxxxxxxxxxxx'`), /permission denied/)
  assert.equal((await svc(`update push_subscriptions set disabled_at = now() where endpoint_hash = $1 returning id`, [hash])).length, 1) // a 410 from the push service
  assert.equal((await svc(`update push_subscriptions set owner_id = $2, disabled_at = null where endpoint_hash = $1 returning id`, [hash, B])).length, 1) // another account signs in on the same browser
  assert.equal((await pro(B, 'select * from push_subscriptions')).length, 1)
  assert.equal((await pro(B, `update push_subscriptions set disabled_at = now() returning id`)).length, 1) // the owner turns it off
  for (let i = 1; i <= 10; i++) await ins(A, `https://fcm.googleapis.com/fcm/send/cap${i}abcdefgh`) // A has no active device left here
  await denied(ins(A, 'https://fcm.googleapis.com/fcm/send/cap11abcdefgh'), /too many devices/) // at most 10 active devices
  await pro(A, `update push_subscriptions set disabled_at = now() where endpoint like '%cap%'`)
})

test('a new profile has diagnosis visits off, an explicit choice stays', async () => {
  const C = '00000000-0000-4000-8000-00000000000c', D = '00000000-0000-4000-8000-00000000000d'
  await db.exec(`insert into auth.users values ('${C}','c@example.test', now()), ('${D}','d@example.test', now())`)
  await pro(C, `insert into profiles (id, full_name) values ($1,'ג')`, [C])
  await pro(D, `insert into profiles (id, full_name, diagnosis_enabled) values ($1,'ד', true)`, [D])
  assert.equal((await pro(C, 'select diagnosis_enabled d from profiles'))[0].d, false)
  assert.equal((await pro(D, 'select diagnosis_enabled d from profiles'))[0].d, true)
})

test('messaging: the gate, removal, caps, skipped result and push-delivered answer; no role reaches the new tables', async () => {
  const wo = await newWO('open')
  const a = await confirmedAt(wo, `${Y}-06-15 10:00`)
  const pushed = (owner, w) => svc('select response_pushed($1,$2) ok', [owner, w]).then(r => r[0].ok)
  assert.equal(await pushed(B, wo), false) // another owner's work order
  assert.equal(await pushed(A, wo), true)
  assert.deepEqual((await q(`select distinct status, error_code c from reminders where work_order_id=$1 and audience='professional' and kind='response'`, [wo])), [{ status: 'skipped', c: 'push_delivered' }])
  await due(`appointment_id = $1 and channel = 'sms' and audience = 'customer'`, [a])
  const [r1, r2] = await claim(100).then(r => r.filter(x => x.audience === 'customer' && x.channel === 'sms'))
  const h = s => createHash('sha256').update(s).digest('hex')
  const gate = (id, dest, token = null, caps = [20, 6, 100, 300]) => svc('select code from message_gate($1,$2,$3,$4,$5,$6,$7)', [id, dest, token, ...caps]).then(r => r[0].code)
  const stop = t => svc('select result from unsubscribe($1)', [t]).then(r => r[0].result)
  assert.equal(await gate(r1.id, h('d1'), h('t1')), 'ok')
  assert.equal(await gate(r1.id, h('d1'), h('t1')), 'ok') // a retry keeps the same token
  assert.equal(await gate(randomUUID(), h('d1')), 'not_claimed')
  assert.equal(await gate(r2.id, h('d2'), null, [20, 0, 100, 300]), 'cap_destination')
  assert.equal(await gate(r2.id, h('d3'), null, [20, 1, 100, 300]), 'ok')
  assert.equal(await gate(r2.id, h('d3'), null, [20, 1, 100, 300]), 'cap_destination')
  assert.equal(await gate(r2.id, h('d4'), null, [0, 6, 100, 300]), 'cap_appointment')
  assert.equal(await gate(r2.id, h('d5'), null, [20, 6, 1, 300]), 'cap_owner')
  assert.equal(await gate(r2.id, h('d6'), null, [20, 6, 100, 1]), 'cap_global')
  assert.equal(await stop(h('nope')), 'unknown')
  assert.equal(await stop(h('t1')), 'done')
  assert.equal(await stop(h('t1')), 'already')
  assert.equal(await gate(r1.id, h('d1')), 'blocked')
  assert.equal(await finish(r1.id, 'skipped', 'blocked', null, false), true)
  assert.deepEqual((await q('select status, error_code c, provider_message_id p from reminders where id=$1', [r1.id]))[0], { status: 'skipped', c: 'blocked', p: null })
  for (const t of ['message_optouts', 'unsubscribe_tokens', 'message_key'])
    for (const run of [s => pro(A, s), s => pro(B, s), s => svc(s), s => as('anon', null, s)])
      for (const s of [`select * from ${t}`, `delete from ${t}`, `update ${t} set created_at=now()`]) await denied(run(s), /permission denied/)
  for (const s of ['select unsubscribe(\'x\')', 'select response_pushed(gen_random_uuid(), gen_random_uuid())', 'select message_gate(gen_random_uuid(), \'x\', null, 1,1,1,1)']) {
    await denied(pro(A, s), /permission denied/)
    await denied(as('anon', null, s), /permission denied/)
  }
})

// ---- security review 30.12 ----
const gateOf = (id, dest, caps = [20, 6, 30, 300]) => svc('select code from message_gate($1,$2,null,$3,$4,$5,$6)', [id, h256(dest), ...caps]).then(r => r[0].code)
const counters = () => q(`select coalesce(sum(n),0)::int n from usage_counters where scope like 'msg:%'`).then(r => r[0].n)
// these tests are about claimed messages, and no SMS is claimed at night: the claim runs as if it were daytime, whatever the hour is
const byDay = async (fn) => {
  const body = (await q(`select pg_get_functiondef('public.reminder_is_quiet(timestamptz)'::regprocedure) d`))[0].d
  await raw(`create or replace function public.reminder_is_quiet(t timestamptz) returns boolean language sql stable set search_path = pg_catalog, pg_temp as 'select false'`)
  try { return await fn() } finally { await raw(body) }
}
// a claimed customer SMS of a confirmed visit of its own customer
const claimedSms = async (name) => {
  const c = (await pro(A, `insert into customers (owner_id, full_name, phone, address) values ($1,$2,'0501112222','x') returning id`, [A, name]))[0].id
  const wo = (await pro(A, `insert into work_orders (owner_id, customer_id, title, status) values ($1,$2,'t','open') returning id`, [A, c]))[0].id
  const a = await confirmedAt(wo, `${Y}-06-15 10:00`)
  await raw(`update reminders set status = 'cancelled' where appointment_id <> '${a}' and status in ('pending','sending')`)
  await due(`appointment_id = $1 and channel = 'sms' and audience = 'customer' and kind = 'day_before'`, [a])
  const [r] = (await byDay(() => claim(100))).filter(x => x.audience === 'customer' && x.channel === 'sms')
  return { c, wo, a, id: r.id }
}

test('review B3: a refusal uses up no counter, and the owner cap is asked before the destination cap', async () => {
  const x = await claimedSms('ג1')
  const before = await counters()
  assert.equal(await gateOf(x.id, 'z1', [20, 6, 30, 0]), 'cap_global')
  assert.equal(await gateOf(x.id, 'z1', [20, 0, 1000, 300]), 'cap_destination')
  assert.equal(await gateOf(x.id, 'z1', [20, 0, 0, 300]), 'cap_owner')
  assert.equal(await counters(), before)
  assert.equal(await gateOf(x.id, 'z1', [20, 6, 1000, 3000]), 'ok')
  assert.equal(await counters(), before + 3)
})

test('review B3: a deferred message goes back for 07:00 tomorrow without using an attempt; with the visit before that, it is skipped', async () => {
  const x = await claimedSms('ג2')
  const row = () => q('select status, attempts, error_code c, to_char(send_at at time zone \'Asia/Jerusalem\', \'HH24:MI\') h, send_at > now() later from reminders where id=$1', [x.id]).then(r => r[0])
  assert.equal(await finish(x.id, 'defer', 'cap_global', null, false), true)
  assert.deepEqual(await row(), { status: 'pending', attempts: 0, c: 'cap_global', h: '07:00', later: true })
  await raw(`update reminders set status = 'sending', starts_at = now() + interval '1 hour' where id = '${x.id}'`)
  assert.equal(await finish(x.id, 'defer', 'cap_global', null, false), true)
  assert.equal((await row()).status, 'skipped')
})

test('review B4: the gate reads again what may have changed since the claim', async () => {
  const version = await claimedSms('ג3')
  await move(version.a, await loc(`${Y}-06-16 10:00`))
  assert.equal(await gateOf(version.id, 'v'), 'stale')
  const cancelled = await claimedSms('ג4')
  await cancelAp(cancelled.a)
  await raw(`update reminders set status = 'sending', appointment_version = (select version from appointments where id = '${cancelled.a}') where id = '${cancelled.id}'`) // the same version: only the status is left to refuse it
  assert.equal(await gateOf(cancelled.id, 'v'), 'stale')
  const notice = (await q(`update reminders set status = 'sending' where appointment_id=$1 and kind='cancelled' and audience='customer' and channel='sms' returning id`, [cancelled.a]))[0].id
  assert.equal(await gateOf(notice, 'v'), 'ok') // the message about the cancellation itself
  const gone = await claimedSms('ג5')
  await raw(`update customers set full_name = 'לקוח שנמחק', phone = '-' where id = '${gone.c}'`)
  assert.equal(await gateOf(gone.id, 'v'), 'stale')
})

test('review B1/B4: anonymising cancels the queued messages and keeps the removal; tokens go after 90 days', async () => {
  const x = await claimedSms('ג6')
  assert.equal((await svc('select code from message_gate($1,$2,$3,20,6,1000,3000)', [x.id, h256('gone'), h256('tok-gone')]))[0].code, 'ok')
  assert.equal((await svc('select result from unsubscribe($1)', [h256('tok-gone')]))[0].result, 'done')
  assert.equal((await svc('select anonymise_customer($1,$2) ok', [A, x.c]))[0].ok, true)
  assert.deepEqual(await q(`select distinct status from reminders where work_order_id=$1 and status in ('pending','sending')`, [x.wo]), [])
  assert.equal((await q('select status from reminders where id=$1', [x.id]))[0].status, 'cancelled')
  assert.equal((await q('select count(*)::int n from message_optouts where dest_hash=$1', [h256('gone')]))[0].n, 1)
  await raw(`update unsubscribe_tokens set created_at = now() - interval '91 days' where token_hash = '${h256('tok-gone')}'`)
  await q(`insert into unsubscribe_tokens (token_hash, channel, dest_hash, created_at) values ($1,'sms',$2, now() - interval '89 days')`, [h256('young'), h256('y')])
  await svc('select message_housekeeping()')
  assert.deepEqual((await q('select token_hash t from unsubscribe_tokens where token_hash = any($1)', [[h256('tok-gone'), h256('young')]])).map(r => r.t), [h256('young')])
  await denied(pro(A, 'select message_housekeeping()'), /permission denied/)
  await denied(as('anon', null, 'select message_housekeeping()'), /permission denied/)
})

// ---- the customer's appointment e-mail (20261230110000) ----
const invites = id => q(`select id, audience, channel, appointment_version v, status, error_code c from reminders where appointment_id=$1 and kind='invite' order by appointment_version`, [id])
const calendarOf = id => svc('select * from reminder_calendar($1)', [id])
const mailVisit = async (email) => {
  const c = (await pro(A, `insert into customers (owner_id, full_name, phone, email, address) values ($1,'לקוח יומן','0501112222',$2,'x') returning id`, [A, email]))[0].id
  const wo = (await pro(A, `insert into work_orders (owner_id, customer_id, title, status) values ($1,$2,'t','open') returning id`, [A, c]))[0].id
  const a = await mkAp(wo, { starts_at: await loc(`${Y}-07-15 10:00`) })
  return { c, wo, a: a.id }
}
const claimInvite = async (a) => {
  await raw(`update reminders set status = 'cancelled' where appointment_id <> '${a}' and status in ('pending','sending')`)
  return (await claim(100)).find(x => x.kind === 'invite')
}

test('appointment e-mail: one invite per confirmation, to the customer by e-mail only; a small move sends no second one', async () => {
  const v = await mailVisit('c@example.test')
  assert.deepEqual(await invites(v.a), [])
  await respond(v.a, 'confirmed')
  assert.deepEqual((await invites(v.a)).map(r => [r.audience, r.channel, r.v, r.status]), [['customer', 'email', 2, 'pending']])
  await move(v.a, plus(await loc(`${Y}-07-15 10:00`), 15 * MIN)) // stays confirmed: the 'changed' message carries the new file
  assert.equal((await apRow(v.a)).status, 'confirmed')
  assert.deepEqual((await invites(v.a)).map(r => r.status), ['cancelled'])
})

test('appointment e-mail: the file is handed out for a claimed customer e-mail of the current version only, to the backend only', async () => {
  const v = await mailVisit('c@example.test')
  await respond(v.a, 'confirmed')
  const id = (await invites(v.a))[0].id
  assert.deepEqual(await calendarOf(id), []) // not claimed yet
  const row = await claimInvite(v.a)
  assert.equal(row.destination, 'c@example.test')
  const [f] = await calendarOf(row.id)
  assert.deepEqual([f.appointment_id, f.version, f.duration_minutes > 0], [v.a, 2, true])
  for (const run of [() => pro(A, 'select * from reminder_calendar($1)', [row.id]), () => pro(B, 'select * from reminder_calendar($1)', [row.id]), () => as('anon', null, 'select * from reminder_calendar($1)', [row.id])])
    await denied(run(), /permission denied/)
  assert.equal((await pro(B, 'select id from reminders where id=$1', [row.id])).length, 0) // another professional does not see the row
  assert.equal((await pro(B, 'select email from customers where id=$1', [v.c])).length, 0) // nor the address
  await cancelAp(v.a)
  assert.deepEqual(await calendarOf(row.id), []) // the version moved on
})

test('appointment e-mail: no address means no send, and anonymising removes the address and cancels the queued invite', async () => {
  const none = await mailVisit(null)
  await respond(none.a, 'confirmed')
  assert.equal(await claimInvite(none.a), undefined)
  assert.deepEqual((await invites(none.a)).map(r => [r.status, r.c]), [['skipped', 'no_destination']])
  const gone = await mailVisit('gone@example.test')
  await respond(gone.a, 'confirmed')
  assert.equal((await svc('select anonymise_customer($1,$2) ok', [A, gone.c]))[0].ok, true)
  assert.deepEqual((await invites(gone.a)).map(r => r.status), ['cancelled'])
  assert.equal((await q('select email from customers where id=$1', [gone.c]))[0].email, null)
})

// ---- second review ----
test('review N2: the first key fingerprint is kept; another one is refused; only the job may ask', async () => {
  const check = f => svc('select message_key_check($1) ok', [h256(f)]).then(r => r[0].ok)
  assert.equal(await check('one'), true)
  assert.equal(await check('two'), false)
  assert.equal(await check('one'), true)
  assert.deepEqual((await q('select fingerprint from message_key')).map(r => r.fingerprint), [h256('one')])
  await denied(pro(A, `select message_key_check('${h256('one')}')`), /permission denied/)
  await denied(as('anon', null, `select message_key_check('${h256('one')}')`), /permission denied/)
})

test('review N4: a deferred day_before is skipped when the hours_before is due by then', async () => {
  for (const [name, send, want] of [['ד1', `now() - interval '1 minute'`, 'skipped'], ['ד2', `now() + interval '100 days'`, 'pending']]) {
    const x = await claimedSms(name)
    await raw(`update reminders set send_at = ${send}, status = 'pending' where appointment_id = '${x.a}' and kind = 'hours_before' and audience = 'customer' and channel = 'sms'`)
    assert.equal((await q(`select count(*)::int n from reminders where appointment_id=$1 and kind='hours_before' and audience='customer' and channel='sms' and status='pending'`, [x.a]))[0].n, 1)
    assert.equal(await finish(x.id, 'defer', 'cap_owner', null, false), true)
    assert.equal((await q('select status from reminders where id=$1', [x.id]))[0].status, want)
  }
})

test('appointment e-mail: held by a daily cap it waits for 07:00 like every message, while the visit is still ahead', async () => {
  const v = await mailVisit('later@example.test')
  await respond(v.a, 'confirmed')
  const row = await claimInvite(v.a)
  assert.equal(await finish(row.id, 'defer', 'cap_owner', null, false), true)
  const r = (await q(`select status, to_char(send_at at time zone 'Asia/Jerusalem', 'HH24:MI') t from reminders where id=$1`, [row.id]))[0]
  assert.deepEqual([r.status, r.t], ['pending', '07:00'])
})

test('voice agent: one notification choice, open items in ai_tasks (own rows, versioned, before any profile), monthly voice seconds, anonymisation', async () => {
  const P = '00000000-0000-4000-8000-0000000000e1', N = '00000000-0000-4000-8000-0000000000e2' // N never has a profile
  await db.query('insert into auth.users (id) values ($1), ($2)', [P, N])
  await pro(P, `insert into profiles (id, full_name, notifications) values ($1,'א',false)`, [P])
  await pro(P, 'update profiles set notifications = true where id = $1', [P])
  const [item] = await pro(N, `insert into ai_tasks (owner_id, task_type, input_reference, result, status, expires_at) values ($1,'agent','agent','{"topic":"profile"}'::jsonb,'needs_clarification', now() + interval '1 day') returning id, rev`, [N])
  assert.equal(item.rev, 1)
  assert.equal((await pro(N, 'update ai_tasks set rev = 2 where id = $1 and rev = 1 returning id', [item.id])).length, 1)
  assert.equal((await pro(N, 'update ai_tasks set rev = 3 where id = $1 and rev = 1 returning id', [item.id])).length, 0) // stale version
  assert.equal((await pro(P, 'select id from ai_tasks where id = $1', [item.id])).length, 0) // another professional sees nothing
  assert.equal((await pro(P, `update ai_tasks set status = 'dismissed' where id = $1 returning id`, [item.id])).length, 0)
  await assert.rejects(pro(N, `insert into ai_tasks (owner_id, task_type, input_reference, result, status) values ($1,'agent','a', jsonb_build_object('x', repeat('y', 30000)), 'pending')`, [N]), e => e.code === '23514')
  const add = async (who, n) => (await svc('select voice_seconds($1,$2) n', [who, n]))[0].n
  assert.equal(await add(P, 90), 90)
  assert.equal(await add(P, 10), 100)
  assert.equal(await add(P, -40), 60)
  assert.equal(await add(P, -3600), 0)
  assert.equal(await add(N, 0), 0)
  await assert.rejects(pro(P, 'select voice_seconds($1,$2)', [P, -100]), /permission denied/)
  await assert.rejects(pro(P, 'select * from voice_usage'), /permission denied/)
  const c = (await pro(P, `insert into customers (owner_id, full_name, phone, address) values ($1,'דנה בדיקה','050-000-0000','רחוב 1') returning id`, [P]))[0].id
  const open = async result => (await pro(P, `insert into ai_tasks (owner_id, task_type, input_reference, result, status) values ($1,'agent','a',$2::jsonb,'pending') returning id`, [P, JSON.stringify(result)]))[0].id
  const byId = await open({ customer_id: c }), byPhone = await open({ fields: { customer_phone: '050-000-0000' } }), other = await open({ fields: { customer_name: 'אחר' } })
  const wo = (await pro(P, `insert into work_orders (owner_id, customer_id, title) values ($1,$2,'t') returning id`, [P, c]))[0].id
  const byJob = await open({ action: 'record_note', fields: { text: 'קוד הכניסה' }, work_order_id: wo })
  await svc('select anonymise_customer($1,$2)', [P, c])
  const rows = Object.fromEntries((await db.query('select id, result, status from ai_tasks where owner_id = $1', [P])).rows.map(r => [r.id, r]))
  assert.deepEqual([rows[byId].result, rows[byId].status, rows[byPhone].result], [null, 'dismissed', null])
  assert.equal(rows[other].status, 'pending')
  assert.equal(rows[byJob].result, null)
})

// ---- tester round: one answer for everything that waits ----
const answer = async (wo, decision, parts, snap) => (await svc('select answer_request($1,$2,$3,$4,$5::jsonb,$6::jsonb) ok',
  [A, wo, randomUUID(), decision, J(snap ?? await shown(wo)), J(parts)]))[0].ok
const partsOf = (...xs) => xs.map(([type, r]) => ({ type, id: r.id, version: r.version }))
const mkVisit = async (wo, days = 3, kind = 'work') => (await pro(A, `insert into appointments (owner_id, work_order_id, kind, starts_at)
  values ($1,$2,$3, date_trunc('minute', now()) + $4 * interval '1 day') returning *`, [A, wo, kind, days]))[0]
const statusOf = async (table, id) => (await svc(`select status from ${table} where id=$1`, [id]))[0].status

test('answer_request: everything that waits is approved together, with evidence per part', async () => {
  const wo = await newWO('open')
  const visit = await mkVisit(wo, 3, 'diagnosis')
  const agr = await mkAgr(wo, { total_amount: '100.00', overrun_cap: '50.00' })
  const ch = await mkCh(wo, { additional_amount: '10.00' })
  assert.equal(await answer(wo, 'approved', partsOf(['appointment', visit], ['agreement', agr], ['change_request', ch])), true)
  assert.deepEqual([await statusOf('appointments', visit.id), await statusOf('work_agreements', agr.id), await statusOf('change_requests', ch.id)],
    ['confirmed', 'approved', 'approved'])
  assert.equal((await svc('select count(*)::int n from approvals where work_order_id=$1', [wo]))[0].n, 2)
  assert.equal((await svc('select count(*)::int n from appointment_events where appointment_id=$1', [visit.id]))[0].n, 2)
  assert.equal((await permOf(agr.id)).status, 'approved')
})

test('answer_request: declined declines all; a second answer, a part left out and a changed version record nothing', async () => {
  const wo = await newWO('open')
  const visit = await mkVisit(wo)
  const agr = await mkAgr(wo, { total_amount: '100.00' })
  const both = partsOf(['appointment', visit], ['agreement', agr])
  await assert.rejects(answer(wo, 'approved', partsOf(['agreement', agr])), code('P0001')) // a partial answer
  await assert.rejects(answer(wo, 'approved', partsOf(['appointment', { ...visit, version: 2 }], ['agreement', agr])), code('P0001'))
  await assert.rejects(answer(wo, 'approved', both, { ...(await shown(wo)), agreed_total: '1.00' }), code('P0001'))
  assert.deepEqual([await statusOf('appointments', visit.id), await statusOf('work_agreements', agr.id)], ['proposed', 'pending'])
  assert.equal(await answer(wo, 'rejected', both), true)
  assert.deepEqual([await statusOf('appointments', visit.id), await statusOf('work_agreements', agr.id)], ['declined', 'rejected'])
  await assert.rejects(answer(wo, 'rejected', both), code('P0001'))
  await assert.rejects(answer(wo, 'approved', []), code('P0001'))
  assert.equal((await svc('select count(*)::int n from approvals where work_order_id=$1', [wo]))[0].n, 1)
})

test('answer_request: a failure at a later part rolls back the earlier ones; only the backend role may call it', async () => {
  const wo = await newWO('open')
  const visit = await mkVisit(wo)
  const agr = await mkAgr(wo, { total_amount: '100.00' })
  const both = partsOf(['appointment', visit], ['agreement', agr])
  await db.exec(`create function public.boom() returns trigger language plpgsql as $$ begin raise exception 'boom' using errcode = 'P0001'; end $$;
    create trigger zz_boom before update on public.appointments for each row execute function public.boom()`)
  try { await assert.rejects(answer(wo, 'approved', both), code('P0001')) } finally { await db.exec('drop trigger zz_boom on public.appointments; drop function public.boom()') }
  assert.deepEqual([await statusOf('work_agreements', agr.id), await statusOf('appointments', visit.id)], ['pending', 'proposed'])
  assert.equal((await svc('select count(*)::int n from approvals where work_order_id=$1', [wo]))[0].n, 0)
  await denied(pro(A, 'select answer_request($1,$2,$3,$4,$5::jsonb,$6::jsonb)', [A, wo, randomUUID(), 'approved', '{}', '[]']), /permission denied/)
})

test('customer app: token kind defaults to link; only the service role reads tokens or customer subscriptions; a subscription goes with its token', async () => {
  const c = (await pro(A, `insert into customers (owner_id, full_name, phone, address) values ($1,'ג','050-7','ג') returning id`, [A]))[0].id
  const wo = (await pro(A, `insert into work_orders (owner_id, customer_id, title) values ($1,$2,'ג') returning id`, [A, c]))[0].id
  const tok = async (h, kind) => (await svc(`insert into portal_tokens (owner_id, work_order_id, token_hash, expires_at${kind ? ', kind' : ''})
    values ($1,$2,$3, now() + interval '5 days'${kind ? `, '${kind}'` : ''}) returning id, kind`, [A, wo, h.repeat(64)]))[0]
  assert.equal((await tok('b')).kind, 'link')
  const app = await tok('c', 'app')
  assert.equal(app.kind, 'app')
  await denied(tok('d', 'admin'), /check constraint/)
  const p256dh = 'B'.repeat(87), auth = 'a'.repeat(22), ep = 'https://fcm.googleapis.com/fcm/send/c1234567890'
  const add = (e, k = p256dh) => svc(`insert into customer_push_subscriptions (token_id, endpoint, p256dh, auth) values ($1,$2,$3,$4)`, [app.id, e, k, auth])
  await denied(add('https://evil.example/fcm/send/1234567890'), /check constraint/)
  await denied(add(ep, 'short'), /check constraint/)
  await add(ep)
  await svc(`update customer_push_subscriptions set disabled_at = now() where token_id = $1`, [app.id])
  await denied(svc(`update customer_push_subscriptions set token_id = gen_random_uuid()`), /permission denied/)
  await denied(svc(`delete from customer_push_subscriptions`), /permission denied/)
  for (const [role, uid] of [['anon', null], ['authenticated', A]]) {
    await denied(as(role, uid, `select * from customer_push_subscriptions`), /permission denied/)
    await denied(as(role, uid, `insert into customer_push_subscriptions (token_id, endpoint, p256dh, auth) values ($1,$2,$3,$4)`, [app.id, ep, p256dh, auth]), /permission denied/)
    await denied(as(role, uid, `select kind from portal_tokens`), /permission denied/)
  }
  // turned off, or dead at the push service: the row goes
  const left = async () => (await svc(`select * from customer_push_subscriptions where token_id = $1`, [app.id])).length
  assert.equal(await left(), 0)
  // a revoked token takes its subscription with it (revoke, "remove from this phone", anonymise)
  await add(ep)
  await svc(`update portal_tokens set revoked_at = now() where id = $1`, [app.id])
  assert.equal(await left(), 0)
  await db.query(`update portal_tokens set revoked_at = null where id = $1`, [app.id])
  // a new phone number revokes the job's links in the same write; another change does not
  await add(ep)
  await pro(A, `update customers set address = 'ד' where id = $1`, [c])
  assert.equal(await left(), 1)
  await pro(A, `update customers set phone = '050-8' where id = $1`, [c])
  assert.equal(await left(), 0)
  assert.equal((await svc(`select * from portal_tokens where work_order_id = $1 and revoked_at is null`, [wo])).length, 0)
  await db.query(`update portal_tokens set revoked_at = null where id = $1`, [app.id])
  await add(ep)
  // anonymising ends app tokens like links
  await svc(`select anonymise_customer($1,$2)`, [A, c])
  assert.equal(await left(), 0)
  assert.ok((await svc(`select revoked_at from portal_tokens where id = $1`, [app.id]))[0].revoked_at)
  await db.query(`update portal_tokens set revoked_at = null where id = $1`, [app.id])
  await add(ep)
  await db.query(`delete from portal_tokens where id = $1`, [app.id]) // only the database owner can delete: the subscription goes with it
  assert.equal((await svc(`select * from customer_push_subscriptions where token_id = $1`, [app.id])).length, 0)
})

test('customer sync: invites and members belong to a customer, never to a job or another owner, and everything that ends access ends them', async () => {
  const mkCust = async (owner, phone) => (await pro(owner, `insert into customers (owner_id, full_name, phone, address) values ($1,'ד',$2,'ד') returning id`, [owner, phone]))[0].id
  const c = await mkCust(A, '050-1111111'), other = await mkCust(B, '050-1111111')
  const wo = (await pro(A, `insert into work_orders (owner_id, customer_id, title) values ($1,$2,'ד') returning id`, [A, c]))[0].id
  const tok = async ({ owner = A, kind, job = null, cust = null, member = null }) => (await svc(`insert into portal_tokens (owner_id, work_order_id, customer_id, member_id, kind, token_hash, expires_at)
    values ($1,$2,$3,$4,$5,$6, now() + interval '5 days') returning id`, [owner, job, cust, member, kind, createHash('sha256').update(randomUUID()).digest('hex')]))[0].id
  for (const bad of [{ kind: 'link', cust: c }, { kind: 'app', job: wo, cust: c }, { kind: 'invite', job: wo }, { kind: 'member', job: wo, cust: c }, { kind: 'member' }, { kind: 'link' }, { kind: 'link', job: wo, member: randomUUID() }]) {
    await denied(tok(bad), /check constraint|foreign key/)
  }
  await denied(tok({ kind: 'member', cust: other }), /foreign key/) // another owner's customer
  await denied(tok({ owner: B, kind: 'invite', cust: c }), /foreign key/)
  for (const [role, uid] of [['anon', null], ['authenticated', A]]) {
    await denied(as(role, uid, 'select customer_id from portal_tokens'), /permission denied/)
    await denied(as(role, uid, `update portal_tokens set revoked_at = now()`), /permission denied/)
  }
  await denied(svc('delete from portal_tokens'), /permission denied/)
  const ended = async id => (await svc('select revoked_at from portal_tokens where id=$1', [id]))[0].revoked_at !== null
  const set = async () => {
    const invite = await tok({ kind: 'invite', cust: c }), member = await tok({ kind: 'member', cust: c }), link = await tok({ kind: 'link', job: wo })
    const app = await tok({ kind: 'app', job: wo, member }), own = await tok({ kind: 'app', job: wo })
    return { invite, member, link, app, own }
  }
  // ending a member ends the app tokens it got, and nothing else
  let t = await set()
  await svc('update portal_tokens set revoked_at = now() where id = $1', [t.member])
  assert.deepEqual(await Promise.all([t.member, t.app, t.own, t.link, t.invite].map(ended)), [true, true, false, false, false])
  // a new phone number, then anonymising: invites, members and the jobs' tokens all end
  t = await set()
  await pro(A, `update customers set phone = '050-2222222' where id = $1`, [c])
  assert.deepEqual(await Promise.all(Object.values(t).map(ended)), [true, true, true, true, true])
  t = await set()
  assert.equal((await svc('select anonymise_customer($1,$2) ok', [A, c]))[0].ok, true)
  assert.deepEqual(await Promise.all(Object.values(t).map(ended)), [true, true, true, true, true])
})
