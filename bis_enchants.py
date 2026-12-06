"""Which enchants are worth buying, by slot and role.

The Enchant Costs page already lists all ~170 Forever enchants with live material costs, pulled
from Blizzard. What it cannot say is which ones anyone actually wants: "Enchant Bracer - Minor
Stamina" and "Enchant Bracer - Greater Spellpower" sit side by side with nothing to separate them.
This is that layer.

**Forever is not Classic here.** Forever added slots Classic never had (necklace, off-hand) and a
pile of new enchants (Mighty Spell Power, Greater Spellpower, Spellblasting, Excellent Stamina,
Insight / Recovery / Revelation on weapons), and rebalanced many existing ones. A ported Classic
BIS list would be wrong in both directions, so every entry below comes from a Forever-specific
source rather than Classic knowledge.

Entries are deliberately incomplete. Where the Forever sources disagreed or said nothing, the slot
and role is left empty rather than filled with a guess from Classic — an empty cell reads as
"nobody has said" on the page, and a wrong one quietly sends people to buy the wrong enchant. The
`note` column on the `enchants` table stays the place for effect text.

Keys are the full enchant name as Blizzard spells it, so they match `enchants.name` directly.
Within a (slot, role) the first entry is the pick and the rest are alternatives, in order.
"""
from __future__ import annotations

# Roles the page offers. "pvp" is deliberately one bucket: the Forever PvP sources agree that
# stamina, health and movement come first for every spec, so the per-role split that matters in a
# raid collapses in a battleground.
ROLES = ("tank", "melee", "caster", "healer", "pvp")

ROLE_LABELS = {
    "tank": "Tank",
    "melee": "Melee",
    "caster": "Caster",
    "healer": "Healer",
    "pvp": "PvP",
}

