-- Real SMS and e-mail: the opt-out list, the removal tokens, the gate that every live send passes, and the "skipped" result.
-- No phone or address is stored here: only the sha256 of "<channel>:<normalised destination>", and of the removal token.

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
-- Append-only, and only through the definer functions below: no role has a table privilege.
alter table public.message_optouts enable row level security;
alter table public.unsubscribe_tokens enable row level security;
revoke all on public.message_optouts, public.unsubscribe_tokens from anon, authenticated, service_role;

-- The gate of one claimed row, right before it is sent: 'ok', or why not. Caps are asked narrowest first, so a refusal does not use up a wider one.
create function public.message_gate(p_id uuid, p_dest_hash text, p_token_hash text, p_per_appointment integer, p_per_destination integer,
                                    p_per_owner integer, p_global integer)
returns table (code text) language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
#variable_conflict use_column
declare
  r public.reminders;
begin
  select * into r from public.reminders x where x.id = p_id and x.status = 'sending';
  code := case
    when not found then 'not_claimed'
    when exists (select 1 from public.message_optouts o where o.channel = r.channel and o.dest_hash = p_dest_hash) then 'opted_out'
    when (select count(*) from public.reminders x where x.appointment_id = r.appointment_id and x.status in ('sent', 'unknown')
            and not x.simulated) >= p_per_appointment then 'cap_appointment'
  end;
  if code is null then
    if not public.usage_hit('msg:' || r.channel || ':' || p_dest_hash, p_per_destination) then code := 'cap_destination';
    elsif not public.usage_hit('msg:owner:' || r.owner_id, p_per_owner) then code := 'cap_owner';
    elsif not public.usage_hit('msg:all', p_global) then code := 'cap_global';
    else
      code := 'ok';
      if p_token_hash is not null then
        insert into public.unsubscribe_tokens (token_hash, channel, dest_hash) values (p_token_hash, r.channel, p_dest_hash)
          on conflict do nothing;
      end if;
    end if;
  end if;
  return next;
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

-- finish_reminder as before (20261130220000), plus the result 'skipped'.
create or replace function public.finish_reminder(p_id uuid, p_result text, p_code text, p_provider_id text, p_simulated boolean)
returns boolean language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
declare
  v_att integer;
  v_old boolean;
begin
  if p_result is null or p_result not in ('sent', 'retry', 'failed', 'unknown', 'skipped') then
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
           status = case p_result when 'sent' then 'sent' when 'unknown' then 'unknown' when 'skipped' then 'skipped' else 'failed' end,
           finished_at = now(),
           provider_message_id = case when p_result = 'sent' then p_provider_id end,
           error_code = case when p_result = 'sent' then null else p_code end,
           simulated = coalesce(p_simulated, false)
      where r.id = p_id;
  end if;
  return true;
end $$;

revoke execute on function public.message_gate(uuid, text, text, integer, integer, integer, integer) from public, anon, authenticated;
revoke execute on function public.unsubscribe(text) from public, anon, authenticated;
revoke execute on function public.response_pushed(uuid, uuid) from public, anon, authenticated;
grant execute on function public.message_gate(uuid, text, text, integer, integer, integer, integer) to service_role;
grant execute on function public.unsubscribe(text) to service_role;
grant execute on function public.response_pushed(uuid, uuid) to service_role;
