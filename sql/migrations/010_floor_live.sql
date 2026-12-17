-- The Floor's live layer (web/floorlive.py): players' AH scans show prices fresher than
-- Blizzard's hourly snapshot, on top of it, never instead of it.
-- Run once as postgres: sudo -u postgres psql -d forever -q -f sql/migrations/010_floor_live.sql

-- What Blizzard said about the item when the scan was filed: lets the next snapshot grade the scan
ALTER TABLE crowd.scan_item ADD COLUMN IF NOT EXISTS blizz_p5_c BIGINT;

-- One row per filed scan upload: was it a full scan, did it agree with Blizzard on what didn't move,
-- and later, how close it came to Blizzard's next snapshot
CREATE TABLE IF NOT EXISTS crowd.scan_check (
    upload_id   BIGINT      PRIMARY KEY REFERENCES crowd.upload,
    install_id  UUID        NOT NULL,
    house_id    SMALLINT    NOT NULL,
    scan_at     TIMESTAMPTZ NOT NULL,
    base_at     TIMESTAMPTZ,                 -- Blizzard's snapshot the scan was compared with
    items       INTEGER     NOT NULL,        -- items in the scan
    coverage    REAL        NOT NULL,        -- items / items Blizzard lists on this realm
    agree       REAL,                        -- share of shared items within 25% of Blizzard
    trusted     BOOLEAN     NOT NULL,
    live_items  INTEGER     NOT NULL DEFAULT 0,
    verified_at TIMESTAMPTZ,                 -- when Blizzard's next snapshot graded it
    graded      INTEGER,                     -- items that moved and could be graded
    within10    INTEGER,                     -- of those, within 10% of Blizzard's next snapshot
    closer      INTEGER                      -- of those, closer to it than Blizzard's previous snapshot
);
CREATE INDEX IF NOT EXISTS scan_check_unverified_idx ON crowd.scan_check (house_id, scan_at) WHERE verified_at IS NULL;

-- Current live prices: one row per realm and item, valid until Blizzard's next snapshot
CREATE TABLE IF NOT EXISTS calc.live_price (
    house_id  SMALLINT    NOT NULL,
    item_id   INTEGER     NOT NULL,
    min_c     BIGINT      NOT NULL,
    p5_c      BIGINT      NOT NULL,
    qty       INTEGER     NOT NULL,
    seen_at   TIMESTAMPTZ NOT NULL,
    installs  SMALLINT    NOT NULL,          -- different players' scans backing it (1 or 2+)
    PRIMARY KEY (house_id, item_id)
);
CREATE INDEX IF NOT EXISTS live_price_seen_idx ON calc.live_price (house_id, seen_at);

GRANT SELECT, INSERT, UPDATE, DELETE ON crowd.scan_check, calc.live_price TO ftapp;
GRANT SELECT ON crowd.scan_check, calc.live_price TO ftweb;
