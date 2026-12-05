local function ftGetItemInfo(itemRef)
  if not itemRef then return nil end
  if C_Item and C_Item.GetItemInfo then
    local ok, n, l, q, il, rl, cn, sc, ms, es, ic, sp = pcall(C_Item.GetItemInfo, itemRef)
    if ok and n then return n, l, q, il, rl, cn, sc, ms, es, ic, sp end
  end
  if GetItemInfo then
    local ok, n, l, q, il, rl, cn, sc, ms, es, ic, sp = pcall(GetItemInfo, itemRef)
    if ok and n then return n, l, q, il, rl, cn, sc, ms, es, ic, sp end
  end
  return nil
end

local ADDON_NAME = "ForeverTicker"
ForeverTickerDB = ForeverTickerDB or {}

local PROF_ORDER = {
  "Alchemy", "Blacksmithing", "Cooking", "Enchanting",
  "Engineering", "First Aid", "Leatherworking", "Tailoring"
}

-- Tooltip lines, in display order. Shown under a "ForeverTicker" header, so labels don't need an "FT" prefix.
-- shiftOnly lines appear while Shift is held (when "Keep tooltips short" is on).
local METRIC_DEFS = {
  { key = "localScan", defaultLabel = "Your AH scan",    defaultOn = true,  shiftOnly = false, note = "Price from your own Auction House scan (falls back to the synced AH price when you haven't scanned)." },
  { key = "avg7",      defaultLabel = "7-day avg",       defaultOn = true,  shiftOnly = false, note = "Average AH price over the last 7 days, and how today's price compares." },
  { key = "craft",     defaultLabel = "Craft cost",      defaultOn = true,  shiftOnly = false, note = "What it costs to craft. Hold Shift for each material and its current price." },
  { key = "de",        defaultLabel = "Disenchant",      defaultOn = true,  shiftOnly = false, note = "Average value of the materials from disenchanting it, and profit vs. buying it." },
  { key = "sellRate",  defaultLabel = "Sell rate",       defaultOn = true,  shiftOnly = false, note = "How many sell per day and how many listings sell, so you know it will actually sell." },
  { key = "p5",        defaultLabel = "AH price (synced)", defaultOn = true, shiftOnly = true, note = "Live AH price from the last ForeverTicker sync (skips 1c bait listings)." },
  { key = "min",       defaultLabel = "Lowest listing",  defaultOn = false, shiftOnly = true,  note = "Single cheapest buyout in the last sync, bait listings included." },
  { key = "profit",    defaultLabel = "Craft profit",    defaultOn = true,  shiftOnly = true,  note = "Profit from crafting and selling it, after the 5% AH cut, and ROI %." },
  { key = "vendor",    defaultLabel = "Vendor sell",     defaultOn = true,  shiftOnly = true,  note = "What a vendor pays for it: the price never worth listing below." },
  { key = "qty",       defaultLabel = "Listed now",      defaultOn = true,  shiftOnly = true,  note = "How many are listed on your Auction House right now." },
  { key = "ahNet",     defaultLabel = "You'd receive",   defaultOn = false, shiftOnly = true,  note = "AH price minus Blizzard's 5% cut." },
  { key = "market",    defaultLabel = "TSM realm value", defaultOn = false, shiftOnly = true,  note = "TradeSkillMaster market value for your realm." },
  { key = "region",    defaultLabel = "TSM region value", defaultOn = false, shiftOnly = true, note = "TradeSkillMaster market value across the region." },
  { key = "crowdSold", defaultLabel = "Players sold",    defaultOn = true,  shiftOnly = true,  note = "Real sales shared by players on your realm in the last 7 days, and their average price." },
  { key = "crowd24h",  defaultLabel = "Players' 24h avg", defaultOn = false, shiftOnly = true, note = "Average of the AH scans players shared in the last 24 hours." },
  { key = "crowd30d",  defaultLabel = "Players' 30d avg", defaultOn = false, shiftOnly = true, note = "Average of the AH scans players shared in the last 30 days." },
}
local TOOLTIP_LAYOUT_VERSION = 2

local DEFAULTS = {
  shiftExpand = true,
  stackScale  = true,
  failSafeEnabled = true,
  blockBelowVendor = true,
  blockBelowCost = true,
  minimap = { angle = 215, hidden = false },
  -- ONE sharing switch (shareData). The four legacy flags mirror it for companions older than alpha.63.
  shareData = false,
  sharePromptV2Seen = false,
  shareScans = false,
  shareTrades = false,
  shareDisenchants = false,
  shareGameData = false,
  localScan = { ts = 0, items = {} },
  scanHistory = {},
  lastSuccessScan = { ts = 0, count = 0 },
  crowdExport = { scanTs = 0, trades = {}, disenchants = {} },
  lines = {},
  tooltipLayout = TOOLTIP_LAYOUT_VERSION,
}

for _, m in ipairs(METRIC_DEFS) do
  DEFAULTS.lines[m.key] = { enabled = m.defaultOn, label = m.defaultLabel }
end

local function copyDefaults(dst, src)
  for k, v in pairs(src) do
    if type(v) == "table" then
      if type(dst[k]) ~= "table" then dst[k] = {} end
      copyDefaults(dst[k], v)
    elseif dst[k] == nil then
      dst[k] = v
    end
  end
end

-- Community sharing: one opt-in switch for everything (AH scans, your AH buys/sales, disenchant
-- results, vendor sales, recipe colors, trainer and vendor lists). Plain-English list of every field:
-- foreverticker.com/transparency
local function ftSharing()
  return ForeverTickerDB ~= nil and ForeverTickerDB.shareData == true
end

local function ftSetSharing(on)
  local db = ForeverTickerDB
  on = on and true or false
  db.shareData = on
  db.shareScans, db.shareTrades, db.shareDisenchants, db.shareGameData = on, on, on, on
  db.shareDataReconfirm = nil
  db.sharePromptV2Seen = true
  if on then
    db.crowdExport = db.crowdExport or { scanTs = 0, trades = {}, disenchants = {} }
    if db.localScan and (db.localScan.ts or 0) > 0 then db.crowdExport.scanTs = db.localScan.ts end
  else
    -- Turning sharing off deletes everything still waiting to be uploaded
    db.crowdExport = { scanTs = 0, trades = {}, disenchants = {} }
    db.gdSeen = {}
  end
  if ForeverTicker_RefreshUI then ForeverTicker_RefreshUI() end
end

-- Before alpha.63 there were four separate checkboxes. Players who had all four on keep sharing (and are
-- shown the new summary once, since vendor sales are new); everyone else starts OFF and is asked once.
local function ftMigrateSharing()
  local db = ForeverTickerDB
  if type(db) ~= "table" or db.shareData ~= nil then return end
  if db.shareScans and db.shareTrades and db.shareDisenchants and db.shareGameData then
    db.shareData = true
    db.shareDataReconfirm = true
  elseif db.shareScans ~= nil or db.shareTrades ~= nil then
    db.shareData = false
    db.shareScans, db.shareTrades, db.shareDisenchants, db.shareGameData = false, false, false, false
    db.crowdExport = { scanTs = 0, trades = {}, disenchants = {} }
    db.gdSeen = {}
  end
  db.crowdPromptSeen, db.deNoticeSeen, db.gdNoticeSeen = nil, nil, nil
end

local function ftMigrateTooltipLayout()
  local db = ForeverTickerDB
  if type(db) ~= "table" or (db.tooltipLayout or 0) >= TOOLTIP_LAYOUT_VERSION then return end
  local hadOld = type(db.lines) == "table" and next(db.lines) ~= nil
  db.lines = {}
  db.tooltipLayout = TOOLTIP_LAYOUT_VERSION
  if hadOld then db.tooltipLayoutNotice = true end
end

local styleDarkFrame -- defined with the other UI helpers below; declared here so the sharing prompt can use it
local queueAnonTrade -- defined with the crowd trade logging below; used by the Loss Guard hooks
local DATA_STALE_S = 6 * 3600 -- synced prices older than this get an "old data" warning

local function fmtGold(c)
  c = tonumber(c) or 0
  local neg = c < 0
  if neg then c = -c end
  c = math.floor(c + 0.5)
  local g = math.floor(c / 10000)
  local s = math.floor((c % 10000) / 100)
  local cp = c % 100
  local parts = {}
  if g > 0 then table.insert(parts, string.format("|cffffd100%dg|r", g)) end
  if s > 0 then table.insert(parts, string.format("|cffc7d7e2%ds|r", s)) end
  if cp > 0 or #parts == 0 then table.insert(parts, string.format("|cffeda55f%dc|r", cp)) end
  local out = table.concat(parts, " ")
  return neg and ("-" .. out) or out
end

local function ftRecordGoodScan(tsVal, itemsTbl)
  if not itemsTbl then return end
  local c = 0
  for _ in pairs(itemsTbl) do c = c + 1 end
  if c > 0 then
    local t = tsVal or time()
    local cur = ForeverTickerDB and ForeverTickerDB.lastSuccessScan
    if not cur or (cur.ts or 0) <= t then
      ForeverTickerDB.lastSuccessScan = { ts = t, count = c }
    end
  end
end

local function fmtAge(ts)
  ts = tonumber(ts) or 0
  if ts <= 0 then return "never" end
  local diff = math.max(0, time() - ts)
  if diff < 60 then return diff .. "s ago" end
  if diff < 3600 then return math.floor(diff / 60) .. "m ago" end
  if diff < 86400 then return string.format("%.1fh ago", diff / 3600) end
  return math.floor(diff / 86400) .. "d ago"
end

local function parseItemId(link)
  if not link then return nil end
  local id = string.match(link, "item:(%d+)")
  return id and tonumber(id) or nil
end

local function getTooltipStackCount(tooltip)
  local name = tooltip and tooltip:GetName()
  if name then
    local textObj = _G[name .. "TextLeft1"]
    if textObj and textObj:GetText() then
      local n = string.match(textObj:GetText(), " x(%d+)$")
      if n then return tonumber(n) end
    end
  end
  if GetMouseFocus and GetMouseFocus() then
    local focus = GetMouseFocus()
    if focus.count and tonumber(focus.count) and tonumber(focus.count) > 1 then
      return tonumber(focus.count)
    end
  end
  return 1
end

local function getLineCfg(key)
  local cfg = ForeverTickerDB.lines and ForeverTickerDB.lines[key]
  if cfg then return cfg end
  for _, m in ipairs(METRIC_DEFS) do
    if m.key == key then
      return { enabled = m.defaultOn, label = m.defaultLabel }
    end
  end
  return { enabled = false, label = key }
end

local SHIFT_ONLY = {}
for _, m in ipairs(METRIC_DEFS) do SHIFT_ONLY[m.key] = m.shiftOnly end

local function ensureHeader(tooltip, addedAny, stack)
  if addedAny then return true end
  tooltip:AddLine(" ")
  local updated = ForeverTickerData and tonumber(ForeverTickerData.updated) or 0
  local stale = (updated > 0 and (time() - updated) > DATA_STALE_S) and (" |cfffbbf24(prices " .. fmtAge(updated) .. ")|r") or ""
  tooltip:AddLine("|cfff59e0bForeverTicker|r" .. ((stack and stack > 1) and (" |cff94a3b8(x" .. stack .. " stack)|r") or "") .. stale)
  return true
end

local function getItemFloorCost(itemId)
  itemId = tonumber(itemId)
  if not itemId then return nil, nil end

  local _, _, _, _, _, _, _, _, _, _, sellPrice = ftGetItemInfo(itemId)
  local vendorUnit = (sellPrice and sellPrice > 0) and sellPrice or 0

  local craftCostUnit = nil
  local craft = ForeverTickerData and ForeverTickerData.crafts and ForeverTickerData.crafts[itemId]
  if craft then
    local cost, _, _, yld = unpack(craft)
    if cost and cost > 0 then
      local div = (yld and yld > 1) and yld or 1
      craftCostUnit = cost / div
    end
  end

  local floorUnit = 0
  local reason = nil
  if ForeverTickerDB.blockBelowVendor and vendorUnit > floorUnit then
    floorUnit = vendorUnit
    reason = "Vendor"
  end
  -- Craft cost is only a sensible floor when the item normally sells for at least that much.
  -- If the market is below craft cost (e.g. Rugged Leather: skinned, not crafted), nobody crafts it
  -- to sell, and a craft floor would block every normal listing.
  if ForeverTickerDB.blockBelowCost and craftCostUnit and craftCostUnit > floorUnit then
    local mrow = ForeverTickerData and ForeverTickerData.items and ForeverTickerData.items[itemId]
    local marketUnit = mrow and ((tonumber(mrow.p5) or 0) > 0 and tonumber(mrow.p5) or tonumber(mrow.min) or 0) or 0
    if marketUnit <= 0 or marketUnit >= craftCostUnit then
      floorUnit = craftCostUnit
      reason = "Craft"
    end
  end
  if floorUnit <= 0 then return nil, nil end
  return floorUnit, reason
end


local enrichTooltipBody

