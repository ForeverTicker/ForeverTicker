-- ForeverTicker Floor: item tooltips (docs/addon-v2.md "Tooltip").
-- Normal: per-item prices. Shift: whole-stack prices and the extra lines.
local _, FT = ...

-- Tooltip lines in display order. shift = only while Shift is held (when "keep tooltips short" is on).
FT.LINES = {
  -- shown without Shift: a price and the 7-day average per source, nothing else
  { key = "market",   label = "Blizzard API price", on = true, shift = false, note = "Blizzard API: ForeverTicker's market value for this realm at Blizzard's last update (about hourly)." },
  { key = "avg7",     label = "7D Avg",          on = true,  shift = false, note = "Blizzard API: the 7-day average, and how today's price compares (red when it's 2x or more: a price spike)." },
  { key = "live",     label = "ForeverTicker price", on = true, shift = false, note = "ForeverTicker: what players who share their scans saw since Blizzard's last update." },
  { key = "scan",     label = "Your scan price", on = true,  shift = false, note = "Your scan: what you saw when you last scanned the whole Auction House." },
  { key = "spike",    label = "Price spike",     on = true,  shift = false, note = "Marks the 7D Avg in red when an item is listed at twice its 7-day average or more." },
  -- Shift: the rest
  { key = "sellRate", label = "Sells",           on = true,  shift = true,  note = "How many sell per day on this realm and how many listings sell." },
  { key = "min",      label = "Lowest listing",  on = true,  shift = true,  note = "The single cheapest listing at Blizzard's last update." },
  { key = "qty",      label = "Listed",          on = true,  shift = true,  note = "How many were listed at Blizzard's last update." },
  { key = "region",   label = "Region avg",      on = true,  shift = true,  note = "Market value across all realms in your region." },
  { key = "craft",    label = "Craft cost",      on = true,  shift = false, note = "Always shown: what crafting one costs with the newest prices for its materials (your scan, players' scans or Blizzard's), vs buying it." },
  { key = "de",       label = "Disenchant",      on = true,  shift = true,  note = "Average value of what disenchanting gives, after the AH cut." },
  { key = "vendor",   label = "Vendor",          on = true,  shift = true,  note = "What a vendor pays for it (from the game): never list below this." },
  { key = "net",      label = "You'd receive",   on = true,  shift = true,  note = "Market price minus Blizzard's 5% AH cut." },
  { key = "profit",   label = "Craft profit",    on = true,  shift = true,  note = "What you'd receive selling it, minus the craft cost." },
  { key = "floor",    label = "Loss Guard floor", on = true, shift = true,  note = "The lowest price Loss Guard lets you post at." },
}
local SHIFT_ONLY = {}
for _, l in ipairs(FT.LINES) do SHIFT_ONLY[l.key] = l.shift end

-- On/off is the player's (saved); the label always comes from FT.LINES, so renames reach everyone
function FT.lineCfg(key)
  local db = ForeverTickerDB
  local c = db and db.lines and db.lines[key]
  for _, l in ipairs(FT.LINES) do
    if l.key == key then
      if c then return { enabled = c.enabled, label = l.label } end
      return { enabled = l.on, label = l.label }
    end
  end
  return { enabled = false, label = key }
end

-- Stack under the cursor: from the hook that showed the tooltip, else " xN" in the title, else the hovered button
local function stackCount(tooltip, override)
  if override and tonumber(override) and tonumber(override) > 1 then return tonumber(override) end
  local name = tooltip and tooltip.GetName and tooltip:GetName()
  local first = name and _G[name .. "TextLeft1"]
  local txt = first and first.GetText and first:GetText()
  local n = txt and tonumber(string.match(txt, " x(%d+)$"))
  if n and n > 1 then return n end
  local focusFn = GetMouseFoci or GetMouseFocus
  local ok, focus = false, nil
  if focusFn then ok, focus = pcall(focusFn) end
  if ok and type(focus) == "table" and focus[1] then focus = focus[1] end
  if ok and type(focus) == "table" and tonumber(focus.count) and tonumber(focus.count) > 1 then return tonumber(focus.count) end
  return 1
end

local function signed(c)
  if c >= 0 then return "|cff4ade80+" .. FT.fmtGold(c) .. "|r" end
  return "|cfff87171-" .. FT.fmtGold(-c) .. "|r"
end

local render

