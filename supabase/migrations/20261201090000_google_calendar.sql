-- P4b round 4 (Google Calendar): the professional's connection (an encrypted refresh token, readable by no client role), one-time
-- OAuth states, and a queue of calendar writes created by the database in the same transaction as the appointment change.
-- Our database stays the source of truth: nothing is ever read back from Google. The backend reaches every table through the
-- definer functions below only (service_role has no table privilege), so service_role still has no DELETE anywhere.

create table public.calendar_connections (
  owner_id uuid primary key references public.profiles (id) on delete restrict,
  status text not null default 'active' check (status in ('active', 'needs_reconnect')),
  token_encrypted text not null check (length(token_encrypted) between 20 and 2000), -- Fernet ciphertext, never the token
  calendar_id text check (calendar_id is null or length(calendar_id) between 1 and 300),
  connected_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  last_error text check (last_error ~ '^[a-z0-9_]{1,40}$')
);
create trigger set_updated_at before update on public.calendar_connections for each row execute function public.set_updated_at();

create table public.calendar_oauth_states (
  state_hash text primary key check (state_hash ~ '^[0-9a-f]{64}$'), -- sha256 of the state; the state itself is never stored
  owner_id uuid not null references public.profiles (id) on delete restrict,
  verifier_encrypted text not null check (length(verifier_encrypted) between 20 and 2000),
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  used_at timestamptz
);
create index on public.calendar_oauth_states (owner_id);

create table public.calendar_jobs (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  work_order_id uuid not null,
  appointment_id uuid not null,
  appointment_version integer not null check (appointment_version > 0),
  action text not null check (action in ('upsert', 'delete')),
  status text not null default 'pending' check (status in ('pending', 'running', 'done', 'failed', 'skipped', 'superseded')),
  attempts integer not null default 0 check (attempts >= 0),
  next_attempt_at timestamptz not null default now(),
  claimed_at timestamptz,
  finished_at timestamptz,
  error_code text check (error_code ~ '^[a-z0-9_]{1,40}$'),
  created_at timestamptz not null default now(),
  foreign key (appointment_id, work_order_id, owner_id)
    references public.appointments (id, work_order_id, owner_id) on delete restrict
);
create unique index calendar_jobs_one_pending on public.calendar_jobs (appointment_id) where status = 'pending';
create index on public.calendar_jobs (status, next_attempt_at);
create index on public.calendar_jobs (appointment_id);
create index on public.calendar_jobs (owner_id);

-- 1. Queue one write for an appointment (internal). Only for an owner with a connection (a broken one too: the claim skips the job as
-- 'reconnect', which is what lets a reconnect find what was missed). A newer job replaces the pending one. It must never fail the
-- appointment change: if another writer's pending row appears between the two statements, that row is updated in place.
create function public.calendar_enqueue(p_id uuid, p_action text) returns void language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
declare
  a public.appointments;
begin
  select * into a from public.appointments x where x.id = p_id for share;
  if not found or not exists (select 1 from public.calendar_connections c where c.owner_id = a.owner_id) then
    return;
  end if;
  update public.calendar_jobs j set status = 'superseded', finished_at = now(), error_code = 'stale'
    where j.appointment_id = a.id and j.status = 'pending';
  insert into public.calendar_jobs (owner_id, work_order_id, appointment_id, appointment_version, action)
  values (a.owner_id, a.work_order_id, a.id, a.version, p_action)
  on conflict (appointment_id) where status = 'pending'
  do update set appointment_version = excluded.appointment_version, action = excluded.action, next_attempt_at = now(), attempts = 0, error_code = null;
end $$;

create function public.appointment_sync_calendar() returns trigger language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
begin
  if tg_op = 'UPDATE' and new.version = old.version then
    return null;
  end if;
  perform public.calendar_enqueue(new.id, case when new.status in ('cancelled', 'declined') then 'delete' else 'upsert' end);
  return null;
end $$;
create trigger appointment_sync_calendar after insert or update on public.appointments
  for each row execute function public.appointment_sync_calendar();

-- Upserts for the owner's future appointments that are still alive (bounded). Used on connect and when the calendar was recreated.
create function public.calendar_backfill(p_owner uuid) returns void language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
declare
  r record;
