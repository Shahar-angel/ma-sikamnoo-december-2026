-- Real SMS and e-mail: the opt-out list, the removal tokens, the gate that every live send passes, and the "skipped" result.
-- No phone or address is kept here: a destination is an HMAC under MESSAGE_HASH_KEY (known only to the reminders job), a removal token its sha256.
-- Opt-outs are kept for good, also after the customer is anonymised, so that number is never messaged again. Tokens are deleted after 90 days.

create table public.message_optouts (
  channel text not null check (channel in ('sms','email')),
  dest_hash text not null check (dest_hash ~ '^[0-9a-f]{64}$'),
  created_at timestamptz not null default now(),
  primary key (channel, dest_hash)
);
create table public.unsubscribe_tokens (
  token_hash text primary key check (token_hash ~ '^[0-9a-f]{64}$'),
  channel text not null check (channel in ('sms','email')),
  dest_hash text not null check (dest_hash ~ '^[0-9a-f]{64}$'),
  created_at timestamptz not null default now()
);
create index on public.unsubscribe_tokens (created_at);
-- One row: the fingerprint (an HMAC of a fixed label, never the key) of the MESSAGE_HASH_KEY the opt-outs were hashed with.
create table public.message_key (
  only_one boolean primary key default true check (only_one),
  fingerprint text not null check (fingerprint ~ '^[0-9a-f]{64}$'),
  created_at timestamptz not null default now()
);
-- Append-only, and only through the definer functions below: no role has a table privilege.
alter table public.message_optouts enable row level security;
alter table public.unsubscribe_tokens enable row level security;
alter table public.message_key enable row level security;
revoke all on public.message_optouts, public.unsubscribe_tokens, public.message_key from anon, authenticated, service_role;

-- The gate of one claimed row, right before it is sent: 'ok', or why not. What may have changed since the claim is read again.
-- Every cap is checked first and counted only when all of them allow it, so a refusal uses up nothing.
create function public.message_gate(p_id uuid, p_dest_hash text, p_token_hash text, p_per_appointment integer, p_per_destination integer,
                                    p_per_owner integer, p_global integer)
returns table (code text) language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
#variable_conflict use_column
declare
  v_day constant date := (now() at time zone 'Asia/Jerusalem')::date;
  v_dest text;
  v_owner text;
  r public.reminders;
begin
  select * into r from public.reminders x where x.id = p_id and x.status = 'sending';
  if not found then
    code := 'not_claimed';
    return next;
    return;
  end if;
  perform pg_advisory_xact_lock(hashtext('public.message_gate')); -- two senders cannot both pass the same last place under a cap
  v_dest := 'msg:' || r.channel || ':' || p_dest_hash;
  v_owner := 'msg:owner:' || r.owner_id;
  code := case
    when not exists (select 1 from public.appointments a
                       join public.work_orders w on w.id = a.work_order_id and w.owner_id = a.owner_id
                       join public.customers c on c.id = w.customer_id and c.owner_id = w.owner_id
                       where a.id = r.appointment_id and a.version = r.appointment_version
                         and (a.status <> 'cancelled' or r.kind = 'cancelled')
                         and not (c.phone = '-' and c.full_name = 'לקוח שנמחק')) then 'stale' -- the values anonymise_customer writes
    when exists (select 1 from public.message_optouts o where o.channel = r.channel and o.dest_hash = p_dest_hash) then 'blocked'
    when (select count(*) from public.reminders x where x.appointment_id = r.appointment_id and x.status in ('sent', 'unknown')
            and not x.simulated) >= p_per_appointment then 'cap_appointment'
    when coalesce((select u.n from public.usage_counters u where u.day = v_day and u.scope = v_owner), 0) >= p_per_owner then 'cap_owner'
    when coalesce((select u.n from public.usage_counters u where u.day = v_day and u.scope = v_dest), 0) >= p_per_destination then 'cap_destination'
    when coalesce((select u.n from public.usage_counters u where u.day = v_day and u.scope = 'msg:all'), 0) >= p_global then 'cap_global'
    else 'ok'
  end;
  if code = 'ok' then
    perform public.usage_hit(v_owner, p_per_owner);
    perform public.usage_hit(v_dest, p_per_destination);
    perform public.usage_hit('msg:all', p_global);
    if p_token_hash is not null then
      insert into public.unsubscribe_tokens (token_hash, channel, dest_hash) values (p_token_hash, r.channel, p_dest_hash)
        on conflict do nothing;
    end if;
  end if;
  return next;
end $$;

-- Run by the reminders job: a removal link works for 90 days, then its row is deleted (every new message carries a new link).
create function public.message_housekeeping()
returns boolean language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
begin
  delete from public.unsubscribe_tokens where created_at < now() - interval '90 days';
  return true;
end $$;

-- The first live run keeps its fingerprint; 'false' means this run holds another key. Two first runs: one insert wins.
create function public.message_key_check(p_fingerprint text)
returns boolean language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
begin
  insert into public.message_key (fingerprint) values (p_fingerprint) on conflict do nothing;
  return exists (select 1 from public.message_key k where k.fingerprint = p_fingerprint);
end $$;

-- The removal page: 'done', 'already' or 'unknown'. It never says which number or address.
create function public.unsubscribe(p_token_hash text)
returns table (result text) language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
declare
  t public.unsubscribe_tokens;
begin
  select * into t from public.unsubscribe_tokens x where x.token_hash = p_token_hash;
  if not found then
    result := 'unknown';
  else
    insert into public.message_optouts (channel, dest_hash) values (t.channel, t.dest_hash) on conflict do nothing;
    result := case when found then 'done' else 'already' end;
  end if;
  return next;
end $$;