local function enrich(tooltip, itemId, override)
  if not tooltip or tooltip._ftBusy then return end
  tooltip._ftBusy = true
  local ok, err = pcall(render, tooltip, tonumber(itemId), override)
  tooltip._ftBusy = false   -- an error must never leave the tooltip skipped for good
  if not ok and ForeverTickerDB and not ForeverTickerDB._tooltipErrShown then
    ForeverTickerDB._tooltipErrShown = true
    FT.print("tooltip error (shown once): " .. tostring(err), "f87171")
  end
end
FT.enrichTooltip = enrich

render = function(tooltip, id, override)
  if not id or id <= 0 or not tooltip.AddDoubleLine then return end
  local db = ForeverTickerDB
  local shift = (IsShiftKeyDown and IsShiftKeyDown()) and true or false
  local sig = id .. ":" .. (shift and "1" or "0")
  if tooltip._ftSig == sig then return end
  tooltip._ftSig = sig
  if not tooltip._ftClearHooked and tooltip.HookScript then
    tooltip._ftClearHooked = true
    tooltip:HookScript("OnTooltipCleared", function(self) self._ftSig = nil end)
  end

  local n = stackCount(tooltip, override)
  local short = db.shiftExpand and not shift
  local showStack = n > 1 and (shift or db.stackAlways)
  local mult = showStack and n or 1
  local added, extra = false, false
  local pending
  local stackTag = showStack and (" |cff94a3b8(x" .. n .. ")|r") or ""
  -- A block: a coloured title with its time, then short indented lines. A block's title shows
  -- only above its first line, so empty blocks take no space.
  local function block(title, color) pending = "|cff" .. color .. title .. "|r" .. stackTag; stackTag = "" end
  local function line(key, label, value, note)
    if not value then return end
    local cfg = FT.lineCfg(key)
    if not cfg.enabled then return end
    if SHIFT_ONLY[key] and short then extra = true return end
    if not added then added = true; tooltip:AddLine(" ") end
    if pending then tooltip:AddLine(pending); pending = nil end
    if note and not note:gsub("|c%x%x%x%x%x%x%x%x", ""):gsub("|r", ""):find("^%(") then note = "(" .. note .. ")" end
    tooltip:AddDoubleLine("   |cffcbd5e1" .. label .. "|r" .. (note and (" |cff94a3b8" .. note .. "|r") or ""), value, 0.9, 0.95, 1.0)
  end
  local function money(unit) return unit and FT.fmtGold(unit * mult) or nil end
  local function vs(price, avg)
    if not price or not avg or avg <= 0 then return nil end
    local ratio = FT.spikeRatio(price, avg)
    if ratio and FT.lineCfg("spike").enabled then return string.format("|cfff87171(%.1fx usual)|r", ratio) end
    local pct = math.floor((price - avg) / avg * 100 + 0.5)
    if pct >= 1 then return "|cff4ade80(+" .. pct .. "%)|r" elseif pct <= -1 then return "|cfff87171(" .. pct .. "%)|r" end
    return "(even)"
  end

  local row = FT.row(id)
  local market = FT.marketPrice(id)
  local avg7 = FT.num(row, "avg7")

  -- Blizzard API: the hourly snapshot (7D Avg comes only from here, until the Floor covers whole weeks)
  local d = FT.data()
  local snap = (d and tonumber(d.snapshot)) or FT.updated()
  local stale = FT.updated() > 0 and time() - FT.updated() > FT.STALE_S
  block("Blizzard API" .. (snap > 0 and (" |cff94a3b8(as of " .. (stale and "|cfffbbf24" or "") .. FT.fmtClock(snap) .. (stale and "|cff94a3b8" or "") .. ")|r") or ""), "60a5fa")
  line("market", "Price", money(market))
  line("avg7", "7D Avg", money(avg7), vs(market, avg7))

  -- ForeverTicker: players' shared scans, newer than Blizzard's
  local lv = FT.live(id)
  if lv then
    block("ForeverTicker |cff94a3b8(as of " .. FT.fmtClock(lv.at) .. ", " .. lv.installs .. (lv.installs == 1 and " player" or " players") .. ")|r", "f59e0b")
    line("live", "Price", money(lv.p5), vs(lv.p5, avg7))
  end

  -- Your scan: the whole AH as you saw it
  local scanP, scanTs = FT.scanPrice(id)
  if scanP then
    local who = (UnitName and UnitName("player")) or "Your"
    block(who .. (who == "Your" and " scan" or "'s scan") .. " |cff94a3b8(as of " .. FT.fmtClock(scanTs) .. ")|r", "4ade80")
    line("scan", "Price", money(scanP), vs(scanP, avg7))
  end

  -- Craft: always shown, so a link clicked in chat (no Shift possible) still says whether it's
  -- cheaper to buy the materials and craft it. Newest prices first, the engine's 3-day typical if not.
  local now, nowFresh = FT.craftNow(id)
  local cost = now or FT.num(row, "craft")
  if cost then
    local farm = row and row[FT.FIELD.farm] == 1
    local buy = FT.currentPrice(id)
    block("Craft |cff94a3b8(" .. (now and (nowFresh and "newest prices" or "Blizzard prices") or "3-day typical") .. ")|r", "c084fc")
    local cmp
    if buy and buy > 0 then
      local diff = buy - cost
      cmp = diff >= 0 and ("|cff4ade80" .. FT.fmtGold(diff * mult) .. " less than buying|r")
                      or ("|cfffbbf24" .. FT.fmtGold(-diff * mult) .. " more than buying|r")
    end
    if farm then cmp = (cmp and (cmp .. ", ") or "") .. "|cfffbbf24+ farm mats|r" end
    line("craft", "Cost", money(cost), cmp)
  end

  -- Shift: everything else, in one block
  block("More", "94a3b8")
  local speed, speedNote = FT.sellRateParts(id)
  line("sellRate", "Sells", speed, speedNote)
  line("min", "Lowest listing", money(FT.num(row, "min")))
  local qty = FT.num(row, "qty")
  if qty then line("qty", "Listed", "|cffe2e8f0" .. qty .. "|r") end
  line("region", "Region avg", money(FT.num(row, "region")))
  local craft = cost                      -- the Craft block's cost: craft profit below uses the same number
  local de = FT.deValue(id)
  if de then
    -- an average: one disenchant can give much less, so say how often it beats the sure thing
    local best, _, chance = FT.bestUse(id)
    local cmp
    if chance then
      local pct = math.floor(chance * 100 + 0.5)
      cmp = (best == "Disenchant" and "|cff4ade80" or "|cfffbbf24") .. "avg; beats "
        .. ((FT.vendorPrice(id) or 0) >= ((FT.marketPrice(id) or 0) * (1 - FT.AH_CUT)) and "vendor" or "selling it")
        .. " " .. pct .. "% of the time|r"
    end
    line("de", "Disenchant", "~" .. money(de), cmp)
  end
  line("vendor", "Vendor", money(FT.vendorPrice(id)))
  if market then line("net", "You'd receive", money(market * (1 - FT.AH_CUT))) end
  if market and craft then line("profit", "Craft profit", signed((market * (1 - FT.AH_CUT) - craft) * mult)) end
  if db.guard and db.guard.on then
    local fl, why = FT.floorPrice(id)
    if fl then line("floor", "Loss Guard floor", money(fl), why) end
  end

  if extra and short then
    if not added then added = true; tooltip:AddLine(" ") end
    tooltip:AddLine(n > 1 and "|cff64748bShift: stack prices & more|r" or "|cff64748bShift: more|r")
  end
  if tooltip.Show then tooltip:Show() end
