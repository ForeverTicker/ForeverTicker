-- Disenchanting when the bag click isn't seen (Forever's bag buttons are protected) and the
-- item has an "of the Whale" name: the item that vanished from the bags is the one disenchanted.
ForeverTickerDB = { dbVersion = 4, shareData = true }
local FT = loadAddon(ADDON_DIR)
fire("ADDON_LOADED", "ForeverTicker"); fire("PLAYER_LOGIN"); runTimers()
local db = ForeverTickerDB
db.shareData = true
db.floor = db.floor or {}; db.floor.disenchants = {}

local bags = { [0] = { 2589, 15219, 4306, nil, 10940 } }       -- 15219: the green bracers
C_Container = {
  GetContainerNumSlots = function(b) return bags[b] and 5 or 0 end,
  GetContainerItemID = function(b, s) return bags[b] and bags[b][s] end,
}
function SpellIsTargeting() return false end                       -- the click never reached the hook
function GetNumLootItems() return 1 end
function GetLootSlotLink() return "item:16204" end                 -- 1 Illusion Dust
function GetLootSlotInfo() return nil, nil, 1 end
function GetLootSourceInfo() return "Item-1-2" end
FT._floorLoggers = nil; FT.installFloorLoggers()

-- the cast names the item by its full name, which can't be looked up
fire("UNIT_SPELLCAST_SENT", "player", "Mighty Armsplints of the Whale", "guid", 13262)
fire("UNIT_SPELLCAST_SUCCEEDED", "player", "guid", 13262)
bags[0][2] = nil                                                   -- the bracers are gone
fire("LOOT_READY"); fire("LOOT_OPENED")
assert(#db.floor.disenchants == 1, "logged from the bag change")
local de = db.floor.disenchants[1]
assert(de[2] == 15219 and de[3][1][1] == 16204 and de[3][1][2] == 1, "the bracers gave 1 Illusion Dust")

-- the bag update lands a moment after the loot: still found
fire("UNIT_SPELLCAST_SENT", "player", "Green Thing of the Bear", "guid2", 13262)
fire("UNIT_SPELLCAST_SUCCEEDED", "player", "guid2", 13262)
fire("LOOT_READY")
assert(#db.floor.disenchants == 1, "not yet: the item is still in the bag")
bags[0][3] = nil
runTimers()
assert(#db.floor.disenchants == 2 and db.floor.disenchants[2][2] == 4306, "found a moment later")

-- two different items gone at once: no guessing
bags[0][1], bags[0][3] = 2589, 4306
fire("UNIT_SPELLCAST_SENT", "player", "x", "guid3", 13262)
fire("UNIT_SPELLCAST_SUCCEEDED", "player", "guid3", 13262)
bags[0][1], bags[0][3] = nil, nil
fire("LOOT_READY"); runTimers()
assert(#db.floor.disenchants == 2, "ambiguous: not logged")

assert(db.floor.disenchants[1][4] == 0, "no Salvager, no camp buff: counted as without it")
print("ok")
