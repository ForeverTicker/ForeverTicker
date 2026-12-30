-- ForeverTicker v2 database schema
-- PostgreSQL 16+ with TimescaleDB 2.13+ (Apache edition: hypertables only;
-- retention is done by retention.sql, run nightly, instead of policies)
--
-- Five areas, one database:
--   game   what exists in the game (items, recipes, vendors). Changes rarely.
--   market prices over time, from Blizzard's hourly snapshots and crowd scans.
--   crowd  what players upload. Raw, short-lived, folded into market/game.
--   calc   what the pricing engine computes. Disposable: rebuild any time.
--   ops    jobs, feed state, download counts. No visitor data, ever.
--
-- Conventions
--   * Money is copper in BIGINT. WoW Forever allows listings up to about
--     1,000,000g (10 billion copper), beyond the 4-byte INTEGER range.
--   * Joins use item_id, never names. Names live only in game.item.
--   * house_id is SMALLINT; there are 24 auction houses.
--   * Every crowd row points at its upload; contributor info is stored once
--     per upload, not on every row.

CREATE EXTENSION IF NOT EXISTS timescaledb;

CREATE SCHEMA IF NOT EXISTS game;
CREATE SCHEMA IF NOT EXISTS market;
CREATE SCHEMA IF NOT EXISTS crowd;
CREATE SCHEMA IF NOT EXISTS calc;
CREATE SCHEMA IF NOT EXISTS ops;

-- ---------------------------------------------------------------------------
-- game: reference data
-- ---------------------------------------------------------------------------

CREATE TABLE game.house (
    house_id    SMALLINT PRIMARY KEY,           -- Blizzard's id, e.g. 113
    region      TEXT     NOT NULL CHECK (region IN ('us', 'eu', 'kr', 'tw')),
    ruleset     TEXT     NOT NULL,              -- 'PvP', 'PvE', 'RP', 'RP-PvP'
    faction     TEXT     NOT NULL CHECK (faction IN ('Alliance', 'Horde')),
    active      BOOLEAN  NOT NULL DEFAULT true
);

