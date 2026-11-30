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
  assert.equal(n.rows[0].n, 13)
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
