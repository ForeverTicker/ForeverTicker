-- ForeverTicker Floor: item tooltips (docs/addon-v2.md "Tooltip").
-- Normal: per-item prices. Shift: whole-stack prices and the extra lines.
local _, FT = ...

-- Tooltip lines in display order. shift = only while Shift is held (when "keep tooltips short" is on).
FT.LINES = {
  { key = "market",   label = "Market (Blizzard)", on = true, shift = false, note = "ForeverTicker's market value for this realm, from Blizzard's own auction data (published about hourly)." },
  { key = "live",     label = "Player scans",    on = true,  shift = false, note = "What players saw at the Auction House since Blizzard's last snapshot (shared through the Floor): the typical listing, and how many players' scans back it." },
  { key = "avg7",     label = "7-day avg",       on = true,  shift = false, note = "Average price over the last 7 days, and how today compares." },
  { key = "spike",    label = "Price spike",     on = true,  shift = false, note = "Warns when an item is listed at twice its 7-day average or more, so you don't overpay for inflated listings." },
  { key = "craft",    label = "Craft cost",      on = true,  shift = false, note = "Cheapest way to craft it with materials at today's prices (vendor goods at vendor price)." },
  { key = "de",       label = "Disenchant",      on = true,  shift = false, note = "Average value of what disenchanting gives, after the AH cut." },
  { key = "sellRate", label = "Sells",           on = true,  shift = false, note = "How many sell per day on this realm and how many listings sell." },
  { key = "vendor",   label = "Vendor",          on = true,  shift = false, note = "What a vendor pays for it (from the game): never list below this." },
  { key = "scan",     label = "Your AH scan",    on = true,  shift = true,  note = "The price from your own Auction House scan." },
  { key = "min",      label = "Lowest listing",  on = true,  shift = true,  note = "The single cheapest listing at the last sync." },
  { key = "qty",      label = "Listed now",      on = true,  shift = true,  note = "How many are listed on this realm." },
  { key = "region",   label = "Region avg",      on = true,  shift = true,  note = "Market value across all realms in your region." },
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
  local added = false

  local function header()
    if added then return end
    added = true
    tooltip:AddLine(" ")
    local upd = FT.updated()
    local stale = (upd > 0 and time() - upd > FT.STALE_S) and (" |cfffbbf24(prices " .. FT.fmtAge(upd) .. ")|r") or ""
    tooltip:AddLine("|cfff59e0bForeverTicker|r" .. (showStack and (" |cff94a3b8(x" .. n .. " stack)|r") or "") .. stale)
  end
  -- Every line: label and any detail on the left, the number alone on the right, so the
  -- prices line up in one column. A detail is grey text: "7-day avg (now 44% below)  55c".
  local function line(key, value, note, unit)
    if not value then return end
    local cfg = FT.lineCfg(key)
    if not cfg.enabled then return end
    if SHIFT_ONLY[key] and short then return end
    header()
    local label = cfg.label or key
    local each = showStack and unit and (FT.fmtGold(unit) .. " each") or nil
    if showStack and key ~= "sellRate" and key ~= "qty" then label = label .. " x" .. n end
    local extra = note and each and (note .. ", " .. each) or note or each
    tooltip:AddDoubleLine("|cff38bdf8" .. label .. "|r" .. (extra and (" |cff94a3b8(" .. extra .. ")|r") or ""), value, 0.9, 0.95, 1.0)
  end
  local function money(unit)
    if not unit then return nil end
    return FT.fmtGold(unit * mult)
  end

  local row = FT.row(id)
  local market = FT.marketPrice(id)
  local now = FT.currentPrice(id)

  line("market", money(market), nil, market)
  local lv = FT.live(id)
  if lv then
    line("live", money(lv.p5), FT.fmtAge(lv.at) .. (lv.installs > 1 and (", " .. lv.installs .. " players") or ""), lv.p5)
  end

  local avg7 = FT.num(row, "avg7")
  if avg7 then
    local cmp
    if now then
      local pct = math.floor((now - avg7) / avg7 * 100 + 0.5)
      if pct >= 1 then cmp = string.format("now %d%% above", pct)
      elseif pct <= -1 then cmp = string.format("now %d%% below", -pct)
      else cmp = "now about the same" end
    end
    line("avg7", money(avg7), cmp, avg7)
    -- Price spike: listed at 2x+ its usual price (inflated posts, a cornered market). Not for copper items.
    local ratio = FT.spikeRatio(now, avg7)
    if ratio then line("spike", string.format("|cfff87171%.1fx usual|r", ratio), "think twice before buying") end
  end

  local craft = FT.num(row, "craft")
  if craft then
    line("craft", money(craft), (row[FT.FIELD.farm] == 1) and "|cfffbbf24+ farm mats|cff94a3b8" or nil, craft)
  end

  local de = FT.deValue(id)
  if de then
    local vs
    if now then
      local diff = de - now
      vs = diff >= 0 and ("|cff4ade80" .. FT.fmtGold(diff) .. " more than buying it|cff94a3b8")
        or (FT.fmtGold(-diff) .. " less than buying it")
    end
    line("de", "~" .. money(de), vs, de)
  end

  local speed, speedNote = FT.sellRateParts(id)
  line("sellRate", speed, speedNote)
  local vend = FT.vendorPrice(id)
  line("vendor", money(vend), nil, vend)

  -- Shift: the rest
  local scanP, scanTs, scanQty = FT.scanPrice(id)
  if scanP then line("scan", money(scanP), FT.fmtAge(scanTs) .. ", " .. scanQty .. " listed", scanP) end
  local minP = FT.num(row, "min")
  line("min", money(minP), nil, minP)
  local qty = FT.num(row, "qty")
  if qty then line("qty", "|cffe2e8f0" .. qty .. "|r") end
  local region = FT.num(row, "region")
  line("region", money(region), nil, region)
  if market then line("net", money(market * (1 - FT.AH_CUT)), nil, market * (1 - FT.AH_CUT)) end
  if market and craft then line("profit", signed((market * (1 - FT.AH_CUT) - craft) * mult)) end
  if db.guard and db.guard.on then
    local fl, why = FT.floorPrice(id)
    if fl then line("floor", money(fl), why, fl) end
  end

  if added and short then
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
        if tt == GameTooltip and owner and owner.GetScript and owner:GetScript("OnEnter") then
          pcall(owner:GetScript("OnEnter"), owner)
        elseif tt.GetItem then
          local _, link = tt:GetItem()
          if link and tt.SetHyperlink then tt:SetHyperlink(link) end
        end
      end
    end
  end)
end
