-- Full sync between the professional and the customer (docs/CUSTOMER_SYNC.md).
-- 'invite' is the token in the first WhatsApp message and 'member' the one a phone keeps after it joined. Both belong to a customer, not to a job:
-- a member asks the backend for an ordinary app token per job that was sent, and every other customer route keeps working with those.
alter table public.portal_tokens alter column work_order_id drop not null;
alter table public.portal_tokens add column customer_id uuid;
alter table public.portal_tokens add column member_id uuid references public.portal_tokens (id) on delete cascade; -- the member that got this app token
alter table public.portal_tokens add foreign key (customer_id, owner_id) references public.customers (id, owner_id) on delete restrict;
alter table public.portal_tokens drop constraint portal_tokens_kind_check;
alter table public.portal_tokens add constraint portal_tokens_kind_check check (kind in ('link', 'app', 'invite', 'member'));
alter table public.portal_tokens add constraint portal_tokens_scope_check check (
  (kind in ('link', 'app') and work_order_id is not null and customer_id is null)
  or (kind in ('invite', 'member') and customer_id is not null and work_order_id is null));
alter table public.portal_tokens add constraint portal_tokens_member_check check (member_id is null or kind = 'app');
create index on public.portal_tokens (customer_id, owner_id) where customer_id is not null;
create index on public.portal_tokens (member_id) where member_id is not null;

-- A member that ends (left, disconnected, counted out, a new phone number, anonymised) takes the app tokens it got with it.
create function public.end_member_tokens() returns trigger
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
begin
  update public.portal_tokens set revoked_at = now() where member_id = new.id and revoked_at is null;
  return null;
end $$;
create trigger end_member_tokens after update of revoked_at on public.portal_tokens
  for each row when (new.revoked_at is not null and new.kind = 'member') execute function public.end_member_tokens();

-- A new phone number may be someone else's: that customer's invites and members stop too.
create or replace function public.phone_revokes_links() returns trigger
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
begin
  update public.portal_tokens t set revoked_at = now()
    where t.owner_id = new.owner_id and t.revoked_at is null
      and (t.customer_id = new.id
        or t.work_order_id in (select w.id from public.work_orders w where w.customer_id = new.id and w.owner_id = new.owner_id));
  return null;
end $$;

-- anonymise_customer as before (20261230120000), and the customer's invites and members end too.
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
      and (t.customer_id = p_customer
        or t.work_order_id in (select w.id from public.work_orders w where w.customer_id = p_customer and w.owner_id = p_owner));
  update public.reminders r set status = 'cancelled', finished_at = now()
    where r.owner_id = p_owner and r.status in ('pending', 'sending')
      and r.work_order_id in (select w.id from public.work_orders w where w.customer_id = p_customer and w.owner_id = p_owner);
  insert into public.audit_log (owner_id, work_order_id, actor, action, details) values (p_owner, null, 'system', 'customer_anonymised', jsonb_build_object('customer_id', p_customer));
  return true;
end $$;

revoke execute on function public.end_member_tokens() from public, anon, authenticated, service_role;
