-- Grok review (13.12.2026), batch 2, G-02: the professional accepts the terms and the privacy notice before first use. One row per version accepted (history kept);
-- it hangs on the login account, not on the profile, because the very first screen after an invitation comes before the profile exists.
-- accept_terms(version) is the only way in: the time is the database's, the account is the caller's own.
create table public.terms_acceptances (
  owner_id uuid not null references auth.users (id) on delete restrict,
  version text not null check (length(version) between 1 and 40),
  accepted_at timestamptz not null default now(),
  primary key (owner_id, version)
);
alter table public.terms_acceptances enable row level security;
create policy own_select on public.terms_acceptances for select to authenticated using (owner_id = (select auth.uid()));
revoke all on public.terms_acceptances from anon, authenticated, service_role;
grant select on public.terms_acceptances to authenticated;

create function public.accept_terms(p_version text) returns boolean
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
begin
  if auth.uid() is null or p_version is null or length(p_version) not between 1 and 40 then
    raise exception 'not allowed' using errcode = '42501';
  end if;
  insert into public.terms_acceptances (owner_id, version) values (auth.uid(), p_version)
    on conflict (owner_id, version) do nothing;
  return true;
end $$;
revoke execute on function public.accept_terms(text) from public, anon, authenticated, service_role;
grant execute on function public.accept_terms(text) to authenticated;
