-- ForeverTicker Floor: start-up, saved-settings migration, events and /ft.
local ADDON, FT = ...

-- v1 (dbVersion missing) -> v2 (3): keep the player's own scan, minimap spot and guard choices;
-- drop v1's upload queue (old format) and tooltip lines; ask the sharing question again, because
-- v2 sends a random app ID instead of v1's daily IP tag.
-- 3 -> 4 (addon 2.3 beta.6): the tooltip became three timed blocks with the rest behind Shift, so
-- every "show this line" switch starts again from the new defaults (said once in chat).
local function migrate(db)
  if (db.dbVersion or 0) >= FT.DB_VERSION then return end
  if (db.dbVersion or 0) >= 3 then
    db.lines = {}
    db.linesReset = true
    db.dbVersion = FT.DB_VERSION
    return
  end
  local guard = {
    on = db.failSafeEnabled ~= false,
    vendor = db.blockBelowVendor ~= false,
    craft = db.blockBelowCost ~= false,
  }
  local keep = {
    localScan = (type(db.localScan) == "table" and db.localScan) or nil,
    minimap = (type(db.minimap) == "table" and db.minimap) or nil,
    shiftExpand = db.shiftExpand,
    guard = guard,
  }
  for k in pairs(db) do db[k] = nil end
  for k, v in pairs(keep) do db[k] = v end
  db.dbVersion = FT.DB_VERSION
  db.migratedFromV1 = true
end

local function onLoaded()
  ForeverTickerDB = type(ForeverTickerDB) == "table" and ForeverTickerDB or {}
  local db = ForeverTickerDB
  migrate(db)
  FT.copyDefaults(db, FT.DEFAULTS)
  db.dbVersion = FT.DB_VERSION
  db.addonVersion = FT.addonVersion()    -- the app sends this with uploads
  db.floorFormat = FT.FLOOR_FORMAT
  FT.pruneFloor()
  FT.installTooltips()
  pcall(FT.installTradeLog)
  pcall(FT.installFloorLoggers)
  FT.buildMinimapButton()
  pcall(FT.installBar)
  pcall(FT.installTickerClicks)
  if AuctionHouseFrame or AuctionFrame then FT.attachAuctionHouse(); FT.installGuard() end
end

local function help()
  FT.print("commands:")
  print("  |cff38bdf8/ft|r  open ForeverTicker")
  print("  |cff38bdf8/ft crafting|r, |cff38bdf8leveling|r, |cff38bdf8prices|r, |cff38bdf8raid|r, |cff38bdf8de|r, |cff38bdf8settings|r  open a section")
  print("  |cff38bdf8/ft bar|r  show or hide the ForeverTicker bar")
  print("  |cff38bdf8" .. FT.chartKeyLabel() .. "-click|r any item: its 7-day price chart")
  print("  |cff38bdf8/ft scan|r  scan the open Auction House")
  print("  |cff38bdf8/ft share on|r / |cff38bdf8off|r  anonymous sharing (the Floor)")
  print("  |cff38bdf8/ft salvager on|r / |cff38bdf8off|r  Arcane Salvager bonus in disenchant values")
  print("  |cff38bdf8/ft minimap|r  show or hide the minimap button")
  print("  |cff38bdf8/ft salvager|r  whether your disenchants count as with the Arcane Salvager right now")
  print("  |cff38bdf8/ft realm pvp|r / |cff38bdf8pve|r / |cff38bdf8rppvp|r / |cff38bdf8rp|r  your realm type, for the daily price pack")
end

