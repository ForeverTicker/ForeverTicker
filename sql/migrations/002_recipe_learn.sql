-- 2026-12-08: real learn levels. A recipe can be taught above its yellow level
-- (Arcanite Skeleton Key: learned at 275, gray at 260), so the learn level is no
-- longer forced below yellow; the colours keep their own order.
BEGIN;
ALTER TABLE game.recipe ADD COLUMN IF NOT EXISTS learn_source TEXT;   -- 'wiki' or 'observed'
DO $$
DECLARE c text;
BEGIN
  FOR c IN SELECT conname FROM pg_constraint
           WHERE conrelid = 'game.recipe'::regclass AND contype = 'c'
             AND pg_get_constraintdef(oid) LIKE '%skill_learn%'
  LOOP
    EXECUTE format('ALTER TABLE game.recipe DROP CONSTRAINT %I', c);
  END LOOP;
END$$;
ALTER TABLE game.recipe DROP CONSTRAINT IF EXISTS recipe_skill_order;
ALTER TABLE game.recipe ADD CONSTRAINT recipe_skill_order
  CHECK (skill_yellow <= skill_green AND skill_green <= skill_gray);
COMMIT;
