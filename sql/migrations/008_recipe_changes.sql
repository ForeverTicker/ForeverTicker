-- Recipe changes reach the site when they are LIVE (web/recipechange.py):
-- every change is logged, Floor-confirmed changes can't be reverted by Blizzard's
-- lagging API data, and hotfix notes are kept as announcements until confirmed.

-- Every change to what a recipe takes, newest first on the site ("What changed").
CREATE TABLE game.recipe_change (
    change_id    BIGSERIAL   PRIMARY KEY,
    recipe_id    INTEGER     NOT NULL REFERENCES game.recipe ON DELETE CASCADE,
    changed_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    source       TEXT        NOT NULL CHECK (source IN ('blizzard', 'floor')),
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

ALTER TABLE crowd.upload DROP CONSTRAINT IF EXISTS upload_kind_check;
ALTER TABLE crowd.upload ADD CONSTRAINT upload_kind_check
    CHECK (kind IN ('scan', 'trade', 'disenchant', 'skill', 'vendor', 'trainer', 'vendor_sale', 'recipe'));

GRANT SELECT, INSERT, UPDATE, DELETE ON game.recipe_change, game.recipe_observed, game.hotfix_source,
    game.hotfix_line, crowd.recipe_seen TO ftapp;
GRANT USAGE, SELECT ON SEQUENCE game.recipe_change_change_id_seq, game.hotfix_line_line_id_seq TO ftapp;
GRANT SELECT ON game.recipe_change, game.recipe_observed, game.hotfix_line TO ftweb;
