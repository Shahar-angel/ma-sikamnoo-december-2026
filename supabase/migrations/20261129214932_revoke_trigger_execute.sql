-- Functions created after the earlier revoke (trigger functions, agreement_version, ...) got the default
-- EXECUTE for PUBLIC. Triggers do not need the caller to hold EXECUTE, so close it for every function.
revoke execute on all functions in schema public from public, anon, authenticated;
grant execute on function public.apply_preapproved_change(uuid, uuid, integer) to service_role;
