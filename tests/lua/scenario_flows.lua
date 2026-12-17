-- Migration from v1, the sharing question, scanning, Loss Guard and every Floor logger.
-- Writes the queued rows to ROWS_OUT as JSON so the Python test can run them through the
-- server's own checks (web/floor.py).
ForeverTickerDB = { shareData = true, shareScans = true, failSafeEnabled = false, blockBelowCost = true,
  crowdExport = { trades = { { 1, "sell", 2, 3, 4, 5, 6, 7 } } }, lines = { p5 = { enabled = true, label = "FT P5" } },
  minimap = { angle = 100 }, localScan = { ts = NOW - 60, items = { [1] = { min = 9, p5 = 10, qty = 5 } } } }
local FT = loadAddon(ADDON_DIR)
fire("ADDON_LOADED", "ForeverTicker"); fire("PLAYER_LOGIN")
local db = ForeverTickerDB
assert(db.dbVersion == 3 and db.crowdExport == nil and db.lines.p5 == nil, "v1 leftovers dropped")
assert(db.shareData == nil, "asked again: v2 sends a random ID instead of v1's IP tag")
assert(db.guard.on == false and db.guard.craft == true, "guard choices kept")
assert(db.minimap.angle == 100 and db.localScan.items[1], "scan and minimap kept")
assert(db.addonVersion == "2.0.0-test" and db.floorFormat == 1, "versions for the app")
runTimers()
assert(printed("Updated to ForeverTicker Floor"), "upgrade notice")
assert(ForeverTickerShareFrame, "sharing question shown")

