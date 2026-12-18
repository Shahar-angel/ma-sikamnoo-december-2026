-- Security review LOW 4: the website check of 20261216090000 had a host part whose repeated class also matched '.', so a long host without a valid ending was quadratic to reject.
-- Same rule, linear: labels without '.' joined by dots (at least two labels), still http(s) only, no spaces, quotes or angle brackets, at most 200 characters. The only strings that stop matching have an empty label ("a..b", ".a.b").
alter table public.profiles drop constraint profiles_website_check;
alter table public.profiles add constraint profiles_website_check check (website is null or (char_length(website) <= 200 and website ~ '^https?://[^\s<>"/?#:@.]+(\.[^\s<>"/?#:@.]+)+(:[0-9]{1,5})?([/?#][^\s<>"]*)?$'));

-- /customer-news reads the newest customer-made events of one owner (created_by is null), newest first: this index serves it without sorting the whole history.
create index work_events_customer_news_idx on public.work_events (owner_id, created_at desc) where created_by is null;

-- Completion round: the reminder to the customer names the professional as well as the business ("כאן דני מאינסטלציה דני"). claim_reminders hands out the professional's own name
-- as a new column (professional_name); a function's result columns cannot change in place, so it is dropped and created again with the same body and the same rights.
drop function public.claim_reminders(integer);
create function public.claim_reminders(p_limit integer)
returns table (id uuid, audience text, channel text, kind text, appointment_kind text, appointment_status text, local_starts_at text,
               destination text, business_name text, professional_name text, professional_phone text, customer_name text, attempts integer)
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
#variable_conflict use_column
declare
  v_open constant text[] := array['open','awaiting_customer_approval','awaiting_action','in_progress'];
  v_lim integer := least(greatest(coalesce(p_limit, 1), 1), 100);
  v_quiet boolean := public.reminder_is_quiet(now());
  v_n integer := 0;
  v_time boolean;
  v_dup boolean;
  v_code text;
  v_dest text;
  r record;
begin
  update public.reminders x set status = 'unknown', error_code = 'lost', finished_at = now()
    where x.status = 'sending' and x.claimed_at < now() - interval '10 minutes';
  for r in
    select rm.id, rm.appointment_id, rm.audience, rm.channel, rm.kind, rm.appointment_version, rm.starts_at rm_starts, rm.send_at, rm.attempts,
           a.status a_status, a.version a_version, a.starts_at, a.kind a_kind, wo.status wo_status,
           c.phone c_phone, c.email c_email, c.full_name c_name, p.phone p_phone, nullif(btrim(p.business_name), '') bn,
           p.full_name p_name, case when u.email_confirmed_at is not null then u.email end u_email,
           exists (select 1 from public.appointment_events e where e.appointment_id = a.id and e.actor = 'customer') has_contact
      from public.reminders rm
      join public.appointments a on a.id = rm.appointment_id
      join public.work_orders wo on wo.id = a.work_order_id and wo.owner_id = a.owner_id
      join public.customers c on c.id = wo.customer_id and c.owner_id = wo.owner_id
      join public.profiles p on p.id = a.owner_id
      left join auth.users u on u.id = a.owner_id
      where rm.status = 'pending' and rm.send_at <= now()
        and not (v_quiet and rm.kind in ('day_before', 'hours_before')) -- held until the quiet hours end
      order by rm.send_at, rm.id
      limit 500
      for update of rm skip locked
  loop
    v_time := r.kind in ('day_before', 'hours_before');
    v_dest := case when r.channel = 'sms' then case when r.audience = 'customer' then r.c_phone else r.p_phone end
                   else case when r.audience = 'customer' then r.c_email else r.u_email end end;
    v_dup := v_time and exists (select 1 from public.reminders x where x.id <> r.id and x.appointment_id = r.appointment_id
                                  and x.audience = r.audience and x.channel = r.channel and x.kind = r.kind and x.starts_at = r.rm_starts
                                  and x.status in ('sending', 'sent', 'unknown'));
    v_code := case
      when r.appointment_version <> r.a_version then 'stale'
      when v_time and r.a_status <> 'confirmed' then 'not_confirmed'
      when v_time and r.starts_at <= now() then 'started'
      when v_time and not (r.wo_status = any (v_open)) then 'work_order_closed'
      when v_dup then 'duplicate'
      when r.audience = 'customer' and not v_time and not r.has_contact then 'no_contact' -- nothing to the customer before they answered once
      when r.kind = 'cancelled' and r.starts_at <= now() then 'started'
      when not v_time and r.send_at < now() - interval '12 hours' then 'late'
      when v_dest is null or btrim(v_dest) = '' then 'no_destination'
    end;
    if v_code is not null then
      update public.reminders x set status = 'skipped', error_code = v_code, finished_at = now() where x.id = r.id;
    else
      update public.reminders x set status = 'sending', attempts = x.attempts + 1, claimed_at = now() where x.id = r.id;
      id := r.id;
      audience := r.audience;
      channel := r.channel;
      kind := r.kind;
      appointment_kind := r.a_kind;
      appointment_status := r.a_status;
      local_starts_at := to_char(r.starts_at at time zone 'Asia/Jerusalem', 'DD.MM.YYYY HH24:MI');
      destination := btrim(v_dest);
      business_name := coalesce(r.bn, r.p_name);
      professional_name := r.p_name;
      professional_phone := r.p_phone;
      customer_name := r.c_name;
      attempts := r.attempts + 1;
      return next;
      v_n := v_n + 1;
      exit when v_n >= v_lim;
    end if;
  end loop;
end $$;

revoke execute on function public.claim_reminders(integer) from public, anon, authenticated;
grant execute on function public.claim_reminders(integer) to service_role;
