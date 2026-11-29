-- Schema hardening (security findings B1-B6, N): column-level grants, database-set fields,
-- frozen decided requests, approval snapshots, stale-agreement guard, strict file paths.

-- 1. Column grants: a professional can write only the columns that are theirs to write.
-- Ids, timestamps, versions, owner/customer links of existing rows and decision fields are never client-writable.
revoke insert, update on all tables in schema public from authenticated;

grant insert (id, full_name, phone, business_name) on public.profiles to authenticated;
grant update (full_name, phone, business_name) on public.profiles to authenticated;
grant insert (owner_id, full_name, phone, email, address) on public.customers to authenticated;
grant update (full_name, phone, email, address) on public.customers to authenticated;
grant insert (owner_id, customer_id, title, description, address, status) on public.work_orders to authenticated;
grant update (title, description, address, status) on public.work_orders to authenticated; -- not customer_id (B3)
grant insert (owner_id, work_order_id, total_amount, currency, terms, status) on public.work_agreements to authenticated;
grant update (total_amount, currency, terms, status) on public.work_agreements to authenticated;
grant insert (owner_id, work_order_id, permission_type, maximum_amount, permitted_scope, conditions, valid_until, status)
  on public.permissions to authenticated;
grant update (maximum_amount, permitted_scope, conditions, valid_until, status) on public.permissions to authenticated;
grant insert (owner_id, work_order_id, description, additional_amount, additional_time, status)
  on public.change_requests to authenticated;
grant update (description, additional_amount, additional_time, status) on public.change_requests to authenticated;
grant insert (owner_id, work_order_id, event_type, description, source_type, source_reference, visibility, created_by,
              corrects_event_id) on public.work_events to authenticated;
grant insert (owner_id, work_order_id, event_id, file_name, file_type, storage_path) on public.attachments to authenticated;
grant update (transcription_text) on public.attachments to authenticated;
grant insert (owner_id, work_order_id, task_type, input_reference, result, confidence, status) on public.ai_tasks to authenticated;
grant update (work_order_id, result, confidence, status) on public.ai_tasks to authenticated;
grant insert (owner_id, work_order_id, notification_type, destination, status, sent_at) on public.notifications to authenticated;
grant update (status, sent_at) on public.notifications to authenticated;

-- 2. opened_at / completed_at are set by the database. Other roles (the seed) may pass opened_at on insert.
create function public.work_order_dates() returns trigger language plpgsql set search_path = '' as $$
begin
  if tg_op = 'INSERT' then
    new.opened_at := coalesce(new.opened_at, case when new.status <> 'draft' then now() end);
    new.completed_at := coalesce(new.completed_at, case when new.status = 'completed' then now() end);
  else
    new.opened_at := coalesce(old.opened_at, case when new.status <> 'draft' then now() end);
    new.completed_at := case when new.status = 'completed' and old.status <> 'completed' then now()
                             else old.completed_at end;
  end if;
  return new;
end $$;
create trigger work_order_dates before insert or update on public.work_orders
  for each row execute function public.work_order_dates();

-- 3. Agreement versions are assigned here; the unique constraint settles races.
create function public.agreement_version() returns trigger language plpgsql set search_path = '' as $$
begin
  select coalesce(max(version), 0) + 1 into new.version
    from public.work_agreements where work_order_id = new.work_order_id;
  return new;
end $$;
create trigger agreement_version before insert on public.work_agreements
  for each row execute function public.agreement_version();

-- Same as before, plus: a professional may withdraw a pending agreement (pending -> superseded).
create or replace function public.binding_record_rules() returns trigger language plpgsql set search_path = '' as $$
begin
  if tg_op = 'UPDATE' then
    if old.status <> 'draft'
       and (to_jsonb(new) - 'status' - 'approved_at') is distinct from (to_jsonb(old) - 'status' - 'approved_at') then
      raise exception '% is frozen after draft', tg_table_name using errcode = '42501';
    end if;
  end if;
  if current_user = 'authenticated' then
    if tg_op = 'INSERT' then
      if new.status not in ('draft','pending') then
        raise exception 'only the customer portal can approve' using errcode = '42501';
      end if;
    elsif new.status is distinct from old.status
      and not (old.status = 'draft' and new.status = 'pending')
      and not (tg_table_name = 'permissions' and new.status = 'revoked')
      and not (tg_table_name = 'work_agreements' and old.status = 'pending' and new.status = 'superseded') then
      raise exception 'only the customer portal can approve' using errcode = '42501';
    end if;
    if tg_table_name = 'permissions' then
      if tg_op = 'INSERT' then
        new.approved_at := null;
      else
        new.approved_at := old.approved_at;
      end if;
    end if;
  end if;
  return new;
end $$;

-- 4. A decided request is frozen for every role: a changed request needs a new request (B2).
create or replace function public.change_request_rules() returns trigger language plpgsql set search_path = '' as $$
begin
  if tg_op = 'INSERT' then
    new.version := 1;
    if current_user = 'authenticated' and new.status not in ('draft','pending') then
      raise exception 'only the customer portal can decide a request' using errcode = '42501';
    end if;
    return new;
  end if;
  if (new.description, new.additional_amount, new.additional_time)
     is distinct from (old.description, old.additional_amount, old.additional_time) then
    if old.status in ('approved','rejected','pre_approved','cancelled') then
      raise exception 'a decided request cannot be edited, create a new one' using errcode = '42501';
    end if;
    new.version := old.version + 1;
    new.status := 'draft';
    new.covered_by_permission_id := null;
    return new;
  end if;
  new.version := old.version;
  if current_user = 'authenticated'
     and ((new.status is distinct from old.status
           and not (old.status in ('draft','pending') and new.status in ('draft','pending','cancelled')))
          or new.covered_by_permission_id is distinct from old.covered_by_permission_id) then
    raise exception 'only the customer portal can decide a request' using errcode = '42501';
  end if;
  return new;