local function enrichTooltip(tooltip, itemId, overrideStack)
  if not tooltip or tooltip._ftBusy then return end
  local ok, err = pcall(enrichTooltipBody, tooltip, itemId, overrideStack)
  tooltip._ftBusy = false -- an error must never leave the tooltip permanently skipped
  if not ok and not ForeverTickerDB._ftTooltipErrShown then
    ForeverTickerDB._ftTooltipErrShown = true
    print("|cfff87171ForeverTicker:|r tooltip error (shown once): " .. tostring(err))
  end
end

-- Disenchant value: classify the item in game (quality, item level, weapon/armor) and look up its band in the
-- server's de_bands table. Returns (value per DE after the 5% cut, odds are mostly WoW Forever data) or nil.
local FT_NO_DE_SLOTS = { INVTYPE_BODY = true, INVTYPE_TABARD = true, INVTYPE_AMMO = true, INVTYPE_BAG = true, INVTYPE_QUIVER = true, [""] = true }
local function ftDisenchantValue(itemId)
  local bands = ForeverTickerData and ForeverTickerData.de_bands
  if not bands then return nil end
  local _, _, quality, ilvl, _, _, _, _, equipLoc = ftGetItemInfo(itemId)
  quality, ilvl = tonumber(quality), tonumber(ilvl)
  if not quality or quality < 2 or quality > 4 or not ilvl or ilvl <= 0 or FT_NO_DE_SLOTS[equipLoc or ""] then return nil end
  local fn = (C_Item and C_Item.GetItemInfoInstant) or GetItemInfoInstant
  local classID = fn and select(6, fn(itemId))
  if classID ~= 2 and classID ~= 4 then return nil end
  local kind = (quality == 4 and "epic") or (quality == 3 and "rare") or (classID == 2 and "weapon") or "armor"
  for _, b in ipairs(bands[kind] or {}) do
    if ilvl >= b[1] and ilvl <= b[2] then
      local ev = tonumber(b[3]) or 0
      if ev > 0 then return ev, b[4] == 1 end
      return nil
    end
  end
  return nil
end

-- "Will it sell?": players' own sales on this realm when there are enough, otherwise TSM region data
local function ftSellRateText(row, crow)
  local csold7 = crow and tonumber(crow[8]) or 0
  local perDay, scope
  if csold7 >= 3 then
    perDay, scope = csold7 / 7, "this realm"
  else
    perDay, scope = row and tonumber(row.rg_spd) or 0, "region"
  end
  local rate = row and tonumber(row.rg_rate) or 0
  if rate > 1 then rate = rate / 100 end
  if perDay <= 0 and rate <= 0 then return nil end
  local speed
  if perDay >= 5 and rate >= 0.25 then speed = "|cff4ade80Fast|r"
  elseif perDay < 0.5 or (rate > 0 and rate < 0.08) then speed = "|cfff87171Slow|r"
  else speed = "|cfffbbf24Steady|r" end
  local perDayTxt = perDay >= 10 and tostring(math.floor(perDay + 0.5)) or string.format("%.1f", perDay)
  local rateTxt = rate > 0 and string.format(" • %d%% of listings sell", math.floor(rate * 100 + 0.5)) or ""
  return string.format("%s |cffe2e8f0%s/day|r |cff94a3b8(%s)%s|r", speed, perDayTxt, scope, rateTxt)
end

-- Best current unit price for a reagent: your own AH scan when it's newer than the last sync
local function ftCurrentUnitPrice(itemId, syncedUnit)
  local ls = ForeverTickerDB.localScan
  local loc = ls and ls.items and ls.items[itemId]
  local updated = ForeverTickerData and tonumber(ForeverTickerData.updated) or 0
  if loc and (tonumber(ls.ts) or 0) > updated then
    local p = tonumber(loc.p5) or tonumber(loc.min) or 0
    if p > 0 then return p, true end
  end
  return tonumber(syncedUnit) or 0, false
end

local function ftSigned(c)
  if c >= 0 then return "|cff4ade80+" .. fmtGold(c) .. "|r" end
  return "|cfff87171-" .. fmtGold(-c) .. "|r"
end

