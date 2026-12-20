-- A character's scan belongs to its own realm and faction; scans and AH trades are shared only
-- from a character on the app's realm (the price file's "US PvP • Alliance").
local FT = loadAddon(ADDON_DIR)
fire("ADDON_LOADED", "ForeverTicker"); fire("PLAYER_LOGIN")
local db = ForeverTickerDB
FT.setSharing(true)
C_AuctionHouse = C_AuctionHouse or {}
C_AuctionHouse.ReplicateItems = function() end
C_AuctionHouse.GetNumReplicateItems = function() return 1 end
C_AuctionHouse.GetReplicateItemInfo = function() return nil, nil, 2, nil, nil, nil, nil, nil, nil, 2000, nil, nil, nil, nil, nil, nil, 13468 end
local function scan() FT.ahOpen = true; FT.startScan(); FT.onReplicateUpdate(); runTimers() end

-- an Alliance character on the app's realm: its scan is shared
assert(FT.charOnPriceFileHouse(), "Alliance on US PvP • Alliance")
scan()
assert(db.localScan.key == "Forever|Alliance" and db.floor.scanAt == db.localScan.ts and db.localScan.ts > 0, "shared")
local allianceTs = db.localScan.ts

-- a Horde alt: starts with no scan of its own, its scan and trades stay on the PC, said once
FACTION = "Horde"; NOW = NOW + 120
FT.useCharScan()
assert((db.localScan.ts or 0) == 0, "the Alliance scan isn't the Horde alt's")
assert(FT.scanAskDue(), "so the scan question asks again on the alt")
assert(not FT.charOnPriceFileHouse(), "Horde isn't on the Alliance house")
local before = #PRINTS
scan()
assert(db.localScan.key == "Forever|Horde" and db.localScan.ts > 0, "the alt's own scan is kept for its tooltips")
assert(db.floor.scanAt ~= db.localScan.ts, "but not shared under the app's Alliance realm")
local warned = 0
for i = before + 1, #PRINTS do if PRINTS[i]:find("stays on your PC") then warned = warned + 1 end end
assert(warned == 1, "said once: " .. warned)
local nTrades = #db.floor.trades
FT.logTrade("buy", 13468, 1, 5000)
assert(#db.floor.trades == nTrades, "the alt's AH trades aren't shared either")

-- back on the Alliance main: its own scan comes back
FACTION = "Alliance"
FT.useCharScan()
assert(db.localScan.key == "Forever|Alliance" and db.localScan.ts == allianceTs, "each character gets its own scan back")
FT.logTrade("buy", 13468, 1, 5000)
assert(#db.floor.trades == nTrades + 1, "the main's trades are shared")

-- another region is another house too
REGION_ID = 3
assert(not FT.charOnPriceFileHouse(), "EU character, US price file")
REGION_ID = 1
