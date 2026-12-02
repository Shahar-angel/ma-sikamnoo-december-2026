-- P4b round 4b: customer search for the professional's own customers.
-- SECURITY INVOKER: it runs as the caller, so RLS on customers and work_orders decides what is searched (no owner filter here to forget).
-- The pattern is built inside the function from escaped text (% _ \ are literal), so no caller text is ever part of a filter string.
-- The only function a client may execute: grant execute to authenticated, nobody else.
create function public.search_customers(p_q text)
returns table (id uuid, full_name text, phone text, address text, wo_id uuid, wo_title text, wo_status text)
language sql stable security invoker set search_path = '' as $$
  with q as (
    select '%' || replace(replace(replace(btrim(p_q), '\', '\\'), '%', '\%'), '_', '\_') || '%' as pat,
           -- a phone-like query (digits and phone punctuation only) also matches the digits of the stored phone
           case when btrim(p_q) ~ '^[0-9+()./\s-]+$' then regexp_replace(p_q, '\D', '', 'g') end as digits
  )
  select c.id, c.full_name, c.phone, c.address, w.id, w.title, w.status
  from public.customers c
  cross join q
  left join lateral (
    select o.id, o.title, o.status from public.work_orders o
    where o.customer_id = c.id and o.status not in ('completed', 'closed')
    order by o.created_at desc, o.id desc limit 1
  ) w on true
  where length(btrim(p_q)) between 2 and 60
    and (c.full_name ilike q.pat escape '\' or c.phone ilike q.pat escape '\' or c.address ilike q.pat escape '\'
         or (q.digits <> '' and regexp_replace(c.phone, '\D', '', 'g') like '%' || q.digits || '%'))
  order by (w.id is not null) desc,
           greatest(c.updated_at, coalesce((select max(o.updated_at) from public.work_orders o where o.customer_id = c.id), c.updated_at)) desc,
           c.id
  limit 10
$$;
revoke all on function public.search_customers(text) from public, anon, authenticated, service_role;
grant execute on function public.search_customers(text) to authenticated;
