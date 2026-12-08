-- 2026-12-07: cooldown length per recipe (already applied on the server).
ALTER TABLE game.recipe ADD COLUMN IF NOT EXISTS cooldown_h REAL, ADD COLUMN IF NOT EXISTS cooldown_source TEXT;
