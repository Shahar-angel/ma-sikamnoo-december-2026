-- Owner decision 1.1.2027 (reverses 18.12): a new profile starts WITH diagnosis visits. The default only: saved choices stay as they are.
alter table public.profiles alter column diagnosis_enabled set default true;