begin
  for r in select x.id from public.appointments x
             where x.owner_id = p_owner and x.starts_at > now() and x.status in ('proposed', 'confirmed', 'change_requested')
             order by x.starts_at, x.id limit 500 loop
    perform public.calendar_enqueue(r.id, 'upsert');
  end loop;
  -- Cancelled or declined while the grant was broken (their delete was skipped as 'reconnect'): delete them now. The connection keeps its
  -- calendar on a reconnect, so this reaches the old events; if the calendar is new (disconnect, recreation) the delete finds nothing, which is success.
  -- Known limit: events written before a full disconnect stay in the old calendar, whose id is not kept.
  for r in select x.id from public.appointments x
             where x.owner_id = p_owner and x.starts_at > now() and x.status in ('cancelled', 'declined')
               and (select j.status || ':' || coalesce(j.error_code, '') from public.calendar_jobs j where j.appointment_id = x.id
                      order by j.created_at desc, j.finished_at desc nulls last limit 1) = 'skipped:reconnect'
             order by x.starts_at, x.id limit 500 loop
    perform public.calendar_enqueue(r.id, 'delete');
  end loop;
end $$;

-- A change of the reminder settings changes the calendar's popups. (A change of the customer's name or phone is NOT followed: known limit.)
create function public.calendar_prefs_sync() returns trigger language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
begin
  if tg_op = 'UPDATE' and new.day_before is not distinct from old.day_before and new.hours_before is not distinct from old.hours_before then
    return null;
  end if;
  if exists (select 1 from public.appointments a where a.id = new.appointment_id and a.status not in ('cancelled', 'declined')) then
    perform public.calendar_enqueue(new.appointment_id, 'upsert');
  end if;
  return null;
end $$;
create trigger calendar_prefs_sync after insert or update on public.appointment_reminder_prefs
  for each row execute function public.calendar_prefs_sync();

-- 2. Connection. Every function below is for the backend (service_role) only.
create function public.save_calendar_connection(p_owner uuid, p_token text, p_calendar_id text) returns boolean
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
begin
  insert into public.calendar_connections (owner_id, token_encrypted, calendar_id) values (p_owner, p_token, p_calendar_id)
  on conflict (owner_id) do update set status = 'active', token_encrypted = excluded.token_encrypted, calendar_id = excluded.calendar_id,
    connected_at = now(), last_error = null;
  perform public.calendar_backfill(p_owner);
  return true;
end $$;

create function public.get_calendar_connection(p_owner uuid) returns table (status text, token_encrypted text, calendar_id text)
language sql stable security definer set search_path = pg_catalog, pg_temp as $$
  select c.status, c.token_encrypted, c.calendar_id from public.calendar_connections c where c.owner_id = p_owner $$;

-- null arguments keep the current value. needs_reconnect skips the owner's pending jobs; a new calendar id queues everything again.
create function public.set_calendar_state(p_owner uuid, p_calendar_id text, p_status text, p_code text, p_token text) returns boolean
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
declare
  v_cal text;
  v_status text;
begin
  if p_status is not null and p_status not in ('active', 'needs_reconnect') then
    raise exception 'unknown status' using errcode = '22023';
  end if;
  select c.calendar_id into v_cal from public.calendar_connections c where c.owner_id = p_owner for update;
  if not found then
    return false;
  end if;
  update public.calendar_connections c set calendar_id = coalesce(p_calendar_id, c.calendar_id), status = coalesce(p_status, c.status),
    token_encrypted = coalesce(p_token, c.token_encrypted),
    last_error = case when p_status = 'active' then null when p_code is not null then p_code else c.last_error end
    where c.owner_id = p_owner returning c.status into v_status;
  if v_status = 'needs_reconnect' then
    update public.calendar_jobs j set status = 'skipped', finished_at = now(), error_code = 'reconnect' where j.owner_id = p_owner and j.status = 'pending';
  elsif p_calendar_id is not null and p_calendar_id is distinct from v_cal then
    perform public.calendar_backfill(p_owner);
  end if;
  return true;
end $$;

-- Removes the token for good and drops what was waiting. Events already in the calendar stay.
create function public.disconnect_calendar(p_owner uuid) returns boolean language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
declare
  v_n integer;
begin
  delete from public.calendar_connections c where c.owner_id = p_owner;
  get diagnostics v_n = row_count;
  update public.calendar_jobs j set status = 'skipped', finished_at = now(), error_code = 'disconnected' where j.owner_id = p_owner and j.status = 'pending';
  delete from public.calendar_oauth_states s where s.owner_id = p_owner;
  return v_n > 0;
end $$;

