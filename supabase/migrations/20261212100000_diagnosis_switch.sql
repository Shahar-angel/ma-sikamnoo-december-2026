-- "Diagnosis visits" switch of the professional: on (default) = the job flow has a diagnosis visit before the estimate; off = the estimate goes out right after the opening.
-- RLS is unchanged (the profiles policies already cover every column); only the column grants are extended.
alter table public.profiles add column diagnosis_enabled boolean not null default true;
grant insert (diagnosis_enabled) on public.profiles to authenticated;
grant update (diagnosis_enabled) on public.profiles to authenticated;

-- One wording for the two kinds of visit everywhere the customer can read it: the timeline text of an appointment now says "ביקור אבחון" / "ביקור לעבודה" (was "פגישת ...").
-- Same function as before (security definer, same grants); only the two labels changed.
create or replace function public.appointment_log() returns trigger language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
declare
  v_fmt constant text := 'DD.MM.YYYY HH24:MI';
  v_tz constant text := 'Asia/Jerusalem';
  v_action text;
  v_k text := case new.kind when 'diagnosis' then 'ביקור אבחון' else 'ביקור לעבודה' end;
  v_new text := to_char(new.starts_at at time zone v_tz, v_fmt);
  v_old text;
  v_prev timestamptz;
  v_note text;
  v_desc text;
begin
  if tg_op = 'UPDATE' then
    if new.version = old.version then
      return null;
    end if;
    v_prev := old.starts_at;
    v_old := to_char(old.starts_at at time zone v_tz, v_fmt);
    v_action := case new.status
      when 'cancelled' then 'cancelled'
      when 'confirmed' then case when old.status <> 'confirmed' then 'confirmed' when new.starts_at > old.starts_at then 'delayed' else 'rescheduled' end
      when 'declined' then 'declined'
      when 'change_requested' then 'change_requested'
      else 'rescheduled' end;
  else
    v_action := 'created';
  end if;
  v_note := case when new.last_actor = 'customer' then new.response_note else new.note end;
  v_desc := case v_action
    when 'created' then 'נקבע ' || v_k || ' ל-' || v_new || ' (ממתין לאישור הלקוח)'
    when 'rescheduled' then 'מועד ' || v_k || ' עודכן מ-' || v_old || ' ל-' || v_new
         || case when new.status = 'proposed' then ' (ממתין לאישור הלקוח)' else ' (בתוך חצי שעה מהמועד שאושר, ללא אישור חדש)' end
    when 'delayed' then v_k || ' התעכב מ-' || v_old || ' ל-' || v_new || ' (בתוך חצי שעה מהמועד שאושר, ללא אישור חדש)'
    when 'cancelled' then 'בעל המקצוע ביטל את ' || v_k || ' שנקבע ל-' || v_new
    when 'confirmed' then 'הלקוח אישר ' || v_k || ' ל-' || v_new
    when 'declined' then 'הלקוח דחה ' || v_k || ' שנקבע ל-' || v_new
    else 'הלקוח ביקש מועד אחר ל' || v_k || ' שנקבע ל-' || v_new
         || coalesce(' (מועד מבוקש: ' || to_char(new.requested_starts_at at time zone v_tz, v_fmt) || ')', '') end;
  if v_action in ('created', 'confirmed') and new.fee_total is not null then
    v_desc := v_desc || '. עלות ביקור ' || new.fee_total || case when new.add_vat then ' כולל מע"מ' else '' end
              || ', לא מקוזזת ממחיר העבודה';
  end if;

  insert into public.appointment_events (appointment_id, owner_id, work_order_id, version, actor, action, starts_at,
                                         previous_starts_at, note, customer_identity_reference, snapshot)
  values (new.id, new.owner_id, new.work_order_id, new.version, new.last_actor, v_action, new.starts_at, v_prev, v_note,
          case when new.last_actor = 'customer' then new.responded_by end,
          jsonb_build_object('kind', new.kind, 'starts_at', new.starts_at, 'duration_minutes', new.duration_minutes,
                             'location', new.location, 'status', new.status, 'requested_starts_at', new.requested_starts_at,
                             'fee', jsonb_build_object('net_amount', new.net_amount, 'vat_rate', new.vat_rate, 'total', new.fee_total)));
  insert into public.work_events (owner_id, work_order_id, event_type, description, source_type, source_reference)
  values (new.owner_id, new.work_order_id, 'appointment', v_desc,
          case when new.last_actor = 'professional' then 'professional_confirmed'
               when v_action = 'confirmed' then 'customer_approved' else 'original' end,
          'appointment ' || new.id || ' v' || new.version);
  return null;
end $$;
