-- A recipe change the site owner confirmed live in game (recipe_watch.py --confirm),
-- applied from the announced hotfix lines while Blizzard's API is still behind.
ALTER TABLE game.recipe_change DROP CONSTRAINT IF EXISTS recipe_change_source_check;
ALTER TABLE game.recipe_change ADD CONSTRAINT recipe_change_source_check
    CHECK (source IN ('blizzard', 'floor', 'confirmed'));
