-- The app-wide voice agent (docs/VOICE_AGENT_PLAN.md), stages 1 and 2. A new migration only; nothing earlier is edited.

-- 1. One notification choice per account. null = not asked yet. A professional who already has an active subscription counts as "yes".
alter table public.profiles add column notifications boolean;
grant insert (notifications) on public.profiles to authenticated;
grant update (notifications) on public.profiles to authenticated;
update public.profiles p set notifications = true
  where exists (select 1 from public.push_subscriptions s where s.owner_id = p.id and s.disabled_at is null);

-- 2. The agent's open items are ai_tasks rows with task_type 'agent': the proposal and what is still missing in it. RLS is unchanged (own rows only).
-- The first profile is filled by talking, before there is a profile row: the owner is the signed-in account, not the profile.
alter table public.ai_tasks drop constraint ai_tasks_owner_id_fkey;
alter table public.ai_tasks add constraint ai_tasks_owner_id_fkey foreign key (owner_id) references auth.users (id) on delete restrict;
alter table public.ai_tasks add column rev integer not null default 1 check (rev >= 1);
alter table public.ai_tasks add column expires_at timestamptz;
alter table public.ai_tasks add column updated_at timestamptz not null default now();
alter table public.ai_tasks add constraint ai_tasks_agent_size check (task_type <> 'agent' or result is null or octet_length(result::text) <= 20000);
create trigger set_updated_at before update on public.ai_tasks for each row execute function public.set_updated_at();
grant insert (expires_at) on public.ai_tasks to authenticated;
grant update (rev, expires_at) on public.ai_tasks to authenticated;
create index on public.ai_tasks (owner_id, status) where task_type = 'agent';

-- 3. Voice seconds per professional per calendar month (Israel), for the monthly cap. Written only by the backend.
create table public.voice_usage (
  owner_id uuid not null references auth.users (id) on delete cascade,
  month date not null,
  seconds integer not null default 0,
  primary key (owner_id, month)
);
alter table public.voice_usage enable row level security;
revoke all on public.voice_usage from anon, authenticated, service_role;

-- Adds (or, when negative, gives back) seconds to this month and returns the new total; 0 only reads.
create function public.voice_seconds(p_owner uuid, p_add integer) returns integer
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
declare v_n integer;
begin
  if p_owner is null or p_add is null or p_add not between -3600 and 3600 then
    raise exception 'invalid usage' using errcode = '22023';
  end if;
  insert into public.voice_usage as u (owner_id, month, seconds)
    values (p_owner, date_trunc('month', now() at time zone 'Asia/Jerusalem')::date, greatest(p_add, 0))
    on conflict (owner_id, month) do update set seconds = greatest(u.seconds + p_add, 0) returning u.seconds into v_n;
  return v_n;
end $$;
revoke execute on function public.voice_seconds(uuid, integer) from public, anon, authenticated, service_role;
grant execute on function public.voice_seconds(uuid, integer) to service_role;

-- 4. Anonymising a customer also blanks what the agent still holds about them (open and saved items), by id, phone or name.
create or replace function public.anonymise_customer(p_owner uuid, p_customer uuid) returns boolean
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
declare v_name text; v_phone text;
begin
  select c.full_name, c.phone into v_name, v_phone from public.customers c where c.id = p_customer and c.owner_id = p_owner;
  if not found then
    return false;
  end if;
  update public.ai_tasks t set result = null, status = 'dismissed'
    where t.owner_id = p_owner and t.task_type = 'agent' and t.result is not null
      and (t.result ->> 'customer_id' = p_customer::text
        or t.result -> 'fields' ->> 'phone' = v_phone or t.result -> 'fields' ->> 'customer_phone' = v_phone
        or t.result -> 'fields' ->> 'full_name' = v_name or t.result -> 'fields' ->> 'customer_name' = v_name
        or t.result ->> 'work_order_id' in (select w.id::text from public.work_orders w where w.customer_id = p_customer and w.owner_id = p_owner)
        or position(p_customer::text in t.result::text) > 0);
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
