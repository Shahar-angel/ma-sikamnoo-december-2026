-- P4b round 1 (money): itemised agreements and changes, VAT from app_settings, agreed overrun cap, customer updates.
-- Money is calculated here and only here: the client never writes a computed amount, a rate or a total.

-- 1. Settings: one row, read by professionals, changed only by the operator (service role). History is append-only.
create table public.app_settings (
  id boolean primary key default true check (id),
  vat_rate numeric(5,2) not null default 18 check (vat_rate between 0 and 100 and vat_rate <> 'NaN'),
  updated_at timestamptz not null default now()
);
insert into public.app_settings (id) values (true);
create trigger set_updated_at before update on public.app_settings for each row execute function public.set_updated_at();

create table public.app_settings_history (
  id uuid primary key default gen_random_uuid(),
  old_rate numeric(5,2) not null,
  new_rate numeric(5,2) not null,
  changed_at timestamptz not null default now(),
  changed_by text not null default current_user
);
create trigger append_only before update or delete on public.app_settings_history
  for each row execute function public.reject_mutation();

create function public.app_settings_log() returns trigger language plpgsql set search_path = '' as $$
begin
  insert into public.app_settings_history (old_rate, new_rate) values (old.vat_rate, new.vat_rate);
  return null;
end $$;
create trigger app_settings_log after update on public.app_settings
  for each row when (old.vat_rate is distinct from new.vat_rate) execute function public.app_settings_log();

alter table public.app_settings enable row level security;
alter table public.app_settings_history enable row level security;
create policy read_all on public.app_settings for select to authenticated using (true);
revoke all on public.app_settings, public.app_settings_history from anon, authenticated;
revoke all on public.app_settings, public.app_settings_history from service_role;
grant select on public.app_settings to authenticated;
grant select on public.app_settings to service_role;
grant update (vat_rate) on public.app_settings to service_role;
grant select on public.app_settings_history to service_role;
grant insert (old_rate, new_rate) on public.app_settings_history to service_role; -- the trigger runs as the caller

-- 2. Money columns. Derived ones (vat_rate, subtotal, vat_amount, has_unknown) are written by the trigger only.
alter table public.work_agreements
  add column items jsonb,
  add column net_amount numeric(12,2) check (net_amount >= 0 and net_amount <> 'NaN'),
  add column add_vat boolean not null default false,
  add column vat_rate numeric(5,2) check (vat_rate between 0 and 100),
  add column subtotal numeric(12,2),
  add column vat_amount numeric(12,2),
  add column is_estimate boolean not null default false,
  add column has_unknown boolean not null default false,
  add column overrun_cap numeric(12,2) check (overrun_cap > 0 and overrun_cap <> 'NaN'),
  add constraint work_agreements_cap_ils check (overrun_cap is null or currency = 'ILS');
alter table public.change_requests
  add column items jsonb,
  add column net_amount numeric(12,2) check (net_amount >= 0 and net_amount <> 'NaN'),
  add column add_vat boolean not null default false,
  add column vat_rate numeric(5,2) check (vat_rate between 0 and 100),
  add column subtotal numeric(12,2),
  add column vat_amount numeric(12,2);

-- Existing rows are single final sums without VAT. Same total, no freeze trigger and no updated_at change.
alter table public.work_agreements disable trigger user;
update public.work_agreements set subtotal = total_amount, vat_amount = 0;
alter table public.work_agreements enable trigger user;
alter table public.change_requests disable trigger user;
update public.change_requests set subtotal = additional_amount, vat_amount = 0;
alter table public.change_requests enable trigger user;

grant insert (items, net_amount, add_vat, is_estimate, overrun_cap) on public.work_agreements to authenticated;
grant update (items, net_amount, add_vat, is_estimate, overrun_cap) on public.work_agreements to authenticated;
grant insert (items, net_amount, add_vat) on public.change_requests to authenticated;
grant update (items, net_amount, add_vat) on public.change_requests to authenticated;

-- 3. One trigger function for both tables (inline: nested calls would need EXECUTE for clients).
-- Fires before agreement_version / change_request_rules / binding_record_rules (alphabetical order).
create function public.money_rules() returns trigger language plpgsql set search_path = '' as $$
declare
  n jsonb := to_jsonb(new);
  o jsonb;
  agr boolean := tg_table_name = 'work_agreements';
  tc text := case tg_table_name when 'work_agreements' then 'total_amount' else 'additional_amount' end;
  est boolean := coalesce((to_jsonb(new) ->> 'is_estimate')::boolean, false);
  e jsonb;
  k text[];
  v_sum numeric := 0;
  v_unknown boolean := false;
  v_sub numeric(12,2);
  v_rate numeric(5,2);
  v_vat numeric(12,2);
  v_total numeric(12,2);