# (slot, role) -> ((enchant name, why), ...). First is the pick.
BIS: dict[tuple[str, str], tuple[tuple[str, str], ...]] = {
    # ---------------------------------------------------------------- one-hand weapon
    ("Weapon", "melee"): (
        ("Enchant Weapon - Crusader", "+100 Strength proc and a self-heal; the melee default"),
        ("Enchant Weapon - Agility", "+15 Agility, for rogues, hunters and ferals who want flat stats"),
        ("Enchant Weapon - Superior Striking", "budget option"),
    ),
    ("Weapon", "tank"): (
        ("Enchant Weapon - Crusader", "+100 Strength proc and a self-heal"),
    ),
    ("Weapon", "caster"): (
        ("Enchant Weapon - Mighty Intellect", "+22 Intellect"),
        ("Enchant Weapon - Spell Power", "+30 Spell Damage and Healing"),
        ("Enchant Weapon - Revelation", "Forever-only; favours big direct spells"),
    ),
    ("Weapon", "healer"): (
        ("Enchant Weapon - Healing Power", "+55 Healing, +19 Spell Damage"),
        ("Enchant Weapon - Mighty Spirit", "+22 Spirit"),
        ("Enchant Weapon - Insight", "Forever-only; spirit builds, less drinking"),
    ),
    ("Weapon", "pvp"): (
        ("Enchant Weapon - Crusader", "the melee pick holds up in PvP"),
    ),

    # ---------------------------------------------------------------- two-hand weapon
    ("2H Weapon", "melee"): (
        ("Enchant 2H Weapon - Agility", "+25 Agility; ferals and melee hunters"),
        ("Enchant 2H Weapon - Superior Impact", "+9 weapon damage"),
    ),
    ("2H Weapon", "caster"): (
        ("Enchant 2H Weapon - Spellblasting", "Forever-only, +65 spell power; the staff pick"),
        ("Enchant 2H Weapon - Mighty Spell Power", "Forever-only"),
        ("Enchant 2H Weapon - Major Intellect", "+22 Intellect"),
    ),
    ("2H Weapon", "healer"): (
        ("Enchant 2H Weapon - Mighty Healing Power", "Forever-only, +100 Healing and +34 damage"),
        ("Enchant 2H Weapon - Major Spirit", "Forever-only"),
    ),

    # ---------------------------------------------------------------- bracer
    ("Bracer", "melee"): (
        ("Enchant Bracer - Superior Strength", "+9 Strength"),
        ("Enchant Bracer - Superior Agility", "+9 Agility, for rogues and hunters"),
    ),
    ("Bracer", "tank"): (
        ("Enchant Bracer - Superior Deflection", "+9 Defense"),
        ("Enchant Bracer - Superior Stamina", "+9 Stamina"),
    ),
    ("Bracer", "caster"): (
        ("Enchant Bracer - Greater Spellpower", "Forever-only, +16 Spell Power"),
        ("Enchant Bracer - Superior Intellect", "+9 Intellect"),
    ),
    ("Bracer", "healer"): (
        ("Enchant Bracer - Mana Regeneration", "+4 mana every 5 sec"),
        ("Enchant Bracer - Healing Power", "+24 Healing, +8 Spell Damage"),
    ),
    ("Bracer", "pvp"): (
        ("Enchant Bracer - Superior Stamina", "+9 Stamina; health first in a battleground"),
        ("Enchant Bracer - Superior Strength", "+9 Strength, once you survive well enough"),
    ),

    # ---------------------------------------------------------------- chest
    ("Chest", "tank"): (
        ("Enchant Chest - Major Stamina", "Forever-only, +10 Stamina"),
    ),
    ("Chest", "melee"): (
        ("Enchant Chest - Greater Stats", "+4 all stats; the all-round melee and hybrid pick"),
        ("Enchant Chest - Major Stamina", "Forever-only, +10 Stamina"),
    ),
    ("Chest", "caster"): (
        ("Enchant Chest - Major Intellect", "Forever-only, +10 Intellect"),
        ("Enchant Chest - Greater Stats", "+4 all stats"),
    ),
    ("Chest", "healer"): (
        ("Enchant Chest - Major Intellect", "Forever-only, +10 Intellect"),
    ),
    ("Chest", "pvp"): (
        ("Enchant Chest - Major Stamina", "Forever-only, +10 Stamina; the PvP pick for every spec"),
        ("Enchant Chest - Major Intellect", "Forever-only, +10 Intellect, for casters and healers"),
    ),

    # ---------------------------------------------------------------- gloves
    ("Gloves", "melee"): (
        ("Enchant Gloves - Superior Strength", "+15 Strength"),
        ("Enchant Gloves - Superior Agility", "+15 Agility, for rogues and hunters"),
        ("Enchant Gloves - Minor Haste", "+1% attack speed"),
    ),
    ("Gloves", "tank"): (
        ("Enchant Gloves - Superior Strength", "+15 Strength"),
    ),
    ("Gloves", "healer"): (
        ("Enchant Gloves - Healing Power", "flat healing"),
    ),
    ("Gloves", "pvp"): (
        ("Enchant Gloves - Superior Strength", "+15 Strength"),
        ("Enchant Gloves - Superior Agility", "+15 Agility"),
    ),

    # ---------------------------------------------------------------- boots
    ("Boots", "melee"): (
        ("Enchant Boots - Minor Speed", "+8% run speed; movement beats stats here"),
        ("Enchant Boots - Greater Agility", "+7 Agility"),
    ),
    ("Boots", "tank"): (
        ("Enchant Boots - Greater Stamina", "+7 Stamina"),
        ("Enchant Boots - Minor Speed", "+8% run speed"),
    ),
    ("Boots", "caster"): (
        ("Enchant Boots - Minor Speed", "+8% run speed"),
    ),
    ("Boots", "healer"): (
        ("Enchant Boots - Minor Speed", "+8% run speed"),
        ("Enchant Boots - Spirit", "flat spirit"),
    ),
    ("Boots", "pvp"): (
        ("Enchant Boots - Minor Speed", "+8% run speed; boots always get movement in PvP"),
    ),

    # ---------------------------------------------------------------- shield
    ("Shield", "tank"): (
        ("Enchant Shield - Excellent Stamina", "Forever-only, +12 Stamina"),
        ("Enchant Shield - Greater Stamina", "+9 Stamina"),
    ),
    ("Shield", "healer"): (
        ("Enchant Shield - Superior Spirit", "flat spirit"),
    ),
    ("Shield", "pvp"): (
        ("Enchant Shield - Excellent Stamina", "Forever-only, +12 Stamina"),
        ("Enchant Shield - Greater Stamina", "+9 Stamina"),
    ),

    # ---------------------------------------------------------------- cloak
    ("Cloak", "tank"): (
        ("Enchant Cloak - Superior Defense", "+70 armor"),
    ),
    ("Cloak", "caster"): (
        ("Enchant Cloak - Subtlety", "-2% threat"),
    ),
    ("Cloak", "healer"): (
        ("Enchant Cloak - Subtlety", "-2% threat"),
    ),
    ("Cloak", "pvp"): (
        ("Enchant Cloak - Greater Resistance", "+5 all resistances"),
    ),

    # ---------------------------------------------------------------- necklace (Forever-only slot)
    ("Necklace", "caster"): (
        ("Enchant Necklace - Spell Power", "Forever-only slot, +6 spell power"),
    ),
    ("Necklace", "healer"): (
        ("Enchant Necklace - Healing Power", "Forever-only slot, +11 healing"),
    ),
    ("Necklace", "melee"): (
        ("Enchant Necklace - Strength", "Forever-only slot"),
        ("Enchant Necklace - Agility", "Forever-only slot, for rogues and hunters"),
    ),
    ("Necklace", "tank"): (
        ("Enchant Necklace - Deflection", "Forever-only slot"),
    ),

    # ---------------------------------------------------------------- off-hand (Forever-only slot)
    ("Off-Hand", "caster"): (
        ("Enchant Off-Hand - Superior Intellect", "Forever-only slot"),
    ),
    ("Off-Hand", "healer"): (
        ("Enchant Off-Hand - Excellent Spirit", "Forever-only slot"),
        ("Enchant Off-Hand - Wisdom", "Forever-only slot"),
    ),
}


def for_enchant(name: str) -> list[dict]:
    """Every (role, rank, why) this enchant is picked for. Empty if nobody picks it.

    rank 1 is the pick for that role, 2+ are alternatives in order.
    """
    key = (name or "").strip().lower()
    out = []
    for (slot, role), picks in BIS.items():
        for i, (pick_name, why) in enumerate(picks, start=1):
            if pick_name.strip().lower() == key:
                out.append({"role": role, "label": ROLE_LABELS[role], "rank": i, "why": why})
    out.sort(key=lambda d: (d["rank"], ROLES.index(d["role"])))
    return out


def all_named() -> set[str]:
    """Every enchant name this table mentions, for coverage checks against the live list."""
    return {n for picks in BIS.values() for n, _ in picks}