CREATE TABLE game.item (
    item_id      INTEGER  PRIMARY KEY,
    name         TEXT     NOT NULL,
    quality      SMALLINT,                       -- 0 poor ... 5 legendary
    item_level   SMALLINT,
    class_id     SMALLINT,
    subclass     TEXT,
    stack_size   SMALLINT,
    vendor_sell_c BIGINT,                       -- what a vendor pays you
    in_forever   BOOLEAN  NOT NULL DEFAULT true, -- false = Classic/SoD only
    icon         TEXT,
    meta         JSONB,                          -- anything else from Blizzard
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX item_name_idx ON game.item (lower(name));

CREATE TABLE game.profession (
    profession_id SMALLINT PRIMARY KEY,
    name          TEXT NOT NULL UNIQUE,          -- 'Tailoring'
    pattern_prefix TEXT                          -- 'Pattern: '
);

-- The ONE recipe table. Replaces recipes, master_recipes.
CREATE TABLE game.recipe (
    recipe_id      INTEGER  PRIMARY KEY,         -- Blizzard spell id
    profession_id  SMALLINT NOT NULL REFERENCES game.profession,
    name           TEXT     NOT NULL,
    category       TEXT,
    output_item_id INTEGER  REFERENCES game.item,
    yield_min      SMALLINT NOT NULL DEFAULT 1,
    yield_max      SMALLINT NOT NULL DEFAULT 1,
    skill_learn    SMALLINT,                     -- orange from here
    skill_yellow   SMALLINT,
    skill_green    SMALLINT,
    skill_gray     SMALLINT,
    skill_source   TEXT CHECK (skill_source IN ('client_export', 'observed')),  -- Forever only
    learned_from   TEXT,                         -- 'trainer', 'vendor', 'drop', 'quest', 'unknown'
    pattern_item_id INTEGER REFERENCES game.item,
    cooldown       BOOLEAN  NOT NULL DEFAULT false,
    cooldown_h     REAL,                         -- hours between crafts; NULL = unknown
    cooldown_source TEXT,                        -- 'research, unconfirmed' or 'observed'
    in_forever     BOOLEAN  NOT NULL DEFAULT true,
    learn_source   TEXT,                         -- 'wiki' or 'observed'
    CONSTRAINT recipe_skill_order CHECK (skill_yellow <= skill_green AND skill_green <= skill_gray)
);
CREATE INDEX recipe_prof_idx ON game.recipe (profession_id, skill_learn);
CREATE INDEX recipe_output_idx ON game.recipe (output_item_id);

CREATE TABLE game.recipe_reagent (
    recipe_id INTEGER  NOT NULL REFERENCES game.recipe ON DELETE CASCADE,
    item_id   INTEGER  NOT NULL REFERENCES game.item,
    qty       SMALLINT NOT NULL CHECK (qty > 0),
    PRIMARY KEY (recipe_id, item_id)
);
CREATE INDEX reagent_item_idx ON game.recipe_reagent (item_id);  -- "what uses this?"

-- What vendors sell. Replaces vendor_prices, forever_vendor_items.
CREATE TABLE game.vendor_item (
    item_id    INTEGER  PRIMARY KEY REFERENCES game.item,
    price_c    BIGINT  NOT NULL,                -- per unit
    limited    BOOLEAN  NOT NULL DEFAULT false,  -- limited stock = not a staple
    source     TEXT     NOT NULL,                -- 'observed', 'import'
    confirmations INTEGER NOT NULL DEFAULT 0,    -- distinct installs that saw it
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Trainer-taught recipes and their cost. Replaces forever_trainer_recipes.
CREATE TABLE game.trainer_recipe (
    recipe_id   INTEGER  PRIMARY KEY REFERENCES game.recipe,
    cost_c      BIGINT  NOT NULL,
    skill_req   SMALLINT,
    confirmations INTEGER NOT NULL DEFAULT 0,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Enchants: which recipe, which slot, what stat. Replaces enchants.
CREATE TABLE game.enchant (
    recipe_id INTEGER PRIMARY KEY REFERENCES game.recipe,
    slot      TEXT    NOT NULL,
    effect    TEXT    NOT NULL,
    roles     TEXT[]                             -- {'tank','healer','melee','caster'}
);

-- Disenchant odds per kind and item-level band, from WoW Forever results only.
-- No Classic or other game-version tables: a band with too few observations
-- simply has no disenchant value until players log enough results.
CREATE TABLE game.disenchant_band (
    kind        TEXT     NOT NULL,               -- 'armor_green', 'weapon_blue', ...
    ilvl_min    SMALLINT NOT NULL,
    ilvl_max    SMALLINT NOT NULL,
    mat_item_id INTEGER  NOT NULL REFERENCES game.item,
    chance      REAL     NOT NULL,               -- 0..1
    avg_qty     REAL     NOT NULL,               -- mean quantity when it drops
    sample_size INTEGER  NOT NULL,               -- disenchants observed in the band
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (kind, ilvl_min, mat_item_id)
);

-- Ready-made consumable kits for the raid prep calculator ("caster raider",
-- "tank"). Curated by us; players' own kits live in the link or their browser.
CREATE TABLE game.kit (
    kit_id   SERIAL   PRIMARY KEY,
    name     TEXT     NOT NULL UNIQUE,
    role     TEXT,                               -- 'tank', 'healer', 'melee', 'caster', NULL = any
    note     TEXT
);
CREATE TABLE game.kit_item (
    kit_id  INTEGER  NOT NULL REFERENCES game.kit ON DELETE CASCADE,
    item_id INTEGER  NOT NULL REFERENCES game.item,
    qty     SMALLINT NOT NULL CHECK (qty > 0),   -- per raider, per raid night
    PRIMARY KEY (kit_id, item_id)
);

-- Auction house fees, so every profit figure is exact to the copper.
-- Values must be confirmed in WoW Forever before they are trusted.
CREATE TABLE game.ah_rule (
    duration_h     SMALLINT PRIMARY KEY,         -- 12, 24, 48
    deposit_factor REAL     NOT NULL,            -- deposit = vendor_sell_c x factor x stack
    cut_pct        REAL     NOT NULL,            -- share of the sale price the AH keeps
    verified       BOOLEAN  NOT NULL DEFAULT false
);

-- ---------------------------------------------------------------------------
-- market: prices over time
-- ---------------------------------------------------------------------------

-- One row per Blizzard snapshot pulled.
CREATE TABLE market.snapshot (
    snapshot_id BIGSERIAL PRIMARY KEY,
    house_id    SMALLINT  NOT NULL REFERENCES game.house,
    taken_at    TIMESTAMPTZ NOT NULL,            -- Blizzard's Last-Modified
    fetched_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    auctions    INTEGER   NOT NULL,
    items       INTEGER   NOT NULL,
    raw_path    TEXT,                            -- archive file in object storage
    UNIQUE (house_id, taken_at)
);

-- Hourly price per item per house. Replaces hourly_ticks.
-- About 2.2M rows a day; dropped after 30 days by retention.sql.
CREATE TABLE market.price_hourly (
    house_id SMALLINT    NOT NULL,
    item_id  INTEGER     NOT NULL,
    hour     TIMESTAMPTZ NOT NULL,
    min_c    BIGINT     NOT NULL,
    p5_c     BIGINT     NOT NULL,               -- 5th-percentile unit price
    qty      INTEGER     NOT NULL,
    PRIMARY KEY (house_id, item_id, hour)
);
SELECT create_hypertable('market.price_hourly', by_range('hour', INTERVAL '1 day'));

-- Daily candles, kept forever. Replaces daily_ohlc.
CREATE TABLE market.price_daily (
    house_id  SMALLINT NOT NULL,
    item_id   INTEGER  NOT NULL,
    day       DATE     NOT NULL,                 -- UTC day
    open_c    BIGINT  NOT NULL,
    high_c    BIGINT  NOT NULL,
    low_c     BIGINT  NOT NULL,
    close_c   BIGINT  NOT NULL,
    avg_qty   INTEGER  NOT NULL,
    est_sold  INTEGER,                           -- from vanished listings + trades
    PRIMARY KEY (house_id, item_id, day)
);
SELECT create_hypertable('market.price_daily', by_range('day', INTERVAL '30 days'));

-- Long-term price pattern by weekday and by hour, kept forever. Each night,
-- before hourly rows expire, every price is divided by its week's average and
-- added here, so buy-timing advice can use more history than 30 days.
CREATE TABLE market.price_profile (
    house_id  SMALLINT NOT NULL,
    item_id   INTEGER  NOT NULL,
    kind      TEXT     NOT NULL CHECK (kind IN ('dow', 'hour')),
    slot      SMALLINT NOT NULL,                 -- 0-6 Mon-Sun, or 0-23 UTC hour
    ratio_sum REAL     NOT NULL DEFAULT 0,       -- sum of price / weekly average
    ratio_sq  REAL     NOT NULL DEFAULT 0,       -- sum of squares, for the spread
    weeks     SMALLINT NOT NULL DEFAULT 0,       -- weeks counted
    below_avg SMALLINT NOT NULL DEFAULT 0,       -- weeks this slot was under the average
    PRIMARY KEY (house_id, item_id, kind, slot)
);

-- The current price of every item on every house: what the site reads.
-- Replaces latest_ticks and the live part of crowd_item_stats.
CREATE TABLE market.price_latest (
    house_id  SMALLINT    NOT NULL,
    item_id   INTEGER     NOT NULL,
    min_c     BIGINT     NOT NULL,
    p5_c      BIGINT     NOT NULL,
    qty       INTEGER     NOT NULL,
    seen_at   TIMESTAMPTZ NOT NULL,              -- how fresh it is
    source    TEXT        NOT NULL CHECK (source IN ('blizzard', 'crowd')),
    PRIMARY KEY (house_id, item_id)
);

-- The full list of current listings per item, cheapest first, so the cost of
-- buying N units is exact (walk up the ladder) instead of N x one price.
CREATE TABLE market.depth_latest (
    house_id SMALLINT    NOT NULL,
    item_id  INTEGER     NOT NULL,
    seen_at  TIMESTAMPTZ NOT NULL,
    source   TEXT        NOT NULL CHECK (source IN ('blizzard', 'crowd')),
    prices   BIGINT[]    NOT NULL,               -- unit prices, ascending
    qtys     INTEGER[]   NOT NULL,               -- units listed at each price
    PRIMARY KEY (house_id, item_id),
    CHECK (cardinality(prices) = cardinality(qtys))
);

-- Sales measured from Blizzard snapshots: every buyout listing is followed from
-- one snapshot to the next. A listing that vanishes with time still left on it
-- was bought (or cancelled, which can't be told apart); one that vanishes at
-- SHORT time left counts as expired.

-- Listings on each house as of the last processed snapshot.
CREATE TABLE market.listing_live (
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
CREATE TABLE market.listing_state (
    house_id    SMALLINT PRIMARY KEY,
    tracking_since TIMESTAMPTZ NOT NULL,
    last_taken  TIMESTAMPTZ NOT NULL
);

-- What happened to listings, per item per UTC day. Kept forever (small).
CREATE TABLE market.sale_daily (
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

-- ---------------------------------------------------------------------------
-- crowd: what players upload (raw, short-lived)
-- ---------------------------------------------------------------------------

-- A random ID created by the addon on first run. No IP, no account.
CREATE TABLE crowd.install (
    install_id UUID PRIMARY KEY,
    first_seen TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen  TIMESTAMPTZ NOT NULL DEFAULT now(),
    trust      REAL        NOT NULL DEFAULT 0.5, -- 0..1, earned by agreeing with Blizzard
    blocked    BOOLEAN     NOT NULL DEFAULT false
);

-- Uploads waiting to be checked and filed (server/floor_ingest.py). The only
-- table the website can write, by INSERT. No IP column, on purpose.
CREATE TABLE crowd.inbox (
    inbox_id      BIGSERIAL   PRIMARY KEY,
    install_id    UUID        NOT NULL,
    house_id      SMALLINT    NOT NULL,
    received_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    app_version   TEXT,
    addon_version TEXT,
    payload       JSONB       NOT NULL,
    bytes         INTEGER     NOT NULL
);
CREATE INDEX inbox_install_idx ON crowd.inbox (install_id, received_at);

-- One row per upload batch; every crowd row points here.
CREATE TABLE crowd.upload (
    upload_id   BIGSERIAL PRIMARY KEY,
    install_id  UUID        NOT NULL REFERENCES crowd.install,
    house_id    SMALLINT    NOT NULL REFERENCES game.house,
    kind        TEXT        NOT NULL CHECK (kind IN ('scan', 'trade', 'disenchant', 'skill', 'vendor', 'trainer', 'vendor_sale', 'recipe')),
    received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    rows        INTEGER     NOT NULL,
    accepted    INTEGER     NOT NULL,
    addon_version TEXT,
    server_code TEXT                             -- optional Discord server code the player entered
);
CREATE INDEX upload_install_idx ON crowd.upload (install_id, received_at);

-- AH scan results. Replaces crowd_scans. Kept 3 days (retention.sql).
-- Ingest stores a row only when the item's price or quantity differs from
-- market.price_latest, so unchanged items in a full scan cost nothing.
CREATE TABLE crowd.scan_item (
    upload_id BIGINT      NOT NULL,
    item_id   INTEGER     NOT NULL,
    seen_at   TIMESTAMPTZ NOT NULL,
    min_c     BIGINT     NOT NULL,
    p5_c      BIGINT     NOT NULL,
    qty       INTEGER     NOT NULL,
    house_id  SMALLINT    NOT NULL                -- copied from upload for fast lookups
);
SELECT create_hypertable('crowd.scan_item', by_range('seen_at', INTERVAL '1 day'));
CREATE INDEX scan_item_lookup_idx ON crowd.scan_item (house_id, item_id, seen_at DESC);

-- The player's own AH buys/sells/posts (opt-in). Replaces crowd_trades.
CREATE TABLE crowd.trade (
    upload_id BIGINT      NOT NULL REFERENCES crowd.upload,
    house_id  SMALLINT    NOT NULL,
    item_id   INTEGER     NOT NULL,
    kind      TEXT        NOT NULL CHECK (kind IN ('buy', 'sell', 'post')),
    qty       INTEGER     NOT NULL,
    unit_c    BIGINT     NOT NULL,
    at        TIMESTAMPTZ NOT NULL,
    dedupe    TEXT        NOT NULL UNIQUE        -- hash of the in-game event
);
CREATE INDEX trade_item_idx ON crowd.trade (house_id, item_id, at DESC);

-- Disenchant results (opt-in). Replaces crowd_de_events.
CREATE TABLE crowd.disenchant (
    upload_id   BIGINT      NOT NULL REFERENCES crowd.upload,
    src_item_id INTEGER     NOT NULL,
    results     JSONB       NOT NULL,            -- [[mat_item_id, qty], ...]
    at          TIMESTAMPTZ NOT NULL,
    dedupe      TEXT        NOT NULL UNIQUE,
    camp        SMALLINT    CHECK (camp IN (0, 1, 2))   -- Arcane Salvager: 1 on, 0 off, 2 unsure, NULL unknown (012)
);
GRANT SELECT ON crowd.disenchant TO ftweb;

-- Opt-in link between a Discord account and an addon install, so a
-- contributing player can use the bot. Deleted on /unlink. Never linked to a character.
CREATE TABLE crowd.discord_link (
    discord_user_id BIGINT      PRIMARY KEY,
    install_id      UUID        NOT NULL UNIQUE REFERENCES crowd.install ON DELETE CASCADE,
    linked_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Recipe colour at a given skill (opt-in). Replaces forever_skill_obs.
CREATE TABLE crowd.skill_color (
    upload_id BIGINT   NOT NULL REFERENCES crowd.upload,
    recipe_id INTEGER  NOT NULL,
    skill     SMALLINT NOT NULL,
    color     SMALLINT NOT NULL CHECK (color BETWEEN 0 AND 3),  -- orange..gray
    at        TIMESTAMPTZ NOT NULL
);

-- Vendor and trainer sightings (opt-in). Replace forever_vendor_obs, forever_trainer_obs.
CREATE TABLE crowd.vendor_seen (
    upload_id BIGINT   NOT NULL REFERENCES crowd.upload,
    item_id   INTEGER  NOT NULL,
    price_c   BIGINT  NOT NULL,
    stack     SMALLINT NOT NULL,
    limited   BOOLEAN  NOT NULL,
    at        TIMESTAMPTZ NOT NULL
);
CREATE TABLE crowd.trainer_seen (
    upload_id BIGINT   NOT NULL REFERENCES crowd.upload,
    recipe_id INTEGER  NOT NULL,
    cost_c    BIGINT  NOT NULL,
    skill_req SMALLINT,
    at        TIMESTAMPTZ NOT NULL
);

-- Items players sold to vendors (opt-in). Replaces forever_vendor_sales.
CREATE TABLE crowd.vendor_sale (
    upload_id BIGINT   NOT NULL REFERENCES crowd.upload,
    house_id  SMALLINT NOT NULL,
    item_id   INTEGER  NOT NULL,
    qty       INTEGER  NOT NULL,
    unit_c    BIGINT  NOT NULL,
    at        TIMESTAMPTZ NOT NULL
);

-- ---------------------------------------------------------------------------
-- calc: what the pricing engine computes (disposable, rebuilt each run)
-- ---------------------------------------------------------------------------

CREATE TABLE calc.item_value (
    house_id      SMALLINT NOT NULL,
    item_id       INTEGER  NOT NULL,
    market_c      BIGINT,                       -- house market value
    region_c      BIGINT,                       -- across the region's houses
    sold_per_day  REAL,                          -- NULL until enough sales data
    sell_through  REAL,                          -- share of listings that sell (0..1)
    confidence    REAL     NOT NULL,             -- 0..1
    sample_size   INTEGER  NOT NULL,
    computed_at   TIMESTAMPTZ NOT NULL,
    inputs        JSONB,                         -- the "why" panel
    PRIMARY KEY (house_id, item_id)
);

-- Stock-style stats per item: change, highs and lows, averages, volatility.
CREATE TABLE calc.item_trend (
    house_id     SMALLINT NOT NULL,
    item_id      INTEGER  NOT NULL,
    last_c       BIGINT  NOT NULL,
    change_24h   REAL,                           -- fraction, e.g. -0.042
    change_7d    REAL,
    change_30d   REAL,
    high_24h_c BIGINT, low_24h_c BIGINT,
    high_7d_c  BIGINT, low_7d_c  BIGINT,
    high_30d_c BIGINT, low_30d_c BIGINT,
    high_1y_c  BIGINT, low_1y_c  BIGINT,
    avg_7d_c   BIGINT, avg_30d_c BIGINT,
    volatility_30d REAL,                         -- std dev of daily % change
    sold_7d      INTEGER,                        -- estimated units sold, last 7 days
    sold_prev_7d INTEGER,                        -- the 7 days before that
    computed_at  TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (house_id, item_id)
);

-- Every recipe's cost on every house, including enchants (no output item).
CREATE TABLE calc.craft (
    house_id     SMALLINT NOT NULL,
    recipe_id    INTEGER  NOT NULL,
    cost_c       BIGINT  NOT NULL,              -- cheapest of buy / craft / vendor per material
    value_c      BIGINT,                        -- NULL for enchants
    profit_c     BIGINT,                        -- after AH cut and expected deposits
    break_even_c BIGINT,                        -- lowest listing price that loses nothing
    mats         JSONB    NOT NULL,              -- each reagent: buy/craft/vendor choice, price, age
    computed_at  TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (house_id, recipe_id)
);

CREATE TABLE calc.disenchant_value (
    house_id    SMALLINT NOT NULL,
    item_id     INTEGER  NOT NULL,
    ev_c        BIGINT  NOT NULL,
    sample_size INTEGER  NOT NULL,               -- Forever disenchants behind the odds
    computed_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (house_id, item_id)
);

-- "Wait until Wednesday": shown only when the pattern held in most weeks.
CREATE TABLE calc.buy_timing (
    house_id      SMALLINT NOT NULL,
    item_id       INTEGER  NOT NULL,
    best_dow      SMALLINT,                      -- 0-6 Mon-Sun
    best_hour     SMALLINT,                      -- UTC hour, NULL if no clear hour
    expected_save REAL     NOT NULL,             -- typical saving vs buying now, fraction
    weeks         SMALLINT NOT NULL,             -- weeks of data behind it
    weeks_held    SMALLINT NOT NULL,             -- weeks the pattern held
    computed_at   TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (house_id, item_id)
);

CREATE TABLE calc.leveling_route (
    house_id      SMALLINT NOT NULL,
    profession_id SMALLINT NOT NULL,
    mode          TEXT     NOT NULL CHECK (mode IN ('flat', 'recover')),  -- no resale / resell + DE
    total_c       BIGINT  NOT NULL,
    route         JSONB    NOT NULL,             -- brackets + shopping list
    computed_at   TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (house_id, profession_id, mode)
);

-- ---------------------------------------------------------------------------
-- ops: running the system (no visitor data)
-- ---------------------------------------------------------------------------

CREATE TABLE ops.job_run (
    run_id     BIGSERIAL PRIMARY KEY,
    job        TEXT        NOT NULL,             -- 'collect', 'ingest', 'price', 'build'
    house_id   SMALLINT,
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at   TIMESTAMPTZ,
    status     TEXT        NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'ok', 'failed')),
    rows       INTEGER,
    error      TEXT
);
CREATE INDEX job_run_recent_idx ON ops.job_run (job, started_at DESC);

-- ETag / Last-Modified per outside feed. Replaces http_sync_state.
CREATE TABLE ops.feed_state (
    feed_key       TEXT PRIMARY KEY,
    etag           TEXT,
    last_modified  TEXT,
    last_check_at  TIMESTAMPTZ,
    last_change_at TIMESTAMPTZ
);

-- Every buy-timing tip given, scored later against what the price really did.
-- Kept for the public accuracy page; not rebuilt like calc.
CREATE TABLE ops.advice_score (
    advice_id    BIGSERIAL PRIMARY KEY,
    house_id     SMALLINT    NOT NULL,
    item_id      INTEGER     NOT NULL,
    given_at     TIMESTAMPTZ NOT NULL,
    price_then_c BIGINT     NOT NULL,
    target_day   DATE        NOT NULL,
    expected_c   BIGINT     NOT NULL,
    actual_c     BIGINT,                        -- filled in after target_day
    was_right    BOOLEAN                         -- was waiting cheaper?
);

-- Fee check: every shared sale's real payout compared with our math.
-- One mismatch of even 1 copper flags game.ah_rule for review.
CREATE TABLE ops.fee_check (
    checked_on   DATE     NOT NULL,
    house_id     SMALLINT NOT NULL,
    sales        INTEGER  NOT NULL,
    exact        INTEGER  NOT NULL,              -- payouts we predicted to the copper
    worst_diff_c BIGINT  NOT NULL,
    PRIMARY KEY (checked_on, house_id)
);

-- Discord servers using the bot. Server-level only: no member lists, no
-- messages, no link between a Discord user and an install.
CREATE TABLE ops.discord_server (
    guild_id      BIGINT      PRIMARY KEY,       -- Discord server ID
    server_code   TEXT        NOT NULL UNIQUE,   -- short code players enter in the addon
    house_id      SMALLINT,                      -- the server's default auction house
    settings      JSONB       NOT NULL DEFAULT '{}',
    contributors_7d SMALLINT  NOT NULL DEFAULT 0, -- distinct installs using the code, last 7 days
    perks_active  BOOLEAN     NOT NULL DEFAULT false,  -- true at 5+ contributors
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Daily download counts. Replaces addon_downloads.
CREATE TABLE ops.download_count (
    day      DATE     NOT NULL,
    kind     TEXT     NOT NULL,                  -- 'addon', 'companion', 'data_lua', 'dump'
    house_id SMALLINT NOT NULL DEFAULT 0,
    count    INTEGER  NOT NULL DEFAULT 0,
    PRIMARY KEY (day, kind, house_id)
);

-- 008: recipe changes (web/recipechange.py)

-- Every change to what a recipe takes, newest first on the site ("What changed").
CREATE TABLE game.recipe_change (
    change_id    BIGSERIAL   PRIMARY KEY,
    recipe_id    INTEGER     NOT NULL REFERENCES game.recipe ON DELETE CASCADE,
    changed_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    source       TEXT        NOT NULL CHECK (source IN ('blizzard', 'floor', 'confirmed')),
    old_reagents JSONB       NOT NULL,          -- [[item, qty], ...]
    new_reagents JSONB       NOT NULL,
    old_yield    SMALLINT[],
    new_yield    SMALLINT[]
);
CREATE INDEX recipe_change_at_idx ON game.recipe_change (changed_at DESC);
CREATE INDEX recipe_change_recipe_idx ON game.recipe_change (recipe_id, changed_at DESC);

-- Materials seen in the live game (2+ Floor installs) before Blizzard's API has them.
CREATE TABLE game.recipe_observed (
    recipe_id    INTEGER     PRIMARY KEY REFERENCES game.recipe ON DELETE CASCADE,
    reagents     JSONB       NOT NULL,          -- what players' games show
    api_reagents JSONB       NOT NULL,          -- what the API had when they were confirmed
    installs     SMALLINT    NOT NULL,
    confirmed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Blizzard hotfix notes: announcements only, never applied from text.
CREATE TABLE game.hotfix_source (
    url        TEXT PRIMARY KEY,               -- a Discourse topic's .json URL
    note       TEXT,
    last_hash  TEXT,
    checked_at TIMESTAMPTZ,
    changed_at TIMESTAMPTZ
);
INSERT INTO game.hotfix_source (url, note) VALUES
    ('https://us.forums.blizzard.com/en/wow/t/2403040.json', 'WoW: Forever hotfixes thread (first post is edited per hotfix)');

CREATE TABLE game.hotfix_line (
    line_id     BIGSERIAL   PRIMARY KEY,
    source_url  TEXT        NOT NULL,
    hotfix_date DATE        NOT NULL,
    recipe_name TEXT        NOT NULL,
    recipe_id   INTEGER,                        -- matched by name; NULL if no recipe has that name
    text        TEXT        NOT NULL,
    mats        JSONB,                          -- {item name: [new, old]}; NULL = not readable
    status      TEXT        NOT NULL DEFAULT 'announced' CHECK (status IN ('announced', 'live', 'unclear')),
    first_seen  TIMESTAMPTZ NOT NULL DEFAULT now(),
    live_at     TIMESTAMPTZ,
    UNIQUE (hotfix_date, text)
);

-- Recipe materials from Floor players' profession windows.
CREATE TABLE crowd.recipe_seen (
    upload_id  BIGINT      NOT NULL REFERENCES crowd.upload,
    install_id UUID        NOT NULL,
    recipe_id  INTEGER     NOT NULL,
    reagents   JSONB       NOT NULL,            -- [[item, qty], ...] sorted
    at         TIMESTAMPTZ NOT NULL
);
CREATE INDEX recipe_seen_idx ON crowd.recipe_seen (recipe_id, at DESC);

-- The Floor's live layer (web/floorlive.py): players' AH scans show prices fresher than
-- Blizzard's hourly snapshot, on top of it, never instead of it.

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
