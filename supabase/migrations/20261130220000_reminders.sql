-- P4b round 3 (reminders): a queue of messages (SMS and e-mail, both sides), created by the database in the same transaction
-- as the appointment change, claimed and finished by the backend through two functions only. No destination, name or text is stored:
-- they are read at send time. Sending is a simulation until a provider is chosen (backend setting MESSAGING).

create table public.appointment_reminder_prefs (
  appointment_id uuid primary key,
  owner_id uuid not null,
  work_order_id uuid not null,
  day_before boolean not null default true,
  hours_before integer default 3 check (hours_before between 1 and 23), -- null = off; no row = the defaults
  updated_at timestamptz not null default now(),
  foreign key (appointment_id, work_order_id, owner_id)
    references public.appointments (id, work_order_id, owner_id) on delete restrict
);
create trigger set_updated_at before update on public.appointment_reminder_prefs for each row execute function public.set_updated_at();

create table public.reminders (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  work_order_id uuid not null,
  appointment_id uuid not null,
  appointment_version integer not null check (appointment_version > 0),
  starts_at timestamptz not null, -- the appointment time this row was queued for (copied, so a send can be matched across versions)
  audience text not null check (audience in ('professional','customer')),
  channel text not null check (channel in ('sms','email')),
  kind text not null check (kind in ('day_before','hours_before','changed','cancelled','response')),
  send_at timestamptz not null check (send_at > '-infinity' and send_at < 'infinity'),
  status text not null default 'pending' check (status in ('pending','sending','sent','failed','unknown','cancelled','skipped')),
  attempts integer not null default 0 check (attempts >= 0),
  claimed_at timestamptz,
  finished_at timestamptz,
  provider_message_id text check (provider_message_id is null or length(provider_message_id) <= 200),
  simulated boolean not null default false,
  error_code text check (error_code ~ '^[a-z0-9_]{1,40}$'),
  created_at timestamptz not null default now(),
  foreign key (appointment_id, work_order_id, owner_id)
    references public.appointments (id, work_order_id, owner_id) on delete restrict
);
-- One live row per key: a second writer cannot queue the same message twice.
create unique index reminders_one_live on public.reminders (appointment_id, appointment_version, audience, channel, kind)
  where status <> 'cancelled';
create index on public.reminders (status, send_at);
create index on public.reminders (appointment_id);
create index on public.reminders (owner_id);

-- 1. Israel quiet hours: 21:00 (incl.) to 07:00 (excl.). A time inside moves to 20:00 of the evening before it.
create function public.reminder_is_quiet(t timestamptz) returns boolean language sql stable set search_path = pg_catalog, pg_temp as $$
  select extract(hour from t at time zone 'Asia/Jerusalem') >= 21 or extract(hour from t at time zone 'Asia/Jerusalem') < 7 $$;

create function public.reminder_shift(t timestamptz) returns timestamptz language sql stable set search_path = pg_catalog, pg_temp as $$
  select case
    when extract(hour from t at time zone 'Asia/Jerusalem') >= 21
      then (date_trunc('day', t at time zone 'Asia/Jerusalem') + interval '20 hours') at time zone 'Asia/Jerusalem'
    when extract(hour from t at time zone 'Asia/Jerusalem') < 7
      then (date_trunc('day', t at time zone 'Asia/Jerusalem') - interval '4 hours') at time zone 'Asia/Jerusalem'
    else t end $$;

-- 2. The time reminders of the appointment's current version, under its prefs. Used by both triggers.
create function public.reminders_enqueue_times(p_id uuid) returns void language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
declare
  v_tz constant text := 'Asia/Jerusalem';
  a public.appointments;
  v_day boolean;
  v_hrs integer;
  v_d timestamptz;
  v_h timestamptz;
