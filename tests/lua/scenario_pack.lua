-- The daily price pack: the character's own realm loads when the app's file is missing, for
-- another realm or older; the app's file wins otherwise; sharing is still judged by the app's file.
local PACKS, LOADED = {}, {}
local function packFor(house, realm, upd)
  PACKS["ForeverTicker_Prices_" .. house] = { format = 2, house = house, realm = realm, updated = upd,
    items = { [2589] = { 50 } } }
end
C_AddOns = {
  GetAddOnInfo = function(name)
    if PACKS[name] then return name, name, "", true, "DEMAND_LOADED" end
    return nil, nil, nil, false, "MISSING"
  end,
  LoadAddOn = function(name)
    if not PACKS[name] then return false end
    LOADED[#LOADED + 1] = name
    ForeverTickerPack = PACKS[name]
    return true
  end,
}
local function login(app, db)
  for i = #FRAMES, 1, -1 do FRAMES[i] = nil end     -- a fresh game session: the last one's frames are gone
  ForeverTickerData = app
  ForeverTickerDB = db or { dbVersion = 4 }
  LOADED = {}
  local FT = loadAddon(ADDON_DIR)
  fire("ADDON_LOADED", "ForeverTicker"); fire("PLAYER_LOGIN")
  return FT
end

REALM, FACTION, REGION_ID = "Skyfury", "Horde", 1
packFor(113, "US PvP • Horde", NOW - 3600)
packFor(110, "US PvP • Alliance", NOW - 3600)

-- 1. no app, realm type unknown: ask once; picking PvP loads US PvP Horde
local FT = login(nil)
assert(FT.packState == "ask" and #LOADED == 0, "asks for the realm type")
runTimers()
assert(ForeverTickerSetup and ForeverTickerSetup:IsShown(), "setup window shown")
SlashCmdList.FOREVERTICKER("realm pvp")
assert(FT.packState == "pack" and LOADED[1] == "ForeverTicker_Prices_113", "loaded this realm's pack")
assert(ForeverTickerData.house == 113 and FT.dataSource == "pack", "pack in use")
assert(FT.freshness().text:find("%(daily%)"), "says it's the daily pack")
assert(ForeverTickerDB.realmType.Skyfury == "PvP", "remembered per realm")

-- 2. next login on the same realm: no question
FT = login(nil, ForeverTickerDB)
assert(FT.packState == "pack" and ForeverTickerData.house == 113, "remembered")

-- 3. the app's fresh file for this realm wins; the pack isn't even loaded
FT = login({ format = 2, house = 113, realm = "US PvP • Horde", updated = NOW - 600, items = {} }, { dbVersion = 4 })
assert(FT.packState == "app" and #LOADED == 0 and FT.dataSource == "app", "app file used")
assert(ForeverTickerDB.realmType.Skyfury == "PvP", "realm type learned from the app's file")

-- 4. the app is set to the Alliance realm; this Horde alt gets its own pack, and still never shares
FT = login({ format = 2, house = 110, realm = "US PvP • Alliance", updated = NOW - 600, items = {} },
           { dbVersion = 4, realmType = { Skyfury = "PvP" } })
assert(FT.packState == "pack" and ForeverTickerData.house == 113, "alt gets its own realm's prices")
assert(FT.charOnPriceFileHouse() == false, "sharing still judged by the app's file: not this character's house")

-- 5. the app's file is older than the pack (app not run for days): the pack wins
FT = login({ format = 2, house = 113, realm = "US PvP • Horde", updated = NOW - 3 * 86400, items = {} },
           { dbVersion = 4, realmType = { Skyfury = "PvP" } })
assert(FT.packState == "pack" and ForeverTickerData.updated == NOW - 3600, "newer pack used")

-- 6. nothing installed at all: the setup window explains both free ways
PACKS = {}
FT = login(nil, { dbVersion = 4 })
assert(FT.packState == "none", "no prices")
runTimers()
assert(ForeverTickerSetup:IsShown(), "setup window explains how to get prices")
print("ok")
