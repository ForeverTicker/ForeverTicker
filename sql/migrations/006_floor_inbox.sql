-- ForeverTicker Floor: uploads from the companion app wait here until
-- server/floor_ingest.py (role ftapp) checks them and files them into crowd.*.
-- This is the only table the website (role ftweb) can write, and only by INSERT.
-- No IP address column exists, on purpose: the app's random install ID is the only tag.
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

GRANT SELECT, INSERT ON crowd.inbox TO ftweb;
GRANT USAGE ON SEQUENCE crowd.inbox_inbox_id_seq TO ftweb;
GRANT USAGE ON SCHEMA crowd TO ftweb, ftapp;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA crowd TO ftapp;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA crowd TO ftapp;
