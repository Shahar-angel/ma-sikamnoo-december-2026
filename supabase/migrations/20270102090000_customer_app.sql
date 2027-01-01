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
