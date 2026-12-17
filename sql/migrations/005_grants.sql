-- 003/004 created tables as postgres and granted only the website's role, so the
-- collector, engine and gamesync (role ftapp) were refused. Grant them, and make
-- tables created later by postgres get the same rights automatically.
GRANT SELECT, INSERT, UPDATE, DELETE ON market.listing_live, market.listing_state, market.sale_daily,
    ops.vendor_check, game.vendor_item TO ftapp;
GRANT SELECT ON market.listing_live, market.listing_state, market.sale_daily, ops.vendor_check,
    game.vendor_item TO ftweb;

ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA game, market, calc, ops, crowd
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO ftapp;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA game, market, calc, ops, crowd
    GRANT SELECT ON TABLES TO ftweb;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA game, market, calc, ops, crowd
    GRANT USAGE, SELECT ON SEQUENCES TO ftapp;
