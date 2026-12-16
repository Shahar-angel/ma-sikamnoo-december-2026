-- The professional's website (shown to customers in the portal as a link) and own e-mail (for later calendar and report mail). Both optional.
-- Checked in the database too: the website is http(s) only with a dotted host and no spaces, quotes or angle brackets; the e-mail has the same shape the API accepts.
-- RLS is unchanged (the profiles policies already cover every column); only the column grants are extended.
alter table public.profiles
  add column website text check (website is null or (char_length(website) <= 200 and website ~ '^https?://[^\s<>"/?#:@]+\.[^\s<>"/?#:@]+(:[0-9]{1,5})?([/?#][^\s<>"]*)?$')),
  add column owner_email text check (owner_email is null or (char_length(owner_email) <= 254 and owner_email ~ '^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$'));
grant insert (website, owner_email) on public.profiles to authenticated;
grant update (website, owner_email) on public.profiles to authenticated;
