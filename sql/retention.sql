-- Nightly retention for the Apache edition of TimescaleDB (no policy jobs).
-- Run: psql -d forever -f retention.sql
SELECT drop_chunks('market.price_hourly', older_than => now() - INTERVAL '30 days');
SELECT drop_chunks('crowd.scan_item',     older_than => now() - INTERVAL '3 days');
DELETE FROM ops.job_run WHERE started_at < now() - INTERVAL '30 days';
-- PRIVACY.md section 4: vendor sales are kept 35 days; live Floor prices only until Blizzard catches up
DELETE FROM crowd.vendor_sale WHERE at < now() - INTERVAL '35 days';
DELETE FROM calc.live_price WHERE seen_at < now() - INTERVAL '1 day';
DELETE FROM crowd.inbox WHERE received_at < now() - INTERVAL '7 days';   -- anything the filer never took