enrichTooltipBody = function(tooltip, itemId, overrideStack)
  itemId = tonumber(itemId)
  if not itemId or itemId <= 0 or not tooltip or not tooltip.AddDoubleLine then return end
  if tooltip._ftBusy then return end
  local stack = (overrideStack and overrideStack > 1 and overrideStack)
    or (ForeverTickerDB.stackScale and getTooltipStackCount(tooltip) or 1)
  local shiftHeld = IsShiftKeyDown() and true or false
  local sig = tostring(itemId) .. ":" .. (shiftHeld and "1" or "0")
  if tooltip._ftRenderedSig == sig then return end
  tooltip._ftBusy = true
  tooltip._ftRenderedSig = sig

  if not tooltip._ftClearedHooked and tooltip.HookScript then
    tooltip._ftClearedHooked = true
    tooltip:HookScript("OnTooltipCleared", function(self)
      self._ftRenderedSig = nil
    end)
  end

  local data = ForeverTickerData
  local added = false
  -- One tooltip line: skipped when turned off in /ft, or Shift-only while Shift isn't held
  local function line(key, text, label)
    if not text then return end
    local cfg = getLineCfg(key)
    if not (cfg and cfg.enabled) then return end
    if SHIFT_ONLY[key] and ForeverTickerDB.shiftExpand and not shiftHeld then return end
    if not added then added = ensureHeader(tooltip, false, stack) end
    tooltip:AddDoubleLine("|cff38bdf8" .. (label or cfg.label or key) .. "|r", text, 0.9, 0.95, 1.0)
  end

  local row = data and data.items and data.items[itemId]
  local craft = data and data.crafts and data.crafts[itemId]
  local crow = data and data.crowd and data.crowd[itemId]
  local syncedAge = (data and tonumber(data.updated) or 0) > 0 and fmtAge(data.updated) or nil
  local p5 = row and tonumber(row.p5) or 0
  local mn = row and tonumber(row.min) or 0
  local synced = (p5 > 0 and p5) or mn

  -- 1. Your AH scan (or the synced AH price when you haven't scanned this item)
  local ls = ForeverTickerDB.localScan
  local locRow = ls and ls.items and ls.items[itemId]
  local localPrice = locRow and ((tonumber(locRow.p5) or 0) > 0 and tonumber(locRow.p5) or tonumber(locRow.min) or 0) or 0
  local nowPrice = 0
  if localPrice > 0 then
    nowPrice = localPrice
    line("localScan", fmtGold(localPrice * stack) .. " |cff94a3b8[" .. fmtAge(ls.ts) .. ", " .. (tonumber(locRow.qty) or 0) .. " listed]|r")
  elseif synced > 0 then
    nowPrice = synced
    -- no scan of your own for this item: show the synced AH price in the same spot
    line("localScan", fmtGold(synced * stack) .. " |cff94a3b8[synced " .. (syncedAge or "?") .. "]|r", "AH price")
  end

  -- 2. 7-day average (and today's price against it)
  local a7 = row and tonumber(row.a7) or 0
  if a7 <= 0 and crow then a7 = tonumber(crow[6]) or 0 end
  if a7 > 0 then
    local cmp = ""
    if nowPrice > 0 then
      local pct = math.floor((nowPrice - a7) / a7 * 100 + 0.5)
      if pct >= 1 then cmp = string.format(" |cff94a3b8(now %d%% above)|r", pct)
      elseif pct <= -1 then cmp = string.format(" |cff94a3b8(now %d%% below)|r", -pct)
      else cmp = " |cff94a3b8(now about the same)|r" end
    end
    line("avg7", fmtGold(a7 * stack) .. cmp)
  end

  -- 3. Craft cost (Shift: each material at its current price)
  if craft then
    local cost, profit, roi, yld, _, part = unpack(craft, 1, 6)
    local yieldTag = (yld and yld > 1) and (" |cff94a3b8(makes " .. yld .. ")|r") or ""
    local partTag = (part == 1) and " |cfffbbf24(some mats unpriced)|r" or ""
    line("craft", fmtGold(cost) .. yieldTag .. partTag)
    local reagents = data.craft_reagents and data.craft_reagents[itemId]
    if shiftHeld and reagents and getLineCfg("craft").enabled then
      for _, rInfo in ipairs(reagents) do
        local rId, rQty, rCost = rInfo[1], rInfo[2], rInfo[3]
        local unit, fromScan = ftCurrentUnitPrice(rId, rCost)
        local rName = ftGetItemInfo(rId) or ("Item #" .. rId)
        local lineCost = (unit > 0) and (fmtGold(unit * rQty) .. (fromScan and " |cff4ade80(your scan)|r" or "")) or "|cff64748bno price|r"
        tooltip:AddDoubleLine("   " .. rQty .. "x " .. rName, lineCost, 0.78, 0.85, 0.92, 0.9, 0.9, 0.9)
      end
    end
    if profit then
      local roiTxt = roi and string.format(" |cff94a3b8(%s%d%%)|r", roi >= 0 and "+" or "", roi) or ""
      line("profit", ftSigned(profit) .. roiTxt)
    end
  end

  -- 4. Disenchant value, and profit vs. buying it at today's price
  local deEv, deForever = ftDisenchantValue(itemId)
  if deEv then
    local vsBuy = ""
    if nowPrice > 0 then
      local diff = deEv - nowPrice
      vsBuy = diff >= 0 and (" |cff4ade80(+" .. fmtGold(diff) .. " profit vs buying)|r")
        or (" |cff94a3b8(" .. fmtGold(-diff) .. " less than buying it)|r")
    end
    local est = deForever and "" or " |cff64748b est.|r"
    line("de", "~" .. fmtGold(deEv * stack) .. est .. vsBuy)
  end

  -- 5. Sell rate: will it actually sell?
  line("sellRate", ftSellRateText(row, crow))

  -- Shift: the rest
  if localPrice > 0 and synced > 0 then line("p5", fmtGold(synced * stack) .. " |cff94a3b8[" .. (syncedAge or "?") .. "]|r") end
  if mn > 0 then line("min", fmtGold(mn * stack)) end
  local _, _, _, _, _, _, _, _, _, _, sellPrice = ftGetItemInfo(itemId)
  if sellPrice and sellPrice > 0 then line("vendor", fmtGold(sellPrice * stack)) end
  local qty = row and tonumber(row.qty) or 0
  if qty > 0 then line("qty", "|cffe2e8f0" .. qty .. "|r") end
  if nowPrice > 0 then line("ahNet", fmtGold(nowPrice * 0.95 * stack)) end
  local mv = row and tonumber(row.rm_mv) or 0
  if mv > 0 then line("market", fmtGold(mv * stack)) end
  local rg = row and tonumber(row.rg_mv) or 0
  if rg > 0 then line("region", fmtGold(rg * stack)) end
  if crow then
    local _, _, _, c24, _, _, c30, csold7, csoldAvg, cts = unpack(crow)
    if csold7 and csold7 > 0 and csoldAvg and csoldAvg > 0 then
      line("crowdSold", csold7 .. " sold, avg " .. fmtGold(csoldAvg))
    end
    if c24 and c24 > 0 then line("crowd24h", fmtGold(c24 * stack) .. ((cts and cts > 0) and (" |cff94a3b8[" .. fmtAge(cts) .. "]|r") or "")) end
    if c30 and c30 > 0 then line("crowd30d", fmtGold(c30 * stack)) end
  end

  local floorUnit, floorReason = getItemFloorCost(itemId)
  if floorUnit and ForeverTickerDB.failSafeEnabled and (shiftHeld or not ForeverTickerDB.shiftExpand) and added then
    tooltip:AddDoubleLine("|cfff87171Loss Guard floor|r", fmtGold(floorUnit * stack) .. (floorReason and (" |cff94a3b8(" .. string.lower(floorReason) .. ")|r") or ""))
  end

  if added and ForeverTickerDB.shiftExpand and not shiftHeld then
    tooltip:AddLine("|cff64748bShift: materials, AH details & more|r")
  end

  tooltip._ftBusy = false
  if tooltip.Show then tooltip:Show() end
end

if TooltipDataProcessor and Enum and Enum.TooltipDataType and Enum.TooltipDataType.Item and not _G._ftTooltipDataHooked then
  _G._ftTooltipDataHooked = true
  TooltipDataProcessor.AddTooltipPostCall(Enum.TooltipDataType.Item, function(tooltip, tooltipData)
    if not tooltip or tooltip._ftBusy then return end
    local id = tooltipData and tooltipData.id
    if not id and tooltip.GetItem then
      local _, link = tooltip:GetItem()
      id = parseItemId(link)
    end
    if id then enrichTooltip(tooltip, id) end
  end)
end

local function hookTooltip(tt)
  if not tt or tt._ftHooked then return end
  tt._ftHooked = true
  if tt.SetHyperlink then
    hooksecurefunc(tt, "SetHyperlink", function(self, link)
      local id = parseItemId(link)
      if id then enrichTooltip(self, id) end
    end)
  end
  if tt.SetBagItem and C_Container and C_Container.GetContainerItemInfo then
    hooksecurefunc(tt, "SetBagItem", function(self, bag, slot)
      local info = C_Container.GetContainerItemInfo(bag, slot)
      local id = info and (info.itemID or parseItemId(info.hyperlink))
      local stk = info and info.stackCount
      if id then enrichTooltip(self, id, stk) end
    end)
  end
  if tt.SetMerchantItem and GetMerchantItemLink then
    hooksecurefunc(tt, "SetMerchantItem", function(self, idx)
      local link = GetMerchantItemLink(idx)
      local id = parseItemId(link)
      local _, _, _, qty = GetMerchantItemInfo(idx)
      if id then enrichTooltip(self, id, qty) end
    end)
  end
  if tt.SetAction and GetActionInfo then
    hooksecurefunc(tt, "SetAction", function(self, slot)
      local kind, itemId = GetActionInfo(slot)
      if kind == "item" and itemId then
        enrichTooltip(self, itemId, GetActionCount and GetActionCount(slot))
      end
    end)
  end
end


local _ftShiftRefreshFrame = CreateFrame("Frame")
_ftShiftRefreshFrame:RegisterEvent("MODIFIER_STATE_CHANGED")
_ftShiftRefreshFrame:SetScript("OnEvent", function(_, event, key)
  if key ~= "LSHIFT" and key ~= "RSHIFT" and key ~= "SHIFT" then return end
  if not ForeverTickerDB or not ForeverTickerDB.shiftExpand then return end
  for _, tt in ipairs({ GameTooltip, ItemRefTooltip }) do
    if tt and tt:IsShown() then
      tt._ftRenderedSig = nil
      local owner = tt:GetOwner()
      local link = nil
      local id = nil
      if tt.GetItem then
        local _, tlink = tt:GetItem()
        link = link or tlink
        id = parseItemId(tlink)
      end
      if not id and owner and owner.GetItem then
        local _, olink = owner:GetItem()
        link = link or olink
        id = parseItemId(olink)
      end
      if tt == GameTooltip and owner and owner.GetScript and owner:GetScript("OnEnter") then
        pcall(owner:GetScript("OnEnter"), owner)
      elseif id then
        enrichTooltip(tt, id)
      end
    end
  end
end)

local function registerTooltipDataHook()
  if _G._ftTooltipDataHooked then return end
  if TooltipDataProcessor and TooltipDataProcessor.AddTooltipPostCall and Enum and Enum.TooltipDataType then
    _G._ftTooltipDataHooked = true
    TooltipDataProcessor.AddTooltipPostCall(Enum.TooltipDataType.Item, function(tooltip, data)
      if not tooltip or not data then return end
      local id = tonumber(data.id)
      if not id and data.guid and C_Item and C_Item.GetItemIDByGUID then
        id = C_Item.GetItemIDByGUID(data.guid)
      end
      if not id and tooltip.GetItem then
        local _, link = tooltip:GetItem()
        id = parseItemId(link)
      end
      if id then enrichTooltip(tooltip, id) end
    end)
  end
end

-- Loss-prevention fail-safe on AH posting
local function checkListingLossGuard(unitBuyoutCopper, explicitItemId)
  if not ForeverTickerDB.failSafeEnabled then return true end
  local itemId = tonumber(explicitItemId)
  if not itemId and C_AuctionHouse and C_AuctionHouse.GetQuoteSellItemInfo then
    local q = C_AuctionHouse.GetQuoteSellItemInfo()
    itemId = q and q.itemID
  end
  if not itemId and GetAuctionSellItemInfo then
    local _, _, _, _, _, _, link = GetAuctionSellItemInfo()
    itemId = parseItemId(link)
  end
  if not itemId then return true end

  local floorUnit, reason = getItemFloorCost(itemId)
  if not floorUnit then return true end

  local netUnitAfterCut = (tonumber(unitBuyoutCopper) or 0) * 0.95
  if netUnitAfterCut < floorUnit then
    if IsShiftKeyDown and IsShiftKeyDown() then
      print("|cfffbbf24ForeverTicker Loss Guard:|r Shift held, posting anyway.")
      return true
    end
    print(string.format(
      "|cfff87171ForeverTicker Loss Guard:|r Blocked listing — %s each after the 5%% AH cut is below the %s floor of %s each. Hold Shift while posting to override.",
      fmtGold(netUnitAfterCut),
      reason or "minimum",
      fmtGold(floorUnit)
    ))
    if UIErrorsFrame and UIErrorsFrame.AddMessage then
      UIErrorsFrame:AddMessage("ForeverTicker Loss Guard: price is below your " .. string.lower(reason or "minimum")
        .. " floor. Hold Shift to post anyway.", 1.0, 0.45, 0.45)
    end
    return false
  end
  return true
end

local function installLossGuardHooks()
  if C_AuctionHouse and C_AuctionHouse.PostItem and not C_AuctionHouse._ftGuarded then
    C_AuctionHouse._ftGuarded = true
    local origPostItem = C_AuctionHouse.PostItem
    C_AuctionHouse.PostItem = function(itemLocation, duration, quantity, bid, buyout, ...)
      local qty = math.max(1, tonumber(quantity) or 1)
      local locItemId = nil
      if itemLocation and C_Item and C_Item.GetItemID then
        local okLoc, lid = pcall(C_Item.GetItemID, itemLocation)
        if okLoc then locItemId = lid end
      end
      -- Item (non-commodity) buyout is the price per item.
      local unitBuyout = tonumber(buyout) or 0
      if unitBuyout > 0 and not checkListingLossGuard(unitBuyout, locItemId) then
        return
      end
      if ftSharing() and itemLocation and C_Item and C_Item.GetItemID and unitBuyout > 0 then
        local okId, pid = pcall(C_Item.GetItemID, itemLocation)
        if okId and pid and queueAnonTrade then
          local gross = math.floor(unitBuyout * qty)
          local cut = math.floor(gross * 0.05)
          queueAnonTrade("post", pid, qty, gross, cut, gross - cut)
        end
      end
      return origPostItem(itemLocation, duration, quantity, bid, buyout, ...)
    end
  end
  if C_AuctionHouse and C_AuctionHouse.PostCommodity and not C_AuctionHouse._ftCommodityGuarded then
    C_AuctionHouse._ftCommodityGuarded = true
    local origPostCommodity = C_AuctionHouse.PostCommodity
    C_AuctionHouse.PostCommodity = function(itemLocation, duration, quantity, unitPrice, ...)
      local qty = math.max(1, tonumber(quantity) or 1)
      local unitBuyout = tonumber(unitPrice) or 0
      local locItemId = nil
      if itemLocation and C_Item and C_Item.GetItemID then
        local okLoc, lid = pcall(C_Item.GetItemID, itemLocation)
        if okLoc then locItemId = lid end
      end
      if unitBuyout > 0 and not checkListingLossGuard(unitBuyout, locItemId) then
        return
      end
      -- (commodity posts are logged by the hooksecurefunc further down; logging here too double-counted them)
      return origPostCommodity(itemLocation, duration, quantity, unitPrice, ...)
    end
  end
  if PostAuction and not _G._ftPostAuctionGuarded then
    _G._ftPostAuctionGuarded = true
    local origPostAuction = PostAuction
    PostAuction = function(minBid, buyoutPrice, runTime, count, ...)
      local qty = math.max(1, tonumber(count) or 1)
      local unitBuyout = (tonumber(buyoutPrice) or 0) / qty
      if unitBuyout > 0 and not checkListingLossGuard(unitBuyout) then
        return
      end
      if ftSharing() and unitBuyout > 0 and GetAuctionSellItemInfo then
        local okS, _, _, _, _, _, _, link = pcall(GetAuctionSellItemInfo)
        local pid = okS and parseItemId(link)
        local stacks = math.max(1, tonumber((...)) or 1)
        if pid then
          local units = qty * stacks
          local gross = math.floor(unitBuyout * units)
          local cut = math.floor(gross * 0.05)
          queueAnonTrade("post", pid, units, gross, cut, gross - cut)
        end
      end
      return origPostAuction(minBid, buyoutPrice, runTime, count, ...)
    end
  end
end

-- AH scanner
local ahIsOpen = false
local scanRunning = false
local scanBuckets = {}
local scanUnits = {}
local scanToken = 0
local SCAN_TIMEOUT_S = 90

local function isAuctionHouseOpen()
  if ahIsOpen then return true end
  if AuctionHouseFrame and AuctionHouseFrame:IsShown() then return true end
  if AuctionFrame and AuctionFrame:IsShown() then return true end
  return false
end

local function recordPrice(itemId, unitPrice, qty)
  itemId = tonumber(itemId)
  unitPrice = tonumber(unitPrice)
  if not itemId or itemId <= 0 or not unitPrice or unitPrice <= 0 then return end
  scanBuckets[itemId] = scanBuckets[itemId] or {}
  scanUnits[itemId] = (scanUnits[itemId] or 0) + math.max(1, tonumber(qty) or 1)
  -- weight each listing by its stack size (capped) so the 5th-percentile price reflects units, not listings
  local copies = math.max(1, math.min(tonumber(qty) or 1, 20))
  for _ = 1, copies do
    table.insert(scanBuckets[itemId], math.floor(unitPrice))
  end
end

local function finishLocalScan()
  if not scanRunning then return end
  scanRunning = false
  local countItems = 0
  local outItems = {}
  for id, prices in pairs(scanBuckets) do
    table.sort(prices)
    local n = #prices
    if n > 0 then
      local p5Idx = math.max(1, math.ceil(n * 0.05))
      outItems[id] = { min = prices[1], p5 = prices[p5Idx], qty = scanUnits[id] or n }
      countItems = countItems + 1
    end
  end
  if countItems == 0 then
    -- keep the previous scan: an empty result means the AH didn't answer, not that it's empty
    print("|cfffbbf24ForeverTicker:|r The Auction House returned no listings. Your previous scan was kept; try again in a moment.")
    return
  end
  local scanNow = time()
  ForeverTickerDB.localScan = { ts = scanNow, items = outItems }
  ForeverTickerDB.lastSuccessScan = { ts = scanNow, count = countItems }
  ForeverTickerDB.scanHistory = ForeverTickerDB.scanHistory or {}
  table.insert(ForeverTickerDB.scanHistory, 1, { ts = scanNow, items = outItems })
  while #ForeverTickerDB.scanHistory > 5 do
    table.remove(ForeverTickerDB.scanHistory)
  end
  ForeverTickerDB.crowdExport = ForeverTickerDB.crowdExport or { scanTs = 0, trades = {} }
  if ftSharing() then
    ForeverTickerDB.crowdExport.scanTs = scanNow
  else
    ForeverTickerDB.crowdExport.scanTs = 0
  end
  if ForeverTickerDB and ForeverTickerDB.localScan then ftRecordGoodScan(ForeverTickerDB.localScan.ts, ForeverTickerDB.localScan.items) end
  print(string.format("|cfff59e0bForeverTicker:|r Local AH scan complete — %d items indexed.", countItems))
  if ForeverTicker_RefreshUI then ForeverTicker_RefreshUI() end
end

local function ingestReplicateItems()
  if not (C_AuctionHouse and C_AuctionHouse.GetNumReplicateItems and C_AuctionHouse.GetReplicateItemInfo) then
    return false
  end
  local numItems = C_AuctionHouse.GetNumReplicateItems()
  if not numItems or numItems <= 0 then return false end
  for i = 0, numItems - 1 do
    local info = { C_AuctionHouse.GetReplicateItemInfo(i) }
    local count = info[3]
    local buyout = info[10]
    local itemId = info[17]
    if itemId and buyout and buyout > 0 then
      local c = (count and count > 0) and count or 1
      recordPrice(itemId, buyout / c, c)
    end
  end
  return true
end

local function startLocalScan()
  if scanRunning then
    print("|cfff59e0bForeverTicker:|r A local AH scan is already running.")
    return
  end
  if not isAuctionHouseOpen() then
    print("|cfff87171ForeverTicker:|r Open the Auction House first to run a local scan.")
    return
  end
  scanBuckets, scanUnits = {}, {}
  scanRunning = true
  scanToken = scanToken + 1
  local myToken = scanToken
  -- Results arrive by event; this only ends a scan the AH never answered
  C_Timer.After(SCAN_TIMEOUT_S, function()
    if scanRunning and scanToken == myToken then
      if C_AuctionHouse and C_AuctionHouse.GetNumReplicateItems then pcall(ingestReplicateItems) end
      finishLocalScan()
    end
  end)

  if C_AuctionHouse and C_AuctionHouse.ReplicateItems then
    print("|cff38bdf8ForeverTicker:|r Requesting Auction House snapshot (this can take up to a minute)...")
    C_AuctionHouse.ReplicateItems()
    return
  end

  if CanSendAuctionQuery then
    local _, canBatch = CanSendAuctionQuery("list", true)
    if not canBatch then
      scanRunning = false
      print("|cfff87171ForeverTicker:|r Full AH scan is on Blizzard's cooldown. Try again later.")
      return
    end
  end
  print("|cff38bdf8ForeverTicker:|r Starting full Auction House scan (this can take up to a minute)...")
  QueryAuctionItems("", nil, nil, nil, nil, nil, nil, nil, nil, true)
end


-- Anonymous Crowd Trade Telemetry (ZERO character, guild, BattleTag, or account info stored)
local pendingBuy = nil
local loggedMailInvoices = {}
local shareScanCbRef

queueAnonTrade = function(eventType, itemId, qty, grossCopper, ahCutCopper, netCopper)
  if not ftSharing() then return end
  itemId = tonumber(itemId)
  qty = math.max(1, tonumber(qty) or 1)
  grossCopper = math.floor(tonumber(grossCopper) or 0)
  ahCutCopper = math.floor(tonumber(ahCutCopper) or 0)
  netCopper = math.floor(tonumber(netCopper) or math.max(0, grossCopper - ahCutCopper))
  if not itemId or itemId <= 0 or grossCopper <= 0 then return end
  local unitCopper = math.floor(grossCopper / qty)
  if unitCopper <= 0 then return end

  ForeverTickerDB.crowdExport = ForeverTickerDB.crowdExport or { scanTs = 0, trades = {} }
  local list = ForeverTickerDB.crowdExport.trades
  table.insert(list, { time(), eventType, itemId, qty, unitCopper, grossCopper, ahCutCopper, netCopper })
  while #list > 1500 do
    table.remove(list, 1)
  end
  if ForeverTicker_RefreshUI then ForeverTicker_RefreshUI() end
end

local function logMailSaleInvoice(mailIndex)
  if not ftSharing() or not GetInboxInvoiceInfo then return end
  local invType, itemName, _, bid, buyout, deposit, consignment, _, _, _, count = GetInboxInvoiceInfo(mailIndex)
  if invType ~= "seller" or not itemName then return end
  local gross = math.max(tonumber(buyout) or 0, tonumber(bid) or 0)
  if gross <= 0 then return end
  local cut = tonumber(consignment) or math.floor(gross * 0.05)
  local net = math.max(0, gross - cut)
  local qty = math.max(1, tonumber(count) or 1)

  -- Resolve itemId cleanly; buyer/seller names are discarded and never read
  local _, link = ftGetItemInfo(itemName)
  local itemId = link and parseItemId(link) or nil
  if not itemId then return end

  local sig = string.format("%d:%d:%d:%d", itemId, qty, gross, cut)
  if loggedMailInvoices[sig] and (time() - loggedMailInvoices[sig]) < 120 then return end
  loggedMailInvoices[sig] = time()
  queueAnonTrade("sell", itemId, qty, gross, cut, net)
end

local function installCrowdTradeHooks()
  if _G._ftCrowdHooksInstalled then return end
  _G._ftCrowdHooksInstalled = true

  if C_AuctionHouse and C_AuctionHouse.ConfirmCommoditiesPurchase then
    hooksecurefunc(C_AuctionHouse, "ConfirmCommoditiesPurchase", function(itemId, quantity)
      local total = C_AuctionHouse.GetCommodityPurchaseTotalPrice and C_AuctionHouse.GetCommodityPurchaseTotalPrice() or 0
      if itemId and quantity and total and total > 0 then
        pendingBuy = { kind = "commodity", itemId = itemId, qty = quantity, gross = total, ts = time() }
      end
    end)
  end

  if C_AuctionHouse and C_AuctionHouse.PlaceBid then
    hooksecurefunc(C_AuctionHouse, "PlaceBid", function(auctionID, bidAmount)
      if not auctionID or not bidAmount or bidAmount <= 0 then return end
      local info = C_AuctionHouse.GetAuctionInfoByID and C_AuctionHouse.GetAuctionInfoByID(auctionID)
      local itemId = info and info.itemKey and info.itemKey.itemID
      local qty = (info and info.quantity) or 1
      if itemId then
        pendingBuy = { kind = "item", itemId = itemId, qty = qty, gross = bidAmount, ts = time() }
      end
    end)
  end

  if C_AuctionHouse and C_AuctionHouse.PostCommodity then
    hooksecurefunc(C_AuctionHouse, "PostCommodity", function(itemLocation, _, quantity, unitPrice)
      if not ftSharing() or not itemLocation or not C_Item or not C_Item.GetItemID then return end
      local ok, itemId = pcall(C_Item.GetItemID, itemLocation)
      local qty = math.max(1, tonumber(quantity) or 1)
      local up = tonumber(unitPrice) or 0
      if ok and itemId and up > 0 then
        local gross = up * qty
        local cut = math.floor(gross * 0.05)
        queueAnonTrade("post", itemId, qty, gross, cut, gross - cut)
      end
    end)
  end

  if PlaceAuctionBid and GetAuctionItemInfo then
    hooksecurefunc("PlaceAuctionBid", function(listType, index, bid)
      if not ftSharing() then return end
      local ok, _, _, count, _, _, _, _, _, _, buyoutPrice, _, _, _, _, _, _, itemId = pcall(GetAuctionItemInfo, listType, index)
      bid = tonumber(bid) or 0
      -- only buyouts are certain purchases; plain bids can still be outbid
      if ok and itemId and buyoutPrice and buyoutPrice > 0 and bid >= buyoutPrice then
        pendingBuy = { kind = "classic", itemId = itemId, qty = math.max(1, tonumber(count) or 1), gross = bid, ts = time() }
      end
    end)
  end

  if TakeInboxMoney then
    hooksecurefunc("TakeInboxMoney", function(mailIndex)
      logMailSaleInvoice(mailIndex)
    end)
  end
  if AutoLootMailItem then
    hooksecurefunc("AutoLootMailItem", function(mailIndex)
      logMailSaleInvoice(mailIndex)
    end)
  end
end

-- Anonymous Disenchant Result Logging (part of the one sharing switch: shareData)
-- Passive only: notes which bag item a Disenchant cast targets, then reads the loot window it opens.
-- Recorded: time, disenchanted item ID, enchanting material IDs + quantities. Nothing else — no names,
-- no character/guild/account data. Never automates anything (Blizzard UI Add-On Policy compliant).
local FT_DE_SPELL_ID = 13262
local FT_DE_MATS = {
  [10940]=true, [11083]=true, [11137]=true, [11176]=true, [16204]=true,                       -- dusts
  [10938]=true, [10939]=true, [10998]=true, [11082]=true, [11134]=true, [11135]=true,          -- essences
  [11174]=true, [11175]=true, [16202]=true, [16203]=true,
  [10978]=true, [11084]=true, [11138]=true, [11139]=true, [11177]=true, [11178]=true,          -- shards
  [14343]=true, [14344]=true, [20725]=true,                                                    -- + Nexus
}
-- WoW Forever adds enchanting materials Classic doesn't have: accept any item the client classes as an
-- enchanting trade good (item class 7 "Tradeskill", subclass 12 "Enchanting"), plus the Classic list.
local function ftIsEnchantingMat(itemId)
  if FT_DE_MATS[itemId] then return true end
  local fn = (C_Item and C_Item.GetItemInfoInstant) or GetItemInfoInstant
  if not fn then return false end
  local ok, _, _, _, _, _, classID, subclassID = pcall(fn, itemId)
  return ok and classID == 7 and subclassID == 12
end

local ftDeTarget = nil   -- { itemId, t } bag item picked while a spell was targeting
local ftDeCast = nil     -- { itemId, t } successful Disenchant awaiting its loot window
local ftDeSpellName = nil

local function ftSpellName(spellId)
  if C_Spell and C_Spell.GetSpellInfo then
    local ok, info = pcall(C_Spell.GetSpellInfo, spellId)
    if ok and type(info) == "table" then return info.name end
  end
  if GetSpellInfo then
    local ok, name = pcall(GetSpellInfo, spellId)
    if ok then return name end
  end
  return nil
end

local function ftIsDisenchant(spellId)
  if not spellId then return false end
  if spellId == FT_DE_SPELL_ID then return true end
  ftDeSpellName = ftDeSpellName or ftSpellName(FT_DE_SPELL_ID)
  return ftDeSpellName ~= nil and ftSpellName(spellId) == ftDeSpellName
end

local function ftBagItemId(bag, slot)
  if C_Container and C_Container.GetContainerItemID then
    local ok, id = pcall(C_Container.GetContainerItemID, bag, slot)
    if ok and id then return id end
  end
  if GetContainerItemID then
    local ok, id = pcall(GetContainerItemID, bag, slot)
    if ok and id then return id end
  end
  return nil
end

local function ftNoteTargetedBagItem(bag, slot)
  if not ftSharing() then return end
  if not (SpellIsTargeting and SpellIsTargeting()) then return end
  local id = ftBagItemId(bag, slot)
  if id then ftDeTarget = { itemId = id, t = GetTime() } end
end

local function ftQueueDisenchant(srcItemId, pairs_)
  ForeverTickerDB.crowdExport = ForeverTickerDB.crowdExport or { scanTs = 0, trades = {}, disenchants = {} }
  ForeverTickerDB.crowdExport.disenchants = ForeverTickerDB.crowdExport.disenchants or {}
  local list = ForeverTickerDB.crowdExport.disenchants
  local row = { time(), srcItemId }
  for _, p in ipairs(pairs_) do
    row[#row + 1] = p[1]
    row[#row + 1] = p[2]
  end
  table.insert(list, row)
  while #list > 1000 do
    table.remove(list, 1)
  end
end

local function ftReadDisenchantLoot()
  if not ftDeCast or not ftSharing() then return end
  if (GetTime() - ftDeCast.t) > 6 then ftDeCast = nil return end
  local src = ftDeCast.itemId
  ftDeCast = nil   -- one loot window per cast (LOOT_READY and LOOT_OPENED may both fire)
  local n = GetNumLootItems and GetNumLootItems() or 0
  if n < 1 or n > 3 then return end
  local found = {}
  for slot = 1, n do
    if GetLootSourceInfo then
      local ok, guid = pcall(GetLootSourceInfo, slot)
      -- disenchant loot comes from an item, never a corpse/object; skip anything else
      if ok and type(guid) == "string" and guid ~= "" and not string.find(guid, "^Item%-") then return end
    end
    local link = GetLootSlotLink and GetLootSlotLink(slot)
    local matId = link and parseItemId(link)
    local _, _, qty = GetLootSlotInfo(slot)
    qty = tonumber(qty) or 0
    if not matId or not ftIsEnchantingMat(matId) or qty < 1 or qty > 12 then return end
    found[#found + 1] = { matId, qty }
  end
  if #found > 0 then ftQueueDisenchant(src, found) end
end

local function installDisenchantLogger()
  if _G._ftDeLoggerInstalled then return end
  _G._ftDeLoggerInstalled = true

  if C_Container and C_Container.UseContainerItem then
    hooksecurefunc(C_Container, "UseContainerItem", function(bag, slot) pcall(ftNoteTargetedBagItem, bag, slot) end)
  end
  if UseContainerItem then
    hooksecurefunc("UseContainerItem", function(bag, slot) pcall(ftNoteTargetedBagItem, bag, slot) end)
  end

  local f = CreateFrame("Frame")
  pcall(f.RegisterEvent, f, "UNIT_SPELLCAST_SENT")
  pcall(f.RegisterEvent, f, "UNIT_SPELLCAST_SUCCEEDED")
  pcall(f.RegisterEvent, f, "UNIT_SPELLCAST_FAILED")
  pcall(f.RegisterEvent, f, "UNIT_SPELLCAST_INTERRUPTED")
  pcall(f.RegisterEvent, f, "LOOT_READY")
  pcall(f.RegisterEvent, f, "LOOT_OPENED")
  f:SetScript("OnEvent", function(_, event, unit, a2, a3, a4)
    if not ftSharing() then return end
    local ok = pcall(function()
      if event == "UNIT_SPELLCAST_SENT" then
        -- args: unit, targetName, castGUID, spellID. Fallback when the bag hook missed the target.
        if unit == "player" and ftIsDisenchant(a4) and (not ftDeTarget or (GetTime() - ftDeTarget.t) > 10)
          and type(a2) == "string" and a2 ~= "" then
          local _, link = ftGetItemInfo(a2)
          local id = link and parseItemId(link)
          if id then ftDeTarget = { itemId = id, t = GetTime() } end
        end
      elseif event == "UNIT_SPELLCAST_SUCCEEDED" then
        -- args: unit, castGUID, spellID
        if unit == "player" and ftIsDisenchant(a3) then
          if ftDeTarget and (GetTime() - ftDeTarget.t) <= 10 then
            ftDeCast = { itemId = ftDeTarget.itemId, t = GetTime() }
          end
          ftDeTarget = nil
        end
      elseif event == "UNIT_SPELLCAST_FAILED" or event == "UNIT_SPELLCAST_INTERRUPTED" then
        if unit == "player" and ftIsDisenchant(a3) then ftDeTarget = nil end
      elseif event == "LOOT_READY" or event == "LOOT_OPENED" then
        ftReadDisenchantLoot()
      end
    end)
    if not ok then ftDeTarget, ftDeCast = nil, nil end
  end)
end

-- Anonymous WoW Forever Game-Data Logging (part of the one sharing switch: shareData)
-- Blizzard's API doesn't publish these for WoW Forever, so opted-in players' own game windows supply them:
--   * profession window: each recipe's difficulty color at your current skill (-> skill-up ranges)
--   * trainer window: which recipes the trainer teaches, the skill needed and the training cost
--   * vendor window: which items the vendor sells and the price
-- Only game facts are recorded (profession, recipe/item, numbers). No character, guild, account or
-- location data. Read-only: never clicks, buys or trains anything (Blizzard UI Add-On Policy compliant).
local FT_GD_MAX_ROWS = 3000
local FT_DIFFICULTY = { optimal = 0, medium = 1, easy = 2, trivial = 3 }

local function ftGdClean(s)
  s = tostring(s or "")
  s = s:gsub('[,"{}\\%[%]]', ""):gsub("|", ""):gsub("%s+", " ")
  return s:sub(1, 80)
end

local function ftGdList(key)
  ForeverTickerDB.crowdExport = ForeverTickerDB.crowdExport or { scanTs = 0, trades = {}, disenchants = {} }
  ForeverTickerDB.crowdExport[key] = ForeverTickerDB.crowdExport[key] or {}
  return ForeverTickerDB.crowdExport[key]
end

local function ftGdPush(key, row)
  local list = ftGdList(key)
  table.insert(list, row)
  while #list > FT_GD_MAX_ROWS do table.remove(list, 1) end
end

-- Log a fact only when it changed since we last logged it (keeps uploads small)
local function ftGdChanged(key, value)
  ForeverTickerDB.gdSeen = ForeverTickerDB.gdSeen or {}
  if ForeverTickerDB.gdSeen[key] == value then return false end
  ForeverTickerDB.gdSeen[key] = value
  return true
end

local function ftGdItemIdFromLink(link)
  return link and parseItemId(link) or 0
end

local function ftReadProfessionWindow()
  if not ftSharing() then return end
  local now = time()
  -- Modern profession UI (C_TradeSkillUI), used by WoW Forever's Professions window
  if C_TradeSkillUI and C_TradeSkillUI.GetAllRecipeIDs and C_TradeSkillUI.GetRecipeInfo then
    local okP, prof = pcall(C_TradeSkillUI.GetBaseProfessionInfo)
    local profName = okP and type(prof) == "table" and prof.professionName
    local skill = okP and type(prof) == "table" and tonumber(prof.skillLevel)
    if (not profName or not skill) and C_TradeSkillUI.GetTradeSkillLine then
      -- older clients return (name, rank, max); some return (skillLineID, name, rank, max)
      local okL, a1, a2, a3 = pcall(C_TradeSkillUI.GetTradeSkillLine)
      if okL then
        if type(a1) == "number" then profName, skill = a2, tonumber(a3) else profName, skill = a1, tonumber(a2) end
      end
    end
    if profName and skill and skill > 0 then
      local okIds, ids = pcall(C_TradeSkillUI.GetAllRecipeIDs)
      for _, rid in ipairs((okIds and ids) or {}) do
        local okI, info = pcall(C_TradeSkillUI.GetRecipeInfo, rid)
        if okI and type(info) == "table" and info.learned and info.name and info.relativeDifficulty ~= nil then
          local color = tonumber(info.relativeDifficulty)
          local outId = 0
          if C_TradeSkillUI.GetRecipeItemLink then
            local okLk, lk = pcall(C_TradeSkillUI.GetRecipeItemLink, rid)
            if okLk then outId = ftGdItemIdFromLink(lk) end
          end
          if color and color >= 0 and color <= 3
            and ftGdChanged("s:" .. profName .. ":" .. info.name, skill .. ":" .. color) then
            ftGdPush("skillObs", { now, ftGdClean(profName), skill, outId, color, ftGdClean(info.name) })
          end
        end
      end
      return
    end
  end
  -- Classic-style trade skill / craft windows
  local function readLegacy(lineFn, numFn, infoFn, linkFn)
    if not (lineFn and numFn and infoFn) then return end
    local okL, profName, skill = pcall(lineFn)
    skill = tonumber(skill)
    if not okL or not profName or profName == "UNKNOWN" or not skill or skill < 1 then return end
    local okN, n = pcall(numFn)
    for i = 1, (okN and tonumber(n)) or 0 do
      local okI, name, kind = pcall(infoFn, i)
      local color = okI and FT_DIFFICULTY[kind or ""]
      if color and name then
        local outId = 0
        if linkFn then
          local okLk, lk = pcall(linkFn, i)
          if okLk then outId = ftGdItemIdFromLink(lk) end
        end
        if ftGdChanged("s:" .. profName .. ":" .. name, skill .. ":" .. color) then
          ftGdPush("skillObs", { now, ftGdClean(profName), skill, outId, color, ftGdClean(name) })
        end
      end
    end
  end
  readLegacy(GetTradeSkillLine, GetNumTradeSkills, function(i)
    local name, kind = GetTradeSkillInfo(i)
    return name, kind
  end, GetTradeSkillItemLink)
  readLegacy(GetCraftDisplaySkillLine, GetNumCrafts, function(i)
    local name, _, kind = GetCraftInfo(i)
    return name, kind
  end, nil)
end

local function ftReadTrainerWindow()
  if not ftSharing() or not GetNumTrainerServices or not GetTrainerServiceInfo then return end
  local now = time()
  local okN, n = pcall(GetNumTrainerServices)
  for i = 1, (okN and tonumber(n)) or 0 do
    local okI, name, _, category = pcall(GetTrainerServiceInfo, i)
    if okI and name and category ~= "header" then
      local okR, skillName, skillRank = false, nil, nil
      if GetTrainerServiceSkillReq then okR, skillName, skillRank = pcall(GetTrainerServiceSkillReq, i) end
      local okC, cost = false, 0
      if GetTrainerServiceCost then okC, cost = pcall(GetTrainerServiceCost, i) end
      cost = (okC and tonumber(cost)) or 0
      skillRank = tonumber(skillRank)
      -- Only profession recipes (they carry a profession skill requirement); class spells are skipped
      if okR and skillName and skillName ~= "" and skillRank then
        if ftGdChanged("t:" .. skillName .. ":" .. name, skillRank .. ":" .. cost) then
          ftGdPush("trainerObs", { now, ftGdClean(skillName), skillRank, cost, ftGdClean(name) })
        end
      end
    end
  end
end

local function ftReadVendorWindow()
  if not ftSharing() or not GetMerchantNumItems or not GetMerchantItemInfo then return end
  local now = time()
  local okN, n = pcall(GetMerchantNumItems)
  for i = 1, (okN and tonumber(n)) or 0 do
    local okI, _, _, price, stack, numAvailable = pcall(GetMerchantItemInfo, i)
    local itemId = nil
    if GetMerchantItemID then
      local okId, id = pcall(GetMerchantItemID, i)
      if okId then itemId = id end
    end
    if not itemId and GetMerchantItemLink then
      local okLk, lk = pcall(GetMerchantItemLink, i)
      if okLk then itemId = ftGdItemIdFromLink(lk) end
    end
    -- Skip items that cost tokens/items/currency instead of (or as well as) gold
    local extra = 0
    if GetMerchantItemCostInfo then
      local okX, x = pcall(GetMerchantItemCostInfo, i)
      extra = (okX and tonumber(x)) or 0
    end
    price, stack, numAvailable = tonumber(price), tonumber(stack), tonumber(numAvailable)
    if okI and itemId and itemId > 0 and price and price > 0 and extra == 0 then
      stack = (stack and stack > 0) and stack or 1
      local limited = (numAvailable and numAvailable >= 0) and 1 or 0
      if ftGdChanged("v:" .. itemId, price .. ":" .. stack .. ":" .. limited) then
        ftGdPush("vendorObs", { now, itemId, price, stack, limited })
      end
    end
  end
end

-- Vendor sales ("vendor rate"): items you sell to a vendor, confirmed by the gold you receive.
-- Row: { ts, itemId, qty, unit sell price in copper }. Only right-click selling with a vendor open is seen.
-- Not logged while shareDataReconfirm is set (players migrated from the old checkboxes who haven't seen
-- the new summary yet), because vendor sales are new in alpha.63.
local ftMerchantOpen, ftLastMoney = false, nil
local ftVendorPending = {}
local ftLastSellKey, ftLastSellAt = nil, 0

local function ftNoteVendorSale(bag, slot)
  if not ftMerchantOpen or not ftSharing() or ForeverTickerDB.shareDataReconfirm then return end
  bag, slot = tonumber(bag), tonumber(slot)
  if not bag or not slot then return end
  -- Some clients route the global UseContainerItem through C_Container: count one click once
  local key, now = bag .. ":" .. slot, GetTime()
  if key == ftLastSellKey and (now - ftLastSellAt) < 0.2 then return end
  ftLastSellKey, ftLastSellAt = key, now

  local itemId, qty, noValue
  if C_Container and C_Container.GetContainerItemInfo then
    local ok, info = pcall(C_Container.GetContainerItemInfo, bag, slot)
    if ok and type(info) == "table" then itemId, qty, noValue = info.itemID, info.stackCount, info.hasNoValue end
  elseif GetContainerItemInfo then
    local ok, _, c, _, _, _, _, _, _, nv, id = pcall(GetContainerItemInfo, bag, slot)
    if ok then itemId, qty, noValue = id, c, nv end
  end
  itemId, qty = tonumber(itemId), tonumber(qty)
  if not itemId or itemId <= 0 or not qty or qty <= 0 or noValue then return end
  local unit = tonumber((select(11, GetItemInfo(itemId))))
  if not unit or unit <= 0 then return end
  table.insert(ftVendorPending, { at = now, ts = time(), itemId = itemId, qty = qty, total = unit * qty, unit = unit })
end

-- Gold went up while sales were pending: record the sales it pays for (oldest first)
local function ftConfirmVendorSales()
  local money = GetMoney and GetMoney() or 0
  local gained = money - (ftLastMoney or money)
  ftLastMoney = money
  if #ftVendorPending == 0 then return end
  local now = GetTime()
  local keep = {}
  for _, p in ipairs(ftVendorPending) do
    if gained >= p.total and gained > 0 then
      gained = gained - p.total
      ftGdPush("vendorSales", { p.ts, p.itemId, p.qty, p.unit })
    elseif now - p.at < 5 then
      table.insert(keep, p)
    end
  end
  ftVendorPending = keep
end

local function installVendorSaleLogger()
  if _G._ftVendorSaleInstalled then return end
  _G._ftVendorSaleInstalled = true
  if C_Container and C_Container.UseContainerItem then hooksecurefunc(C_Container, "UseContainerItem", ftNoteVendorSale) end
  if UseContainerItem then hooksecurefunc("UseContainerItem", ftNoteVendorSale) end
  local f = CreateFrame("Frame")
  for _, ev in ipairs({ "MERCHANT_SHOW", "MERCHANT_CLOSED", "PLAYER_MONEY" }) do pcall(f.RegisterEvent, f, ev) end
  f:SetScript("OnEvent", function(_, event)
    if event == "MERCHANT_SHOW" then
      ftMerchantOpen, ftLastMoney, ftVendorPending = true, GetMoney and GetMoney() or 0, {}
    elseif event == "MERCHANT_CLOSED" then
      ftMerchantOpen = false
    elseif event == "PLAYER_MONEY" then
      pcall(ftConfirmVendorSales)
    end
  end)
end

local function installGameDataLogger()
  if _G._ftGdLoggerInstalled then return end
  _G._ftGdLoggerInstalled = true
  local f = CreateFrame("Frame")
  for _, ev in ipairs({ "TRADE_SKILL_SHOW", "TRADE_SKILL_LIST_UPDATE", "TRADE_SKILL_UPDATE", "CRAFT_SHOW",
      "CRAFT_UPDATE", "SKILL_LINES_CHANGED", "TRAINER_SHOW", "TRAINER_UPDATE", "MERCHANT_SHOW", "MERCHANT_UPDATE" }) do
    pcall(f.RegisterEvent, f, ev)
  end
  local pending = {}
  local function later(key, fn)
    -- windows fire several update events in a row; read once, shortly after the last one
    if pending[key] then return end
    pending[key] = true
    C_Timer.After(0.75, function()
      pending[key] = nil
      pcall(fn)
    end)
  end
  f:SetScript("OnEvent", function(_, event)
    if not ftSharing() then return end
    if event:find("^TRADE_SKILL") or event:find("^CRAFT") or event == "SKILL_LINES_CHANGED" then
      later("prof", ftReadProfessionWindow)
    elseif event:find("^TRAINER") then
      later("trainer", ftReadTrainerWindow)
    elseif event:find("^MERCHANT") then
      later("vendor", ftReadVendorWindow)
    end
  end)
end

-- Dark UI helpers
function styleDarkFrame(f, w, h, title)
  f:SetSize(w, h)
  f:SetPoint("CENTER")
  f:SetMovable(true)
  f:EnableMouse(true)
  f:RegisterForDrag("LeftButton")
  f:SetScript("OnDragStart", f.StartMoving)
  f:SetScript("OnDragStop", f.StopMovingOrSizing)
  f:SetBackdrop({
    bgFile = "Interface\\Buttons\\WHITE8x8",
    edgeFile = "Interface\\Buttons\\WHITE8x8",
    edgeSize = 1,
  })
  f:SetBackdropColor(0.043, 0.071, 0.125, 0.98)
  f:SetBackdropBorderColor(0.165, 0.235, 0.361, 1)

  local hdr = CreateFrame("Frame", nil, f, "BackdropTemplate")
  hdr:SetPoint("TOPLEFT", 1, -1)
  hdr:SetPoint("TOPRIGHT", -1, -1)
  hdr:SetHeight(30)
  hdr:SetBackdrop({ bgFile = "Interface\\Buttons\\WHITE8x8" })
  hdr:SetBackdropColor(0.071, 0.110, 0.188, 1)

  local lbl = hdr:CreateFontString(nil, "OVERLAY", "GameFontNormal")
  lbl:SetPoint("LEFT", 12, 0)
  lbl:SetText("|cfff59e0bForever|r|cff38bdf8Ticker|r  |cff94a3b8" .. (title or "") .. "|r")

  local closeBtn = CreateFrame("Button", nil, hdr, "BackdropTemplate")
  closeBtn:SetSize(22, 22)
  closeBtn:SetPoint("RIGHT", -4, 0)
  closeBtn:SetBackdrop({ bgFile = "Interface\\Buttons\\WHITE8x8", edgeFile = "Interface\\Buttons\\WHITE8x8", edgeSize = 1 })
  closeBtn:SetBackdropColor(0.14, 0.19, 0.30, 1)
  closeBtn:SetBackdropBorderColor(0.28, 0.38, 0.54, 1)
  local xTxt = closeBtn:CreateFontString(nil, "OVERLAY", "GameFontNormalSmall")
  xTxt:SetAllPoints()
  xTxt:SetText("|cffe2e8f0X|r")
  closeBtn:SetScript("OnEnter", function(self) self:SetBackdropColor(0.75, 0.18, 0.18, 1) end)
  closeBtn:SetScript("OnLeave", function(self) self:SetBackdropColor(0.14, 0.19, 0.30, 1) end)
  closeBtn:SetScript("OnClick", function() f:Hide() end)

  return f
end

-- One-time prompt: the single sharing switch, in plain English. Shown to new players and, once, to everyone
-- who used the old four checkboxes (alpha.63 merged them and added vendor sales).
local function showSharingPrompt()
  local db = ForeverTickerDB
  if db.sharePromptV2Seen then return end
  db.sharePromptV2Seen = true
  local wf = CreateFrame("Frame", "ForeverTickerWelcomeFrame", UIParent, "BackdropTemplate")
  wf:SetFrameStrata("DIALOG")
  wf:SetFrameLevel(125)
  styleDarkFrame(wf, 520, 360, "Help build a live WoW Forever market")
  tinsert(UISpecialFrames, "ForeverTickerWelcomeFrame")

  local body = wf:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
  body:SetPoint("TOPLEFT", 16, -42)
  body:SetWidth(488)
  body:SetJustifyH("LEFT")
  body:SetText(
    "|cfff59e0bFree  •  No ads  •  No accounts  •  Off unless you say yes|r\n\n"
    .. "One switch shares what you see in game, anonymously, so prices update like a live stock ticker instead of once an hour:\n\n"
    .. "|cff38bdf8•|r |cffe2e8f0AH prices you scan|r  → live prices between Blizzard's hourly snapshots\n"
    .. "|cff38bdf8•|r |cffe2e8f0Your AH buys & sales|r  → real sale prices and how fast items sell\n"
    .. "|cff38bdf8•|r |cffe2e8f0Items you sell to vendors|r  → a \"vendor rate\": how much of each item leaves the game\n"
    .. "|cff38bdf8•|r |cffe2e8f0Disenchant results|r  → real WoW Forever disenchant odds\n"
    .. "|cff38bdf8•|r |cffe2e8f0Recipe colors, trainer & vendor lists|r  → accurate leveling guides and costs\n\n"
    .. "Each entry is just an item or recipe, a number (price, quantity, skill) and the time.\n"
    .. "|cfff87171Never shared:|r character, guild or account names, BattleTag, your gold, chat, location, or your IP.\n\n"
    .. "Every field, and why: |cff38bdf8foreverticker.com/transparency|r   •   Change anytime in |cff38bdf8/ft|r"
  )

  local yesBtn = CreateFrame("Button", nil, wf, "UIPanelButtonTemplate")
  yesBtn:SetSize(235, 26)
  yesBtn:SetPoint("BOTTOMLEFT", 16, 16)
  yesBtn:SetText("Yes, share anonymously")
  yesBtn:SetScript("OnClick", function()
    ftSetSharing(true)
    wf:Hide()
    print("|cff4ade80ForeverTicker:|r Anonymous sharing ON. Thank you! Turn it off anytime in /ft.")
  end)

  local noBtn = CreateFrame("Button", nil, wf, "UIPanelButtonTemplate")
  noBtn:SetSize(235, 26)
  noBtn:SetPoint("BOTTOMRIGHT", -16, 16)
  noBtn:SetText("No, keep everything local")
  noBtn:SetScript("OnClick", function()
    ftSetSharing(false)
    wf:Hide()
    print("|cff94a3b8ForeverTicker:|r Sharing OFF. Nothing leaves your PC. You can turn it on anytime in /ft.")
  end)
  -- Closing with X / Escape changes nothing. Players migrated with sharing on keep sharing what they agreed to
  -- before; vendor sales (new) stay off for them until they press Yes here or toggle the switch in /ft.
end

local settingsFrame, guideFrame
local selectedProf = "Alchemy"
local guideMode = "cheapest"

local function buildGuideWindow()
  if guideFrame then return guideFrame end
  local f = CreateFrame("Frame", "ForeverTickerGuideFrame", UIParent, "BackdropTemplate")
  f:SetFrameStrata("DIALOG")
  f:SetFrameLevel(110)
  styleDarkFrame(f, 680, 420, "1–300 Leveling Guide")
  f:Hide()
  tinsert(UISpecialFrames, "ForeverTickerGuideFrame")

  local summary = f:CreateFontString(nil, "OVERLAY", "GameFontHighlight")
  summary:SetPoint("TOPLEFT", 14, -38)
  summary:SetWidth(420)
  summary:SetJustifyH("LEFT")

  local refreshGuide -- defined below; the mode and profession buttons call it
  local modeBtn = CreateFrame("Button", nil, f, "UIPanelButtonTemplate")
  modeBtn:SetSize(165, 22)
  modeBtn:SetPoint("TOPRIGHT", -14, -36)
  modeBtn:SetText("Mode: Cheapest Mats")
  modeBtn:SetScript("OnClick", function(self)
    if guideMode == "cheapest" then
      guideMode = "smart"
      self:SetText("Mode: Smart Profit/DE")
    else
      guideMode = "cheapest"
      self:SetText("Mode: Cheapest Mats")
    end
    refreshGuide()
  end)

  local profButtons = {}
  local scroll = CreateFrame("ScrollFrame", nil, f, "UIPanelScrollFrameTemplate")
  scroll:SetPoint("TOPLEFT", 14, -100)
  scroll:SetPoint("BOTTOMRIGHT", -30, 14)

  local content = CreateFrame("Frame", nil, scroll)
  content:SetSize(620, 450)
  scroll:SetScrollChild(content)

  local rows = {}
  refreshGuide = function()
    for _, btn in ipairs(profButtons) do
      local active = (btn.profName == selectedProf)
      btn:SetBackdropColor(active and 0.14 or 0.071, active and 0.25 or 0.110, active and 0.38 or 0.188, 1)
      btn:SetBackdropBorderColor(active and 0.961 or 0.165, active and 0.620 or 0.235, active and 0.043 or 0.361, 1)
    end
    for _, fs in ipairs(rows) do fs:SetText(""); fs:Hide() end

    local tbl = (guideMode == "smart" and ForeverTickerData and ForeverTickerData.leveling_smart)
  or (ForeverTickerData and ForeverTickerData.leveling)
local lvlData = tbl and tbl[selectedProf]
    if not lvlData then
      summary:SetText("|cff94a3b8No leveling route for " .. selectedProf .. " yet. Run the ForeverTicker app to sync prices, then /reload.|r")
      content:SetHeight(100)
      return
    end
    local modeTag = (guideMode == "smart") and "Smart Profit / DE" or "Cheapest Mats"
    if guideMode == "smart" then
      local rawC = tonumber(lvlData.raw_c) or tonumber(lvlData.total_c) or 0
      local recC = tonumber(lvlData.rec_c) or 0
      local netC = tonumber(lvlData.total_c) or 0
      local roiP = tonumber(lvlData.roi_pct) or 0
      local netStr = (netC < 0) and ("|cff4ade80+" .. fmtGold(-netC) .. " profit|r") or fmtGold(netC)
      local riskStr = ""
      if netC < 0 then
        local rCol = (roiP < 15) and "|cfffbbf24" or "|cff4ade80"
        riskStr = string.format(" %s(%+.1f%% ROI%s)|r", rCol, roiP, (roiP < 15) and " Thin" or "")
      elseif rawC > 0 then
        riskStr = string.format(" |cff38bdf8(%.0f%% rec)|r", (recC / rawC) * 100)
      end
      summary:SetText(string.format("|cfff59e0b%s|r |cff38bdf8[Smart]|r • Buy-In: %s  |  Net: %s%s\n|cff64748bEst. Recovery: %s  •  Cooldown crafts excluded  •  Prices %s|r",
        selectedProf, fmtGold(rawC), netStr, riskStr, fmtGold(recC), fmtAge(ForeverTickerData and ForeverTickerData.updated)))
    else
      summary:SetText(string.format("|cfff59e0b%s|r |cff38bdf8[%s]|r  •  Buy-In: %s\n|cff64748bMaterial cost only  •  Cooldown crafts excluded  •  Prices %s|r",
        selectedProf, modeTag, fmtGold(lvlData.total_c or 0), fmtAge(ForeverTickerData and ForeverTickerData.updated)))
    end

    local y = -2
    for idx, b in ipairs(lvlData.brackets or {}) do
      local sFrom, sTo, rName, craftsCnt, pSrc, costC, recC, recTag, rawBC = b[1], b[2], b[3], b[4], b[5], b[6], b[7], b[8], b[9]
      local fs = rows[idx]
      if not fs then
        fs = content:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
        fs:SetWidth(608)
        fs:SetJustifyH("LEFT")
        rows[idx] = fs
      end
      fs:ClearAllPoints()
      fs:SetPoint("TOPLEFT", 2, y)
      if guideMode == "smart" then
        local bBuy = rawBC or costC or 0
        local netDisp = (costC and costC < 0) and ("|cff4ade80+" .. fmtGold(-costC) .. "|r") or fmtGold(costC or 0)
        local recStr = (recC and recC > 0) and string.format(" |cff4ade80(-%s %s)|r", fmtGold(recC), recTag or "") or ""
        fs:SetText(string.format("|cff38bdf8[%3d–%3d]|r |cffffffff%s|r |cff94a3b8(%dx)|r  Buy-In: %s -> %s%s",
          sFrom, sTo, rName, craftsCnt, fmtGold(bBuy), netDisp, recStr))
      else
        fs:SetText(string.format("|cff38bdf8[%3d–%3d]|r |cffffffff%s|r  |cff94a3b8(%dx • %s)|r  —  %s",
          sFrom, sTo, rName, craftsCnt, pSrc, fmtGold(costC or 0)))
      end
      fs:Show()
      y = y - 20
    end
    content:SetHeight(math.max(100, -y + 16))
    scroll:SetVerticalScroll(0)
  end

  local shortLabels = { Blacksmithing = "BS", Enchanting = "Ench", Engineering = "Eng", Leatherworking = "LW" }
  for idx, prof in ipairs(PROF_ORDER) do
    local pBtn = CreateFrame("Button", nil, f, "BackdropTemplate")
    pBtn:SetSize(78, 22)
    pBtn:SetPoint("TOPLEFT", 14 + ((idx - 1) * 81), -70)
    pBtn:SetBackdrop({ bgFile = "Interface\\Buttons\\WHITE8x8", edgeFile = "Interface\\Buttons\\WHITE8x8", edgeSize = 1 })
    local tLbl = pBtn:CreateFontString(nil, "OVERLAY", "GameFontNormalSmall")
    tLbl:SetAllPoints()
    tLbl:SetText(shortLabels[prof] or prof)
    pBtn.profName = prof
    pBtn:SetScript("OnClick", function() selectedProf = prof; refreshGuide() end)
    profButtons[idx] = pBtn
  end

  f.RefreshGuide = refreshGuide
  guideFrame = f
  return f
end

-- Clean Settings Window (/ft) with grouped sections
local function buildSettingsFrame()
  if settingsFrame then return settingsFrame end
  local f = CreateFrame("Frame", "ForeverTickerSettingsFrame", UIParent, "BackdropTemplate")
  f:SetFrameStrata("DIALOG")
  f:SetFrameLevel(100)
  styleDarkFrame(f, 590, 460, "Settings")
  f:Hide()
  tinsert(UISpecialFrames, "ForeverTickerSettingsFrame")

  local guideBtn = CreateFrame("Button", nil, f, "UIPanelButtonTemplate")
  guideBtn:SetSize(115, 22)
  guideBtn:SetPoint("TOPRIGHT", -14, -36)
  guideBtn:SetText("Leveling Guide")
  guideBtn:SetScript("OnClick", function()
    local gf = buildGuideWindow()
    gf:Show()
    gf.RefreshGuide()
  end)

  local scanBtn = CreateFrame("Button", nil, f, "UIPanelButtonTemplate")
  scanBtn:SetSize(105, 22)
  scanBtn:SetPoint("RIGHT", guideBtn, "LEFT", -8, 0)
  scanBtn:SetText("Scan AH Now")
  scanBtn:SetScript("OnClick", startLocalScan)

  local scroll = CreateFrame("ScrollFrame", nil, f, "UIPanelScrollFrameTemplate")
  scroll:SetPoint("TOPLEFT", 14, -66)
  scroll:SetPoint("BOTTOMRIGHT", -30, 14)

  local child = CreateFrame("Frame", nil, scroll)
  child:SetSize(535, 1050)
  scroll:SetScrollChild(child)

  local y = -2
  -- Status first: is my data fresh, which realm, is sharing on
  local statusFs = child:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
  statusFs:SetPoint("TOPLEFT", 4, y)
  statusFs:SetWidth(520)
  statusFs:SetJustifyH("LEFT")
  y = y - 78

  local function addSectionHeader(title)
    local h = child:CreateFontString(nil, "OVERLAY", "GameFontNormal")
    h:SetPoint("TOPLEFT", 2, y)
    h:SetText("|cfff59e0b" .. title .. "|r")
    y = y - 22
  end

  local function addCheckbox(x, rowY, labelText, getter, setter)
    local cb = CreateFrame("CheckButton", nil, child, "UICheckButtonTemplate")
    cb:SetPoint("TOPLEFT", x, rowY)
    cb:SetSize(20, 20)
    cb:SetChecked(getter())
    local fs = child:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
    fs:SetPoint("LEFT", cb, "RIGHT", 4, 0)
    fs:SetText(labelText)
    cb:SetScript("OnClick", function(self) setter(self:GetChecked() and true or false) end)
    return cb
  end

  -- Group 0: Community sharing (explicit opt-in)
  addSectionHeader("Community Sharing (optional, anonymous)")
  shareScanCbRef = addCheckbox(0, y, "Share anonymous market & game data (one switch for everything)", ftSharing, function(v)
    ftSetSharing(v)
    print(v and "|cff4ade80ForeverTicker:|r Anonymous sharing ON." or "|cff94a3b8ForeverTicker:|r Sharing OFF. Anything waiting to upload was deleted.")
  end)
  y = y - 22
  local privNote = child:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
  privNote:SetPoint("TOPLEFT", 4, y)
  privNote:SetWidth(520)
  privNote:SetJustifyH("LEFT")
  privNote:SetText("Shares: AH prices you scan, your AH buys & sales, disenchant results, items you sell to vendors, and recipe colors / trainer / vendor lists you open. "
    .. "|cfff87171Never:|r names, guild, account, BattleTag, gold, chat, location or IP. "
    .. "Full plain-English list: |cff38bdf8foreverticker.com/transparency|r. Turning it off deletes anything not yet uploaded.")
  y = y - 48

  -- Group 1: Loss-Prevention Fail-Safes
  addSectionHeader("Loss Guard (stops you posting at a loss)")
  addCheckbox(0, y, "Block AH listings below the floor", function() return ForeverTickerDB.failSafeEnabled end, function(v) ForeverTickerDB.failSafeEnabled = v end)
  addCheckbox(275, y, "Floor = vendor sell price", function() return ForeverTickerDB.blockBelowVendor end, function(v) ForeverTickerDB.blockBelowVendor = v end)
  y = y - 22
  addCheckbox(0, y, "Floor = craft cost (crafted items)", function() return ForeverTickerDB.blockBelowCost end, function(v) ForeverTickerDB.blockBelowCost = v end)
  local lgNote = child:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
  lgNote:SetPoint("TOPLEFT", 275, y - 3)
  lgNote:SetWidth(250)
  lgNote:SetJustifyH("LEFT")
  lgNote:SetText("|cff94a3b8Hold Shift while posting to override once.|r")
  y = y - 28

  -- Group 2: Tooltip Behavior & Display
  addSectionHeader("Tooltip Behavior")
  addCheckbox(0, y, "Keep tooltips short (Shift shows the rest)", function() return ForeverTickerDB.shiftExpand end, function(v) ForeverTickerDB.shiftExpand = v end)
  addCheckbox(275, y, "Multiply prices by stack size", function() return ForeverTickerDB.stackScale end, function(v) ForeverTickerDB.stackScale = v end)
  y = y - 22
  addCheckbox(0, y, "Show minimap gavel button", function() return not (ForeverTickerDB.minimap and ForeverTickerDB.minimap.hidden) end, function(v)
    ForeverTickerDB.minimap.hidden = not v
    if ForeverTickerMinimapBtn then ForeverTickerMinimapBtn:SetShown(v) end
  end)
  y = y - 28

  -- Group 3: Tooltip Lines, Custom Labels & Plain-English Notes
  addSectionHeader("Tooltip Lines (tick to show, click a name to rename, Enter to save)")
  local lineWidgets = {}
  for _, m in ipairs(METRIC_DEFS) do
    local cfg = getLineCfg(m.key)
    local cb = CreateFrame("CheckButton", nil, child, "UICheckButtonTemplate")
    cb:SetPoint("TOPLEFT", 0, y)
    cb:SetSize(20, 20)
    cb:SetChecked(cfg.enabled)

    local eb = CreateFrame("EditBox", nil, child, "InputBoxTemplate")
    eb:SetSize(125, 18)
    eb:SetPoint("LEFT", cb, "RIGHT", 4, 0)
    eb:SetAutoFocus(false)
    eb:SetText(cfg.label or m.defaultLabel)

    cb:SetScript("OnClick", function(self) ForeverTickerDB.lines[m.key].enabled = self:GetChecked() and true or false end)
    eb:SetScript("OnEnterPressed", function(self)
      local v = strtrim(self:GetText())
      ForeverTickerDB.lines[m.key].label = (v ~= "" and v) or m.defaultLabel
      self:ClearFocus()
    end)

    local note = child:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
    note:SetPoint("LEFT", eb, "RIGHT", 8, 0)
    note:SetWidth(365)
    note:SetJustifyH("LEFT")
    note:SetText((m.shiftOnly and "|cfffbbf24[Shift]|r " or "") .. "|cff94a3b8" .. m.note .. "|r")
    lineWidgets[#lineWidgets + 1] = { def = m, cb = cb, eb = eb }

    y = y - 38
  end

  local resetBtn = CreateFrame("Button", nil, child, "UIPanelButtonTemplate")
  resetBtn:SetSize(200, 22)
  resetBtn:SetPoint("TOPLEFT", 0, y - 2)
  resetBtn:SetText("Reset tooltip lines to default")
  resetBtn:SetScript("OnClick", function()
    for _, w in ipairs(lineWidgets) do
      ForeverTickerDB.lines[w.def.key] = { enabled = w.def.defaultOn, label = w.def.defaultLabel }
      w.cb:SetChecked(w.def.defaultOn)
      w.eb:SetText(w.def.defaultLabel)
    end
    print("|cff38bdf8ForeverTicker:|r Tooltip lines reset to default.")
  end)
  y = y - 34
  child:SetHeight(-y + 10)

  ForeverTicker_RefreshUI = function()
    if shareScanCbRef then shareScanCbRef:SetChecked(ftSharing()) end
    local d = ForeverTickerData
    local ls = ForeverTickerDB.localScan or { ts = 0, items = {} }
    local lCnt = 0
    for _ in pairs(ls.items or {}) do lCnt = lCnt + 1 end
    local updated = d and tonumber(d.updated) or 0
    local dataLine
    if updated <= 0 then
      dataLine = "|cfff87171No synced prices yet.|r Run the ForeverTicker app (or download the addon zip from |cff38bdf8foreverticker.com|r), then /reload."
    elseif time() - updated > DATA_STALE_S then
      dataLine = string.format("Prices for |cffe2e8f0%s|r were last updated |cfffbbf24%s|r. Make sure the ForeverTicker app is running, then /reload.",
        d.house_name or "your realm", fmtAge(updated))
    else
      dataLine = string.format("Prices for |cffe2e8f0%s|r updated |cff4ade80%s|r.", d.house_name or "your realm", fmtAge(updated))
    end
    local queued, ce = 0, ForeverTickerDB.crowdExport or {}
    for _, k in ipairs({ "trades", "disenchants", "skillObs", "trainerObs", "vendorObs", "vendorSales" }) do
      queued = queued + ((type(ce[k]) == "table") and #ce[k] or 0)
    end
    statusFs:SetText(string.format(
      "|cfff59e0bStatus|r\n%s\nYour own AH scan: %s\nSharing: %s%s\n|cff64748b/ft help for commands|r",
      dataLine,
      (ls.ts or 0) > 0 and string.format("|cff38bdf8%d items|r, %s", lCnt, fmtAge(ls.ts)) or "|cff94a3b8none yet (open the AH and press Scan AH Now)|r",
      ftSharing() and "|cff4ade80On (anonymous)|r" or "|cff94a3b8Off (nothing leaves your PC)|r",
      (ftSharing() and queued > 0) and string.format("  •  %d waiting for the app to upload", queued) or ""
    ))
  end

  ForeverTicker_RefreshUI()
  settingsFrame = f
  return f
end

-- Attach ForeverTicker tab into AuctionHouseFrame (Auctionator / TSM pattern)
local ahTabBtn
local ahHooked = false

local function getLastAHTab()
  if AuctionHouseFrame and type(AuctionHouseFrame.Tabs) == "table" and #AuctionHouseFrame.Tabs > 0 then
    local last = nil
    for _, t in ipairs(AuctionHouseFrame.Tabs) do
      if t and t ~= ahTabBtn and t:IsShown() then
        last = t
      end
    end
    if last then return last end
  end
  local best, bestRight = nil, -999999
  for i = 1, 15 do
    local t = _G["AuctionHouseFrameTab" .. i]
    if t and t ~= ahTabBtn and t:IsShown() then
      local r = t:GetRight()
      if r and r > bestRight then
        bestRight = r
        best = t
      end
    end
  end
  return best
end

local function positionAHTab()
  if not ahTabBtn or not AuctionHouseFrame then return end
  local anchor = getLastAHTab()
  ahTabBtn:ClearAllPoints()
  if anchor then
    ahTabBtn:SetPoint("LEFT", anchor, "RIGHT", 3, 0)
  else
    ahTabBtn:SetPoint("TOPLEFT", AuctionHouseFrame, "BOTTOMLEFT", 15, 2)
  end
  if PanelTemplates_TabResize then
    pcall(PanelTemplates_TabResize, ahTabBtn, 0)
  end
  if PanelTemplates_DeselectTab then
    pcall(PanelTemplates_DeselectTab, ahTabBtn)
  end
  ahTabBtn:Show()
end

local function attachAuctionHouseTab()
  if not AuctionHouseFrame then return end

  if not ahTabBtn then
    local tabIdx = (type(AuctionHouseFrame.Tabs) == "table" and (#AuctionHouseFrame.Tabs + 1)) or 5
    local ok, tab = pcall(CreateFrame, "Button", "AuctionHouseFrameTab" .. tabIdx, AuctionHouseFrame, "AuctionHouseFrameTabTemplate")
    if not ok or not tab or not tab.SetText then
      tab = CreateFrame("Button", "ForeverTickerAHTab", AuctionHouseFrame, "PanelTabButtonTemplate")
      if not tab or not tab.SetText then
        tab = CreateFrame("Button", "ForeverTickerAHTab", AuctionHouseFrame, "UIPanelButtonTemplate")
        tab:SetSize(102, 24)
      end
    end
    tab:SetID(tabIdx)
    tab:SetText("ForeverTicker")
    tab:SetFrameStrata("HIGH")
    tab:SetScript("OnClick", function()
      local sf = buildSettingsFrame()
      if ForeverTicker_RefreshUI then ForeverTicker_RefreshUI() end
      if sf:IsShown() then sf:Hide() else sf:Show() end
      positionAHTab()
    end)
    ahTabBtn = tab
  end

  if not ahHooked then
    ahHooked = true
    AuctionHouseFrame:HookScript("OnShow", function()
      ahIsOpen = true
      C_Timer.After(0, positionAHTab)
      if ForeverTicker_RefreshUI then ForeverTicker_RefreshUI() end
    end)
    AuctionHouseFrame:HookScript("OnHide", function()
      ahIsOpen = false
      if ahTabBtn then ahTabBtn:Hide() end
      if ForeverTicker_RefreshUI then ForeverTicker_RefreshUI() end
    end)
    if AuctionHouseFrame.SetDisplayMode then
      hooksecurefunc(AuctionHouseFrame, "SetDisplayMode", function()
        C_Timer.After(0, positionAHTab)
      end)
    end
    if PanelTemplates_SetTab then
      hooksecurefunc("PanelTemplates_SetTab", function(frame)
        if frame == AuctionHouseFrame then
          C_Timer.After(0, positionAHTab)
        end
      end)
    end
  end

  if AuctionHouseFrame:IsShown() then
    C_Timer.After(0, positionAHTab)
  end
end

-- Classic-style Auction House (AuctionFrame): no tab system to join, so add a small button instead
local classicAHBtn
local function attachClassicAHButton()
  if classicAHBtn or not AuctionFrame then return end
  local b = CreateFrame("Button", "ForeverTickerClassicAHButton", AuctionFrame, "UIPanelButtonTemplate")
  b:SetSize(120, 22)
  b:SetPoint("TOPRIGHT", AuctionFrame, "TOPRIGHT", -34, -14)
  b:SetText("ForeverTicker")
  b:SetScript("OnClick", function()
    local sf = buildSettingsFrame()
    if ForeverTicker_RefreshUI then ForeverTicker_RefreshUI() end
    if sf:IsShown() then sf:Hide() else sf:Show() end
  end)
  b:SetScript("OnEnter", function(self)
    GameTooltip:SetOwner(self, "ANCHOR_BOTTOM")
    GameTooltip:AddLine("ForeverTicker")
    GameTooltip:AddLine("|cff94a3b8Click: settings & Scan AH Now|r")
    GameTooltip:Show()
  end)
  b:SetScript("OnLeave", function() GameTooltip:Hide() end)
  classicAHBtn = b
end

-- Minimap button
local function buildMinimapButton()
  if ForeverTickerMinimapBtn then return end
  local btn = CreateFrame("Button", "ForeverTickerMinimapBtn", Minimap)
  btn:SetSize(32, 32)
  btn:SetFrameStrata("MEDIUM")
  btn:RegisterForClicks("LeftButtonUp", "RightButtonUp")
  btn:RegisterForDrag("LeftButton")

  local icon = btn:CreateTexture(nil, "ARTWORK")
  icon:SetAllPoints()
  icon:SetTexture("Interface\\AddOns\\ForeverTicker\\icon.tga")

  local border = btn:CreateTexture(nil, "OVERLAY")
  border:SetTexture("Interface\\Minimap\\MiniMap-TrackingBorder")
  border:SetSize(54, 54)
  border:SetPoint("TOPLEFT")

  local function updatePos()
    local ang = math.rad((ForeverTickerDB.minimap and ForeverTickerDB.minimap.angle) or 215)
    btn:ClearAllPoints()
    btn:SetPoint("CENTER", Minimap, "CENTER", math.cos(ang) * 80, math.sin(ang) * 80)
  end

  btn:SetScript("OnDragStart", function(self) self._dragging = true end)
  btn:SetScript("OnDragStop", function(self) self._dragging = false end)
  btn:SetScript("OnUpdate", function(self)
    if not self._dragging then return end
    local mx, my = Minimap:GetCenter()
    local cx, cy = GetCursorPosition()
    local scale = Minimap:GetEffectiveScale()
    cx, cy = cx / scale, cy / scale
    ForeverTickerDB.minimap.angle = math.deg(math.atan2(cy - my, cx - mx))
    updatePos()
  end)

  btn:SetScript("OnClick", function(_, button)
    if button == "RightButton" then
      local gf = buildGuideWindow()
      if gf:IsShown() then gf:Hide() else gf:Show(); gf.RefreshGuide() end
    else
      local sf = buildSettingsFrame()
      if ForeverTicker_RefreshUI then ForeverTicker_RefreshUI() end
      if sf:IsShown() then sf:Hide() else sf:Show() end
    end
  end)

  btn:SetScript("OnEnter", function(self)
    GameTooltip:SetOwner(self, "ANCHOR_LEFT")
    GameTooltip:AddLine("|cfff59e0bForever|r|cff38bdf8Ticker|r")
    local d = ForeverTickerData
    local ls = ForeverTickerDB.localScan
    local upd = d and tonumber(d.updated) or 0
    local old = upd <= 0 or (time() - upd) > DATA_STALE_S
    GameTooltip:AddDoubleLine("Prices synced:", upd > 0 and fmtAge(upd) or "never", 0.75, 0.8, 0.85, old and 1 or 0.3, old and 0.75 or 0.85, old and 0.2 or 1)
    GameTooltip:AddDoubleLine("Local AH Scan:", fmtAge(ls and ls.ts), 0.75, 0.8, 0.85, 0.3, 0.9, 0.5)
    GameTooltip:AddLine(" ")
    GameTooltip:AddLine("|cff94a3b8Left-click: settings & status|r")
    GameTooltip:AddLine("|cff94a3b8Right-click: leveling guide|r")
    GameTooltip:AddLine("|cff94a3b8Drag: move this button|r")
    GameTooltip:Show()
  end)
  btn:SetScript("OnLeave", function() GameTooltip:Hide() end)

  btn:SetShown(not (ForeverTickerDB.minimap and ForeverTickerDB.minimap.hidden))
  updatePos()
end

SLASH_FOREVERTICKER1 = "/ft"
SLASH_FOREVERTICKER2 = "/foreverticker"
SlashCmdList["FOREVERTICKER"] = function(msg)
  msg = strtrim(string.lower(msg or ""))
  local cmd, arg = msg:match("^(%S*)%s*(.-)$")
  if cmd == "guide" then
    local gf = buildGuideWindow()
    gf:Show()
    gf.RefreshGuide()
  elseif cmd == "scan" then
    startLocalScan()
  elseif cmd == "share" and (arg == "on" or arg == "off") then
    ftSetSharing(arg == "on")
    print(arg == "on" and "|cff4ade80ForeverTicker:|r Anonymous sharing ON." or "|cff94a3b8ForeverTicker:|r Sharing OFF. Anything waiting to upload was deleted.")
  elseif cmd == "minimap" then
    ForeverTickerDB.minimap.hidden = not ForeverTickerDB.minimap.hidden
    if ForeverTickerMinimapBtn then ForeverTickerMinimapBtn:SetShown(not ForeverTickerDB.minimap.hidden) end
    print("|cff38bdf8ForeverTicker:|r Minimap button " .. (ForeverTickerDB.minimap.hidden and "hidden" or "shown") .. ".")
  elseif cmd == "help" or cmd == "?" then
    print("|cfff59e0bForeverTicker commands:|r")
    print("  |cff38bdf8/ft|r  settings & status")
    print("  |cff38bdf8/ft guide|r  1–300 leveling guide")
    print("  |cff38bdf8/ft scan|r  scan the open Auction House")
    print("  |cff38bdf8/ft share on||off|r  anonymous sharing")
    print("  |cff38bdf8/ft minimap|r  show/hide the minimap button")
  else
    if cmd ~= "" then print("|cfffbbf24ForeverTicker:|r Unknown command \"" .. cmd .. "\". Type /ft help.") end
    local sf = buildSettingsFrame()
    if ForeverTicker_RefreshUI then ForeverTicker_RefreshUI() end
    sf:Show()
  end
end

local evFrame = CreateFrame("Frame")
pcall(evFrame.RegisterEvent, evFrame, "ADDON_LOADED")
pcall(evFrame.RegisterEvent, evFrame, "AUCTION_HOUSE_SHOW")
pcall(evFrame.RegisterEvent, evFrame, "AUCTION_HOUSE_CLOSED")
pcall(evFrame.RegisterEvent, evFrame, "AUCTION_ITEM_LIST_UPDATE")
pcall(evFrame.RegisterEvent, evFrame, "REPLICATE_ITEM_LIST_UPDATE")
pcall(evFrame.RegisterEvent, evFrame, "COMMODITY_PURCHASE_SUCCEEDED")
pcall(evFrame.RegisterEvent, evFrame, "AUCTION_HOUSE_PURCHASE_COMPLETED")
pcall(evFrame.RegisterEvent, evFrame, "CHAT_MSG_SYSTEM")
pcall(evFrame.RegisterEvent, evFrame, "PLAYER_LOGIN")
evFrame:SetScript("OnEvent", function(_, event, arg1)
  if event == "ADDON_LOADED" and arg1 == "Blizzard_AuctionHouseUI" then
    attachAuctionHouseTab()
  elseif event == "ADDON_LOADED" and arg1 == ADDON_NAME then
    if ForeverTickerGuideFrame then ForeverTickerGuideFrame:Hide() end
    ftMigrateSharing()
    ftMigrateTooltipLayout()
    copyDefaults(ForeverTickerDB, DEFAULTS)
    hookTooltip(GameTooltip)
    hookTooltip(ItemRefTooltip)
    registerTooltipDataHook()
    if ForeverTickerDB.scanHistory and #ForeverTickerDB.scanHistory > 0 then
      local curItems = ForeverTickerDB.localScan and ForeverTickerDB.localScan.items
      if not curItems or not next(curItems) then
        local latestSnap = ForeverTickerDB.scanHistory[1]
        if latestSnap and latestSnap.items then
          ForeverTickerDB.localScan = { ts = latestSnap.ts or time(), items = latestSnap.items }
          local snapCount = 0
          for _ in pairs(latestSnap.items) do snapCount = snapCount + 1 end
          if snapCount > 0 and ((ForeverTickerDB.lastSuccessScan and ForeverTickerDB.lastSuccessScan.ts) or 0) < (latestSnap.ts or 0) then
            ForeverTickerDB.lastSuccessScan = { ts = latestSnap.ts or time(), count = snapCount }
          end
        end
      end
    end
    installLossGuardHooks()
    installCrowdTradeHooks()
    pcall(installDisenchantLogger)
    pcall(installGameDataLogger)
    pcall(installVendorSaleLogger)
    buildMinimapButton()
    if AuctionHouseFrame then
      AuctionHouseFrame:HookScript("OnShow", function()
        ahIsOpen = true
        attachAuctionHouseTab()
        if ForeverTicker_RefreshUI then ForeverTicker_RefreshUI() end
      end)
      AuctionHouseFrame:HookScript("OnHide", function()
        ahIsOpen = false
        if ahTabBtn then ahTabBtn:Hide() end
        if ForeverTicker_RefreshUI then ForeverTicker_RefreshUI() end
      end)
    end
  elseif event == "AUCTION_HOUSE_SHOW" then
    ahIsOpen = true
    installLossGuardHooks()
    attachAuctionHouseTab()
    pcall(attachClassicAHButton)
    if ForeverTicker_RefreshUI then ForeverTicker_RefreshUI() end
  elseif event == "AUCTION_HOUSE_CLOSED" then
    ahIsOpen = false
    if ahTabBtn then ahTabBtn:Hide() end
    if ForeverTicker_RefreshUI then ForeverTicker_RefreshUI() end
  elseif event == "PLAYER_LOGIN" then
    C_Timer.After(4, function() pcall(showSharingPrompt) end)
    if ForeverTickerDB.tooltipLayoutNotice then
      ForeverTickerDB.tooltipLayoutNotice = nil
      C_Timer.After(6, function()
        print("|cff38bdf8ForeverTicker:|r New tooltip: your scan, 7-day avg, craft cost, disenchant value and sell rate. Hold Shift for more. Change lines in /ft.")
      end)
    end
  elseif event == "CHAT_MSG_SYSTEM" and pendingBuy and pendingBuy.kind == "classic" then
    local won = ERR_AUCTION_WON_S and string.format(ERR_AUCTION_WON_S, "")
    if arg1 == ERR_AUCTION_BID_PLACED or (won and won ~= "" and type(arg1) == "string" and arg1:find(won:sub(1, 12), 1, true)) then
      if (time() - (pendingBuy.ts or 0)) <= 15 then
        queueAnonTrade("buy", pendingBuy.itemId, pendingBuy.qty, pendingBuy.gross, 0, pendingBuy.gross)
      end
      pendingBuy = nil
    end
  elseif (event == "COMMODITY_PURCHASE_SUCCEEDED" or event == "AUCTION_HOUSE_PURCHASE_COMPLETED") and pendingBuy and pendingBuy.kind ~= "classic" then
    if (time() - (pendingBuy.ts or 0)) <= 15 then
      queueAnonTrade("buy", pendingBuy.itemId, pendingBuy.qty, pendingBuy.gross, 0, pendingBuy.gross)
    end
    pendingBuy = nil
  elseif event == "REPLICATE_ITEM_LIST_UPDATE" and scanRunning then
    ingestReplicateItems()
    finishLocalScan()
  elseif event == "AUCTION_ITEM_LIST_UPDATE" and scanRunning then
    local batch = GetNumAuctionItems and GetNumAuctionItems("list") or 0
    for i = 1, batch do
      -- name, texture, count, quality, canUse, level, levelColHeader, minBid, minIncrement, buyoutPrice,
      -- bidAmount, highBidder, bidderFullName, owner, ownerFullName, saleStatus, itemId (names never read)
      local _, _, count, _, _, _, _, _, _, buyoutPrice, _, _, _, _, _, _, itemId = GetAuctionItemInfo("list", i)
      if itemId and itemId > 0 and buyoutPrice and buyoutPrice > 0 then
        local c = (count and count > 0) and count or 1
        recordPrice(itemId, buyoutPrice / c, c)
      end
    end
    if batch > 0 then finishLocalScan() end
  end
end)