begin
  -- Serialises with a concurrent change of the appointment, so a stale version is not queued.
  select * into a from public.appointments x where x.id = p_id for share;
  if not found then
    return;
  end if;
  update public.reminders r set status = 'cancelled', finished_at = now()
    where r.appointment_id = a.id and r.status = 'pending' and r.kind in ('day_before', 'hours_before');
  if a.status <> 'confirmed' then
    return;
  end if;
  select p.day_before, p.hours_before into v_day, v_hrs from public.appointment_reminder_prefs p where p.appointment_id = a.id;
  if not found then
    v_day := true;
    v_hrs := 3;
  end if;
  if v_hrs is not null then
    v_h := public.reminder_shift(a.starts_at - make_interval(hours => v_hrs));
  end if;
  if v_day then -- the same wall-clock time the day before, so a clock change does not move it
    v_d := public.reminder_shift(((a.starts_at at time zone v_tz) - interval '1 day') at time zone v_tz);
  end if;
  if v_d <= now() or v_d = v_h then
    v_d := null; -- past, or the same moment as hours_before (which is kept)
  end if;
  if v_h <= now() then
    v_h := null;
  end if;
  -- Not again for the same appointment time once one was (or may have been) sent, whatever the version or the hours setting.
  insert into public.reminders (owner_id, work_order_id, appointment_id, appointment_version, starts_at, audience, channel, kind, send_at)
  select a.owner_id, a.work_order_id, a.id, a.version, a.starts_at, au.v, ch.v, t.kind, t.at
    from (values ('professional'), ('customer')) au(v)
    cross join (values ('sms'), ('email')) ch(v)
    cross join (values ('day_before', v_d), ('hours_before', v_h)) t(kind, at)
    where t.at is not null
      and not exists (select 1 from public.reminders x where x.appointment_id = a.id and x.audience = au.v and x.channel = ch.v
                        and x.kind = t.kind and x.starts_at = a.starts_at and x.status in ('sending', 'sent', 'unknown'))
  on conflict do nothing;
end $$;

-- 3. On every new appointment version (named after appointment_log, so it fires after it).
create function public.appointment_reminders() returns trigger language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
begin
  if tg_op = 'UPDATE' then
    if new.version = old.version then
      return null;
    end if;
    update public.reminders r set status = 'cancelled', finished_at = now()
      where r.appointment_id = new.id and r.status = 'pending' and r.appointment_version < new.version; -- 'sending' rows are left
  end if;
  perform public.reminders_enqueue_times(new.id);
  if tg_op = 'UPDATE' then
    -- the professional's change or cancellation goes to the customer at once; the customer's response to the professional
    insert into public.reminders (owner_id, work_order_id, appointment_id, appointment_version, starts_at, audience, channel, kind, send_at)
    select new.owner_id, new.work_order_id, new.id, new.version, new.starts_at, n.au, ch.v, n.kind, now()
      from (values ('customer', case when new.last_actor = 'professional' then case when new.status = 'cancelled' then 'cancelled' else 'changed' end end),
                   ('professional', case when new.last_actor = 'customer' then 'response' end)) n(au, kind)
      cross join (values ('sms'), ('email')) ch(v)
      where n.kind is not null
    on conflict do nothing;
  end if;
  return null;
end $$;
create trigger appointment_reminders after insert or update on public.appointments
  for each row execute function public.appointment_reminders();

create function public.reminder_prefs_apply() returns trigger language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
begin
  if tg_op = 'UPDATE' and new.day_before is not distinct from old.day_before and new.hours_before is not distinct from old.hours_before then
    return null;
  end if;
  perform public.reminders_enqueue_times(new.appointment_id);
  return null;
end $$;
create trigger reminder_prefs_apply after insert or update on public.appointment_reminder_prefs
  for each row execute function public.reminder_prefs_apply();

