-- The professional's accessibility contact, shown to customers in the portal's accessibility statement. Nullable in the database (existing profiles and
-- the partial voice save have none); the full profile form requires all three. RLS is unchanged; only the column grants are extended.
alter table public.profiles
  add column a11y_contact_name text check (char_length(a11y_contact_name) <= 120),
  add column a11y_contact_phone text check (char_length(a11y_contact_phone) <= 30),
  add column a11y_contact_email text check (char_length(a11y_contact_email) <= 254);
grant insert (a11y_contact_name, a11y_contact_phone, a11y_contact_email) on public.profiles to authenticated;
grant update (a11y_contact_name, a11y_contact_phone, a11y_contact_email) on public.profiles to authenticated;
