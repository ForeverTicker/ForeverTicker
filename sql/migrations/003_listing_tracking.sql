-- Sales measured from Blizzard snapshots: every buyout listing is followed from
-- one snapshot to the next. A listing that vanishes with time still left on it
-- was bought (or cancelled, which can't be told apart); one that vanishes at
-- SHORT time left counts as expired.

-- Listings on each house as of the last processed snapshot.
CREATE TABLE IF NOT EXISTS market.listing_live (
    house_id    SMALLINT NOT NULL,
    auction_id  BIGINT   NOT NULL,
    item_id     INTEGER  NOT NULL,
    unit_c      BIGINT   NOT NULL,
    qty         INTEGER  NOT NULL,
    time_left   SMALLINT NOT NULL,                -- 1 SHORT, 2 MEDIUM, 3 LONG, 4 VERY_LONG
    first_seen  TIMESTAMPTZ NOT NULL,
    near_market BOOLEAN  NOT NULL,                -- priced within 10% of the cheap end when first seen
    PRIMARY KEY (house_id, auction_id)
);

-- When each house's listings were last compared, and since when.
CREATE TABLE IF NOT EXISTS market.listing_state (
    house_id    SMALLINT PRIMARY KEY,
    tracking_since TIMESTAMPTZ NOT NULL,
    last_taken  TIMESTAMPTZ NOT NULL
);

-- What happened to listings, per item per UTC day. Kept forever (small).
CREATE TABLE IF NOT EXISTS market.sale_daily (
    house_id     SMALLINT NOT NULL,
    item_id      INTEGER  NOT NULL,
    day          DATE     NOT NULL,
    sold_qty     INTEGER  NOT NULL DEFAULT 0,      -- units bought (whole listings + partial buys)
    sold         INTEGER  NOT NULL DEFAULT 0,      -- listings that vanished with time left
    expired      INTEGER  NOT NULL DEFAULT 0,      -- listings that ran out
    near_sold    INTEGER  NOT NULL DEFAULT 0,      -- the same two, for listings priced near the market
    near_expired INTEGER  NOT NULL DEFAULT 0,
    unclear      INTEGER  NOT NULL DEFAULT 0,      -- vanished, but a snapshot gap hides how
    PRIMARY KEY (house_id, item_id, day)
);

GRANT SELECT ON market.sale_daily, market.listing_state TO ftweb;
