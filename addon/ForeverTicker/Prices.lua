-- ForeverTicker Floor: reading the realm's Data.lua (written by the app) and the
-- numbers built from it: market price, disenchant value, sell rate, Loss Guard floor.
-- Every number comes from ForeverTicker's own Blizzard-based data or your own scan.
local _, FT = ...

-- Data.lua format 2: items[id] = { market, p5, min, qty, region, avg7, perDay, sellThrough, craft, farm }
local F = { market = 1, p5 = 2, min = 3, qty = 4, region = 5, avg7 = 6, perDay = 7, sellThrough = 8, craft = 9, farm = 10 }
FT.FIELD = F

function FT.data()
  local d = ForeverTickerData
  if type(d) == "table" and d.format == FT.DATA_FORMAT and type(d.items) == "table" then return d end
  return nil
end

function FT.updated()
  local d = FT.data()
  return d and tonumber(d.updated) or 0
end

-- WoW reads the price file only when it loads (login or /reload). The app rewrites it every
-- 10 minutes, so a while after loading, newer prices are usually sitting on disk.
FT.loadedAt = time()
FT.FRESH_S = 75 * 60        -- Blizzard publishes hourly: under this, prices are as new as they get
FT.RELOAD_AFTER_S = 12 * 60 -- the app syncs every 10 minutes: after this long, a reload brings newer ones

-- The app was running when the game last loaded: its Sent.lua (ForeverTicker_Data) is fresh
function FT.appRunning()
  local s = FT.floorSent and FT.floorSent()
  return s ~= nil and (FT.loadedAt - s.at) < 30 * 60
end

-- How fresh the prices are, in one place for the header, Home and the minimap tooltip:
-- age text, its colour key, whether a /reload would bring newer prices, and a short hint
function FT.freshness()
  local d, upd = FT.data(), FT.updated()
  if not d or upd <= 0 then
    return { none = true, colour = "bad", text = "none yet", hint = "Free app or price file: foreverticker.com" }
  end
  local now = time()
  local age = now - upd
  local f = { age = age, text = FT.fmtAge(upd) }
  f.colour = (age < FT.FRESH_S and "good") or (age < FT.STALE_S and "gold") or "bad"
  f.reload = FT.appRunning() and (now - FT.loadedAt) >= FT.RELOAD_AFTER_S
  if FT.dataSource == "pack" then
    f.text = f.text .. " (daily)"
    f.hint = "Daily price pack. Prices every 10 minutes + live: the free app, foreverticker.com/install"
  elseif f.reload then
    f.hint = "Newer prices are ready: /reload"
  elseif FT.appRunning() then
    f.hint = age < FT.FRESH_S and "Kept fresh by the ForeverTicker app" or "Blizzard's data is late; the app will catch up"
  elseif FT.floorSent and FT.floorSent() then
    f.hint = "Is the ForeverTicker app running?"
  else
    f.hint = age < FT.FRESH_S and "From your price file" or "Get a newer price file at foreverticker.com"
  end
  return f
end

function FT.reloadForPrices()
  if InCombatLockdown and InCombatLockdown() then
    FT.print("After combat: type /reload for the newer prices.", "fbbf24")
    return
  end
  ReloadUI()
end

function FT.row(id)
  local d = FT.data()
  return d and d.items[tonumber(id)]
end

local function num(row, key)
  local v = row and row[F[key]]
  v = tonumber(v)
  if v and v > 0 then return v end
  return nil
end
FT.num = num

-- The realm's price: ForeverTicker's market value, else the typical (5th-cheapest) listing, else the cheapest
function FT.marketPrice(id)
  local row = FT.row(id)
  return num(row, "market") or num(row, "p5") or num(row, "min")
end

-- Your own AH scan of this item, when it is newer than the synced prices
function FT.scanPrice(id)
  local ls = ForeverTickerDB and ForeverTickerDB.localScan
  local it = ls and ls.items and ls.items[tonumber(id)]
  if not it then return nil end
  local p = tonumber(it.p5) or tonumber(it.min)
  if p and p > 0 then return p, tonumber(ls.ts) or 0, tonumber(it.qty) or 0 end
  return nil
end

-- The Floor's live price (ForeverTicker_Data\Live.lua, fetched by the app every 2 minutes): players'
-- full AH scans newer than the Blizzard snapshot behind Data.lua. Right-now prices only: market value,
-- averages and craft costs stay on Blizzard's data. Nil when there's none, or it's no longer newer.
FT.LIVE_MAX_AGE_S = 90 * 60
local function liveTable()
  local L, d = ForeverTickerLive, FT.data()
  if type(L) ~= "table" or L.format ~= 1 or type(L.items) ~= "table" or not d or tonumber(L.house) ~= tonumber(d.house) then
    return nil
  end
  -- live rows must be newer than whichever Blizzard snapshot is newest: Data.lua's or the one the server used
  local base = math.max(tonumber(d.snapshot) or ((tonumber(d.updated) or 0) - 15 * 60), tonumber(L.base) or 0)
  return L, base
end

