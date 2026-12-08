-- Which recipe materials a vendor sells, as checked against Warcraft Wiki.
-- One row per item looked up, sold or not, so reruns only check new items.
CREATE TABLE IF NOT EXISTS ops.vendor_check (
    item_id      INTEGER PRIMARY KEY,
    checked_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    sold         BOOLEAN NOT NULL,          -- wiki says it can be bought AND its price matches Blizzard's
    wiki_price_c BIGINT,                    -- first price the wiki's intro gives
    limited      BOOLEAN NOT NULL DEFAULT false,
    note         TEXT
);