-- 3. One-time states. At most 4 live states per owner; the used and expired ones are removed on every new one.
create function public.create_calendar_state(p_hash text, p_owner uuid, p_verifier text) returns boolean
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
begin
  delete from public.calendar_oauth_states s where s.owner_id = p_owner and (s.expires_at <= now() or s.used_at is not null);
  delete from public.calendar_oauth_states s where s.owner_id = p_owner and s.state_hash in
    (select x.state_hash from public.calendar_oauth_states x where x.owner_id = p_owner order by x.created_at desc, x.state_hash offset 3); -- 3 kept + the new one = 4 live
  insert into public.calendar_oauth_states (state_hash, owner_id, verifier_encrypted, expires_at) values (p_hash, p_owner, p_verifier, now() + interval '10 minutes');
  return true;
end $$;

-- Returns the verifier once, to the owner the state was made for, before it expires. No row: unknown, used, expired or foreign.
create function public.consume_calendar_state(p_hash text, p_owner uuid) returns table (verifier_encrypted text)
language sql security definer set search_path = pg_catalog, pg_temp as $$
  update public.calendar_oauth_states s set used_at = now()
    where s.state_hash = p_hash and s.owner_id = p_owner and s.used_at is null and s.expires_at > now()
    returning s.verifier_encrypted $$;

-- 4. Claiming. Every check runs again here. A job that is not to run is marked, so the scan always makes progress.
-- A running job stuck for 15 minutes goes back to pending (Google writes are idempotent: the event id is derived from the appointment).
-- Invariant with the worker: a run starts no new job after 4 minutes and one job lasts about a minute at most, so a live job is never reclaimed.
create function public.claim_calendar_jobs(p_limit integer)
returns table (id uuid, action text, attempts integer, owner_id uuid, appointment_id uuid, appointment_version integer, appointment_kind text,
               appointment_status text, starts_at timestamptz, duration_minutes integer, location text, customer_name text, customer_phone text,
               day_before boolean, hours_before integer, calendar_id text, token_encrypted text)
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
#variable_conflict use_column
declare
  v_lim integer := least(greatest(coalesce(p_limit, 1), 1), 100);
  v_n integer := 0;
  v_code text;
  v_to text;
  r record;
begin
  for r in select j.id, j.appointment_id, j.appointment_version, j.attempts, a.version a_version
             from public.calendar_jobs j join public.appointments a on a.id = j.appointment_id
             where j.status = 'running' and j.claimed_at < now() - interval '15 minutes' for update of j skip locked loop
    if r.appointment_version <> r.a_version or exists (select 1 from public.calendar_jobs y where y.appointment_id = r.appointment_id and y.status = 'pending') then
      update public.calendar_jobs x set status = 'superseded', finished_at = now(), error_code = 'stale' where x.id = r.id;
    elsif r.attempts >= 5 then
      update public.calendar_jobs x set status = 'failed', finished_at = now(), error_code = 'lost' where x.id = r.id;
    else
      update public.calendar_jobs x set status = 'pending', claimed_at = null, next_attempt_at = now(), error_code = 'lost' where x.id = r.id;
    end if;
  end loop;
  for r in
    select j.id, j.appointment_id, j.appointment_version, j.action, j.attempts, j.owner_id, a.version a_version, a.status a_status, a.kind a_kind,
           a.starts_at, a.duration_minutes, a.location, c.full_name c_name, c.phone c_phone,
           coalesce(p.day_before, true) day_b, case when p.appointment_id is null then 3 else p.hours_before end hrs,
           cc.status cc_status, cc.calendar_id cc_cal, cc.token_encrypted cc_tok
      from public.calendar_jobs j
      join public.appointments a on a.id = j.appointment_id
      join public.work_orders wo on wo.id = a.work_order_id and wo.owner_id = a.owner_id
      join public.customers c on c.id = wo.customer_id and c.owner_id = wo.owner_id
      left join public.appointment_reminder_prefs p on p.appointment_id = a.id
      left join public.calendar_connections cc on cc.owner_id = j.owner_id
      where j.status = 'pending' and j.next_attempt_at <= now()
        and not exists (select 1 from public.calendar_jobs y where y.appointment_id = j.appointment_id and y.status = 'running') -- one at a time per appointment
      order by j.next_attempt_at, j.id
      limit 200
      for update of j skip locked
  loop
    v_code := case
      when r.appointment_version <> r.a_version then 'stale'
      when r.cc_status is null then 'no_connection'
      when r.cc_status <> 'active' then 'reconnect'
      when r.cc_cal is null then 'no_calendar'
    end;
    if v_code is not null then
      v_to := case when v_code = 'stale' then 'superseded' else 'skipped' end;
      update public.calendar_jobs x set status = v_to, error_code = v_code, finished_at = now() where x.id = r.id;
    else
      update public.calendar_jobs x set status = 'running', attempts = x.attempts + 1, claimed_at = now() where x.id = r.id;
      id := r.id;
      action := r.action;
      attempts := r.attempts + 1;
      owner_id := r.owner_id;
      appointment_id := r.appointment_id;
      appointment_version := r.appointment_version;
      appointment_kind := r.a_kind;
      appointment_status := r.a_status;
      starts_at := r.starts_at;
      duration_minutes := r.duration_minutes;
      location := r.location;
      customer_name := r.c_name;
      customer_phone := r.c_phone;
      day_before := r.day_b;
      hours_before := r.hrs;
      calendar_id := r.cc_cal;
      token_encrypted := r.cc_tok;
      return next;
      v_n := v_n + 1;
      exit when v_n >= v_lim;
    end if;
  end loop;
