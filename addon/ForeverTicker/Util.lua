-- ForeverTicker Floor: shared helpers, saved settings and the one sharing switch.
local ADDON, FT = ...
FT.ADDON = ADDON

-- Saved settings (account-wide). DB_VERSION 3 = the v2 addon; older saves are migrated in Core.lua.
FT.DB_VERSION = 4
FT.DATA_FORMAT = 2         -- the Data.lua format this addon reads (web/addondata.py on the server)
FT.FLOOR_FORMAT = 1        -- the upload row shapes the app forwards (web/floor.py on the server)
FT.STALE_S = 6 * 3600      -- prices older than this get an "old prices" warning
FT.AH_CUT = 0.05
FT.NO_PRICES = "No prices yet. Get the free ForeverTicker app (Windows) at foreverticker.com/install, or install "
  .. "\"ForeverTicker Prices\" from CurseForge (every realm, updated daily), then /reload. Realm type: /ft realm."

FT.DEFAULTS = {
  dbVersion = 4,
  shiftExpand = true,      -- keep tooltips short; Shift shows stack prices and the rest
  stackAlways = false,     -- always show whole-stack prices, Shift or not
  salvager = false,        -- Arcane Salvager: +15% dust and essence on disenchants
  askScan = true,          -- offer a full AH scan when you open the AH and your last one is old
  guildAsk = false,        -- offer a ready answer when a guildie asks an item's price (Guild.lua)
  guard = { on = true, vendor = true, craft = true },
  minimap = { angle = 215, hidden = false },
  lines = {},
  shareData = nil,         -- nil = not asked yet, then true / false
  localScan = { ts = 0, items = {} },
  floor = { scanAt = 0, trades = {}, disenchants = {}, skills = {}, trainers = {}, vendors = {}, vendorSales = {}, recipes = {} },
  gdSeen = {},
  -- the ForeverTicker window and bar (addon 2.1)
  ui = { theme = "midnight", bar = "useful", welcomed = false, hideCd = false, barCollapsed = false, watch = {}, chartKey = "lctrl" },
  chars = {},              -- per character: professions, recipes known, raid kit (stays on your PC)
}

function FT.copyDefaults(dst, src)
  for k, v in pairs(src) do
    if type(v) == "table" then
      if type(dst[k]) ~= "table" then dst[k] = {} end
      FT.copyDefaults(dst[k], v)
    elseif dst[k] == nil then
      dst[k] = v
    end
  end
end

function FT.db() return ForeverTickerDB end

function FT.sharing()
  return ForeverTickerDB ~= nil and ForeverTickerDB.shareData == true
end

-- Turning sharing off deletes everything still waiting for the app to upload.
function FT.setSharing(on)
  local db = ForeverTickerDB
  db.shareData = on and true or false
  if not on then
    db.floor = { scanAt = 0, trades = {}, disenchants = {}, skills = {}, trainers = {}, vendors = {}, vendorSales = {}, recipes = {} }
    db.gdSeen = {}
  elseif (db.localScan and (db.localScan.ts or 0) > 0) then
    db.floor.scanAt = db.localScan.ts
  end
  if FT.RefreshUI then FT.RefreshUI() end
  if FT.refreshWindow then pcall(FT.refreshWindow) end
end

function FT.print(msg, color)
  print("|cfff59e0bForeverTicker:|r " .. (color and ("|cff" .. color) or "") .. msg .. (color and "|r" or ""))
end

-- Money as one decimal number: "113.40g", "1,234.50g", "40.25s", "25c" (easy to compare in a column)
local function commas(n)
  local s = tostring(n)
  local out = s:reverse():gsub("(%d%d%d)", "%1,"):reverse()
  return (out:gsub("^,", ""))