function FT.live(id)
  local L, base = liveTable()
  local r = L and L.items[tonumber(id)]
  if type(r) ~= "table" then return nil end
  local at = tonumber(r[4]) or 0
  if at <= base or time() - at > FT.LIVE_MAX_AGE_S then return nil end
  return { min = tonumber(r[1]), p5 = tonumber(r[2]), qty = tonumber(r[3]), at = at, installs = tonumber(r[5]) or 1 }
end

function FT.liveCount()
  local L, base = liveTable()
  if not L then return 0 end
  local n, now = 0, time()
  for _, r in pairs(L.items) do
    local at = type(r) == "table" and tonumber(r[4]) or 0
    if at > base and now - at <= FT.LIVE_MAX_AGE_S then n = n + 1 end
  end
  return n
end

-- The best "what it costs right now": the newest of your own scan and the Floor's live price,
-- else the realm price. Second value: true when it's newer than the synced prices.
function FT.currentPrice(id)
  local sp, ts = FT.scanPrice(id)
  local lv = FT.live(id)
  if sp and ts > FT.updated() and (not lv or ts >= lv.at) then return sp, true end
  if lv and lv.p5 and lv.p5 > 0 then return lv.p5, true end
  return FT.marketPrice(id), false
end

-- Disenchanting ---------------------------------------------------------------
local NO_DE_SLOTS = { INVTYPE_BODY = true, INVTYPE_TABARD = true, INVTYPE_AMMO = true, INVTYPE_BAG = true,
                      INVTYPE_QUIVER = true, [""] = true }
FT.DUST = { [10940] = true, [11083] = true, [11137] = true, [11176] = true, [16204] = true }
FT.ESSENCE = { [10938] = true, [10939] = true, [10998] = true, [11082] = true, [11134] = true, [11135] = true,
               [11174] = true, [11175] = true, [16202] = true, [16203] = true }

-- "armor" / "weapon" / "rare" / "epic", or nil when the item can't be disenchanted
function FT.deKind(id)
  local _, _, quality, ilvl, _, _, _, _, equipLoc = FT.itemInfo(id)
  quality, ilvl = tonumber(quality), tonumber(ilvl)
  if not quality or quality < 2 or quality > 4 or not ilvl or ilvl <= 0 or NO_DE_SLOTS[equipLoc or ""] then return nil end
  local classID = FT.itemClass(id)
  if classID ~= 2 and classID ~= 4 then return nil end
  local kind = (quality == 4 and "epic") or (quality == 3 and "rare") or (classID == 2 and "weapon") or "armor"
  return kind, ilvl
end

-- Expected value of one disenchant after the AH cut (Classic odds until Floor traders confirm them).
-- nil when the item can't be disenchanted or a likely material has no price (never guessed).
function FT.deValue(id)
  local d = FT.data()
  local de = d and d.de
  if not de or not de.kinds then return nil end
  local kind, ilvl = FT.deKind(id)
  if not kind then return nil end
  local bonus = (ForeverTickerDB and ForeverTickerDB.salvager) and (1 + (tonumber(de.salvager) or 0)) or 1
  local cut = 1 - (tonumber(de.ahCut) or FT.AH_CUT)
  for _, band in ipairs(de.kinds[kind] or {}) do
    if ilvl >= band[1] and ilvl <= band[2] then
      local ev = 0
      for _, o in ipairs(band[3]) do
        local mat, prob, qmin, qmax = o[1], o[2], o[3], o[4]
        local price = FT.marketPrice(mat)
        if not price then
          if prob >= 0.05 then return nil end
        else
          local q = (qmin + qmax) / 2
          if FT.DUST[mat] or FT.ESSENCE[mat] then q = q * bonus end
          ev = ev + prob * q * price * cut
        end
      end
      if ev > 0 then return ev end
      return nil
    end
  end
  return nil
end

-- Chance that ONE disenchant of this item gives more than `amount` (after the AH cut): each
-- outcome is one material (dust OR essence OR shard), its quantity equally likely from min to max.
-- A material with no price counts as worth nothing. nil when the item can't be disenchanted.
FT.DE_SURE = 0.80   -- a disenchant is only recommended when it beats the alternative this often
function FT.deChance(id, amount)
  local d = FT.data()
  local de = d and d.de
  if not de or not de.kinds then return nil end
  local kind, ilvl = FT.deKind(id)
  if not kind then return nil end
  local bonus = (ForeverTickerDB and ForeverTickerDB.salvager) and (1 + (tonumber(de.salvager) or 0)) or 1
  local cut = 1 - (tonumber(de.ahCut) or FT.AH_CUT)
  amount = tonumber(amount) or 0
  for _, band in ipairs(de.kinds[kind] or {}) do
    if ilvl >= band[1] and ilvl <= band[2] then
      local p = 0
      for _, o in ipairs(band[3]) do
        local mat, prob, qmin, qmax = o[1], o[2], o[3], o[4]
        local price = FT.marketPrice(mat) or 0
        local mult = (FT.DUST[mat] or FT.ESSENCE[mat]) and bonus or 1
        local n, wins = qmax - qmin + 1, 0
        for q = qmin, qmax do
          if q * mult * price * cut > amount then wins = wins + 1 end
        end
        p = p + prob * wins / n
      end
      return p
    end
  end
  return nil
