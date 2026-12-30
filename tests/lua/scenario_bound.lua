-- Soulbound items in the bags: never valued or offered at AH prices
ForeverTickerDB = { dbVersion = 4 }
local FT = loadAddon(ADDON_DIR)
fire("ADDON_LOADED", "ForeverTicker"); fire("PLAYER_LOGIN"); runTimers()
local slots = { { itemID = 9001, stackCount = 1, isBound = true }, { itemID = 13468, stackCount = 2, isBound = false } }
C_Container = { GetContainerNumSlots = function(b) return b == 0 and 2 or 0 end,
  GetContainerItemInfo = function(b, s) return b == 0 and slots[s] or nil end }
local items = FT.bagItems()
assert(items[1].bound == true and items[2].bound == false, "bound flag read")
local best = FT.bestUse(9001, true, true)
assert(best ~= "Sell on AH", "a soulbound item is never 'Sell on AH'")
FT.openWindow("home")
local body = FT._pages.home.frame.bags.body:GetText()
assert(body:find("1 to sell on the AH") and body:find("1 soulbound"), body)
print("ok")