end $$;

-- 5. The result, only from 'running'. A sure failure is retried with a growing delay (2, 4, 8, 16 minutes), five attempts at most.
-- A retry for a version that moved on, or while a newer job waits, is superseded and never comes back as pending.
create function public.finish_calendar_job(p_id uuid, p_result text, p_code text) returns boolean
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
declare
  v_att integer;
  v_old boolean;
begin
  if p_result is null or p_result not in ('done', 'retry', 'failed', 'skipped') then
    raise exception 'unknown result' using errcode = '22023';
  end if;
  select j.attempts into v_att from public.calendar_jobs j where j.id = p_id and j.status = 'running' for update;
  if not found then
    return false;
  end if;
  v_old := exists (select 1 from public.calendar_jobs j join public.appointments a on a.id = j.appointment_id
                     where j.id = p_id and (a.version <> j.appointment_version or exists (
                       select 1 from public.calendar_jobs y where y.appointment_id = j.appointment_id and y.status = 'pending')));
  if p_result = 'retry' and v_old then
    update public.calendar_jobs j set status = 'superseded', finished_at = now(), error_code = 'stale' where j.id = p_id;
  elsif p_result = 'retry' and v_att < 5 then
    update public.calendar_jobs j set status = 'pending', claimed_at = null, next_attempt_at = now() + make_interval(mins => power(2, v_att)::integer),
           error_code = p_code where j.id = p_id;
  else
    update public.calendar_jobs j set status = case p_result when 'done' then 'done' when 'skipped' then 'skipped' else 'failed' end,
           finished_at = now(), error_code = case when p_result = 'done' then null else p_code end where j.id = p_id;
  end if;
  return true;
end $$;

-- 6. Access. A professional reads their own connection state (never the token) and their own jobs; nobody writes directly.
alter table public.calendar_connections enable row level security;
alter table public.calendar_oauth_states enable row level security;
alter table public.calendar_jobs enable row level security;
create policy own_select on public.calendar_connections for select to authenticated using (owner_id = (select auth.uid()));
create policy own_select on public.calendar_jobs for select to authenticated using (owner_id = (select auth.uid()));

revoke all on public.calendar_connections, public.calendar_oauth_states, public.calendar_jobs from anon, authenticated, service_role;
grant select (owner_id, status, connected_at, last_error) on public.calendar_connections to authenticated;
grant select on public.calendar_jobs to authenticated;

-- 7. Same closing as the earlier rounds.
revoke all on all tables in schema public from anon;
revoke delete, truncate, references, trigger on all tables in schema public from authenticated, service_role;
revoke all on all sequences in schema public from anon, authenticated, service_role;
revoke execute on all functions in schema public from public, anon, authenticated, service_role;
grant execute on function public.apply_preapproved_change(uuid, uuid, integer) to service_role;
grant execute on function public.claim_reminders(integer) to service_role;
grant execute on function public.finish_reminder(uuid, text, text, text, boolean) to service_role;
grant execute on function public.create_calendar_state(text, uuid, text) to service_role;
grant execute on function public.consume_calendar_state(text, uuid) to service_role;
grant execute on function public.save_calendar_connection(uuid, text, text) to service_role;
grant execute on function public.get_calendar_connection(uuid) to service_role;
grant execute on function public.set_calendar_state(uuid, text, text, text, text) to service_role;
grant execute on function public.disconnect_calendar(uuid) to service_role;
grant execute on function public.claim_calendar_jobs(integer) to service_role;
grant execute on function public.finish_calendar_job(uuid, text, text) to service_role;