-- 4. Claiming. Rows stuck in 'sending' are never sent again (the result is unknown). Every check runs again here.
-- A row that is not to be sent is marked skipped, so the scan always makes progress; the scan is bounded.
create function public.claim_reminders(p_limit integer)
returns table (id uuid, audience text, channel text, kind text, appointment_kind text, appointment_status text, local_starts_at text,
               destination text, business_name text, professional_phone text, customer_name text, attempts integer)
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
#variable_conflict use_column
declare
  v_open constant text[] := array['open','awaiting_customer_approval','awaiting_action','in_progress'];
  v_lim integer := least(greatest(coalesce(p_limit, 1), 1), 100);
  v_quiet boolean := public.reminder_is_quiet(now());
  v_n integer := 0;
  v_time boolean;
  v_dup boolean;
  v_code text;
  v_dest text;
  r record;
begin
  update public.reminders x set status = 'unknown', error_code = 'lost', finished_at = now()
    where x.status = 'sending' and x.claimed_at < now() - interval '10 minutes';
  for r in
    select rm.id, rm.appointment_id, rm.audience, rm.channel, rm.kind, rm.appointment_version, rm.starts_at rm_starts, rm.send_at, rm.attempts,
           a.status a_status, a.version a_version, a.starts_at, a.kind a_kind, wo.status wo_status,
           c.phone c_phone, c.email c_email, c.full_name c_name, p.phone p_phone, nullif(btrim(p.business_name), '') bn,
           p.full_name p_name, case when u.email_confirmed_at is not null then u.email end u_email,
           exists (select 1 from public.appointment_events e where e.appointment_id = a.id and e.actor = 'customer') has_contact
      from public.reminders rm
      join public.appointments a on a.id = rm.appointment_id
      join public.work_orders wo on wo.id = a.work_order_id and wo.owner_id = a.owner_id
      join public.customers c on c.id = wo.customer_id and c.owner_id = wo.owner_id
      join public.profiles p on p.id = a.owner_id
      left join auth.users u on u.id = a.owner_id
      where rm.status = 'pending' and rm.send_at <= now()
        and not (v_quiet and rm.kind in ('day_before', 'hours_before')) -- held until the quiet hours end
      order by rm.send_at, rm.id
      limit 500
      for update of rm skip locked
  loop
    v_time := r.kind in ('day_before', 'hours_before');
    v_dest := case when r.channel = 'sms' then case when r.audience = 'customer' then r.c_phone else r.p_phone end
                   else case when r.audience = 'customer' then r.c_email else r.u_email end end;
    v_dup := v_time and exists (select 1 from public.reminders x where x.id <> r.id and x.appointment_id = r.appointment_id
                                  and x.audience = r.audience and x.channel = r.channel and x.kind = r.kind and x.starts_at = r.rm_starts
                                  and x.status in ('sending', 'sent', 'unknown'));
    v_code := case
      when r.appointment_version <> r.a_version then 'stale'
      when v_time and r.a_status <> 'confirmed' then 'not_confirmed'
      when v_time and r.starts_at <= now() then 'started'
      when v_time and not (r.wo_status = any (v_open)) then 'work_order_closed'
      when v_dup then 'duplicate'
      when r.audience = 'customer' and not v_time and not r.has_contact then 'no_contact' -- nothing to the customer before they answered once
      when r.kind = 'cancelled' and r.starts_at <= now() then 'started'
      when not v_time and r.send_at < now() - interval '12 hours' then 'late'
      when v_dest is null or btrim(v_dest) = '' then 'no_destination'
    end;
    if v_code is not null then
      update public.reminders x set status = 'skipped', error_code = v_code, finished_at = now() where x.id = r.id;
    else
      update public.reminders x set status = 'sending', attempts = x.attempts + 1, claimed_at = now() where x.id = r.id;
      id := r.id;
      audience := r.audience;
      channel := r.channel;
      kind := r.kind;
      appointment_kind := r.a_kind;
      appointment_status := r.a_status;
      local_starts_at := to_char(r.starts_at at time zone 'Asia/Jerusalem', 'DD.MM.YYYY HH24:MI');
      destination := btrim(v_dest);
      business_name := coalesce(r.bn, r.p_name);
      professional_phone := r.p_phone;
      customer_name := r.c_name;
      attempts := r.attempts + 1;
      return next;
      v_n := v_n + 1;
      exit when v_n >= v_lim;
    end if;
  end loop;