-- nothing is recorded while sharing is undecided
FT.logTrade("sell", 1, 1, 10)
assert(#db.floor.trades == 0, "no rows before opting in")
SlashCmdList.FOREVERTICKER("share on")
assert(db.shareData == true, "share on")
SlashCmdList.FOREVERTICKER("bogus"); assert(printed("Unknown command"), "unknown command")

-- classic AH scan: buyout (10th) and itemId (17th), per unit
AuctionFrame = CreateFrame("Frame", "AuctionFrame"); AuctionFrame:Show()
function CanSendAuctionQuery() return true, true end
function QueryAuctionItems() end
local L = { { "Black Lotus", nil, 1, 1, true, 60, "", 900000, 1, 1100000, 0, false, nil, "S", "S", 0, 13468 },
            { "Black Lotus", nil, 5, 1, true, 60, "", 900000, 1, 5250000, 0, false, nil, "S", "S", 0, 13468 },
            { "Linen Cloth", nil, 20, 1, true, 5, "", 1, 1, 2000, 0, false, nil, "S", "S", 0, 1 } }
function GetNumAuctionItems() return #L end
function GetAuctionItemInfo(_, i) return unpack(L[i], 1, 17) end
fire("AUCTION_HOUSE_SHOW")
SlashCmdList.FOREVERTICKER("scan"); fire("AUCTION_ITEM_LIST_UPDATE")
local it = db.localScan.items
assert(it[13468].min == 1050000 and it[13468].qty == 6, "lotus per unit")
assert(it[1].min == 100 and it[1].qty == 20, "linen")
assert(db.floor.scanAt == NOW, "scan marked for upload")
L = {}
SlashCmdList.FOREVERTICKER("scan"); fire("AUCTION_ITEM_LIST_UPDATE"); runTimers()
assert(db.localScan.items[13468], "an empty scan keeps the previous one")

-- Loss Guard on the classic AH: Linen Cloth sells to vendors for 13c
db.guard.on = true
local posted = 0
PostAuction = function() posted = posted + 1 end
FT._guardClassic = nil
function GetAuctionSellItemInfo() return "Linen Cloth", nil, 20, 1, true, 13, "item:1" end
fire("AUCTION_HOUSE_SHOW")
PostAuction(1, 200, 1, 20, 1); assert(posted == 0, "10c each is below the 13c vendor floor")
SHIFT = true; PostAuction(1, 200, 1, 20, 1); SHIFT = false; assert(posted == 1, "Shift overrides")
PostAuction(1, 600, 1, 20, 2); assert(posted == 2, "30c each is fine")
local last = db.floor.trades[#db.floor.trades]
assert(last[2] == "post" and last[3] == 1 and last[4] == 40 and last[5] == 30, "post logged per unit, both stacks")

-- an AH sale arriving by mail (buyer name never read)
function GetInboxInvoiceInfo() return "seller", "Black Lotus", "SomeBuyer", 0, 2200000, 0, 110000, 0, 0, 0, 2 end
function TakeInboxMoney() end
FT._tradeLog = nil; FT.installTradeLog()
TakeInboxMoney(1); TakeInboxMoney(1)
local sells = 0
for _, r in ipairs(db.floor.trades) do if r[2] == "sell" then sells = sells + 1; assert(r[3] == 13468 and r[4] == 2 and r[5] == 1100000) end end
assert(sells == 1, "one sale, logged once")

-- vendor window, trainer window, Classic trade skill window
function GetMerchantNumItems() return 2 end
function GetMerchantItemInfo(i) if i == 1 then return "Empty Vial", nil, 20, 1, -1 end return "Token Thing", nil, 0, 1, -1 end
function GetMerchantItemID(i) return i == 1 and 6 or 7 end
function GetNumTrainerServices() return 2 end
function GetTrainerServiceInfo(i) if i == 1 then return "Bolt of Silk Cloth", nil, "available" end return "Fireball", nil, "available" end
function GetTrainerServiceSkillReq(i) if i == 1 then return "Tailoring", 125 end return nil end
function GetTrainerServiceCost() return 900 end
function GetTrainerServiceItemLink(i) return i == 1 and "item:4305" or nil end
function GetTradeSkillLine() return "Tailoring", 150, 300 end
function GetNumTradeSkills() return 2 end
function GetTradeSkillInfo(i) if i == 1 then return "Bolt of Silk Cloth", "medium" end return "Tailoring", "header" end
function GetTradeSkillItemLink(i) return "item:4305" end
-- Bolt of Silk Cloth: 4 Silk Cloth (header rows have no reagents)
function GetTradeSkillNumReagents(i) if i == 1 then return 1 end return 0 end
function GetTradeSkillReagentInfo(i, j) return "Silk Cloth", "tex", 4, 10 end
function GetTradeSkillReagentItemLink(i, j) return "|cffffffff|Hitem:4306::::::::60:::::|h[Silk Cloth]|h|r" end
fire("MERCHANT_SHOW"); fire("TRAINER_SHOW"); fire("TRADE_SKILL_SHOW"); runTimers()
assert(#db.floor.vendors == 1 and db.floor.vendors[1][2] == 6 and db.floor.vendors[1][3] == 20, "gold-only vendor item")
assert(#db.floor.trainers == 1 and db.floor.trainers[1][2] == "Tailoring" and db.floor.trainers[1][6] == 4305, "trainer recipe only")
assert(#db.floor.skills == 1 and db.floor.skills[1][4] == 1, "skill colour yellow")
assert(#db.floor.recipes == 1, "recipe materials logged")
local rr = db.floor.recipes[1]
assert(rr[2] == "Tailoring" and rr[4] == 4305 and rr[5] == "Bolt of Silk Cloth" and rr[6][1][1] == 4306 and rr[6][1][2] == 4,
  "recipe row: profession, output, name, 4 Silk Cloth")
fire("TRADE_SKILL_UPDATE"); runTimers()
assert(#db.floor.skills == 1, "unchanged colour not logged twice")
assert(#db.floor.recipes == 1, "unchanged materials not logged twice")
-- a hotfix: 3 Silk Cloth now
function GetTradeSkillReagentInfo(i, j) return "Silk Cloth", "tex", 3, 10 end
fire("TRADE_SKILL_UPDATE"); runTimers()
assert(#db.floor.recipes == 2 and db.floor.recipes[2][6][1][2] == 3, "changed materials logged again")

-- selling to a vendor: confirmed by the money gained
MONEY = 1000
function GetMoney() return MONEY end
function UseContainerItem() end
C_Container = { GetContainerItemInfo = function() return { itemID = 1, stackCount = 20 } end }
FT._floorLoggers = nil; FT.installFloorLoggers()
fire("MERCHANT_SHOW")
UseContainerItem(0, 1); MONEY = MONEY + 260; fire("PLAYER_MONEY")
assert(#db.floor.vendorSales == 1 and db.floor.vendorSales[1][3] == 20 and db.floor.vendorSales[1][4] == 13, "vendor sale")

-- disenchanting the bracers: target, cast, loot window
function SpellIsTargeting() return true end
C_Container.GetContainerItemID = function() return 9001 end
UseContainerItem(0, 2)
fire("UNIT_SPELLCAST_SUCCEEDED", "player", "cast-guid", 13262)
local LOOT = { { 16204, 3 }, { 16203, 2 } }
function GetNumLootItems() return #LOOT end
function GetLootSlotLink(i) return "item:" .. LOOT[i][1] end
function GetLootSlotInfo(i) return nil, nil, LOOT[i][2] end
function GetLootSourceInfo() return "Item-1-2" end
fire("LOOT_READY"); fire("LOOT_OPENED")
assert(#db.floor.disenchants == 1, "one disenchant per cast")
local de = db.floor.disenchants[1]
assert(de[2] == 9001 and de[3][1][1] == 16204 and de[3][1][2] == 3, "disenchant row")

-- write the queued rows as JSON for the server-side check
local function enc(v)
  local t = type(v)
  if t == "number" then return tostring(v) end
  if t == "string" then return '"' .. v:gsub('\\', '\\\\'):gsub('"', '\\"') .. '"' end
  if t == "boolean" then return v and "true" or "false" end
  local parts = {}
  for _, x in ipairs(v) do parts[#parts + 1] = enc(x) end
  return "[" .. table.concat(parts, ",") .. "]"
end
local f = assert(io.open(ROWS_OUT, "w"))
local keys = { "trades", "disenchants", "skills", "trainers", "vendors", "vendorSales", "recipes" }
local parts = {}
for _, k in ipairs(keys) do parts[#parts + 1] = '"' .. k .. '":' .. enc(db.floor[k]) end
f:write("{" .. table.concat(parts, ",") .. "}")
f:close()

-- and the whole saved table the way WoW writes SavedVariables, for the app's parser
if SV_OUT then
  local out = {}
  local function key(k)
    if type(k) == "number" then return "[" .. k .. "]" end
    return '["' .. k .. '"]'
  end
  local function val(v, ind)
    local t = type(v)
    if t == "string" then return string.format("%q", v) end
    if t == "number" or t == "boolean" then return tostring(v) end
    if t ~= "table" then return "nil" end
    local lines, n = { "{" }, #v
    for i = 1, n do lines[#lines + 1] = ind .. "\t" .. val(v[i], ind .. "\t") .. ", -- [" .. i .. "]" end
    for k, x in pairs(v) do
      if not (type(k) == "number" and k >= 1 and k <= n and k % 1 == 0) then
        lines[#lines + 1] = ind .. "\t" .. key(k) .. " = " .. val(x, ind .. "\t") .. ","
      end
    end
    lines[#lines + 1] = ind .. "}"
    return table.concat(lines, "\n")
  end
  local sv = assert(io.open(SV_OUT, "w"))
  sv:write("\nForeverTickerDB = " .. val(db, "") .. "\n")
  sv:close()
end

-- turning sharing off deletes the queue
SlashCmdList.FOREVERTICKER("share off")
assert(#db.floor.trades == 0 and #db.floor.disenchants == 0 and db.shareData == false, "off clears the queue")
