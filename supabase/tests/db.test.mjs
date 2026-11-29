// Applies the real migrations to an embedded Postgres and attacks them as each role.
// shortcut: auth/storage are minimal stubs, rerun against a real Supabase project once one is available.
import { test, before } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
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
const decide = (id, version, decision = 'approved') =>
  svc(`insert into approvals (owner_id, work_order_id, change_request_id, approval_type, decision, customer_identity_reference, request_version)
    values ($1,$2,$3,'change_request',$4,'token-1',$5)`, [A, woA, id, decision, version])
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
  await denied(pro(A, `update work_orders set owner_id=$1 where id=$2`, [B, woA]), /row-level security|foreign key/)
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

test('approval binds to the exact version, and editing voids it', async () => {
  const id = await newChange(50)
  await decide(id, 1)
  assert.deepEqual(await change(id), { status: 'approved', version: 1 })
  await denied(decide(id, 1), /not awaiting/)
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
  await denied(svc(`insert into approvals (owner_id, work_order_id, change_request_id, approval_type, decision, customer_identity_reference, request_version) values ($1,$2,$3,'change_request','approved','t',1)`, [B, woB, id]), /foreign key/)
  assert.equal((await change(id)).status, 'pending')
})

test('a new approved agreement supersedes the old one', async () => {
  const approve = (id, v) => svc(`insert into approvals (owner_id, work_order_id, agreement_id, approval_type, decision, customer_identity_reference, request_version) values ($1,$2,$3,'agreement','approved','t',$4)`, [A, woA, id, v])
  const [{ id: v1 }] = await pro(A, 'select id from work_agreements where work_order_id=$1', [woA])
  await approve(v1, 1)
  await denied(pro(A, 'update work_agreements set total_amount=1 where id=$1', [v1]), /frozen/)
  const [{ id: v2 }] = await pro(A, `insert into work_agreements (owner_id, work_order_id, total_amount, terms, version, status) values ($1,$2,500,'חדש',2,'pending') returning id`, [A, woA])
  await approve(v2, 2)
  assert.deepEqual((await pro(A, 'select status from work_agreements where work_order_id=$1 order by version', [woA])).map(r => r.status), ['superseded', 'approved'])
})

test('pre-approved cap is cumulative and released by edits', async () => {
  const [{ id: p }] = await pro(A, 'select id from permissions where work_order_id=$1', [woA])
  const apply = async (c, v = 1) => (await svc('select apply_preapproved_change($1,$2,$3) ok', [c, p, v]))[0].ok
  const c1 = await newChange(200, 'draft')
  assert.equal(await apply(c1), false) // customer has not approved the permission yet
  await svc(`insert into approvals (owner_id, work_order_id, permission_id, approval_type, decision, customer_identity_reference, request_version) values ($1,$2,$3,'permission','approved','t',1)`, [A, woA, p])
  assert.equal(await apply(c1), true)
  const c2 = await newChange(150, 'draft')
  assert.equal(await apply(c2), false) // 200 + 150 > 300
  const c3 = await newChange(100, 'draft')
  assert.equal(await apply(c3), true) // exactly 300
  await pro(A, 'update change_requests set additional_amount=50 where id=$1', [c1])
  assert.deepEqual(await change(c1), { status: 'draft', version: 2 })
  assert.equal(await apply(c2), true) // 100 + 150, after c1 was released
  await denied(apply(c1, 1), /applicable state/) // stale version
  await pro(A, `update permissions set status='revoked' where id=$1`, [p])
  assert.equal(await apply(c1, 2), false)
})

test('expired permission is refused', async () => {
  const [{ id: p }] = await pro(A, `insert into permissions (owner_id, work_order_id, maximum_amount, permitted_scope, valid_until, status) values ($1,$2,100,'x',now() - interval '1 day','pending') returning id`, [A, woA])
  await svc(`insert into approvals (owner_id, work_order_id, permission_id, approval_type, decision, customer_identity_reference, request_version) values ($1,$2,$3,'permission','approved','t',1)`, [A, woA, p])
  const c = await newChange(1, 'draft')
  assert.equal((await svc('select apply_preapproved_change($1,$2,1) ok', [c, p]))[0].ok, false)
})

test('storage is private per owner and work order', async () => {
  assert.equal((await db.query(`select public from storage.buckets`)).rows[0].public, false)
  const put = (uid, name) => pro(uid, `insert into storage.objects (bucket_id, name) values ('work-files',$1)`, [name])
  await put(A, `${A}/${woA}/f1`)
  await denied(put(B, `${A}/${woA}/f2`), /row-level security/)
  await denied(put(B, `${B}/${woA}/f2`), /row-level security/)
  assert.equal((await pro(B, 'select * from storage.objects')).length, 0)
  assert.equal((await as('anon', null, 'select * from storage.objects')).length, 0)
})