end

-- Hooks -----------------------------------------------------------------------
-- Game functions are looked up when the tooltip shows (clients move them: GetMerchantItemInfo
-- became C_MerchantFrame.GetItemInfo), and a missing or failing one just means no extra lines.
local unpack = unpack or table.unpack
local function call(name, ...)
  local fn = _G[name]
  if type(fn) ~= "function" then return nil end
  local r = { pcall(fn, ...) }
  if r[1] then return unpack(r, 2) end
  return nil
end

-- A hook that can never raise an error into Blizzard's own code; the first problem is printed once.
local function hook(tt, method, fn)
  if not tt[method] then return end
  hooksecurefunc(tt, method, function(...)
    local ok, err = pcall(fn, ...)
    if not ok and ForeverTickerDB and not ForeverTickerDB._tooltipErrShown then
      ForeverTickerDB._tooltipErrShown = true
      FT.print("tooltip error (shown once): " .. tostring(err), "f87171")
    end
  end)
end

local function hookTooltip(tt)
  if not tt or tt._ftHooked then return end
  tt._ftHooked = true
  hook(tt, "SetHyperlink", function(self, link)
    local id = FT.itemIdFromLink(link)
    if id then enrich(self, id) end
  end)
  hook(tt, "SetBagItem", function(self, bag, slot)
    local id, n
    if C_Container and C_Container.GetContainerItemInfo then
      local ok, info = pcall(C_Container.GetContainerItemInfo, bag, slot)
      if ok and type(info) == "table" then id, n = info.itemID or FT.itemIdFromLink(info.hyperlink), info.stackCount end
    end
    if not id then
      local _, c, _, _, _, _, link = call("GetContainerItemInfo", bag, slot)
      id, n = FT.itemIdFromLink(link), c
    end
    if id then enrich(self, id, n) end
  end)
  hook(tt, "SetMerchantItem", function(self, idx)
    local id = FT.itemIdFromLink(call("GetMerchantItemLink", idx))
    local info = FT.merchantItem(idx)
    if id then enrich(self, id, info and info.stack) end
  end)
  hook(tt, "SetAction", function(self, slot)
    local kind, id = call("GetActionInfo", slot)
    if kind == "item" and id then enrich(self, id, call("GetActionCount", slot)) end
  end)
  hook(tt, "SetLootItem", function(self, slot)
    local id = FT.itemIdFromLink(call("GetLootSlotLink", slot))
    local _, _, n = call("GetLootSlotInfo", slot)
    if id then enrich(self, id, n) end
  end)
  hook(tt, "SetInboxItem", function(self, mail, att)
    local id = FT.itemIdFromLink(call("GetInboxItemLink", mail, att or 1))
    local _, _, _, n = call("GetInboxItem", mail, att or 1)
    if id then enrich(self, id, n) end
  end)
  hook(tt, "SetAuctionItem", function(self, listType, i)
    local id = FT.itemIdFromLink(call("GetAuctionItemLink", listType, i))
    local _, _, n = call("GetAuctionItemInfo", listType, i)
    if id then enrich(self, id, n) end
  end)
