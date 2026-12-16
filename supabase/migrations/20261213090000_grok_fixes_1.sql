-- Grok review (13.12.2026), batch 1.
-- G-17: the question check no longer depends on line endings. The old text had a literal tab and newline inside E'...', so a CRLF checkout and an LF checkout
-- built different constraints. Escapes make it the same everywhere.
alter table public.customer_updates drop constraint customer_updates_question_check;
alter table public.customer_updates add constraint customer_updates_question_check check (length(btrim(question, E' \t\r\n')) between 1 and 1000);

-- G-13: a file event may be internal (only system events could be), so an upload is not shown to the customer unless the professional chooses it.
-- Business events (change, approval, ...) still can never be hidden.
do $$
declare c text;
begin
  select conname into c from pg_constraint
   where conrelid = 'public.work_events'::regclass and contype = 'c' and pg_get_constraintdef(oid) like '%system%' and pg_get_constraintdef(oid) like '%visibility%';
  if c is null then raise exception 'work_events visibility check not found'; end if;
  execute format('alter table public.work_events drop constraint %I', c);
end $$;
alter table public.work_events add constraint work_events_internal_kinds check (visibility = 'customer' or event_type in ('system', 'file'));