end
function FT.fmtGold(c)
  c = tonumber(c) or 0
  local neg = c < 0
  if neg then c = -c end
  c = math.floor(c + 0.5)
  local out
  if c >= 10000 then
    local whole, frac = math.floor(c / 10000), math.floor((c % 10000) / 100)
    out = string.format("|cffffd100%s.%02dg|r", commas(whole), frac)
  elseif c >= 100 then
    out = string.format("|cffc7d7e2%d.%02ds|r", math.floor(c / 100), c % 100)
  else
    out = string.format("|cffeda55f%dc|r", c)
  end
  return neg and ("-" .. out) or out
end

-- Compact money for lists: whole gold from 100g up ("1,234g"), otherwise as above
function FT.fmtShort(c)
  c = tonumber(c) or 0
  local neg = c < 0
  if neg then c = -c end
  c = math.floor(c + 0.5)
  if c >= 1000000 then
    return (neg and "-" or "") .. string.format("|cffffd100%sg|r", commas(math.floor(c / 10000 + 0.5)))
  end
  return (neg and "-" or "") .. FT.fmtGold(c)
end

function FT.fmtAge(ts)
  ts = tonumber(ts) or 0
  if ts <= 0 then return "never" end
  local diff = math.max(0, time() - ts)
  if diff < 60 then return diff .. "s ago" end
  if diff < 3600 then return math.floor(diff / 60) .. "m ago" end
  if diff < 86400 then return string.format("%.1fh ago", diff / 3600) end
  return math.floor(diff / 86400) .. "d ago"
end

-- "12:05am" (today), "Dec 19 3:33pm" (any other day): when, not how long ago
function FT.fmtClock(ts)
  ts = tonumber(ts) or 0
  if ts <= 0 or not date then return "never" end
  local clock = date("%I:%M%p", ts):lower():gsub("^0", "")
  if date("%Y%m%d", ts) ~= date("%Y%m%d", time()) then return date("%b ", ts) .. tonumber(date("%d", ts)) .. " " .. clock end
  return clock
end

-- A vendor's item i: price, stack size, how many are left (-1 = unlimited) and whether it costs
-- tokens or currency. Newer clients have C_MerchantFrame.GetItemInfo (a table); older ones
-- GetMerchantItemInfo. Nil when neither works.
function FT.merchantItem(i)
  if C_MerchantFrame and C_MerchantFrame.GetItemInfo then
    local ok, info = pcall(C_MerchantFrame.GetItemInfo, i)
    if ok and type(info) == "table" then
      return { price = tonumber(info.price), stack = tonumber(info.stackCount), available = tonumber(info.numAvailable),
               extended = info.hasExtendedCost and true or false }
    end
  end
  if GetMerchantItemInfo then
    local ok, _, _, price, stack, available, _, _, extended = pcall(GetMerchantItemInfo, i)
    if ok then
      return { price = tonumber(price), stack = tonumber(stack), available = tonumber(available), extended = extended and true or false }
    end
  end
  return nil
end

function FT.itemIdFromLink(link)
  if not link then return nil end
  local id = string.match(link, "item:(%d+)")
  return id and tonumber(id) or nil
end

-- GetItemInfo across client versions: name, link, quality, ilvl, reqLevel, type, subtype, stack, equipLoc, icon, sellPrice
function FT.itemInfo(ref)
  if not ref then return nil end
  if C_Item and C_Item.GetItemInfo then
    local ok, n, l, q, il, rl, t, st, ms, el, ic, sp = pcall(C_Item.GetItemInfo, ref)
    if ok and n then return n, l, q, il, rl, t, st, ms, el, ic, sp end
  end
  if GetItemInfo then
    local ok, n, l, q, il, rl, t, st, ms, el, ic, sp = pcall(GetItemInfo, ref)
    if ok and n then return n, l, q, il, rl, t, st, ms, el, ic, sp end
  end
  return nil
end

-- item class ID (2 weapon, 4 armor, 7 trade goods) and subclass, without a server round trip
function FT.itemClass(id)
  local fn = (C_Item and C_Item.GetItemInfoInstant) or GetItemInfoInstant
  if not fn then return nil end
  local ok, _, _, _, _, _, classID, subclassID = pcall(fn, id)
  if ok then return classID, subclassID end
  return nil