end $$;

-- 5 + 6. Approvals keep a snapshot of the record at decision time, and agreements cannot go backwards.
-- default only to backfill existing rows; apply_approval always sets the value.
alter table public.approvals add column snapshot jsonb not null default '{}';
alter table public.approvals alter column snapshot drop default;

create or replace function public.apply_approval() returns trigger language plpgsql set search_path = '' as $$
declare
  v_version integer;
  v_status text;
  v_label text;
  v_amount text;
  v_target jsonb;
begin
  -- Work order first for every type: decisions and pre-approvals on one job queue in the same order.
  perform 1 from public.work_orders where id = new.work_order_id for update;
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

  select jsonb_build_object('target', v_target,
           'customer', jsonb_build_object('full_name', c.full_name, 'phone', c.phone, 'address', c.address),
           'work_order', jsonb_build_object('title', w.title, 'description', w.description, 'address', w.address))
    into new.snapshot
    from public.work_orders w join public.customers c on c.id = w.customer_id and c.owner_id = w.owner_id
    where w.id = new.work_order_id;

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

-- Same as before, plus: lock the work order first (same order as apply_approval, no deadlock) and put the amount in the event.
create or replace function public.apply_preapproved_change(p_change_id uuid, p_permission_id uuid, p_version integer)
returns boolean language plpgsql set search_path = '' as $$
declare
  c public.change_requests;
  p public.permissions;
  used numeric;
  v_wo uuid;
begin
  select work_order_id into v_wo from public.change_requests where id = p_change_id;
  perform 1 from public.work_orders where id = v_wo for update;
  select * into c from public.change_requests where id = p_change_id for update;
  -- Locking the permission serializes concurrent charges against the same cap.
  select * into p from public.permissions where id = p_permission_id for update;
  if c.id is null or p.id is null or c.work_order_id <> p.work_order_id or c.owner_id <> p.owner_id then
    raise exception 'change and permission do not match' using errcode = 'P0001';
  end if;
  if c.status not in ('draft','pending') or c.version <> p_version then
    raise exception 'change is not in an applicable state' using errcode = 'P0001';
  end if;
  if p.status <> 'approved' or (p.valid_until is not null and p.valid_until < now()) then
    return false;
  end if;
  select coalesce(sum(additional_amount), 0) into used
    from public.change_requests where covered_by_permission_id = p.id and status = 'pre_approved';
  if used + c.additional_amount > p.maximum_amount then
    return false;
  end if;
  update public.change_requests set status = 'pre_approved', covered_by_permission_id = p.id where id = c.id;
  insert into public.work_events (owner_id, work_order_id, event_type, description, source_type, source_reference)
  values (c.owner_id, c.work_order_id, 'change',
          'בוצע במסגרת הרשאה מראש: ' || c.description || ' (סכום ' || c.additional_amount || ')',
          'professional_confirmed', 'permission ' || p.id);
  return true;
end $$;

-- 7. Attachments: the transcription is written once; the path is strictly owner/work order/file.
create function public.attachment_rules() returns trigger language plpgsql set search_path = '' as $$
begin
  if old.transcription_text is not null and new.transcription_text is distinct from old.transcription_text then
    raise exception 'a transcription can be set only once' using errcode = '42501';
  end if;
  return new;
end $$;
create trigger attachment_rules before update on public.attachments
  for each row execute function public.attachment_rules();

do $$
declare c text;
begin
  for c in select conname from pg_constraint
           where conrelid = 'public.attachments'::regclass and contype = 'c'
             and pg_get_constraintdef(oid) like '%storage_path%' loop
    execute format('alter table public.attachments drop constraint %I', c);
  end loop;
end $$;
alter table public.attachments add constraint attachments_storage_path_check
  check (storage_path ~ ('^' || owner_id::text || '/' || work_order_id::text || '/[0-9a-f-]{36}(\.[a-z0-9]{1,5})?$'));

drop policy work_files_insert on storage.objects;
create policy work_files_insert on storage.objects for insert to authenticated
  with check (bucket_id = 'work-files'
    and name ~ '^[0-9a-f-]{36}/[0-9a-f-]{36}/[0-9a-f-]{36}(\.[a-z0-9]{1,5})?$'
    and (storage.foldername(name))[1] = (select auth.uid())::text
    and exists (select 1 from public.work_orders w
                where w.owner_id = (select auth.uid()) and w.id::text = (storage.foldername(objects.name))[2]));

-- 8. NaN passes the existing >= / > checks.
alter table public.work_agreements add constraint work_agreements_total_amount_not_nan check (total_amount <> 'NaN');
alter table public.permissions add constraint permissions_maximum_amount_not_nan check (maximum_amount <> 'NaN');
alter table public.change_requests add constraint change_requests_additional_amount_not_nan check (additional_amount <> 'NaN');

-- 9. A professional cannot mimic the pre-approval event the database writes.
drop policy own_insert on public.work_events;
create policy own_insert on public.work_events for insert to authenticated with check (
  owner_id = (select auth.uid()) and created_by = (select auth.uid())
  and source_type <> 'customer_approved' and event_type <> 'approval'
  and coalesce(source_reference, '') not ilike 'permission %');
