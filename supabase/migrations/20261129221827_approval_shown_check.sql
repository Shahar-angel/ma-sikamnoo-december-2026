-- M1: the approval must carry what the customer was shown, and the database compares it with the locked rows.
-- The caller (portal service) passes {"work_order":{title,description,address},"customer":{full_name,phone,address},
-- "agreed_total":"<numeric text>"}; anything different or missing is P0001. The stored snapshot is built from the
-- locked rows (plus the target), never from the caller's values.
create or replace function public.apply_approval() returns trigger language plpgsql set search_path = '' as $$
declare
  v_version integer;
  v_status text;
  v_label text;
  v_amount text;
  v_target jsonb;
  v_customer_id uuid;
  v_wo jsonb;
  v_cust jsonb;
  v_agreed text;
begin
  -- Work order first for every type: decisions and pre-approvals on one job queue in the same order.
  select jsonb_build_object('title', w.title, 'description', w.description, 'address', w.address), w.customer_id
    into v_wo, v_customer_id
    from public.work_orders w where w.id = new.work_order_id for update;
  -- Then the customer, so an edit cannot slip in between the comparison and the insert.
  select jsonb_build_object('full_name', c.full_name, 'phone', c.phone, 'address', c.address)
    into v_cust
    from public.customers c where c.id = v_customer_id and c.owner_id = new.owner_id for update;
  if new.change_request_id is not null then
    select to_jsonb(t), t.version, t.status, t.description, 'סכום ' || t.additional_amount
      into v_target, v_version, v_status, v_label, v_amount
      from public.change_requests t where t.id = new.change_request_id for update;
  elsif new.agreement_id is not null then
    select to_jsonb(t), t.version, t.status, t.terms, 'סכום ' || t.total_amount || ' ' || t.currency
      into v_target, v_version, v_status, v_label, v_amount
      from public.work_agreements t where t.id = new.agreement_id for update;
  else
    select to_jsonb(t), t.version, t.status, t.permitted_scope, 'תקרה ' || t.maximum_amount
      into v_target, v_version, v_status, v_label, v_amount
      from public.permissions t where t.id = new.permission_id for update;
  end if;
  if v_status is distinct from 'pending' then
    raise exception 'request is not awaiting a decision' using errcode = 'P0001';
  end if;
  if v_version is distinct from new.request_version then
    raise exception 'request changed since it was shown (version %, current %)', new.request_version, v_version
      using errcode = 'P0001';
  end if;

  -- agreed total = approved agreement + approved and pre-approved changes of this work order (before this decision)
  select round(coalesce((select a.total_amount from public.work_agreements a
                          where a.work_order_id = new.work_order_id and a.status = 'approved'
                          order by a.version desc limit 1), 0)
             + coalesce((select sum(ch.additional_amount) from public.change_requests ch
                          where ch.work_order_id = new.work_order_id and ch.status in ('approved', 'pre_approved')), 0), 2)::text
    into v_agreed;
  if v_wo is null or v_cust is null
     or new.snapshot -> 'work_order' is distinct from v_wo
     or new.snapshot -> 'customer' is distinct from v_cust
     or jsonb_typeof(new.snapshot -> 'agreed_total') is distinct from 'string'
     or new.snapshot ->> 'agreed_total' is distinct from v_agreed then
    raise exception 'what was shown differs from the current record' using errcode = 'P0001';
  end if;
  new.snapshot := jsonb_build_object('target', v_target, 'customer', v_cust, 'work_order', v_wo, 'agreed_total', v_agreed);

  if new.change_request_id is not null then
    update public.change_requests set status = new.decision where id = new.change_request_id;
  elsif new.agreement_id is not null then
    if new.decision = 'approved' then
      if exists (select 1 from public.work_agreements
                 where work_order_id = new.work_order_id and status = 'approved' and version > v_version) then
        raise exception 'a newer agreement is already approved' using errcode = 'P0001';
      end if;
      update public.work_agreements set status = 'superseded'
        where work_order_id = new.work_order_id and id <> new.agreement_id
          and (status = 'approved' or (status = 'pending' and version < v_version));
    end if;
    update public.work_agreements set status = new.decision where id = new.agreement_id;
  else
    update public.permissions
      set status = new.decision, approved_at = case when new.decision = 'approved' then now() end
      where id = new.permission_id;
  end if;

  insert into public.work_events (owner_id, work_order_id, event_type, description, source_type, source_reference)
  values (new.owner_id, new.work_order_id, 'approval',
          case new.decision when 'approved' then 'הלקוח אישר: ' else 'הלקוח דחה: ' end || v_label || ' (' || v_amount || ')',
          'customer_approved', new.approval_type || ' v' || new.request_version);
  return new;
end $$;