begin
  if tg_op = 'UPDATE' then
    o := to_jsonb(old);
    -- Nothing money-related was edited (e.g. a status change): derived fields never move, whatever app_settings says.
    if (n -> 'items', n -> 'net_amount', n -> 'add_vat', n -> tc, n -> 'is_estimate', n -> 'overrun_cap')
       is not distinct from (o -> 'items', o -> 'net_amount', o -> 'add_vat', o -> tc, o -> 'is_estimate', o -> 'overrun_cap') then
      new.vat_rate := old.vat_rate;
      new.subtotal := old.subtotal;
      new.vat_amount := old.vat_amount;
      if agr then new.has_unknown := old.has_unknown; end if;
      return new;
    end if;
    -- A frozen row is not recalculated: the freeze / decided-request rules refuse the edit.
    if (agr and old.status <> 'draft') or (not agr and old.status not in ('draft','pending')) then
      return new;
    end if;
  end if;

  if new.items is not null and new.net_amount is not null then
    raise exception 'items and net_amount are mutually exclusive' using errcode = '23514';
  end if;
  if new.items is not null then
    if jsonb_typeof(new.items) <> 'array' or jsonb_array_length(new.items) not between 1 and 50 then
      raise exception 'items must be an array of 1 to 50 lines' using errcode = '23514';
    end if;
    for e in select value from jsonb_array_elements(new.items) loop
      if jsonb_typeof(e) <> 'object' then
        raise exception 'an item must be an object' using errcode = '23514';
      end if;
      select array_agg(kk order by kk) into k from jsonb_object_keys(e) as kk;
      if k is distinct from array['amount','description','kind'] then
        raise exception 'an item must have exactly kind, description, amount' using errcode = '23514';
      end if;
      if jsonb_typeof(e -> 'kind') <> 'string' or (e ->> 'kind') not in ('part','labor','other')
         or jsonb_typeof(e -> 'description') <> 'string'
         or length(btrim(e ->> 'description', E' \t\r\n')) not between 1 and 200
         or jsonb_typeof(e -> 'amount') not in ('null','string') then
        raise exception 'invalid item' using errcode = '23514';
      end if;
      if jsonb_typeof(e -> 'amount') = 'null' then
        if not est then
          raise exception 'an unknown amount is allowed only in an estimate' using errcode = '23514';
        end if;
        v_unknown := true;
      elsif (e ->> 'amount') !~ '^[0-9]{1,10}(\.[0-9]{1,2})?$' then
        raise exception 'invalid item amount' using errcode = '23514';
      else
        v_sum := v_sum + (e ->> 'amount')::numeric;
      end if;
    end loop;
    v_sub := v_sum::numeric(12,2);
  elsif new.net_amount is not null then
    v_sub := new.net_amount;
  else
    v_sub := (n ->> tc)::numeric(12,2); -- legacy: one final sum, no VAT
    if new.add_vat then
      raise exception 'VAT can be added only to items or a net amount' using errcode = '23514';
    end if;
  end if;

  if new.add_vat then
    if tg_op = 'UPDATE' then v_rate := old.vat_rate; end if; -- an existing rate never moves
    if v_rate is null then
      select s.vat_rate into v_rate from public.app_settings s;
      if v_rate is null then
        raise exception 'the VAT rate is not configured' using errcode = 'P0001';
      end if;
    end if;
  end if;
  v_vat := round(v_sub * coalesce(v_rate, 0) / 100, 2);
  v_total := v_sub + v_vat;

  new.vat_rate := v_rate;
  new.subtotal := v_sub;
  new.vat_amount := v_vat;
  if agr then
    new.has_unknown := v_unknown;
    new.total_amount := v_total;
  else
    new.additional_amount := v_total;
  end if;
  return new;
end $$;
create trigger agreement_money before insert or update on public.work_agreements
  for each row execute function public.money_rules();
create trigger change_request_money before insert or update on public.change_requests
  for each row execute function public.money_rules();

-- 4. Same as before, plus: a change in items, net_amount or add_vat is an edit too.
create or replace function public.change_request_rules() returns trigger language plpgsql set search_path = '' as $$
begin
  if tg_op = 'INSERT' then
    new.version := 1;
    if current_user = 'authenticated' and new.status not in ('draft','pending') then
      raise exception 'only the customer portal can decide a request' using errcode = '42501';
    end if;
    return new;
  end if;
  if (new.description, new.additional_amount, new.additional_time, new.items, new.net_amount, new.add_vat)
     is distinct from (old.description, old.additional_amount, old.additional_time, old.items, old.net_amount, old.add_vat) then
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

-- 5. A permission can come from an agreement (the agreed overrun). Not client-writable (no column grant).
alter table public.permissions add column agreement_id uuid,
  add constraint permissions_agreement_fk foreign key (agreement_id, work_order_id, owner_id)
    references public.work_agreements (id, work_order_id, owner_id) on delete restrict;
create unique index permissions_one_per_agreement on public.permissions (agreement_id) where agreement_id is not null;
create index on public.permissions (agreement_id, work_order_id, owner_id);

