insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('work-files', 'work-files', false, 26214400,
  array['image/jpeg','image/png','image/webp','audio/mpeg','audio/mp4','audio/webm','audio/wav','audio/ogg','application/pdf'])
on conflict (id) do update set public = false, file_size_limit = excluded.file_size_limit,
  allowed_mime_types = excluded.allowed_mime_types;

-- Path: {owner_id}/{work_order_id}/{uuid}. No update or delete policy: files are evidence.
create policy work_files_select on storage.objects for select to authenticated
  using (bucket_id = 'work-files' and (storage.foldername(name))[1] = (select auth.uid())::text);
create policy work_files_insert on storage.objects for insert to authenticated
  with check (bucket_id = 'work-files' and (storage.foldername(name))[1] = (select auth.uid())::text
    and exists (select 1 from public.work_orders w
                where w.owner_id = (select auth.uid()) and w.id::text = (storage.foldername(objects.name))[2]));
