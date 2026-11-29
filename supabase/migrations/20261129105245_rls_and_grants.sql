-- Professionals reach the database with their own JWT. The portal has no database role at all:
-- it goes through the backend, which validates the token hash and uses the secret key.

revoke all on all tables in schema public from anon, authenticated;
revoke execute on all functions in schema public from public, anon, authenticated;
grant usage on schema public to authenticated, service_role;
grant select, insert, update on all tables in schema public to service_role;
grant execute on function public.apply_preapproved_change(uuid, uuid, integer) to service_role;

-- No DELETE for anyone. portal_tokens has no grant at all for professionals.
grant select, insert, update on public.profiles, public.customers, public.work_orders, public.work_agreements,
  public.permissions, public.change_requests, public.attachments, public.ai_tasks, public.notifications to authenticated;
grant select, insert on public.work_events to authenticated;
grant select on public.approvals, public.audit_log to authenticated;

alter table public.profiles enable row level security;
alter table public.customers enable row level security;
alter table public.work_orders enable row level security;
alter table public.work_agreements enable row level security;
alter table public.permissions enable row level security;
alter table public.change_requests enable row level security;
alter table public.work_events enable row level security;
alter table public.approvals enable row level security;
alter table public.attachments enable row level security;
alter table public.ai_tasks enable row level security;
alter table public.notifications enable row level security;
alter table public.portal_tokens enable row level security;
alter table public.audit_log enable row level security;

create policy own_select on public.profiles for select to authenticated using (id = (select auth.uid()));
create policy own_insert on public.profiles for insert to authenticated with check (id = (select auth.uid()));
create policy own_update on public.profiles for update to authenticated
  using (id = (select auth.uid())) with check (id = (select auth.uid()));

do $$
declare t text;
begin
  foreach t in array array['customers','work_orders','work_agreements','permissions','change_requests',
                           'attachments','ai_tasks','notifications'] loop
    execute format('create policy own_select on public.%I for select to authenticated using (owner_id = (select auth.uid()))', t);
    execute format('create policy own_insert on public.%I for insert to authenticated with check (owner_id = (select auth.uid()))', t);
    execute format('create policy own_update on public.%I for update to authenticated using (owner_id = (select auth.uid())) with check (owner_id = (select auth.uid()))', t);
  end loop;
end $$;

create policy own_select on public.work_events for select to authenticated using (owner_id = (select auth.uid()));
-- A professional cannot write an event that claims to come from the customer.
create policy own_insert on public.work_events for insert to authenticated with check (
  owner_id = (select auth.uid()) and created_by = (select auth.uid())
  and source_type <> 'customer_approved' and event_type <> 'approval');
create policy own_select on public.approvals for select to authenticated using (owner_id = (select auth.uid()));
create policy own_select on public.audit_log for select to authenticated using (owner_id = (select auth.uid()));
