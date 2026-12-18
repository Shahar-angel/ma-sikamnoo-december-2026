-- Owner notes 18.12.2026: (1) per-item "seen" for home's "חדש מהלקוחות", (2) Web Push subscriptions, (3) diagnosis visits are off for a new profile.

-- 1. One row per news item the professional opened (or dismissed). Owner-only, written by the professional with the user's own JWT.
-- event_id has no foreign key on purpose: work_events is append-only and a purge must never be blocked by a bookkeeping row.
create table public.news_seen (
  owner_id uuid not null references auth.users (id) on delete cascade,
  event_id uuid not null,
  seen_at timestamptz not null default now(),
  primary key (owner_id, event_id)
);
alter table public.news_seen enable row level security;
create policy own_select on public.news_seen for select to authenticated using (owner_id = (select auth.uid()));
create policy own_insert on public.news_seen for insert to authenticated with check (
  owner_id = (select auth.uid())
  and exists (select 1 from public.work_events e where e.id = event_id and e.owner_id = (select auth.uid())));
revoke all on public.news_seen from anon, authenticated, service_role;
grant select, insert (owner_id, event_id) on public.news_seen to authenticated;

-- 2. Web Push: one row per browser the professional turned notifications on in. Nothing is ever deleted (like every table here): turning it off, or a 404/410 from the push service, sets disabled_at.
-- endpoint_hash (sha256 hex of the endpoint) is how a row is found, so no URL is ever put in a filter. The backend (service role) sends, and may take a device over when
-- another account signs in on the same browser (owner_id, keys, disabled_at).
create table public.push_subscriptions (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references auth.users (id) on delete cascade,
  endpoint text not null check (length(endpoint) between 20 and 500 and endpoint like 'https://%'),
  endpoint_hash text not null unique check (endpoint_hash ~ '^[0-9a-f]{64}$'),
  p256dh text not null check (length(p256dh) between 80 and 100),
  auth text not null check (length(auth) between 20 and 30),
  disabled_at timestamptz,
  created_at timestamptz not null default now()
);
create index on public.push_subscriptions (owner_id);
alter table public.push_subscriptions enable row level security;
create policy own_select on public.push_subscriptions for select to authenticated using (owner_id = (select auth.uid()));
create policy own_insert on public.push_subscriptions for insert to authenticated with check (owner_id = (select auth.uid()));
create policy own_update on public.push_subscriptions for update to authenticated using (owner_id = (select auth.uid())) with check (owner_id = (select auth.uid()));
revoke all on public.push_subscriptions from anon, authenticated, service_role;
grant select on public.push_subscriptions to authenticated, service_role;
grant insert (owner_id, endpoint, endpoint_hash, p256dh, auth) on public.push_subscriptions to authenticated;
grant update (disabled_at) on public.push_subscriptions to authenticated;
grant update (owner_id, p256dh, auth, disabled_at) on public.push_subscriptions to service_role;

-- 3. A profile that never chose starts with diagnosis visits off. Saved choices stay as they are.
alter table public.profiles alter column diagnosis_enabled set default false;
