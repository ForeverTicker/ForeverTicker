#!/usr/bin/env python3
import api

# (profession, recipe_name, learn, yellow, green, gray)
STARTERS = [
    # Alchemy (1-100)
    ("Alchemy", "Minor Healing Potion", 1, 55, 75, 95),
    ("Alchemy", "Elixir of Lion's Strength", 1, 55, 75, 95),
    ("Alchemy", "Elixir of Minor Defense", 1, 55, 75, 95),
    ("Alchemy", "Minor Mana Potion", 25, 65, 85, 105),
    ("Alchemy", "Minor Rejuvenation Potion", 40, 80, 100, 120),
    ("Alchemy", "Elixir of Minor Agility", 50, 90, 110, 130),
    ("Alchemy", "Lesser Healing Potion", 55, 95, 115, 135),
    # Blacksmithing (1-150)
    ("Blacksmithing", "Rough Sharpening Stone", 1, 25, 37, 50),
    ("Blacksmithing", "Rough Weightstone", 1, 25, 37, 50),
    ("Blacksmithing", "Rough Grinding Stone", 25, 50, 62, 75),
    ("Blacksmithing", "Copper Chain Belt", 35, 60, 72, 85),
    ("Blacksmithing", "Coarse Sharpening Stone", 65, 90, 102, 115),
    ("Blacksmithing", "Runed Copper Belt", 70, 95, 107, 120),
    ("Blacksmithing", "Coarse Grinding Stone", 75, 100, 112, 125),
    ("Blacksmithing", "Silver Skeleton Key", 100, 125, 137, 150),
    ("Blacksmithing", "Rough Bronze Leggings", 105, 130, 142, 155),
    ("Blacksmithing", "Heavy Grinding Stone", 125, 150, 162, 175),
    # Cooking (1-125)
    ("Cooking", "Spice Bread", 1, 45, 65, 85),
    ("Cooking", "Charred Wolf Meat", 1, 45, 65, 85),
    ("Cooking", "Roasted Boar Meat", 1, 45, 65, 85),
    ("Cooking", "Herb Baked Egg", 1, 45, 65, 85),
    ("Cooking", "Smoked Bear Meat", 40, 80, 100, 120),
    ("Cooking", "Boiled Clams", 50, 90, 110, 130),
    ("Cooking", "Coyote Steak", 50, 90, 110, 130),
    ("Cooking", "Crab Cake", 75, 115, 135, 155),
    ("Cooking", "Dry Pork Ribs", 80, 120, 140, 160),
    # Enchanting (1-75)
    ("Enchanting", "Runed Copper Rod", 1, 1, 1, 10),
    ("Enchanting", "Enchant Bracer - Minor Health", 1, 50, 70, 90),
    ("Enchanting", "Enchant Bracer - Minor Deflection", 1, 50, 70, 90),
    ("Enchanting", "Enchant Chest - Minor Health", 15, 65, 85, 105),
    ("Enchanting", "Enchant Bracer - Minor Stamina", 50, 80, 95, 110),
    # Engineering (1-150)
    ("Engineering", "Rough Blasting Powder", 1, 20, 30, 40),
    ("Engineering", "Handful of Copper Bolts", 30, 45, 60, 75),
    ("Engineering", "Rough Copper Bomb", 30, 50, 62, 75),
    ("Engineering", "Copper Tube", 50, 70, 82, 95),
    ("Engineering", "Coarse Blasting Powder", 75, 85, 95, 105),
    ("Engineering", "Silver Contact", 90, 110, 122, 135),
    ("Engineering", "Bronze Tube", 105, 125, 137, 150),
    ("Engineering", "Small Bronze Bomb", 120, 140, 152, 165),
    ("Engineering", "Heavy Blasting Powder", 125, 145, 157, 170),
    # First Aid (1-150)
    ("First Aid", "Linen Bandage", 1, 40, 55, 70),
    ("First Aid", "Heavy Linen Bandage", 40, 60, 75, 90),
    ("First Aid", "Wool Bandage", 80, 115, 130, 145),
    ("First Aid", "Heavy Wool Bandage", 115, 150, 165, 180),
    # Leatherworking (1-150)
    ("Leatherworking", "Light Armor Kit", 1, 30, 45, 60),
    ("Leatherworking", "Handstitched Leather Boots", 1, 30, 45, 60),
    ("Leatherworking", "Embossed Leather Gloves", 55, 85, 100, 115),
    ("Leatherworking", "Fine Leather Belt", 80, 110, 125, 140),
    ("Leatherworking", "Medium Armor Kit", 100, 125, 140, 155),
    ("Leatherworking", "Cured Medium Hide", 100, 115, 127, 140),
    ("Leatherworking", "Dark Leather Boots", 100, 130, 145, 160),
    ("Leatherworking", "Dark Leather Belt", 125, 155, 170, 185),
    # Tailoring (1-100)
    ("Tailoring", "Bolt of Linen Cloth", 1, 25, 37, 50),
    ("Tailoring", "Linen Belt", 1, 25, 37, 50),
    ("Tailoring", "Heavy Linen Gloves", 35, 60, 72, 85),
    ("Tailoring", "Reinforced Linen Cape", 60, 85, 97, 110),
    ("Tailoring", "Bolt of Woolen Cloth", 75, 100, 112, 125),
]

conn = api.get_db()
updated = 0
for prof, name, learn, yellow, green, gray in STARTERS:
    cur = conn.execute(
        """
        UPDATE master_recipes
        SET learn_skill = ?, yellow_skill = ?, green_skill = ?, gray_skill = ?
        WHERE lower(profession) = lower(?) AND lower(name) = lower(?)
        """,
        (learn, yellow, green, gray, prof, name),
    )
    conn.execute(
        "UPDATE recipes SET skill = ? WHERE lower(profession) = lower(?) AND lower(name) = lower(?)",
        (learn, prof, name),
    )
    updated += cur.rowcount

conn.commit()
print(f"Seeded {updated} starter (1-150) recipes.")
for r in conn.execute("""
    SELECT profession, COUNT(*) AS cnt, MIN(learn_skill) AS min_s, MAX(learn_skill) AS max_s
    FROM master_recipes
    WHERE gray_skill > 1
    GROUP BY profession
    ORDER BY profession
"""):
    print(f"  {r[0]:15s}: {r[1]:3d} leveled recipes (skill {r[2]}..{r[3]})")
conn.close()