end

function FT.installTooltips()
  if TooltipDataProcessor and TooltipDataProcessor.AddTooltipPostCall and Enum and Enum.TooltipDataType
     and not FT._tooltipDataHooked then
    FT._tooltipDataHooked = true
    TooltipDataProcessor.AddTooltipPostCall(Enum.TooltipDataType.Item, function(tooltip, data)
      if not tooltip or tooltip._ftBusy then return end
      local id = data and tonumber(data.id)
      if not id and tooltip.GetItem then
        local _, link = tooltip:GetItem()
        id = FT.itemIdFromLink(link)
      end
      if id then enrich(tooltip, id) end
    end)
  end
  hookTooltip(GameTooltip)
  hookTooltip(ItemRefTooltip)

  -- Shift pressed or released: redraw the open tooltip
  local f = CreateFrame("Frame")
  f:RegisterEvent("MODIFIER_STATE_CHANGED")
  f:SetScript("OnEvent", function(_, _, key)
    if key ~= "LSHIFT" and key ~= "RSHIFT" and key ~= "SHIFT" then return end
    if not ForeverTickerDB or not ForeverTickerDB.shiftExpand then return end
    for _, tt in ipairs({ GameTooltip, ItemRefTooltip }) do
      if tt and tt:IsShown() then
        tt._ftSig = nil
        local owner = tt.GetOwner and tt:GetOwner()
        -- Re-running a button's OnEnter from addon code taints it: on secure buttons (action bars,
        -- unit frames) that blocks their protected calls in combat (ADDON_ACTION_BLOCKED). So only
        -- plain frames are redrawn that way, never in combat; elsewhere Shift applies on the next hover.
        local secure = owner and ((owner.IsProtected and owner:IsProtected())
          or (owner.IsForbidden and owner:IsForbidden()) or (owner.GetAttribute and owner:GetAttribute("type")))
        if InCombatLockdown() or secure then
          -- leave it
        elseif tt == GameTooltip and owner and owner.GetScript and owner:GetScript("OnEnter") then
          pcall(owner:GetScript("OnEnter"), owner)
        elseif tt.GetItem then
          local _, link = tt:GetItem()
          if link and tt.SetHyperlink then tt:SetHyperlink(link) end
        end
      end
    end
  end)
end
