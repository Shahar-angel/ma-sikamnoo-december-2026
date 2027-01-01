-- Owner decision 2.1.2027 (back to main): a new profile starts WITHOUT diagnosis visits. The default only: saved choices stay as they are.
alter table public.profiles alter column diagnosis_enabled set default false;