SLASH_FOREVERTICKER1 = "/ft"
SLASH_FOREVERTICKER2 = "/foreverticker"
SlashCmdList["FOREVERTICKER"] = function(msg)
  msg = strtrim(string.lower(msg or ""))
  local cmd, arg = msg:match("^(%S*)%s*(.-)$")
  local db = ForeverTickerDB
  if cmd == "scan" then
    FT.startScan()
  elseif cmd == "share" and (arg == "on" or arg == "off") then
    FT.setSharing(arg == "on")
    FT.print(arg == "on" and "Sharing is on." or "Sharing is off. Anything waiting to upload was deleted.",
      arg == "on" and "4ade80" or "94a3b8")
  elseif cmd == "salvager" and (arg == "on" or arg == "off") then
    db.salvager = (arg == "on")
    FT.print("Arcane Salvager bonus " .. (db.salvager and "on" or "off") .. " in disenchant values.")
  elseif cmd == "salvager" then
    -- is an Arcane Salvager counted for your disenchants right now, and which camp buffs you have
    local st = FT.salvagerStatus()
    FT.print(st and ("Arcane Salvager: on (placed by " .. st.by .. ", " .. math.floor(st.left / 60) .. " min left). "
      .. "Your disenchants count as with the Salvager.")
      or "Arcane Salvager: none seen in the last 15 minutes. Your disenchants count as without it.")
    local buffs = FT.campBuffs()
    if #buffs > 0 then
      local t = {}
      for _, b in ipairs(buffs) do t[#t + 1] = b.name .. " (" .. tostring(b.id) .. ")" end
      FT.print("Camp buffs on you: " .. table.concat(t, ", "))
    end
  elseif cmd == "realm" then
    local pick
    for _, rs in ipairs(FT.RULESETS) do if string.lower(rs):gsub("%-", "") == arg:gsub("%-", "") then pick = rs end end
    if pick and FT.setRealmRuleset(pick) then
      local got = FT.usePricePack()
      if FT.updateHeader then pcall(FT.updateHeader) end
      FT.print((GetRealmName() or "This realm") .. " is " .. pick .. "."
        .. (got == "pack" and " Daily prices loaded." or got == "app" and " Using the app's prices." or ""))
    else
      FT.print("Which kind of realm: /ft realm pvp, pve, rppvp or rp. Now: " .. (FT.realmRuleset() or "not set"), "fbbf24")
    end
  elseif cmd == "minimap" then
    FT.setMinimapShown(db.minimap.hidden)
    FT.print("Minimap button " .. (db.minimap.hidden and "hidden." or "shown."))
  elseif cmd == "help" or cmd == "?" then
    help()
  elseif cmd == "bar" then
    db.ui.bar = (db.ui.bar == "hidden") and "useful" or "hidden"
    FT.updateBar()
    FT.print("Bar " .. (db.ui.bar == "hidden" and "hidden." or "on (shows when useful)."))
  else
    local pagesBy = { crafting = "crafting", craft = "crafting", leveling = "leveling", level = "leveling", lvl = "leveling", prices = "prices", price = "prices", raid = "consumes",
      consumes = "consumes", de = "disenchant", disenchant = "disenchant", floor = "floor", settings = "settings",
      config = "settings", home = "home" }
    if cmd ~= "" and not pagesBy[cmd] then FT.print("Unknown command \"" .. cmd .. "\". Type /ft help.", "fbbf24") end
    FT.openWindow(pagesBy[cmd])
  end
end

local ev = CreateFrame("Frame")
for _, e in ipairs({ "ADDON_LOADED", "PLAYER_LOGIN", "AUCTION_HOUSE_SHOW", "AUCTION_HOUSE_CLOSED",
    "AUCTION_ITEM_LIST_UPDATE", "REPLICATE_ITEM_LIST_UPDATE", "COMMODITY_PURCHASE_SUCCEEDED",
    "AUCTION_HOUSE_PURCHASE_COMPLETED", "CHAT_MSG_SYSTEM" }) do
  pcall(ev.RegisterEvent, ev, e)
end
ev:SetScript("OnEvent", function(_, event, arg1)
  if event == "ADDON_LOADED" and arg1 == ADDON then
    onLoaded()
  elseif event == "ADDON_LOADED" and arg1 == "Blizzard_AuctionHouseUI" then
    FT.attachAuctionHouse()
    FT.installGuard()
  elseif event == "PLAYER_LOGIN" then
    pcall(FT.usePricePack)                  -- this realm's daily prices when the app's file isn't for it
    C_Timer.After(3, function() pcall(FT.showSetup) end)
    pcall(FT.useCharScan)                   -- this character's own realm/faction scan
    -- every addon has loaded now: use the shared minimap library if one of them brought it
    pcall(FT.buildMinimapButton)
    pcall(FT.readProfessions)
    C_Timer.After(4, function() pcall(FT.showSharingPrompt) end)
    if not ForeverTickerDB.ui.welcomed then
      C_Timer.After(5, function()
        FT.print("New: the ForeverTicker window. Type |cff38bdf8/ft|r or click the minimap button.", "e2e8f0")
      end)
    end
    if ForeverTickerDB.linesReset then
      ForeverTickerDB.linesReset = nil
      C_Timer.After(7, function()
        FT.print("New tooltip: Blizzard API, ForeverTicker and your scan, each with its time. Hold Shift for the rest. "
          .. "Your tooltip-line choices were reset for the new layout: /ft settings.")
      end)
    end
    if ForeverTickerDB.migratedFromV1 then
      ForeverTickerDB.migratedFromV1 = nil
      C_Timer.After(6, function()
        FT.print("Updated to ForeverTicker Floor (v2). New tooltip: market, 7-day avg, craft cost, disenchant, sell rate and vendor price. Hold Shift for stack prices. /ft for settings.")
      end)
    end
  elseif event == "AUCTION_HOUSE_SHOW" then
    FT.ahOpen = true
    FT.installGuard()
    FT.attachAuctionHouse()
    if FT.RefreshUI then FT.RefreshUI() end
    C_Timer.After(1.5, function() pcall(FT.askScan) end)   -- let the AH finish opening first
  elseif event == "AUCTION_HOUSE_CLOSED" then
    FT.ahOpen = false
    if FT.hideScanAsk then FT.hideScanAsk() end
    if FT.RefreshUI then FT.RefreshUI() end
  elseif event == "REPLICATE_ITEM_LIST_UPDATE" then
    FT.onReplicateUpdate()
  elseif event == "AUCTION_ITEM_LIST_UPDATE" then
    FT.onAuctionListUpdate()
  elseif event == "COMMODITY_PURCHASE_SUCCEEDED" or event == "AUCTION_HOUSE_PURCHASE_COMPLETED" then
    FT.confirmBuy(true)
  elseif event == "CHAT_MSG_SYSTEM" then
    FT.confirmBuy(false, arg1)
  end
end)

FT.migrate = migrate   -- for tests
_G.ForeverTickerFloor = FT   -- lets other addons (and tests) read prices: ForeverTickerFloor.marketPrice(id)
