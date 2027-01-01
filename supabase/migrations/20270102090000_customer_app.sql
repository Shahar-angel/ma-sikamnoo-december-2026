-- The customer's side of the app (docs/CUSTOMER_APP.md).
-- 'link' is the token in the WhatsApp message; 'app' is the one a device keeps after it saved a job. Only a live link creates an app token (in the backend).
-- Everything that ends links (revoke, phone change, anonymise) is written per work order or customer, so it ends app tokens too.
alter table public.portal_tokens add column kind text not null default 'link' check (kind in ('link', 'app'));

-- Phone notifications the customer turned on: one per saved job (app token). The service role only: no policy, no grant to anyone else.
create table public.customer_push_subscriptions (
  token_id uuid primary key references public.portal_tokens (id) on delete cascade,
  -- the same push-service allow-list as the backend and push_subscriptions
  endpoint text not null check (length(endpoint) between 20 and 500
    and endpoint ~ '^https://([a-z0-9-]+\.)*(fcm\.googleapis\.com|push\.services\.mozilla\.com|push\.apple\.com|notify\.windows\.com)(:443)?/[^\s@\\]*$'),
  p256dh text not null check (length(p256dh) between 80 and 100),
  auth text not null check (length(auth) between 20 and 30),
  disabled_at timestamptz,
  created_at timestamptz not null default now()
);
alter table public.customer_push_subscriptions enable row level security;
revoke all on public.customer_push_subscriptions from anon, authenticated, service_role;
grant select, insert on public.customer_push_subscriptions to service_role;
grant update (endpoint, p256dh, auth, disabled_at) on public.customer_push_subscriptions to service_role;

-- A subscription lives only while it is wanted: gone when its token is revoked (revoke, phone change, anonymise, "remove from this phone")
-- and when it is turned off or the push service says it is dead (disabled_at).
create function public.drop_customer_push() returns trigger
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
begin
  delete from public.customer_push_subscriptions
    where token_id = (to_jsonb(new) ->> case when tg_table_name = 'portal_tokens' then 'id' else 'token_id' end)::uuid;
  return null;
end $$;
create trigger drop_push_with_token after update of revoked_at on public.portal_tokens
  for each row when (new.revoked_at is not null) execute function public.drop_customer_push();
create trigger drop_push_turned_off after update of disabled_at on public.customer_push_subscriptions
  for each row when (new.disabled_at is not null) execute function public.drop_customer_push();

-- A new phone number may be someone else's: the old links stop in the same write as the number, or neither happens.
create function public.phone_revokes_links() returns trigger
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
begin
  update public.portal_tokens t set revoked_at = now()
    where t.owner_id = new.owner_id and t.revoked_at is null
      and t.work_order_id in (select w.id from public.work_orders w where w.customer_id = new.id and w.owner_id = new.owner_id);
  return null;
end $$;
create trigger phone_revokes_links after update of phone on public.customers
  for each row when (old.phone is distinct from new.phone) execute function public.phone_revokes_links();

revoke execute on function public.drop_customer_push() from public, anon, authenticated, service_role;
revoke execute on function public.phone_revokes_links() from public, anon, authenticated, service_role;