end $$;

-- 5. The result. Only from 'sending'. A sure failure is retried with a growing delay, three attempts at most.
create function public.finish_reminder(p_id uuid, p_result text, p_code text, p_provider_id text, p_simulated boolean)
returns boolean language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
declare
  v_att integer;
  v_old boolean;
begin
  if p_result is null or p_result not in ('sent', 'retry', 'failed', 'unknown') then
    raise exception 'unknown result' using errcode = '22023';
  end if;
  select r.attempts into v_att from public.reminders r where r.id = p_id and r.status = 'sending' for update;
  if not found then
    return false;
  end if;
  -- a retry for a version that is no longer current (or already replaced by a newer row) must not come back as pending
  v_old := exists (select 1 from public.reminders r join public.appointments a on a.id = r.appointment_id
                     where r.id = p_id and (a.version <> r.appointment_version or exists (
                       select 1 from public.reminders x where x.appointment_id = r.appointment_id and x.audience = r.audience
                         and x.channel = r.channel and x.kind = r.kind and x.appointment_version > r.appointment_version and x.status <> 'cancelled')));
  if p_result = 'retry' and v_old then
    update public.reminders r set status = 'cancelled', finished_at = now(), error_code = p_code, simulated = coalesce(p_simulated, false) where r.id = p_id;
  elsif p_result = 'retry' and v_att < 3 then
    update public.reminders r set status = 'pending', send_at = now() + make_interval(mins => v_att * 5), claimed_at = null,
           error_code = p_code, simulated = coalesce(p_simulated, false) where r.id = p_id;
  else
    update public.reminders r set
           status = case p_result when 'sent' then 'sent' when 'unknown' then 'unknown' else 'failed' end,
           finished_at = now(),
           provider_message_id = case when p_result = 'sent' then p_provider_id end,
           error_code = case when p_result = 'sent' then null else p_code end,
           simulated = coalesce(p_simulated, false)
      where r.id = p_id;
  end if;
  return true;
end $$;

-- 6. Access. Professionals read their queue and set the prefs of their own appointments; nobody writes the queue directly.
alter table public.appointment_reminder_prefs enable row level security;
alter table public.reminders enable row level security;
create policy own_select on public.appointment_reminder_prefs for select to authenticated using (owner_id = (select auth.uid()));
create policy own_insert on public.appointment_reminder_prefs for insert to authenticated with check (owner_id = (select auth.uid()));
create policy own_update on public.appointment_reminder_prefs for update to authenticated
  using (owner_id = (select auth.uid())) with check (owner_id = (select auth.uid()));
create policy own_select on public.reminders for select to authenticated using (owner_id = (select auth.uid()));

revoke all on public.appointment_reminder_prefs, public.reminders from anon, authenticated, service_role;
grant select on public.appointment_reminder_prefs, public.reminders to authenticated;
grant insert (appointment_id, owner_id, work_order_id, day_before, hours_before) on public.appointment_reminder_prefs to authenticated;
grant update (day_before, hours_before) on public.appointment_reminder_prefs to authenticated;

-- 7. Same closing as the earlier rounds.
revoke all on all tables in schema public from anon;
revoke delete, truncate, references, trigger on all tables in schema public from authenticated, service_role;
revoke all on all sequences in schema public from anon, authenticated, service_role;
revoke execute on all functions in schema public from public, anon, authenticated, service_role;
grant execute on function public.apply_preapproved_change(uuid, uuid, integer) to service_role;
grant execute on function public.claim_reminders(integer) to service_role;
grant execute on function public.finish_reminder(uuid, text, text, text, boolean) to service_role;
