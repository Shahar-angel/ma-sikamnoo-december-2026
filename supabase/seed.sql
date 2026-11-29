-- DEV ONLY. Fictional people and phone numbers. Never run on production.
-- Create the user dev@example.test (Authentication > Users) first; without it this does nothing.
do $$
declare
  u uuid; c uuid; w uuid;
begin
  select id into u from auth.users where email = 'dev@example.test';
  if u is null or exists (select 1 from public.customers where owner_id = u) then
    return;
  end if;
  insert into public.profiles (id, full_name, phone, business_name)
    values (u, 'ישראל לדוגמה', '050-000-0000', 'אינסטלציה לדוגמה') on conflict (id) do nothing;
  insert into public.customers (owner_id, full_name, phone, address)
    values (u, 'לקוחה בדיונית', '050-000-0001', 'רחוב הדוגמה 1, עיר בדויה') returning id into c;
  insert into public.work_orders (owner_id, customer_id, title, description, address, status, opened_at)
    values (u, c, 'נזילה מתחת לכיור', 'נזילה במטבח, כנראה מהסיפון', 'רחוב הדוגמה 1, עיר בדויה', 'open', now())
    returning id into w;
  insert into public.work_events (owner_id, work_order_id, event_type, description, source_type, created_by)
    values (u, w, 'initial_diagnosis', 'הסיפון סדוק וצריך להחליף אותו', 'professional_confirmed', u);
  insert into public.work_agreements (owner_id, work_order_id, total_amount, terms, status)
    values (u, w, 400, 'ביקור והחלפת סיפון', 'pending');
  insert into public.permissions (owner_id, work_order_id, maximum_amount, permitted_scope, status)
    values (u, w, 300, 'החלפת חלקים נלווים מתחת לכיור', 'pending');
end $$;
