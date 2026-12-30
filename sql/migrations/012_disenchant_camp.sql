-- 012: disenchants say whether the Arcane Salvager's bonus was on (addon 2.3 beta.12+), and the
-- site reads players' disenchant results to blend them into the odds.
--   camp: 1 = a Salvager placed in the last 15 minutes nearby (yours, a groupmate's, or seen in the
--         combat log); 0 = no Salvager and no camp buff; 2 = a camp buff but no Salvager seen (left
--         out of both); NULL = an addon too old to say.
-- Run once, as postgres:  sudo -u postgres psql -d forever -f sql/migrations/012_disenchant_camp.sql
ALTER TABLE crowd.disenchant ADD COLUMN IF NOT EXISTS camp SMALLINT CHECK (camp IN (0, 1, 2));
GRANT SELECT ON crowd.disenchant, crowd.upload TO ftweb;