end

-- What to do with an item you have: "Disenchant" only when it beats the best sure thing
-- (vendor, or the AH after its cut) in FT.DE_SURE of disenchants; else the better of those.
-- Returns best, its value, the disenchant's chance of beating the alternative.
-- bound: the item is soulbound (no AH). noDE: this character can't disenchant (no Enchanting).
function FT.bestUse(id, bound, noDE)
  local de = (not noDE) and FT.deValue(id) or nil
  local m = (not bound) and FT.marketPrice(id) or nil
  local ah = m and math.floor(m * (1 - FT.AH_CUT)) or nil
  local vendor = FT.vendorPrice(id)
  local alt, altName = nil, nil
  if ah and (not vendor or ah > vendor) then alt, altName = ah, "Sell on AH" elseif vendor then alt, altName = vendor, "Vendor" end
  if not de then return altName, alt, nil end
  if not alt then return "Disenchant", de, nil end
  local chance = FT.deChance(id, alt) or 0
  if de > alt and chance >= FT.DE_SURE then return "Disenchant", de, chance end
  return altName, alt, chance
end

-- Sell rate: from ForeverTicker's own listing tracking on this realm
function FT.sellRateText(id)
  local row = FT.row(id)
  local perDay, rate = num(row, "perDay"), num(row, "sellThrough")
  if not perDay and not rate then return nil end
  perDay, rate = perDay or 0, rate or 0
  local speed
  if perDay >= 5 and rate >= 0.25 then speed = "|cff4ade80Fast|r"
  elseif perDay < 0.5 or (rate > 0 and rate < 0.08) then speed = "|cfff87171Slow|r"
  else speed = "|cfffbbf24Steady|r" end
  local perDayTxt = perDay >= 10 and tostring(math.floor(perDay + 0.5)) or string.format("%.1f", perDay)
  local rateTxt = rate > 0 and string.format(" |cff94a3b8- %d%% of listings sell|r", math.floor(rate * 100 + 0.5)) or ""
  return string.format("%s |cffe2e8f0%s/day|r%s", speed, perDayTxt, rateTxt)
end

-- Price spike: how many times its 7-day average an item is listed at now, when that's 2x or more.
-- nil for ordinary prices and for items under 1 silver (copper swings are noise).
FT.SPIKE_AT = 2.0
function FT.spikeRatio(now, avg7)
  if not now or not avg7 or avg7 < 100 or now < 100 then return nil end
  local r = now / avg7
  return r >= FT.SPIKE_AT and r or nil
end

-- For the tooltip: the speed word on the right, the numbers beside the label.
-- -> "|cff4ade80Fast|r", "43/day, 31% of listings sell"
function FT.sellRateParts(id)
  local row = FT.row(id)
  local perDay, rate = num(row, "perDay"), num(row, "sellThrough")
  if not perDay and not rate then return nil end
  perDay, rate = perDay or 0, rate or 0
  local speed
  if perDay >= 5 and rate >= 0.25 then speed = "|cff4ade80Fast|r"
  elseif perDay < 0.5 or (rate > 0 and rate < 0.08) then speed = "|cfff87171Slow|r"
  else speed = "|cfffbbf24Steady|r" end
  local note = (perDay >= 10 and tostring(math.floor(perDay + 0.5)) or string.format("%.1f", perDay)) .. "/day"
  if rate > 0 then note = note .. string.format(", %d%% of listings sell", math.floor(rate * 100 + 0.5)) end
  return speed, note
end

-- Short sell-speed tag for lists: "Fast 84/d"
function FT.speedTag(id)
  local row = FT.row(id)
  local perDay, rate = num(row, "perDay"), num(row, "sellThrough")
  if not perDay then return "" end
  rate = rate or 0
  local col, word
  if perDay >= 5 and rate >= 0.25 then col, word = "|cff4ade80", "Fast"
  elseif perDay < 0.5 or (rate > 0 and rate < 0.08) then col, word = "|cfff87171", "Slow"
  else col, word = "|cfffbbf24", "Steady" end
  return string.format("%s%s|r %s/d", col, word, perDay >= 10 and tostring(math.floor(perDay + 0.5)) or string.format("%.1f", perDay))
end

-- Loss Guard floor: never list below what a vendor pays, or below craft cost when
-- the item normally sells for at least that much (nobody crafts Rugged Leather to sell).
function FT.floorPrice(id)
  local g = ForeverTickerDB and ForeverTickerDB.guard
  if not g then return nil end
  local floor, why = 0, nil
  local vendor = FT.vendorPrice(id)
  if g.vendor and vendor and vendor > floor then floor, why = vendor, "vendor" end
  local craft = num(FT.row(id), "craft")
  if g.craft and craft and craft > floor then
    local market = FT.marketPrice(id)
    if not market or market >= craft then floor, why = craft, "craft cost" end
  end
  if floor <= 0 then return nil end
  return floor, why
end
