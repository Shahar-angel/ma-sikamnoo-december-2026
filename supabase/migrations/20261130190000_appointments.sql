-- P4b round 2 (appointments): a visit or a work slot per work order, customer approval bound to a version,
-- a delay of up to 30 minutes from the last time the customer confirmed (cumulative), a complete history.
-- The state machine lives in the database: a professional cannot confirm for the customer, the portal cannot move the time.

create table public.appointments (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  work_order_id uuid not null,
  kind text not null check (kind in ('diagnosis','work')),
  starts_at timestamptz not null check (starts_at > '-infinity' and starts_at < 'infinity'),
  duration_minutes integer not null default 60 check (duration_minutes between 15 and 720),
  location text, -- copied from the work order (else the customer) when created; never client-written
  note text check (note is null or length(btrim(note, E' \t\r\n')) between 1 and 300),
  -- A visit fee (diagnosis only). It is shown to the customer and is never part of an agreed total.
  net_amount numeric(12,2) check (net_amount > 0 and net_amount <> 'NaN'),
  add_vat boolean not null default false,
  vat_rate numeric(5,2) check (vat_rate between 0 and 100), -- read from app_settings when created, never moves
  fee_total numeric(12,2),
  status text not null default 'proposed' check (status in ('proposed','confirmed','declined','change_requested','cancelled')),
  version integer not null default 1 check (version > 0),
  confirmed_starts_at timestamptz check (confirmed_starts_at > '-infinity' and confirmed_starts_at < 'infinity'),
  requested_starts_at timestamptz check (requested_starts_at > '-infinity' and requested_starts_at < 'infinity'),
  response_note text check (response_note is null or length(btrim(response_note, E' \t\r\n')) between 1 and 500),
  responded_by text, -- portal_tokens.id of the link the customer used
  last_actor text not null default 'professional' check (last_actor in ('professional','customer')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (id, work_order_id, owner_id),
  foreign key (work_order_id, owner_id) references public.work_orders (id, owner_id) on delete restrict,
  check (kind = 'diagnosis' or (net_amount is null and not add_vat)),
  check (net_amount is not null or not add_vat),
  check ((status = 'confirmed') = (confirmed_starts_at is not null))
);
create index on public.appointments (owner_id, starts_at, id);
create index on public.appointments (work_order_id, owner_id);
create trigger set_updated_at before update on public.appointments for each row execute function public.set_updated_at();

create table public.appointment_events (
  id uuid primary key default gen_random_uuid(),
  appointment_id uuid not null,
  owner_id uuid not null,
  work_order_id uuid not null,
  version integer not null,
  actor text not null check (actor in ('professional','customer')),
  action text not null check (action in ('created','rescheduled','delayed','cancelled','confirmed','declined','change_requested')),
  starts_at timestamptz not null,
  previous_starts_at timestamptz,
  note text,
  customer_identity_reference text,
  snapshot jsonb not null,
  created_at timestamptz not null default now(),
  unique (appointment_id, version),
  foreign key (appointment_id, work_order_id, owner_id)
    references public.appointments (id, work_order_id, owner_id) on delete restrict
);
create index on public.appointment_events (owner_id);
create trigger append_only before update or delete on public.appointment_events
  for each row execute function public.reject_mutation();

-- 1. The rules, for every role. Fires before set_updated_at (alphabetical order).
create function public.appointment_rules() returns trigger language plpgsql set search_path = '' as $$
declare
  v_pro boolean := current_user = 'authenticated';
  v_open constant text[] := array['open','awaiting_customer_approval','awaiting_action','in_progress'];
  v_wo text;
  v_addr text;
  v_rate numeric(5,2);
begin
  if tg_op = 'INSERT' then
    -- Shared lock: a work order cannot be completed between this check and the insert. Not found: the foreign key answers.
    select o.status, coalesce(nullif(btrim(o.address), ''), c.address) into v_wo, v_addr
      from public.work_orders o join public.customers c on c.id = o.customer_id and c.owner_id = o.owner_id
      where o.id = new.work_order_id and o.owner_id = new.owner_id for share of o;
    if found and not (v_wo = any (v_open)) then
      raise exception 'the work order is not open for appointments' using errcode = 'P0001';
    end if;
    if new.starts_at <= now() or new.starts_at > now() + interval '2 years' or date_trunc('minute', new.starts_at) <> new.starts_at then
      raise exception 'the time must be a whole minute in the future, within 2 years' using errcode = '23514';
    end if;
    new.location := v_addr;
    new.status := 'proposed';
    new.version := 1;
    new.last_actor := 'professional';
    new.confirmed_starts_at := null;
    new.requested_starts_at := null;
    new.response_note := null;
    new.responded_by := null;
    new.vat_rate := null;
    new.fee_total := null;
    if new.net_amount is not null and new.kind = 'diagnosis' then
      if new.add_vat then
        select s.vat_rate into v_rate from public.app_settings s;
        if v_rate is null then
          raise exception 'the VAT rate is not configured' using errcode = 'P0001';
        end if;
        new.vat_rate := v_rate;
      end if;
      new.fee_total := new.net_amount + round(new.net_amount * coalesce(v_rate, 0) / 100, 2);
    end if;
    return new;
  end if;

  -- UPDATE. Only the columns below can differ; everything else (fee, location, kind, note, links) is frozen.
  if (to_jsonb(new) - 'starts_at' - 'status' - 'version' - 'confirmed_starts_at' - 'requested_starts_at' - 'response_note'
        - 'responded_by' - 'last_actor' - 'updated_at')
     is distinct from (to_jsonb(old) - 'starts_at' - 'status' - 'version' - 'confirmed_starts_at' - 'requested_starts_at'
        - 'response_note' - 'responded_by' - 'last_actor' - 'updated_at') then
    raise exception 'appointment columns are immutable' using errcode = '42501';
  end if;
  new.version := old.version;
  new.last_actor := old.last_actor;
  new.confirmed_starts_at := old.confirmed_starts_at;
  if v_pro then
    new.requested_starts_at := old.requested_starts_at;
    new.response_note := old.response_note;
    new.responded_by := old.responded_by;
  elsif new.starts_at is distinct from old.starts_at then
    raise exception 'the portal cannot move an appointment' using errcode = '42501';
  end if;
  if (new.starts_at, new.status, new.requested_starts_at, new.response_note, new.responded_by)
     is not distinct from (old.starts_at, old.status, old.requested_starts_at, old.response_note, old.responded_by) then
    return new; -- nothing changed: no new version
  end if;
  if old.status = 'cancelled' then
    raise exception 'a cancelled appointment is final' using errcode = '42501';
  end if;

  if v_pro and new.status is distinct from old.status then
    -- the only status a professional can set is cancelled, on its own
    if new.status <> 'cancelled' or new.starts_at is distinct from old.starts_at then
      raise exception 'only the customer can respond to an appointment' using errcode = '42501';
    end if;
    new.confirmed_starts_at := null;
    new.version := old.version + 1;
    new.last_actor := 'professional';
    return new;
  end if;

  -- A work order that is finished takes no reschedules and no responses (cancel stays possible, above).
  select o.status into v_wo from public.work_orders o where o.id = new.work_order_id and o.owner_id = new.owner_id for share;
  if v_wo is null or not (v_wo = any (v_open)) then
    raise exception 'the work order is not open for appointments' using errcode = 'P0001';
  end if;

  if v_pro then
    -- reschedule. A delay stays confirmed only within 30 minutes of the time the customer confirmed, however many steps it took.
    if new.starts_at <= now() or new.starts_at > now() + interval '2 years' or date_trunc('minute', new.starts_at) <> new.starts_at then
      raise exception 'the time must be a whole minute in the future, within 2 years' using errcode = '23514';
    end if;
    new.version := old.version + 1;
    new.last_actor := 'professional';
    if old.status = 'confirmed' and new.starts_at >= old.confirmed_starts_at
       and new.starts_at <= old.confirmed_starts_at + interval '30 minutes' then
      new.status := 'confirmed';
    else
      new.status := 'proposed';
      new.confirmed_starts_at := null;
      new.requested_starts_at := null;
      new.response_note := null;
      new.responded_by := null;
    end if;
    return new;
  end if;

  -- the customer portal: a response to the version shown
  if new.status is not distinct from old.status
     or not ((old.status = 'proposed' and new.status in ('confirmed','declined','change_requested'))
          or (old.status = 'confirmed' and new.status in ('declined','change_requested'))) then
    raise exception 'this response is not allowed in the current state' using errcode = '42501';
  end if;
  if old.starts_at <= now() then
    raise exception 'the appointment has already started' using errcode = 'P0001';
  end if;
  if new.responded_by is null or btrim(new.responded_by) = '' then
    raise exception 'a response needs the portal link it came from' using errcode = '23514';
  end if;
  if new.requested_starts_at is not null
     and (new.status <> 'change_requested' or new.requested_starts_at <= now() or new.requested_starts_at > now() + interval '2 years'
          or date_trunc('minute', new.requested_starts_at) <> new.requested_starts_at) then
    raise exception 'invalid requested time' using errcode = '23514';
  end if;
  if new.status = 'change_requested' and new.requested_starts_at is null and new.response_note is null then
    raise exception 'a request for another time needs a time or a note' using errcode = '23514';
  end if;
  new.confirmed_starts_at := case when new.status = 'confirmed' then old.starts_at end;
  new.version := old.version + 1;
  new.last_actor := 'customer';
  return new;
end $$;
create trigger appointment_rules before insert or update on public.appointments
  for each row execute function public.appointment_rules();

-- 2. A customer-visible event for the new event type. Professionals cannot write it themselves (see the policy below).
alter table public.work_events drop constraint work_events_event_type_check;
alter table public.work_events add constraint work_events_event_type_check check (event_type in
  ('initial_diagnosis','original_agreement','price_documentation','customer_communication','new_finding',
   'change','approval','file','work_progress','completion_summary','correction','system','appointment'));

-- Same as before, plus: the appointment event is written by the database only.
drop policy own_insert on public.work_events;
create policy own_insert on public.work_events for insert to authenticated with check (
  owner_id = (select auth.uid()) and created_by = (select auth.uid())
  and source_type <> 'customer_approved' and event_type not in ('approval', 'appointment')
  and coalesce(source_reference, '') not ilike 'permission %' and coalesce(source_reference, '') not ilike 'appointment %');

-- 3. History and timeline. Security definer, so a professional cannot forge or skip either; nobody can execute it directly.
-- The actor is last_actor (set above): inside a definer function current_user is the owner.
create function public.appointment_log() returns trigger language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
declare
  v_fmt constant text := 'DD.MM.YYYY HH24:MI';
  v_tz constant text := 'Asia/Jerusalem';
  v_action text;
  v_k text := case new.kind when 'diagnosis' then 'פגישת אבחון' else 'פגישת עבודה' end;
  v_new text := to_char(new.starts_at at time zone v_tz, v_fmt);
  v_old text;
  v_prev timestamptz;
  v_note text;
  v_desc text;
begin
  if tg_op = 'UPDATE' then
    if new.version = old.version then
      return null;
    end if;
    v_prev := old.starts_at;
    v_old := to_char(old.starts_at at time zone v_tz, v_fmt);
    v_action := case new.status
      when 'cancelled' then 'cancelled'
      when 'confirmed' then case when old.status <> 'confirmed' then 'confirmed' when new.starts_at > old.starts_at then 'delayed' else 'rescheduled' end
      when 'declined' then 'declined'
      when 'change_requested' then 'change_requested'
      else 'rescheduled' end;
  else
    v_action := 'created';
  end if;
  v_note := case when new.last_actor = 'customer' then new.response_note else new.note end;
  v_desc := case v_action
    when 'created' then 'נקבעה ' || v_k || ' ל-' || v_new || ' (ממתין לאישור הלקוח)'
    when 'rescheduled' then 'מועד ' || v_k || ' עודכן מ-' || v_old || ' ל-' || v_new
         || case when new.status = 'proposed' then ' (ממתין לאישור הלקוח)' else ' (בתוך חצי שעה מהמועד שאושר, ללא אישור חדש)' end
    when 'delayed' then v_k || ' התעכבה מ-' || v_old || ' ל-' || v_new || ' (בתוך חצי שעה מהמועד שאושר, ללא אישור חדש)'
    when 'cancelled' then 'בעל המקצוע ביטל את ' || v_k || ' שנקבעה ל-' || v_new
    when 'confirmed' then 'הלקוח אישר ' || v_k || ' ל-' || v_new
    when 'declined' then 'הלקוח דחה ' || v_k || ' שנקבעה ל-' || v_new
    else 'הלקוח ביקש מועד אחר ל' || v_k || ' שנקבעה ל-' || v_new
         || coalesce(' (מועד מבוקש: ' || to_char(new.requested_starts_at at time zone v_tz, v_fmt) || ')', '') end;
  if v_action in ('created', 'confirmed') and new.fee_total is not null then
    v_desc := v_desc || '. עלות ביקור ' || new.fee_total || case when new.add_vat then ' כולל מע"מ' else '' end
              || ', לא מקוזזת ממחיר העבודה';
  end if;

  insert into public.appointment_events (appointment_id, owner_id, work_order_id, version, actor, action, starts_at,
                                         previous_starts_at, note, customer_identity_reference, snapshot)
  values (new.id, new.owner_id, new.work_order_id, new.version, new.last_actor, v_action, new.starts_at, v_prev, v_note,
          case when new.last_actor = 'customer' then new.responded_by end,
          jsonb_build_object('kind', new.kind, 'starts_at', new.starts_at, 'duration_minutes', new.duration_minutes,
                             'location', new.location, 'status', new.status, 'requested_starts_at', new.requested_starts_at,
                             'fee', jsonb_build_object('net_amount', new.net_amount, 'vat_rate', new.vat_rate, 'total', new.fee_total)));
  insert into public.work_events (owner_id, work_order_id, event_type, description, source_type, source_reference)
  values (new.owner_id, new.work_order_id, 'appointment', v_desc,
          case when new.last_actor = 'professional' then 'professional_confirmed'
               when v_action = 'confirmed' then 'customer_approved' else 'original' end,
          'appointment ' || new.id || ' v' || new.version);
  return null;
end $$;
create trigger appointment_log after insert or update on public.appointments
  for each row execute function public.appointment_log();

-- 4. Access: a professional creates and moves or cancels their own; the portal (service role) only responds.
alter table public.appointments enable row level security;
alter table public.appointment_events enable row level security;
create policy own_select on public.appointments for select to authenticated using (owner_id = (select auth.uid()));
create policy own_insert on public.appointments for insert to authenticated with check (owner_id = (select auth.uid()));
create policy own_update on public.appointments for update to authenticated
  using (owner_id = (select auth.uid())) with check (owner_id = (select auth.uid()));
create policy own_select on public.appointment_events for select to authenticated using (owner_id = (select auth.uid()));

revoke all on public.appointments, public.appointment_events from anon, authenticated, service_role;
grant select on public.appointments, public.appointment_events to authenticated;
grant insert (owner_id, work_order_id, kind, starts_at, duration_minutes, note, net_amount, add_vat) on public.appointments to authenticated;
grant update (starts_at, status) on public.appointments to authenticated;
grant select on public.appointments, public.appointment_events to service_role;
grant update (status, requested_starts_at, response_note, responded_by) on public.appointments to service_role;

-- 5. Same closing as the earlier rounds: new tables and functions got Supabase's default grants.
revoke all on all tables in schema public from anon;
revoke delete, truncate, references, trigger on all tables in schema public from authenticated, service_role;
revoke all on all sequences in schema public from anon, authenticated, service_role;
revoke execute on all functions in schema public from public, anon, authenticated, service_role;
grant execute on function public.apply_preapproved_change(uuid, uuid, integer) to service_role;
