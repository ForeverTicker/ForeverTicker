-- Nightly retention for the Apache edition of TimescaleDB (no policy jobs).
-- Run: psql -d forever -f retention.sql
SELECT drop_chunks('market.price_hourly', older_than => now() - INTERVAL '30 days');
SELECT drop_chunks('crowd.scan_item',     older_than => now() - INTERVAL '3 days');
DELETE FROM ops.job_run WHERE started_at < now() - INTERVAL '30 days';
