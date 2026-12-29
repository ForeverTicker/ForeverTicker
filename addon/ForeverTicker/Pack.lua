-- Daily price pack (the "ForeverTicker Prices" download on CurseForge): every realm's prices,
-- refreshed once a day, as 24 load-on-demand folders ForeverTicker_Prices_<house>. Only the
-- character's own realm is loaded, so memory use is the same as one price file.
-- The app's price file (ForeverTicker_Data) always wins when it's for this realm and newer;
-- the pack is the fallback that makes the addon useful the moment it's installed.
local _, FT = ...

FT.PACK_PREFIX = "ForeverTicker_Prices_"
FT.RULESETS = { "PvP", "PvE", "RP-PvP", "RP" }
local BASE = { PvP = { Alliance = 110, Horde = 113 }, PvE = { Alliance = 111, Horde = 114 },
               ["RP-PvP"] = { Alliance = 123, Horde = 124 }, RP = { Alliance = 119, Horde = 120 } }
local OFFSET = { [1] = 0, [3] = 10000, [2] = 20000, [4] = 30000 }   -- US, EU, KR, TW
local APP_FRESH_S = 20 * 3600       -- the app's file is used without looking at the pack when newer than this

-- The app's own price file, as the game loaded it (before any pack replaces it). Sharing is
-- always judged against this one: the app tags uploads with the realm picked in the app.
-- Taken at login (FT.usePricePack), when every addon's files have loaded.
FT.appData = nil

local function addonState(name)
  local fn = (C_AddOns and C_AddOns.GetAddOnInfo) or GetAddOnInfo
  if not fn then return nil end
  local ok, n, _, _, loadable, reason = pcall(fn, name)
  if not ok or not n or reason == "MISSING" then return nil end
  return loadable, reason
end

local function loadAddon(name)
  local fn = (C_AddOns and C_AddOns.LoadAddOn) or LoadAddOn
  if not fn then return false end
  local ok, loaded = pcall(fn, name)
  return ok and loaded and true or false
end

-- Is any realm pack installed at all? (to know whether to ask the realm type or point to the download)
function FT.packInstalled()
  for _, rs in pairs(BASE) do
    for _, h in pairs(rs) do
      for _, off in pairs(OFFSET) do
        if addonState(FT.PACK_PREFIX .. (h + off)) ~= nil then return true end
      end
    end
  end
  return false
end

-- PvP / PvE / RP-PvP / RP for this character's realm. The game can't tell an addon, so it's
-- remembered per realm: picked once by the player, or learned from the app's price file when
-- that file is for this character's faction and region.
function FT.realmRuleset()
  local db = ForeverTickerDB
  if not db then return nil end
  db.realmType = type(db.realmType) == "table" and db.realmType or {}
  local realm = GetRealmName and GetRealmName()
  if not realm then return nil end
  if db.realmType[realm] then return db.realmType[realm] end
  local app = FT.appData or (FT.dataSource ~= "pack" and ForeverTickerData) or nil
  if type(app) == "table" and type(app.realm) == "string" and FT.charOnPriceFileHouse() then
    local rs = app.realm:match("^%u%u (%S+) ")
    if rs and BASE[rs] then db.realmType[realm] = rs; return rs end
  end
  return nil
end

function FT.setRealmRuleset(rs)
  local db = ForeverTickerDB
  if not db or not BASE[rs] then return false end
  db.realmType = type(db.realmType) == "table" and db.realmType or {}
  db.realmType[GetRealmName()] = rs
  return true
end

-- This character's auction house ID (113 = US PvP Horde), or nil while the realm type is unknown
function FT.charHouse()
  local rs = FT.realmRuleset()
  local faction = UnitFactionGroup and UnitFactionGroup("player")
  local off = OFFSET[GetCurrentRegion and GetCurrentRegion() or 0]
  if not rs or not off or not BASE[rs][faction or ""] then return nil end
  return BASE[rs][faction] + off
end

local function valid(d)
  return type(d) == "table" and d.format == FT.DATA_FORMAT and type(d.items) == "table"
end

