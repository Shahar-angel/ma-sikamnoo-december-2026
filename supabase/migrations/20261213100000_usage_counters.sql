-- Grok review (13.12.2026), batch 2, G-12: daily usage counters kept in the database, so a redeploy does not reset a paid-call cap and every instance shares one count.
-- usage_hit(scope, limit) counts one use for today (Israel's calendar day) and says whether it is still within the limit. The backend calls it with the service key only.
create table public.usage_counters (
  day date not null,
  scope text not null check (length(scope) between 1 and 80),
  n integer not null default 0,
  primary key (day, scope)
);
alter table public.usage_counters enable row level security;
revoke all on public.usage_counters from anon, authenticated, service_role;

create function public.usage_hit(p_scope text, p_limit integer) returns boolean
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
declare v_n integer;
begin
  if p_scope is null or length(p_scope) not between 1 and 80 or p_limit is null or p_limit < 1 then
    raise exception 'invalid usage scope or limit' using errcode = '22023';
  end if;
  insert into public.usage_counters as u (day, scope, n) values ((now() at time zone 'Asia/Jerusalem')::date, p_scope, 1)
    on conflict (day, scope) do update set n = u.n + 1 returning u.n into v_n;
  delete from public.usage_counters where day < (now() at time zone 'Asia/Jerusalem')::date - 7 and random() < 0.01; -- old days are not needed; a light, occasional tidy
  return v_n <= p_limit;
end $$;
revoke execute on function public.usage_hit(text, integer) from public, anon, authenticated, service_role;
grant execute on function public.usage_hit(text, integer) to service_role;
