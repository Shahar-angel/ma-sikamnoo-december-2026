-- The customer's appointment e-mail: a new reminder kind 'invite' (e-mail to the customer when a visit becomes confirmed), and what the
-- backend needs to build the calendar file of one claimed e-mail. It goes through the same queue, gate, opt-out and caps as every message.
-- Whether the customer has an address is read at send time (claim_reminders: 'no_destination'), as for every other row.

alter table public.reminders drop constraint reminders_kind_check;
alter table public.reminders add constraint reminders_kind_check check (kind in ('day_before','hours_before','changed','cancelled','response','invite'));

-- Fires before appointment_reminders (name order): that trigger only cancels rows of older versions, so this one stays.
create function public.appointment_invite() returns trigger language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
begin
  if new.version <> old.version and new.status = 'confirmed' and old.status <> 'confirmed' then
    insert into public.reminders (owner_id, work_order_id, appointment_id, appointment_version, starts_at, audience, channel, kind, send_at)
    values (new.owner_id, new.work_order_id, new.id, new.version, new.starts_at, 'customer', 'email', 'invite', now())
    on conflict do nothing;
  end if;
  return null;
end $$;
create trigger appointment_invite after update on public.appointments for each row execute function public.appointment_invite();

-- The appointment behind one claimed customer e-mail, only while it is still the version the row was queued for. No row: send nothing
-- extra (and an 'invite' for a visit that already started or is not confirmed is not sent at all).
create function public.reminder_calendar(p_id uuid)
returns table (appointment_id uuid, version integer, starts_at timestamptz, duration_minutes integer, location text, updated_at timestamptz)
language sql stable security definer set search_path = pg_catalog, pg_temp as $$
  select a.id, a.version, a.starts_at, a.duration_minutes, a.location, a.updated_at
    from public.reminders r join public.appointments a on a.id = r.appointment_id and a.version = r.appointment_version
   where r.id = p_id and r.status = 'sending' and r.audience = 'customer' and r.channel = 'email'
     and r.kind in ('invite', 'changed', 'cancelled')
     and (r.kind <> 'invite' or (a.status = 'confirmed' and a.starts_at > now())) $$;

revoke execute on function public.appointment_invite() from public, anon, authenticated, service_role;
revoke execute on function public.reminder_calendar(uuid) from public, anon, authenticated;
grant execute on function public.reminder_calendar(uuid) to service_role;