-- At login: load this realm's pack when the app's file is missing, for another realm, or older.
-- Returns "app" (the app's file is in use), "pack", "ask" (realm type needed), or "none".
function FT.usePricePack()
  if FT.dataSource ~= "pack" then FT.appData = ForeverTickerData end
  local app = valid(FT.appData) and FT.appData or nil
  local house = FT.charHouse()
  FT.dataSource = app and "app" or nil
  if not house then
    FT.packState = (not app and FT.packInstalled()) and "ask" or (app and "app" or "none")
    return FT.packState
  end
  if app and tonumber(app.house) == house and time() - (tonumber(app.updated) or 0) < APP_FRESH_S then
    FT.packState = "app"
    return "app"
  end
  local name = FT.PACK_PREFIX .. house
  if addonState(name) == nil or not loadAddon(name) then
    FT.packState = app and "app" or "none"
    return FT.packState
  end
  local p = ForeverTickerPack
  ForeverTickerPack = nil
  if valid(p) and tonumber(p.house) == house
     and (not app or tonumber(app.house) ~= house or (tonumber(p.updated) or 0) > (tonumber(app.updated) or 0)) then
    ForeverTickerData = p
    FT.dataSource = "pack"
    FT.packState = "pack"
  else
    FT.packState = app and "app" or "none"
  end
  return FT.packState
end

-- The setup window: shown at login while there are no prices, or the realm type is needed
local setup
function FT.showSetup(force)
  local state = FT.packState
  if not force and state ~= "ask" and state ~= "none" then return end
  if InCombatLockdown and InCombatLockdown() then return end
  if not setup then
    setup = CreateFrame("Frame", "ForeverTickerSetup", UIParent, "BackdropTemplate")
    setup:SetFrameStrata("DIALOG")
    FT.darkFrame(setup, 440, 240, "ForeverTicker: get your prices")
    setup:SetPoint("CENTER", 0, 120)
    setup.body = setup:CreateFontString(nil, "OVERLAY", "GameFontHighlight")
    setup.body:SetPoint("TOPLEFT", 16, -40)
    setup.body:SetWidth(408)
    setup.body:SetJustifyH("LEFT")
    setup.buttons = {}
    for i, rs in ipairs(FT.RULESETS) do
      local b = CreateFrame("Button", nil, setup, "UIPanelButtonTemplate")
      b:SetSize(96, 24)
      b:SetPoint("BOTTOMLEFT", 16 + (i - 1) * 102, 52)
      b:SetText(rs)
      b:SetScript("OnClick", function()
        FT.setRealmRuleset(rs)
        local got = FT.usePricePack()
        if FT.updateHeader then pcall(FT.updateHeader) end
        if got == "pack" or got == "app" then
          FT.print("Prices loaded for " .. (ForeverTickerData.realm or rs) .. ". Hover any item.", "4ade80")
          setup:Hide()
        else
          FT.showSetup(true)
        end
      end)
      setup.buttons[i] = b
    end
    setup.link = CreateFrame("Button", nil, setup, "UIPanelButtonTemplate")
    setup.link:SetSize(200, 24)
    setup.link:SetPoint("BOTTOMLEFT", 16, 14)
    setup.link:SetText("Copy the app's link")
    setup.link:SetScript("OnClick", function()
      FT.showCopyBox("ForeverTicker app", "https://foreverticker.com/install",
        "Ctrl+C to copy, then paste it in your web browser.")
    end)
    setup.close = CreateFrame("Button", nil, setup, "UIPanelButtonTemplate")
    setup.close:SetSize(110, 24)
    setup.close:SetPoint("BOTTOMRIGHT", -16, 14)
    setup.close:SetText("Not now")
    setup.close:SetScript("OnClick", function() setup:Hide() end)
    tinsert(UISpecialFrames, "ForeverTickerSetup")
  end
  local ask = FT.packState == "ask"
  for _, b in ipairs(setup.buttons) do b:SetShown(ask) end
  if ask then
    setup.body:SetText("Which kind of realm is |cfffbbf24" .. (GetRealmName() or "this realm") .. "|r? "
      .. "ForeverTicker's daily prices are per realm type and faction, and the game doesn't tell addons which "
      .. "it is. You only pick this once per realm.\n\n|cff94a3b8For prices every 10 minutes, plus live prices "
      .. "from players' scans, get the free ForeverTicker app (Windows).|r")
  else
    setup.body:SetText("ForeverTicker has no prices for this realm yet. Two free ways to get them:\n\n"
      .. "|cff38bdf81.|r The |cfffbbf24ForeverTicker app|r (Windows): prices every 10 minutes, plus live prices "
      .. "from players' scans. foreverticker.com/install\n\n"
      .. "|cff38bdf82.|r Or install |cfffbbf24ForeverTicker Prices|r from CurseForge: every realm's prices, "
      .. "updated daily. Then /reload.")
  end
  setup:Show()
end
