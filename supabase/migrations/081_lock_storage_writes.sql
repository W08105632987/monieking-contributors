-- 081: close public write access to Supabase Storage.
-- Before this, ANY logged-in user (including a fresh fake sign-up) could upload to, or overwrite files in,
-- the public 'promo-banners' and 'avatars' buckets through Supabase's public API, so someone could swap a
-- banner every customer sees for a phishing image. Neither the web app nor the backend writes to Storage
-- through this route (searched both), so removing these write rules changes nothing for customers.
-- Reads stay public. Safe to run more than once.
DROP POLICY IF EXISTS "promo_banners_upload" ON storage.objects;
DROP POLICY IF EXISTS "promo_banners_update" ON storage.objects;
DROP POLICY IF EXISTS "avatars_upload_own"   ON storage.objects;
DROP POLICY IF EXISTS "avatars_update_own"   ON storage.objects;

-- Check afterwards: this should list only read (SELECT) rules for these two buckets, or nothing.
-- select policyname, cmd from pg_policies where schemaname = 'storage' and tablename = 'objects' order by 1;
