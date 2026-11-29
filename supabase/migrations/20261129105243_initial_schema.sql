-- Tables, constraints, indexes and integrity triggers. Access control is in the next migration.

create function public.set_updated_at() returns trigger language plpgsql set search_path = '' as $$
begin
  new.updated_at := now();
  return new;
end $$;

create table public.profiles (
  id uuid primary key references auth.users (id) on delete restrict,
  full_name text not null check (length(trim(full_name)) between 1 and 120),
  phone text,
  business_name text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.customers (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references public.profiles (id) on delete restrict,
  full_name text not null check (length(trim(full_name)) between 1 and 120),
  phone text not null check (length(trim(phone)) between 1 and 30),
  email text,
  address text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (id, owner_id)
);

-- Children reference (id, owner_id), so a row can never point at another owner's record.
create table public.work_orders (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references public.profiles (id) on delete restrict,
  customer_id uuid not null,
  title text not null check (length(trim(title)) between 1 and 200),
  description text,
  address text,
  status text not null default 'draft' check (status in
    ('draft','open','awaiting_customer_approval','awaiting_action','in_progress','completed','closed')),
  opened_at timestamptz,
  completed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (id, owner_id),
  foreign key (customer_id, owner_id) references public.customers (id, owner_id) on delete restrict
);

create table public.work_agreements (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  work_order_id uuid not null,
  total_amount numeric(12,2) not null check (total_amount >= 0),
  currency text not null default 'ILS' check (currency ~ '^[A-Z]{3}$'),
  terms text not null check (length(trim(terms)) > 0),
  version integer not null default 1 check (version > 0),
  status text not null default 'draft' check (status in ('draft','pending','approved','rejected','superseded')),
  created_at timestamptz not null default now(),
  unique (work_order_id, version),
  unique (id, work_order_id, owner_id),
  foreign key (work_order_id, owner_id) references public.work_orders (id, owner_id) on delete restrict
);

create table public.permissions (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  work_order_id uuid not null,
  permission_type text not null default 'additional_work' check (permission_type in ('additional_work')),
  maximum_amount numeric(12,2) not null check (maximum_amount > 0),
  permitted_scope text not null check (length(trim(permitted_scope)) > 0),
  conditions text,
  valid_until timestamptz,
  approved_at timestamptz,
  status text not null default 'draft' check (status in ('draft','pending','approved','rejected','revoked')),
  version integer not null default 1 check (version > 0),
  created_at timestamptz not null default now(),
  unique (id, work_order_id, owner_id),
  foreign key (work_order_id, owner_id) references public.work_orders (id, owner_id) on delete restrict
);

create table public.change_requests (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  work_order_id uuid not null,
  description text not null check (length(trim(description)) > 0),
  additional_amount numeric(12,2) not null default 0 check (additional_amount >= 0),
  additional_time text,
  status text not null default 'draft' check (status in
    ('draft','pending','approved','rejected','pre_approved','cancelled')),
  version integer not null default 1 check (version > 0),
  covered_by_permission_id uuid,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (id, work_order_id, owner_id),
  check ((status = 'pre_approved') = (covered_by_permission_id is not null)),
  foreign key (work_order_id, owner_id) references public.work_orders (id, owner_id) on delete restrict,
  foreign key (covered_by_permission_id, work_order_id, owner_id)
    references public.permissions (id, work_order_id, owner_id) on delete restrict
);

create table public.work_events (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  work_order_id uuid not null,
  event_type text not null check (event_type in
    ('initial_diagnosis','original_agreement','price_documentation','customer_communication','new_finding',
     'change','approval','file','work_progress','completion_summary','correction','system')),
  description text not null check (length(trim(description)) > 0),
  source_type text not null check (source_type in
    ('original','ai_extracted','ai_inference','professional_confirmed','customer_approved')),
  source_reference text,
  visibility text not null default 'customer' check (visibility in ('customer','internal')),
  created_by uuid references public.profiles (id) on delete restrict, -- null: recorded by the portal or the database
  corrects_event_id uuid,
  created_at timestamptz not null default now(),
  unique (id, work_order_id, owner_id),
  -- Business events can never be hidden from the customer; only system events may be internal.
  check (visibility = 'customer' or event_type = 'system'),
  check ((event_type = 'correction') = (corrects_event_id is not null)),
  foreign key (work_order_id, owner_id) references public.work_orders (id, owner_id) on delete restrict,
  foreign key (corrects_event_id, work_order_id, owner_id)
    references public.work_events (id, work_order_id, owner_id) on delete restrict
);

create table public.approvals (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  work_order_id uuid not null,
  change_request_id uuid,
  agreement_id uuid,
  permission_id uuid,
  approval_type text not null check (approval_type in ('agreement','change_request','permission')),
  decision text not null check (decision in ('approved','rejected')),
  customer_identity_reference text not null, -- portal_tokens.id of the link used
  request_version integer not null,
  approved_at timestamptz not null default now(), -- when the decision was made, either way
  created_at timestamptz not null default now(),
  check (num_nonnulls(change_request_id, agreement_id, permission_id) = 1),
  check (case approval_type when 'agreement' then agreement_id is not null
                            when 'change_request' then change_request_id is not null
                            else permission_id is not null end),
  foreign key (work_order_id, owner_id) references public.work_orders (id, owner_id) on delete restrict,
  foreign key (change_request_id, work_order_id, owner_id)
    references public.change_requests (id, work_order_id, owner_id) on delete restrict,
  foreign key (agreement_id, work_order_id, owner_id)
    references public.work_agreements (id, work_order_id, owner_id) on delete restrict,
  foreign key (permission_id, work_order_id, owner_id)
    references public.permissions (id, work_order_id, owner_id) on delete restrict
);

create table public.attachments (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  work_order_id uuid not null,
  event_id uuid,
  file_name text not null,
  file_type text not null,
  storage_path text not null unique,
  transcription_text text,
  created_at timestamptz not null default now(),
  check (storage_path like owner_id::text || '/' || work_order_id::text || '/%'),
  foreign key (work_order_id, owner_id) references public.work_orders (id, owner_id) on delete restrict,
  foreign key (event_id, work_order_id, owner_id)
    references public.work_events (id, work_order_id, owner_id) on delete restrict
);

create table public.ai_tasks (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references public.profiles (id) on delete restrict,
  work_order_id uuid, -- null while the AI is only proposing a new work order
  task_type text not null,
  input_reference text,
  result jsonb,
  confidence numeric(4,3) check (confidence between 0 and 1),
  status text not null default 'pending' check (status in
    ('pending','completed','failed','needs_clarification','confirmed','dismissed')),
  created_at timestamptz not null default now(),
  foreign key (work_order_id, owner_id) references public.work_orders (id, owner_id) on delete restrict
);

create table public.notifications (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  work_order_id uuid not null,
  notification_type text not null,
  destination text not null,
  status text not null default 'pending' check (status in ('pending','manual_copy','sent','failed')),
  sent_at timestamptz,
  created_at timestamptz not null default now(),
  foreign key (work_order_id, owner_id) references public.work_orders (id, owner_id) on delete restrict
);

-- Added beyond the spec list: required by sections 8 and 13 (hashed portal links, audit log).
create table public.portal_tokens (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  work_order_id uuid not null,
  token_hash text not null unique check (token_hash ~ '^[0-9a-f]{64}$'), -- sha-256 hex; the raw token is never stored
  expires_at timestamptz not null,
  revoked_at timestamptz,
  last_used_at timestamptz,
  created_at timestamptz not null default now(),
  foreign key (work_order_id, owner_id) references public.work_orders (id, owner_id) on delete restrict
);

create table public.audit_log (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references public.profiles (id) on delete restrict,
  work_order_id uuid,
  actor text not null check (actor in ('professional','customer','system')),
  action text not null,
  details jsonb not null default '{}',
  created_at timestamptz not null default now(),
  foreign key (work_order_id, owner_id) references public.work_orders (id, owner_id) on delete restrict
);

create index on public.customers (owner_id);
create index on public.work_orders (owner_id, status);
create index on public.work_orders (customer_id, owner_id);
create index on public.work_agreements (owner_id);
create index on public.permissions (work_order_id, owner_id);
create index on public.permissions (owner_id);
create index on public.change_requests (work_order_id, owner_id);
create index on public.change_requests (owner_id);
create index on public.change_requests (covered_by_permission_id);
create index on public.work_events (work_order_id, created_at);
create index on public.work_events (owner_id);
create index on public.approvals (work_order_id, created_at);
create index on public.approvals (owner_id);
create index on public.approvals (change_request_id);
create index on public.attachments (work_order_id, owner_id);
create index on public.attachments (owner_id);
create index on public.attachments (event_id);
create index on public.ai_tasks (owner_id, work_order_id);
create index on public.notifications (work_order_id, owner_id);
create index on public.notifications (owner_id);
create index on public.portal_tokens (work_order_id, owner_id);
create index on public.audit_log (owner_id, created_at);
-- Only one agreement can be the binding baseline.
create unique index one_approved_agreement on public.work_agreements (work_order_id) where status = 'approved';

create trigger set_updated_at before update on public.profiles for each row execute function public.set_updated_at();
create trigger set_updated_at before update on public.customers for each row execute function public.set_updated_at();
create trigger set_updated_at before update on public.work_orders for each row execute function public.set_updated_at();
create trigger set_updated_at before update on public.change_requests for each row execute function public.set_updated_at();

-- History is append-only for every role, service_role included.
create function public.reject_mutation() returns trigger language plpgsql set search_path = '' as $$
begin
  raise exception '% is append-only', tg_table_name using errcode = '42501';
end $$;
create trigger append_only before update or delete on public.work_events for each row execute function public.reject_mutation();
create trigger append_only before update or delete on public.approvals for each row execute function public.reject_mutation();
create trigger append_only before update or delete on public.audit_log for each row execute function public.reject_mutation();

-- Editing a change request makes a new version and voids any earlier decision or coverage.
create function public.change_request_rules() returns trigger language plpgsql set search_path = '' as $$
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
    if old.status = 'cancelled' then
      raise exception 'a cancelled request cannot be edited' using errcode = '42501';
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
create trigger change_request_rules before insert or update on public.change_requests
  for each row execute function public.change_request_rules();

-- Agreements and permissions are frozen once they leave draft. A new agreement is a new version row.
create function public.binding_record_rules() returns trigger language plpgsql set search_path = '' as $$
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
      and not (tg_table_name = 'permissions' and new.status = 'revoked') then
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
create trigger binding_record_rules before insert or update on public.work_agreements
  for each row execute function public.binding_record_rules();
create trigger binding_record_rules before insert or update on public.permissions
  for each row execute function public.binding_record_rules();

-- Recording an approval checks the exact version and applies the decision in the same transaction.
create function public.apply_approval() returns trigger language plpgsql set search_path = '' as $$
declare
  v_version integer;
  v_status text;
  v_label text;
begin
  if new.change_request_id is not null then
    select version, status, description into v_version, v_status, v_label
      from public.change_requests where id = new.change_request_id for update;
  elsif new.agreement_id is not null then
    select version, status, terms into v_version, v_status, v_label
      from public.work_agreements where id = new.agreement_id for update;
  else
    select version, status, permitted_scope into v_version, v_status, v_label
      from public.permissions where id = new.permission_id for update;
  end if;
  if v_status is distinct from 'pending' then
    raise exception 'request is not awaiting a decision' using errcode = 'P0001';
  end if;
  if v_version is distinct from new.request_version then
    raise exception 'request changed since it was shown (version %, current %)', new.request_version, v_version
      using errcode = 'P0001';
  end if;

  if new.change_request_id is not null then
    update public.change_requests set status = new.decision where id = new.change_request_id;
  elsif new.agreement_id is not null then
    if new.decision = 'approved' then
      update public.work_agreements set status = 'superseded'
        where work_order_id = new.work_order_id and status = 'approved';
    end if;
    update public.work_agreements set status = new.decision where id = new.agreement_id;
  else
    update public.permissions
      set status = new.decision, approved_at = case when new.decision = 'approved' then now() end
      where id = new.permission_id;
  end if;

  insert into public.work_events (owner_id, work_order_id, event_type, description, source_type, source_reference)
  values (new.owner_id, new.work_order_id, 'approval',
          case new.decision when 'approved' then 'הלקוח אישר: ' else 'הלקוח דחה: ' end || v_label,
          'customer_approved', new.approval_type || ' v' || new.request_version);
  return new;
end $$;
create trigger apply_approval before insert on public.approvals
  for each row execute function public.apply_approval();

-- Cumulative cap: the sum of everything charged to a permission can never pass its maximum.
-- The backend calls this only after the professional has confirmed the change is within the scope.
create function public.apply_preapproved_change(p_change_id uuid, p_permission_id uuid, p_version integer)
returns boolean language plpgsql set search_path = '' as $$
declare
  c public.change_requests;
  p public.permissions;
  used numeric;
begin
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
          'בוצע במסגרת הרשאה מראש: ' || c.description, 'professional_confirmed', 'permission ' || p.id);
  return true;
end $$;
