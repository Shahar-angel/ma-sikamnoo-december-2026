-- One answer of the customer for everything that waits on a job (visit, estimate, permission, addition): all of it or nothing.
-- One function call is one transaction: any refusal below rolls back every part. The evidence stays per part, written by the same
-- triggers as before (approvals, appointment history, work events). SECURITY INVOKER: only the backend role may call it.
create function public.answer_request(p_owner uuid, p_work_order uuid, p_token uuid, p_decision text, p_snapshot jsonb, p_parts jsonb)
returns boolean language plpgsql security invoker set search_path = '' as $$
declare
  v_wo jsonb;
  v_cust jsonb;
  v_customer_id uuid;
  v_open boolean;
  v_agreed text;
  v_waiting jsonb;
  v_part record;
  v_first boolean := true;
begin
  if p_decision is null or p_decision not in ('approved', 'rejected') then
    raise exception 'unknown decision' using errcode = '22023';
  end if;
  -- The same lock order as apply_approval (work order, then customer), so two answers on one job queue.
  select jsonb_build_object('title', w.title, 'description', w.description, 'address', w.address), w.customer_id,
         w.status in ('open', 'awaiting_customer_approval', 'awaiting_action', 'in_progress')
    into v_wo, v_customer_id, v_open
    from public.work_orders w where w.id = p_work_order and w.owner_id = p_owner for update;
  select jsonb_build_object('full_name', c.full_name, 'phone', c.phone, 'address', c.address) into v_cust
    from public.customers c where c.id = v_customer_id and c.owner_id = p_owner for update;
  if v_wo is null or v_cust is null
     or p_snapshot -> 'work_order' is distinct from v_wo or p_snapshot -> 'customer' is distinct from v_cust then
    raise exception 'what was shown differs from the current record' using errcode = 'P0001';
  end if;
  if v_open and exists (select 1 from public.appointments a where a.work_order_id = p_work_order and a.owner_id = p_owner
                          and a.status = 'proposed' and a.starts_at <= now()) then
    raise exception 'the time of a visit in this request has passed' using errcode = 'P0001';
  end if;

  -- What waits right now must be exactly what was shown: ids and versions, nothing more and nothing less.
  select coalesce(jsonb_agg(jsonb_build_object('type', x.type, 'id', x.id, 'version', x.version) order by x.type, x.id), '[]') into v_waiting
    from (
      (select 'agreement' as type, a.id, a.version from public.work_agreements a
        where a.work_order_id = p_work_order and a.owner_id = p_owner and a.status = 'pending' order by a.version desc limit 1)
      union all
      select 'permission', p.id, p.version from public.permissions p
        where p.work_order_id = p_work_order and p.owner_id = p_owner and p.status = 'pending' and (p.valid_until is null or p.valid_until >= now())
      union all
      select 'change_request', c.id, c.version from public.change_requests c
        where c.work_order_id = p_work_order and c.owner_id = p_owner and c.status = 'pending'
      union all
      select 'appointment', v.id, v.version from public.appointments v
        where v.work_order_id = p_work_order and v.owner_id = p_owner and v.status = 'proposed' and v_open
    ) x;
  if v_waiting = '[]'::jsonb or v_waiting is distinct from
     (select coalesce(jsonb_agg(e order by e ->> 'type', (e ->> 'id')::uuid), '[]') from jsonb_array_elements(p_parts) e) then
    raise exception 'what waits for an answer has changed' using errcode = 'P0001';
  end if;

  -- The estimate first: approving it opens the agreed overrun. Each approval moves the agreed total, so it is read again for each one.
  for v_part in select e ->> 'type' as type, (e ->> 'id')::uuid as id, (e ->> 'version')::integer as version
                  from jsonb_array_elements(p_parts) e
                 order by array_position(array['agreement', 'permission', 'change_request', 'appointment'], e ->> 'type'), e ->> 'id' loop
    select round(coalesce((select a.total_amount from public.work_agreements a
                            where a.work_order_id = p_work_order and a.status = 'approved' order by a.version desc limit 1), 0)
               + coalesce((select sum(ch.additional_amount) from public.change_requests ch
                            where ch.work_order_id = p_work_order and ch.status in ('approved', 'pre_approved')), 0), 2)::text
      into v_agreed;
    if v_first and p_snapshot ->> 'agreed_total' is distinct from v_agreed then
      raise exception 'what was shown differs from the current record' using errcode = 'P0001';
    end if;
    v_first := false;
    if v_part.type = 'appointment' then
      update public.appointments
         set status = case p_decision when 'approved' then 'confirmed' else 'declined' end,
             responded_by = p_token::text, response_note = null, requested_starts_at = null
       where id = v_part.id and work_order_id = p_work_order and owner_id = p_owner and version = v_part.version and status = 'proposed';
      if not found then
        raise exception 'the appointment changed' using errcode = 'P0001';
      end if;
    else
      insert into public.approvals (owner_id, work_order_id, agreement_id, permission_id, change_request_id, approval_type, decision,
                                    customer_identity_reference, request_version, snapshot)
      values (p_owner, p_work_order, case when v_part.type = 'agreement' then v_part.id end, case when v_part.type = 'permission' then v_part.id end,
              case when v_part.type = 'change_request' then v_part.id end, v_part.type, p_decision, p_token::text, v_part.version,
              jsonb_set(p_snapshot, '{agreed_total}', to_jsonb(v_agreed)));
    end if;
  end loop;
  return true;
end $$;
revoke execute on function public.answer_request(uuid, uuid, uuid, text, jsonb, jsonb) from public, anon, authenticated;
grant execute on function public.answer_request(uuid, uuid, uuid, text, jsonb, jsonb) to service_role;
