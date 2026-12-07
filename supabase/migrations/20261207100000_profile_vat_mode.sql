-- The professional's VAT status: 'add' (licensed dealer, VAT is added to prices) or 'exempt' (no VAT). The default of every VAT box in the app.
-- RLS is unchanged (the profiles policies already cover every column); only the column grants are extended.
alter table public.profiles add column vat_mode text not null default 'add' check (vat_mode in ('add', 'exempt'));
grant insert (vat_mode) on public.profiles to authenticated;
grant update (vat_mode) on public.profiles to authenticated;
