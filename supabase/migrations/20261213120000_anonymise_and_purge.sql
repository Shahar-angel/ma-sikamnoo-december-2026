-- Grok review (13.12.2026), batch 2, G-03: a way to delete a customer's personal details, and a mark for files whose stored copy was purged.
-- anonymise_customer blanks the customer's contact details and the free text of their jobs (the address and the opening description), revokes their portal links and
-- writes the audit row. It does NOT touch approvals (append-only: the snapshot of what the customer approved stays as it was), agreements, amounts or the timeline,
-- so every total and every signed approval still verifies. Job titles, timeline texts and the customer's own questions are kept as written (the professional's record).
-- Only the service role can call it (the owner's decision on when and how is still open: no route calls it yet).
create function public.anonymise_customer(p_owner uuid, p_customer uuid) returns boolean
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
begin
  if not exists (select 1 from public.customers c where c.id = p_customer and c.owner_id = p_owner) then
    return false;
  end if;
  update public.customers set full_name = 'לקוח שנמחק', phone = '-', email = null, address = '-' where id = p_customer and owner_id = p_owner;
  update public.work_orders set description = null, address = null where customer_id = p_customer and owner_id = p_owner;
  update public.portal_tokens t set revoked_at = now()
    where t.owner_id = p_owner and t.revoked_at is null
      and t.work_order_id in (select w.id from public.work_orders w where w.customer_id = p_customer and w.owner_id = p_owner);
  insert into public.audit_log (owner_id, work_order_id, actor, action, details) values (p_owner, null, 'system', 'customer_anonymised', jsonb_build_object('customer_id', p_customer));
  return true;
end $$;
revoke execute on function public.anonymise_customer(uuid, uuid) from public, anon, authenticated, service_role;
grant execute on function public.anonymise_customer(uuid, uuid) to service_role;

-- A file purged from storage keeps its row (rows cannot be deleted); purged_at says the stored copy is gone. Only the service role may set it.
alter table public.attachments add column purged_at timestamptz;
create or replace function public.attachment_rules() returns trigger language plpgsql set search_path = '' as $$
begin
  if old.transcription_text is not null and new.transcription_text is distinct from old.transcription_text then
    raise exception 'a transcription can be set only once' using errcode = '42501';
  end if;
  if new.purged_at is distinct from old.purged_at and current_user <> 'service_role' then
    raise exception 'only the purge job marks a file purged' using errcode = '42501';
  end if;
  return new;
end $$;