end

-- A weapon or armour piece of green quality or better: something Disenchant can take.
-- Unknown class or quality counts as yes (the server checks every result anyway).
function FT.canDisenchant(id)
  local cls = FT.itemClass(id)
  if cls and cls ~= 2 and cls ~= 4 then return false end
  local q = select(3, FT.itemInfo(id))
  return q == nil or (q >= 2 and q <= 4)
end

function FT.vendorPrice(id)
  local sp = select(11, FT.itemInfo(id))
  sp = tonumber(sp)
  if sp and sp > 0 then return sp end
  return nil
end

function FT.addonVersion()
  local fn = (C_AddOns and C_AddOns.GetAddOnMetadata) or GetAddOnMetadata
  local ok, v = false, nil
  if fn then ok, v = pcall(fn, ADDON, "Version") end
  return (ok and v) or "2"
end

-- Push a row onto a capped list (oldest dropped first)
function FT.push(list, row, cap)
  list[#list + 1] = row
  while #list > cap do table.remove(list, 1) end
end


-- Which auction house a character trades on --------------------------------------------------
-- A character's scan belongs to its own realm and faction. The app tags everything it shares
-- with the realm picked in the app (the price file's realm, "US PvP - Alliance"), so a scan or an
-- AH trade from a character on another faction or region must never be shared under it.
local REGION = { [1] = "US", [2] = "KR", [3] = "EU", [4] = "TW" }
function FT.charHouseKey()
  local realm = (GetRealmName and GetRealmName()) or "?"
  local faction = (UnitFactionGroup and UnitFactionGroup("player")) or "?"
  return realm .. "|" .. faction
end

-- true when this character trades on the price file's auction house, as far as the game can tell
-- (faction and region; the ruleset is checked by the server against Blizzard's prices).
function FT.charOnPriceFileHouse()
  -- the app's own file: a daily price pack loaded for this character doesn't change what the app shares
  local d = (type(FT.appData) == "table" and FT.appData) or FT.data()
  local realm = d and d.realm
  if type(realm) ~= "string" or realm == "" then return true end
  local faction = UnitFactionGroup and UnitFactionGroup("player")
  if faction and (faction == "Alliance" or faction == "Horde") and not realm:find(faction, 1, true) then return false, realm end
  local region = GetCurrentRegion and REGION[GetCurrentRegion()]
  if region and realm:sub(1, 2) ~= region then return false, realm end
  return true, realm
end

-- At login: this character's own scan becomes the current one (tooltips, the scan question).
-- Up to 6 realm/faction scans are kept; the oldest go first.
function FT.useCharScan()
  local db = ForeverTickerDB
  if not db then return end
  db.scans = type(db.scans) == "table" and db.scans or {}
  local key = FT.charHouseKey()
  local cur = db.localScan
  if type(cur) == "table" and (tonumber(cur.ts) or 0) > 0 then
    cur.key = cur.key or key                -- a scan from before 2.3 beta.7: it belongs to whoever logs in first
    db.scans[cur.key] = cur
  end
  db.localScan = db.scans[key] or { ts = 0, items = {}, key = key }
  local keys = {}
  for k, v in pairs(db.scans) do keys[#keys + 1] = { k = k, ts = tonumber(v.ts) or 0 } end
  table.sort(keys, function(a, b) return a.ts > b.ts end)
  for i = 7, #keys do db.scans[keys[i].k] = nil end
end

local warnedHouse = false
function FT.warnOtherHouse(what)
  local ok, realm = FT.charOnPriceFileHouse()
  if ok or warnedHouse or not FT.sharing() then return ok end
  warnedHouse = true
  FT.print((what or "This") .. " stays on your PC: this character isn't on " .. tostring(realm)
    .. ", the realm your ForeverTicker app is set to. Switch the app's realm to share from this character.", "fbbf24")
  return false
end
