-- /api/floor/upload checks crowd.install.blocked before queueing, but the site's role
-- (ftweb) was never granted read on that table (created before 005's default privileges),
-- so every upload failed with "permission denied for table install". Read only.
GRANT SELECT ON crowd.install TO ftweb;
