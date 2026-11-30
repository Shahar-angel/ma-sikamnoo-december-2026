// Applies the real migrations to an embedded Postgres and attacks them as each role.
// shortcut: auth/storage are minimal stubs, rerun against a real Supabase project once one is available.
import { test, before } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { randomUUID } from 'node:crypto'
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
    create table auth.users (id uuid primary key, email text);
    create function auth.uid() returns uuid language sql stable as $$ select nullif(current_setting('request.uid', true),'')::uuid $$;
    grant usage on schema auth, storage to authenticated, service_role, anon;
    create table storage.buckets (id text primary key, name text, public boolean, file_size_limit bigint, allowed_mime_types text[]);
    create table storage.objects (id uuid primary key default gen_random_uuid(), bucket_id text, name text);
    alter table storage.objects enable row level security;
    grant select, insert on storage.objects to authenticated, anon;
    create function storage.foldername(name text) returns text[] language sql immutable as $$
      select (string_to_array(name,'/'))[1:cardinality(string_to_array(name,'/'))-1] $$;
    insert into auth.users values ('${A}','dev@example.test'), ('${B}','b@example.test');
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
  assert.equal(n.rows[0].n, 16)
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

test('positive path: every normal professional action still works', async () => {
  await pro(A, `update profiles set full_name='ישראל', phone='1', business_name='ב' where id=$1`, [A])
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

test('anon and authenticated can execute no public function; service_role only apply_preapproved_change', async () => {
  const q = role => db.query(
    `select p.proname from pg_proc p where p.pronamespace = 'public'::regnamespace and has_function_privilege('${role}', p.oid, 'EXECUTE') order by 1`)
  assert.ok((await db.query(`select 1 from pg_proc where pronamespace = 'public'::regnamespace`)).rows.length > 5)
  assert.deepEqual((await q('anon')).rows, [])
  assert.deepEqual((await q('authenticated')).rows, [])
  assert.deepEqual((await q('service_role')).rows.map(r => r.proname), ['apply_preapproved_change'])
  await assert.rejects(pro(A, 'select public.set_updated_at()'), /permission denied/)
})

// ---- P4b round 1: money ----
const ins = async (table, obj) => {
  const ks = Object.keys(obj)
  return (await pro(A, `insert into ${table} (${ks.join(',')}) values (${ks.map((_, i) => `$${i + 1}`).join(',')}) returning *`, ks.map(k => obj[k])))[0]
}
const J = JSON.stringify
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

test('no client-executable function after round 1', async () => {
  assert.deepEqual((await db.query(`select p.proname from pg_proc p where p.pronamespace='public'::regnamespace
    and (has_function_privilege('authenticated', p.oid, 'EXECUTE') or has_function_privilege('anon', p.oid, 'EXECUTE')
      or (has_function_privilege('service_role', p.oid, 'EXECUTE') and p.proname <> 'apply_preapproved_change'))`)).rows, [])
  await denied(pro(A, 'select public.money_rules()'), /permission denied/)
})

test('default privileges: no client function, service_role only the RPC, no delete/truncate, anon has no table access', async () => {
  const fn = async role => (await db.query(`select p.proname from pg_proc p where p.pronamespace='public'::regnamespace
    and has_function_privilege('${role}', p.oid, 'EXECUTE') order by 1`)).rows.map(r => r.proname)
  assert.deepEqual(await fn('anon'), [])
  assert.deepEqual(await fn('authenticated'), [])
  assert.deepEqual(await fn('service_role'), ['apply_preapproved_change'])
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
