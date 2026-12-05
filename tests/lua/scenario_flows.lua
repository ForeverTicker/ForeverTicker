-- Migration, slash commands, leveling guide Mode button, classic AH scan, Loss Guard.
local function fire(ev, ...) for _, f in ipairs(FRAMES) do if f._events[ev] and f._scripts.OnEvent then f._scripts.OnEvent(f, ev, ...) end end end
local function printed(pat) for _, p in ipairs(PRINTS) do if p:find(pat) then return true end end return false end

-- alpha.60 save: four sharing flags on, an old "FT" label
ForeverTickerDB = { shareScans = true, shareTrades = true, shareDisenchants = true, shareGameData = true,
  lines = { p5 = { enabled = true, label = "FT P5 Floor" } }, minimap = { angle = 215 } }
fire("ADDON_LOADED", "ForeverTicker"); fire("PLAYER_LOGIN")
for _, t in ipairs(TIMERS) do t() end; TIMERS = {}
assert(ForeverTickerDB.shareData == true and ForeverTickerDB.shareDataReconfirm == true, "full opt-in kept, reconfirm pending")
assert(ForeverTickerDB.tooltipLayout == 2 and ForeverTickerDB.lines.p5.label == "AH price (synced)", "tooltip layout migrated")
assert(printed("New tooltip"), "layout notice")

SlashCmdList.FOREVERTICKER("share off")
assert(ForeverTickerDB.shareData == false and ForeverTickerDB.shareTrades == false, "share off mirrors legacy flags")
SlashCmdList.FOREVERTICKER("bogus"); assert(printed("Unknown command"), "unknown command message")

-- leveling guide: the Mode button used to call refreshGuide before it existed
local before = #FRAMES
SlashCmdList.FOREVERTICKER("guide")
local clicked = 0
for i = before + 1, #FRAMES do
  local f = FRAMES[i]
  if f._text and f._text:find("^Mode") and f._scripts.OnClick then
    f._scripts.OnClick(f); assert(f._text == "Mode: Smart Profit/DE", f._text)
    f._scripts.OnClick(f); assert(f._text == "Mode: Cheapest Mats", f._text)
    clicked = clicked + 1
  end
end
assert(clicked == 1, "mode button found")

-- classic AH scan reads buyout (10th) and itemId (17th) and counts units
AuctionFrame = CreateFrame("Frame", "AuctionFrame"); AuctionFrame.IsShown = function() return true end
function CanSendAuctionQuery() return true, true end
function QueryAuctionItems() end
local L = { { "Black Lotus", nil, 1, 1, true, 60, "", 900000, 1, 1100000, 0, false, nil, "S", "S", 0, 13468 },
            { "Black Lotus", nil, 5, 1, true, 60, "", 900000, 1, 5250000, 0, false, nil, "S", "S", 0, 13468 },
            { "Linen Cloth", nil, 20, 1, true, 5, "", 1, 1, 2000, 0, false, nil, "S", "S", 0, 1 } }
function GetNumAuctionItems() return #L end
function GetAuctionItemInfo(_, i) return table.unpack(L[i]) end
fire("AUCTION_HOUSE_SHOW")
SlashCmdList.FOREVERTICKER("scan"); fire("AUCTION_ITEM_LIST_UPDATE")
local it = ForeverTickerDB.localScan.items
assert(it[13468] and it[13468].min == 1050000 and it[13468].qty == 6, "lotus scanned per unit")
assert(it[1] and it[1].min == 100 and it[1].qty == 20, "linen scanned")
L = {}
SlashCmdList.FOREVERTICKER("scan"); fire("AUCTION_ITEM_LIST_UPDATE")
for _, t in ipairs(TIMERS) do t() end; TIMERS = {}
assert(ForeverTickerDB.localScan.items[13468], "an empty scan keeps the previous one")

-- Loss Guard (classic PostAuction): Linen Cloth sells to vendors for 13c
ForeverTickerData = { updated = NOW, items = {}, crafts = {} }
local posted = false
PostAuction = function() posted = true end
function GetAuctionSellItemInfo() return "Linen Cloth", nil, 20, 1, true, 13, "item:1" end
fire("AUCTION_HOUSE_SHOW")
PostAuction(1, 200, 1, 20, 1); assert(not posted, "10c each is below the 13c vendor floor")
SHIFT = true; PostAuction(1, 200, 1, 20, 1); SHIFT = false; assert(posted, "Shift overrides")
posted = false; PostAuction(1, 600, 1, 20, 1); assert(posted, "30c each is fine")