-- A push about the customer's answer reached the professional: the queued message about it is not sent too.
create function public.response_pushed(p_owner_id uuid, p_work_order_id uuid)
returns boolean language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
begin
  update public.reminders r set status = 'skipped', error_code = 'push_delivered', finished_at = now()
    where r.owner_id = p_owner_id and r.work_order_id = p_work_order_id and r.audience = 'professional' and r.kind = 'response'
      and r.status = 'pending';
  return found;
end $$;

-- finish_reminder as before (20261130220000), plus 'skipped', and 'defer': back to the queue for 07:00 tomorrow (the daily cap starts
-- again at midnight) without using one of the attempts, while the visit is still after that; otherwise skipped.
create or replace function public.finish_reminder(p_id uuid, p_result text, p_code text, p_provider_id text, p_simulated boolean)
returns boolean language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
declare
  v_att integer;
  v_old boolean;
  v_covered boolean;
  v_starts timestamptz;
  v_next constant timestamptz := (date_trunc('day', now() at time zone 'Asia/Jerusalem') + interval '1 day 7 hours') at time zone 'Asia/Jerusalem';
begin
  if p_result is null or p_result not in ('sent', 'retry', 'failed', 'unknown', 'skipped', 'defer') then
    raise exception 'unknown result' using errcode = '22023';
  end if;
  select r.attempts, r.starts_at into v_att, v_starts from public.reminders r where r.id = p_id and r.status = 'sending' for update;
  if not found then
    return false;
  end if;
  -- a retry for a version that is no longer current (or already replaced by a newer row) must not come back as pending
  v_old := exists (select 1 from public.reminders r join public.appointments a on a.id = r.appointment_id
                     where r.id = p_id and (a.version <> r.appointment_version or exists (
                       select 1 from public.reminders x where x.appointment_id = r.appointment_id and x.audience = r.audience
                         and x.channel = r.channel and x.kind = r.kind and x.appointment_version > r.appointment_version and x.status <> 'cancelled')));
  -- a day_before moved to tomorrow is not wanted when the hours_before of the same visit is due by then
  v_covered := exists (select 1 from public.reminders r join public.reminders h on h.appointment_id = r.appointment_id
                         and h.audience = r.audience and h.channel = r.channel and h.kind = 'hours_before'
                         where r.id = p_id and r.kind = 'day_before' and h.status in ('pending', 'sending', 'sent') and h.send_at <= v_next);
  if p_result in ('retry', 'defer') and v_old then
    update public.reminders r set status = 'cancelled', finished_at = now(), error_code = p_code, simulated = coalesce(p_simulated, false) where r.id = p_id;
  elsif p_result = 'defer' and v_starts > v_next and not v_covered then
    update public.reminders r set status = 'pending', send_at = v_next, claimed_at = null, attempts = v_att - 1,
           error_code = p_code, simulated = coalesce(p_simulated, false) where r.id = p_id;
  elsif p_result = 'retry' and v_att < 3 then
    update public.reminders r set status = 'pending', send_at = now() + make_interval(mins => v_att * 5), claimed_at = null,
           error_code = p_code, simulated = coalesce(p_simulated, false) where r.id = p_id;
  else
    update public.reminders r set
           status = case p_result when 'sent' then 'sent' when 'unknown' then 'unknown' when 'skipped' then 'skipped' when 'defer' then 'skipped' else 'failed' end,
           finished_at = now(),
           provider_message_id = case when p_result = 'sent' then p_provider_id end,
           error_code = case when p_result = 'sent' then null else p_code end,
           simulated = coalesce(p_simulated, false)
      where r.id = p_id;
  end if;
  return true;
end $$;

-- anonymise_customer as before (20261213120000), and the customer's queued messages are cancelled. The opt-out rows stay on purpose.
create or replace function public.anonymise_customer(p_owner uuid, p_customer uuid) returns boolean
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
begin
  if not exists (select 1 from public.customers c where c.id = p_customer and c.owner_id = p_owner) then
    return false;
  end if;
  update public.customers set full_name = 'לקוח שנמחק', phone = '-', email = null, address = '-' where id = p_customer and owner_id = p_owner;
  update public.work_orders set description = null, address = null where customer_id = p_customer and owner_id = p_owner;
  update public.portal_tokens t set revoked_at = now()
    where t.owner_id = p_owner and t.revoked_at is null
      and t.work_order_id in (select w.id from public.work_orders w where w.customer_id = p_customer and w.owner_id = p_owner);
  update public.reminders r set status = 'cancelled', finished_at = now()
    where r.owner_id = p_owner and r.status in ('pending', 'sending')
      and r.work_order_id in (select w.id from public.work_orders w where w.customer_id = p_customer and w.owner_id = p_owner);
  insert into public.audit_log (owner_id, work_order_id, actor, action, details) values (p_owner, null, 'system', 'customer_anonymised', jsonb_build_object('customer_id', p_customer));
  return true;
end $$;

revoke execute on function public.message_gate(uuid, text, text, integer, integer, integer, integer) from public, anon, authenticated;
revoke execute on function public.unsubscribe(text) from public, anon, authenticated;
revoke execute on function public.response_pushed(uuid, uuid) from public, anon, authenticated;
grant execute on function public.message_gate(uuid, text, text, integer, integer, integer, integer) to service_role;
grant execute on function public.unsubscribe(text) to service_role;
grant execute on function public.response_pushed(uuid, uuid) to service_role;
revoke execute on function public.message_key_check(text) from public, anon, authenticated;
grant execute on function public.message_key_check(text) to service_role;
revoke execute on function public.message_housekeeping() from public, anon, authenticated;
grant execute on function public.message_housekeeping() to service_role;
