-- Flow focus: (1) "new from the customers" on home: a per-professional watermark, so "seen" is right on every device;
-- (2) the customer's feedback after a job: the portal (service role) writes one customer_communication event per job.
-- RLS is unchanged (the profiles policies already cover every column); only grants and one index are added.
alter table public.profiles add column news_seen_at timestamptz;
grant update (news_seen_at) on public.profiles to authenticated;

grant select, insert on public.work_events to service_role; -- the portal writes the feedback event (author null = the customer)
-- one feedback per job, enforced by the database (the portal also checks first, for a clear answer)
create unique index work_events_one_feedback on public.work_events (work_order_id) where source_reference = 'feedback';