-- 6. Approval: from the latest definition, plus the agreed overrun of an approved agreement.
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
  v_cap numeric;
  v_unknown boolean;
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
    select to_jsonb(t), t.version, t.status, t.terms, 'סכום ' || t.total_amount || ' ' || t.currency, t.overrun_cap, t.has_unknown
      into v_target, v_version, v_status, v_label, v_amount, v_cap, v_unknown
      from public.work_agreements t where t.id = new.agreement_id for update;
    if v_cap is not null then
      v_amount := v_amount || ' כולל חריגה מוסכמת עד ' || v_cap;
    end if;
    if v_unknown then
      v_amount := v_amount || ' (הערכה חלקית, יש פריט שמחירו עוד לא ידוע)';
    end if;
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
      -- The agreed overrun follows the approved agreement: the old one ends, the new one (if any) starts.
      update public.permissions set status = 'revoked'
        where work_order_id = new.work_order_id and agreement_id is not null and status = 'approved';
      if v_cap is not null then
        insert into public.permissions (owner_id, work_order_id, agreement_id, maximum_amount, permitted_scope, status, approved_at)
        values (new.owner_id, new.work_order_id, new.agreement_id, v_cap, 'חריגה שסוכמה בהערכה', 'approved', now());
      end if;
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

-- 7. Customer updates: one row per change charged to a permission. "Seen" and a question are written once, never an approval.
create table public.customer_updates (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  work_order_id uuid not null,
  change_request_id uuid not null unique,
  created_at timestamptz not null default now(),
  seen_at timestamptz,
  question text check (length(btrim(question, E' 	
')) between 1 and 1000),
  question_at timestamptz,
  foreign key (work_order_id, owner_id) references public.work_orders (id, owner_id) on delete restrict,
  foreign key (change_request_id, work_order_id, owner_id)
    references public.change_requests (id, work_order_id, owner_id) on delete restrict
);
create index on public.customer_updates (work_order_id, owner_id, created_at);
create index on public.customer_updates (owner_id);

create function public.customer_update_rules() returns trigger language plpgsql set search_path = '' as $$
begin
  if (to_jsonb(new) - 'seen_at' - 'question' - 'question_at') is distinct from (to_jsonb(old) - 'seen_at' - 'question' - 'question_at') then
    raise exception 'customer_updates columns are immutable' using errcode = '42501';
  end if;
  if (old.seen_at is not null and new.seen_at is distinct from old.seen_at)
     or (old.question is not null and new.question is distinct from old.question) then
    raise exception 'seen and question are written once' using errcode = '42501';
  end if;
  new.seen_at := case when old.seen_at is null and new.seen_at is not null then now() else old.seen_at end;
  if old.question is null and new.question is not null then
    new.question_at := now();
    insert into public.work_events (owner_id, work_order_id, event_type, description, source_type)
    values (new.owner_id, new.work_order_id, 'customer_communication', 'שאלת לקוח על עדכון: ' || new.question, 'original');
  else
    new.question_at := old.question_at;
  end if;
  return new;
end $$;
create trigger customer_update_rules before update on public.customer_updates
  for each row execute function public.customer_update_rules();

alter table public.customer_updates enable row level security;
create policy own_select on public.customer_updates for select to authenticated using (owner_id = (select auth.uid()));
revoke all on public.customer_updates from anon, authenticated;
revoke all on public.customer_updates from service_role;
grant select on public.customer_updates to authenticated;
grant select, insert on public.customer_updates to service_role;
grant update (seen_at, question, question_at) on public.customer_updates to service_role;

-- 8. Pre-approval: from the latest definition. A permission that came from an agreement counts every
-- pre-approved change of the work order, also those charged to an earlier (revoked) agreement's permission.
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
  if p.agreement_id is not null then
    select coalesce(sum(ch.additional_amount), 0) into used
      from public.change_requests ch join public.permissions pp on pp.id = ch.covered_by_permission_id
      where ch.work_order_id = p.work_order_id and ch.status = 'pre_approved' and pp.agreement_id is not null;
  else
    select coalesce(sum(additional_amount), 0) into used
      from public.change_requests where covered_by_permission_id = p.id and status = 'pre_approved';
  end if;
  if used + c.additional_amount > p.maximum_amount then
    return false;
  end if;
  update public.change_requests set status = 'pre_approved', covered_by_permission_id = p.id where id = c.id;
  insert into public.work_events (owner_id, work_order_id, event_type, description, source_type, source_reference)
  values (c.owner_id, c.work_order_id, 'change',
          'בוצע במסגרת הרשאה מראש: ' || c.description || ' (סכום ' || c.additional_amount || ')',
          'professional_confirmed', 'permission ' || p.id);
  insert into public.customer_updates (owner_id, work_order_id, change_request_id) values (c.owner_id, c.work_order_id, c.id);
  return true;
end $$;

-- 9. Supabase's default privileges hand every new table and function to anon, authenticated and service_role.
-- Take back what nobody needs: history cannot be deleted or truncated by any role, triggers need no EXECUTE.
revoke all on all tables in schema public from anon;
revoke delete, truncate, references, trigger on all tables in schema public from authenticated, service_role;
revoke all on all sequences in schema public from anon, authenticated, service_role;
revoke execute on all functions in schema public from public, anon, authenticated, service_role;
grant execute on function public.apply_preapproved_change(uuid, uuid, integer) to service_role;
