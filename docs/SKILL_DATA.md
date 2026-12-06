# Recipe difficulty data

Blizzard's recipe endpoint does not publish difficulty. `sync_forever_recipes.py` therefore leaves
`master_recipes.yellow_skill / green_skill / gray_skill` at the placeholder `1` for most recipes,
and `leveling.py` skips any recipe it cannot judge. The effect is severe: with ~17% of recipes
carrying a real curve, the solver's menu at high skill is whatever epics happen to have data, which
is how Blacksmithing 275-300 came out at 1,272g on Arcanite Skeleton Key when Imperial Plate Chest
at the same skill costs 6.7g a craft.

The numbers exist in the client. `SkillLineAbility` carries them for every recipe in the game.

## What the client has, and what it does not

| Threshold | Column | Trustworthy |
|---|---|---|
| Yellow | `TrivialSkillLineRankLow` | yes, exact |
| Gray | `TrivialSkillLineRankHigh` | yes, exact |
| Green | derived: `yellow + (gray - yellow) // 2` | yes, that is the client's own rule |
| Learn (orange) | `MinSkillLineRank` | **no** |

`MinSkillLineRank` is `1` for almost every recipe, so it is not the trainer's skill requirement.
Learn levels have to come from somewhere else:

* **player trainer windows** - `forever_obs.trainer_recipe`, already flowing in from the addon with
  sharing on. Authoritative, and fills in gradually.
* **an outside list** - warcraft.wiki.gg carries Forever learn levels for ~2,430 recipes under
  CC BY-SA 4.0.

This matters because yellow and gray drive the *cost* of a bracket (how many crafts per skill
point) while the learn level decides whether a recipe is *available yet*.

How the importer handles it:

* **A learn level already above 1 is kept exactly as it is**, even when it sits above yellow. That
  combination is meaningful, not broken: Arcanite Skeleton Key is taught at 275 and grays at 260,
  so it never grants a skill-up — a utility recipe, not a leveling one. Pulling its learn level
  down to yellow would invent a 250-260 window nobody can use.
* **An unknown learn level (1) defaults to the yellow rank**, not left at 1. A recipe that turns
  yellow at 280 would otherwise read as orange — a guaranteed skill-up — at skill 1, and the solver
  would route a level-one tailor through Felcloth Bags. The cost of being conservative is that such
  a recipe loses its orange window and routes read slightly more expensive than reality. Importing
  real learn levels recovers it.

## Getting the CSV

### Easiest: wago.tools in a browser

1. Open <https://wago.tools/db2/SkillLineAbility>.
2. Pick the WoW Forever build in the build selector (it looks like `1.60.x.xxxxx`).
3. Export as CSV.

If that build's export has no spell-name column, do the same for `SpellName` and pass both files.
wago.tools refuses automated requests, so this step has to be a human with a browser.

### Alternative: from an installed client

[wow.export](https://github.com/Kruithne/wow.export) or DBC2CSV against the Forever install, taking
`SkillLineAbility` and `SpellName`. Only worth it if wago.tools lacks the build.

Column names differ between exporters; the importer accepts either style
(`TrivialSkillLineRankLow` or `skill_yellow_level`, `Spell` or `spell_id`, and so on).

## Importing

```bash
cd /srv/foreverticker
sudo -u foreverticker venv/bin/python import_skill_curves.py --csv /tmp/SkillLineAbility.csv
```

That is a dry run: it prints what matched, what did not, and what it would change, and writes
nothing. Add `--names /tmp/SpellName.csv` if the first file has no names. When the report looks
right:

```bash
sudo -u foreverticker venv/bin/python import_skill_curves.py --csv /tmp/SkillLineAbility.csv --apply
```

Recipes are matched on `(profession, name)` — the same key `forever_obs` uses for player-observed
curves — with the profession taken from the row's `SkillLine`. Imported rows are marked
`skill_src = 'client_db2'`.

### What it refuses to do

* **Overwrite player-confirmed curves.** Rows at `skill_src = 'forever'` came from a real Forever
  client reporting a real colour, so they are left alone and any disagreement with the client file
  is printed. `--force` overrides. A pile of disagreements means the two sources have diverged and
  is worth reading before forcing.
* **Write a near-empty import.** If under 25% of the client's curves match a recipe, it exits
  instead of writing — that pattern means the wrong build or an unsynced `master_recipes`.
* **Guess a learn level.** See above.

### Rows it drops on purpose

* `TrivialSkillLineRankHigh = 0` — profession ranks (Apprentice, Journeyman, ...), not recipes.
* `gray <= yellow` — a minority of rows in the client. The skill-up formula is
  `(gray - skill) / (gray - yellow)`, so a zero-width band divides by zero.
* Duplicate `(SkillLine, Spell)` rows collapse to the lowest ability ID.
* Skill lines outside the eight tracked professions (gathering, class skills).

## After importing

`sync_forever_recipes.py` does `DELETE FROM master_recipes` and rebuilds, which drops imported
curves along with everything else. Re-run the import after any full recipe sync. `forever_obs`
updates are incremental and safe.

Check the result on the Leveling Guide: Blacksmithing 275-300 should stop routing through Arcanite
Skeleton Key once the cheaper recipes at that skill have curves of their own.
