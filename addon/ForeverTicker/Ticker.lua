-- ForeverTicker: the 7-day ticker. A price-check window with the last week on a
-- chart (from Data.lua hist: 28 points, 6 hours apart, plus units sold per day),
-- and your watchlist. Left Ctrl-click any item to open it (Settings can change the key).
local _, FT = ...

local function hx(role) return FT.hex(FT.theme()[role]) end

-- 7-day history of an item: { points = {price|nil x28}, vols = {7}, first, last, hi, lo, change }
function FT.history(id)
  local d = FT.data()
  local row = d and d.hist and d.hist[tonumber(id)]
  if not row then return nil end
  local base = row[1]
  local n = 28
  local pts, known = {}, 0
  local first, last, hi, lo
  for i = 1, n do
    local v = row[1 + i]
    if v and v > 0 then
      local p = base * v / 1000
      pts[i] = p
      known = known + 1
      first = first or p
      last = p
      if not hi or p > hi then hi = p end
      if not lo or p < lo then lo = p end
    end
  end
  if known < 4 then return nil end
  local vols, sold = {}, 0
  for i = 1, 7 do vols[i] = row[1 + n + i] or 0; sold = sold + vols[i] end
  -- 7-day change: the first day's typical price against the last day's (medians of 4 points each),
  -- so one odd listing at either end can't swing it
  local function median(a, b)
    local xs = {}
    for i = a, b do if pts[i] then xs[#xs + 1] = pts[i] end end
    if #xs == 0 then return nil end
    table.sort(xs)
    return xs[math.floor((#xs + 1) / 2)]
  end
  local m0, m1 = median(1, 4), median(n - 3, n)
  local change = (m0 and m1 and m0 > 0) and (m1 - m0) / m0 or nil
  return { points = pts, n = n, vols = vols, sold = sold, first = first, last = last, hi = hi, lo = lo,
    change = change, start = d.histStart, step = d.histStep }
end

-- "+12.4%" in green / red
function FT.fmtChange(ch, digits)
  if not ch then return "" end
  local pct = ch * 100
  local col = pct >= 0.05 and hx("good") or (pct <= -0.05 and hx("bad") or hx("muted"))
  local arrow = pct >= 0.05 and "+" or (pct <= -0.05 and "" or "")
  return col .. arrow .. string.format("%." .. (digits or 1) .. "f%%", pct) .. "|r"
end

-- ---------------------------------------------------------------------------
-- A chart widget: a line (or bars on clients without lines) with a volume strip
-- ---------------------------------------------------------------------------
function FT.ui.chart(parent, w, h, withVolume)
  local c = CreateFrame("Frame", nil, parent)
  c:SetSize(w, h)
  local volH = withVolume and math.floor(h * 0.22) or 0
  local plotH = h - volH - (withVolume and 4 or 0)
  c.segs, c.bars, c.vbars = {}, {}, {}
  local base = c:CreateTexture(nil, "BACKGROUND")
  base:SetPoint("BOTTOMLEFT", 0, volH + (withVolume and 4 or 0))
  base:SetSize(w, 1)
  c.baseLine = base
  local function tex(layer)
    local t = c:CreateTexture(nil, layer or "ARTWORK")
    t:SetTexture("Interface\\Buttons\\WHITE8x8")
    return t
  end
  function c:SetHistory(hist)
    local th = FT.theme()
    base:SetColorTexture(th.line[1], th.line[2], th.line[3], 0.8)
    for _, s in ipairs(self.segs) do s:Hide() end
    for _, b in ipairs(self.bars) do b:Hide() end
    for _, b in ipairs(self.vbars) do b:Hide() end
    if not hist then return end
    local lo, hi = hist.lo, hist.hi
    if hi - lo < hi * 0.02 then local mid = (hi + lo) / 2; lo, hi = mid * 0.99, mid * 1.01 end
    local function y(p) return volH + (withVolume and 4 or 0) + 4 + (p - lo) / (hi - lo) * (plotH - 10) end
    local stepX = w / (hist.n - 1)
    local up = (hist.change or 0) >= 0
    local col = up and th.good or th.bad
    local prevX, prevY
    local segi = 0
    for i = 1, hist.n do
      local p = hist.points[i]
      if p then
        local x, yy = (i - 1) * stepX, y(p)
        if prevX then
          segi = segi + 1
          local ok, line = false, self.segs[segi]
          if not line and self.CreateLine then
            ok, line = pcall(self.CreateLine, self, nil, "ARTWORK")
            if not ok then line = nil end
            if line then self.segs[segi] = line end
          end
          if line and line.SetStartPoint then
            line:SetThickness(2)
            line:SetColorTexture(col[1], col[2], col[3], 1)
            line:SetStartPoint("BOTTOMLEFT", self, prevX, prevY)
            line:SetEndPoint("BOTTOMLEFT", self, x, yy)
            line:Show()
          else
            -- no line objects: a bar per point
            local b = self.bars[i] or tex("ARTWORK")
            self.bars[i] = b
            b:ClearAllPoints()
            b:SetPoint("BOTTOMLEFT", self, "BOTTOMLEFT", x - 2, volH + (withVolume and 4 or 0))
            b:SetSize(4, math.max(1, yy - volH))
            b:SetColorTexture(col[1], col[2], col[3], 0.8)
            b:Show()
          end
        end
        prevX, prevY = x, yy
      end
    end
    if withVolume then
      local maxV = 1
      for i = 1, 7 do if hist.vols[i] > maxV then maxV = hist.vols[i] end end
      local bw = w / 7
      for i = 1, 7 do
        local b = self.vbars[i] or tex("ARTWORK")
        self.vbars[i] = b
        b:ClearAllPoints()
        b:SetPoint("BOTTOMLEFT", self, "BOTTOMLEFT", (i - 1) * bw + 2, 0)
        b:SetSize(bw - 4, math.max(1, hist.vols[i] / maxV * volH))
        b:SetColorTexture(th.accent[1], th.accent[2], th.accent[3], 0.45)
        b:Show()
      end
    end
  end
  return c
end

-- ---------------------------------------------------------------------------
-- Watchlist (account-wide)
-- ---------------------------------------------------------------------------
function FT.watching(id)
  for _, w in ipairs(ForeverTickerDB.ui.watch or {}) do if w == id then return true end end
  return false
end

function FT.toggleWatch(id)
  local list = ForeverTickerDB.ui.watch
  for i, w in ipairs(list) do
    if w == id then table.remove(list, i); if FT.refreshWindow then FT.refreshWindow() end return false end
  end
  if #list >= 20 then table.remove(list, 1) end
  list[#list + 1] = id
  if FT.refreshWindow then FT.refreshWindow() end
  return true
end

-- ---------------------------------------------------------------------------
-- The ticker window
-- ---------------------------------------------------------------------------
local tk
local function build()
  local db = ForeverTickerDB
  tk = FT.ui.panel(UIParent, "bg", "ForeverTickerTicker")
  tk:SetSize(540, 330)
  tk:SetFrameStrata("HIGH")
  tk:SetToplevel(true)
  tk:SetMovable(true)
  tk:SetClampedToScreen(true)
  tk:EnableMouse(true)
  tk:RegisterForDrag("LeftButton")
  tk:SetScript("OnDragStart", tk.StartMoving)
  tk:SetScript("OnDragStop", function(self)
    self:StopMovingOrSizing()
    local p, _, rp, x, y = self:GetPoint()
    db.ui.tickerPos = { p, rp, x, y }
  end)
  local pos = db.ui.tickerPos
  if type(pos) == "table" and pos[1] then tk:SetPoint(pos[1], UIParent, pos[2], pos[3], pos[4]) else tk:SetPoint("CENTER", 220, 60) end
  tinsert(UISpecialFrames, "ForeverTickerTicker")
  tk:Hide()

  local close = CreateFrame("Button", nil, tk, "UIPanelCloseButton")
  close:SetPoint("TOPRIGHT", 2, 2)
  tk.icon = tk:CreateTexture(nil, "ARTWORK")
  tk.icon:SetSize(36, 36)
  tk.icon:SetPoint("TOPLEFT", 12, -12)
  tk.name = FT.ui.text(tk, "text", "normal")
  tk.name:SetPoint("TOPLEFT", 56, -12)
  tk.name:SetWidth(300)
  tk.name:SetWordWrap(false)
  tk.sub = FT.ui.text(tk, "muted", "small")
  tk.sub:SetPoint("TOPLEFT", 56, -32)
  tk.price = tk:CreateFontString(nil, "OVERLAY", "GameFontNormalHuge")
  tk.price:SetPoint("TOPLEFT", 12, -56)
  tk.change = FT.ui.text(tk, "text", "normal")
  tk.change:SetPoint("LEFT", tk.price, "RIGHT", 10, 0)
  tk.pin = FT.ui.button(tk, "Watch", 70, 20, function()
    if tk.id then local on = FT.toggleWatch(tk.id); tk.pin:Select(on) end
  end)
  tk.pin:SetPoint("TOPRIGHT", -34, -14)
  tk.pin.tip = "Add to your watchlist (Home page and the bar)"

  -- high / low on one line under the price, the chart below, its dates under it
  tk.range = FT.ui.text(tk, "muted", "small")
  tk.range:SetPoint("TOPLEFT", 12, -84)
  tk.chart = FT.ui.chart(tk, 320, 160, true)
  tk.chart:SetPoint("TOPLEFT", 12, -102)
  tk.axisL = FT.ui.text(tk, "muted", "small")
  tk.axisL:SetPoint("TOPLEFT", tk.chart, "BOTTOMLEFT", 0, -3)
  tk.axisR = FT.ui.text(tk, "muted", "small")
  tk.axisR:SetPoint("TOPRIGHT", tk.chart, "BOTTOMRIGHT", 0, -3)
  tk.axisR:SetJustifyH("RIGHT")

  tk.stats = FT.ui.text(tk, "text", "small")
  tk.stats:SetPoint("TOPLEFT", 350, -100)
  tk.stats:SetWidth(176)
  tk.stats:SetSpacing(3)

  tk.search = FT.ui.button(tk, "Search AH", 96, 22, function() if tk.id then FT.searchAH(tk.id) end end)
  tk.search:SetPoint("BOTTOMLEFT", 12, 12)
  tk.more = FT.ui.button(tk, "All details", 96, 22, function() if tk.id then FT.searchPrice(tk.id) end end)
  tk.more:SetPoint("LEFT", tk.search, "RIGHT", 6, 0)
  tk.note = FT.ui.text(tk, "muted", "small")
  tk.note:SetPoint("BOTTOMRIGHT", -12, 16)
  tk.note:SetJustifyH("RIGHT")
  FT.applyTheme()
end

local function day(ts) return date and date("%a", ts) or "" end

function FT.openTicker(id)
  id = tonumber(id)
  if not id then return end
  if not tk then build() end
  tk.id = id
  local name, _, quality = FT.itemInfo(id)
  name = name or FT.itemName(id) or ("item " .. id)
  local qc = quality and ITEM_QUALITY_COLORS and ITEM_QUALITY_COLORS[quality]
  tk.name:SetText((qc and qc.hex or "") .. name .. (qc and "|r" or ""))
  tk.icon:SetTexture(FT.itemIcon(id) or "Interface\\Icons\\INV_Misc_QuestionMark")
  tk.sub:SetText((FT.data() and FT.data().realm or "") .. "  -  last 7 days")
  local now = FT.marketPrice(id)          -- the realm price; your own scan is shown on its own below
  tk.price:SetText(now and FT.fmtShort(now) or "--")
  local hist = FT.history(id)
  tk.change:SetText(hist and (FT.fmtChange(hist.change) .. hx("muted") .. "  7d|r") or (hx("muted") .. "no 7-day history|r"))
  tk.chart:SetHistory(hist)
  if hist then
    tk.range:SetText("7-day high " .. FT.fmtShort(hist.hi) .. "   low " .. FT.fmtShort(hist.lo))
    tk.axisL:SetText(day(hist.start or 0))
    tk.axisR:SetText("now")
  else
    tk.range:SetText("")
    tk.axisL:SetText(hx("muted") .. "Not traded enough for a chart yet.|r")
    tk.axisR:SetText("")
  end
  local row, n = FT.row(id), FT.num
  local lines = {}
  local function add(label, v) if v then lines[#lines + 1] = hx("muted") .. label .. "|r\n" .. v end end
  local d = FT.data()
  local snap = (d and tonumber(d.snapshot)) or FT.updated()
  add("Blizzard API" .. (snap > 0 and (", as of " .. FT.fmtClock(snap)) or ""), n(row, "market") and FT.fmtShort(n(row, "market")))
  local lv = FT.live(id)
  if lv then
    add("ForeverTicker, as of " .. FT.fmtClock(lv.at) .. ", " .. lv.installs .. (lv.installs == 1 and " player" or " players"),
      FT.fmtShort(lv.p5) .. hx("muted") .. "  cheapest " .. FT.fmtShort(lv.min) .. "|r")
  end
  add("Cheapest (Blizzard)", n(row, "min") and FT.fmtShort(n(row, "min")) .. (n(row, "qty") and (hx("muted") .. "  " .. n(row, "qty") .. " listed|r") or ""))
  add("Sold, 7 days", hist and (hist.sold .. " units") or nil)
  local tag = FT.speedTag(id)
  add("Sells", tag ~= "" and tag or nil)
  add("Craft cost", n(row, "craft") and FT.fmtShort(n(row, "craft")))
  add("Disenchant", FT.deValue(id) and FT.fmtShort(FT.deValue(id)))
  tk.stats:SetText(table.concat(lines, "\n"))
  local sp, ts = FT.scanPrice(id)
  tk.note:SetText(sp and ("Your scan, as of " .. FT.fmtClock(ts) .. ": " .. FT.fmtShort(sp)) or "")
  tk.pin:Select(FT.watching(id))
  tk.search:SetShown((AuctionHouseFrame and AuctionHouseFrame:IsShown()) or (AuctionFrame and AuctionFrame:IsShown()) or false)
  tk:Show()
  FT.applyTheme()
end

-- Left Ctrl-click any item (bags, links, the AH, loot) to open its ticker.
-- Left Ctrl by default because Alt-click belongs to loot addons like Gargul; Settings can change it.
FT.CHART_KEYS = {
  { "lctrl", "Left Ctrl" },
  { "alt", "Alt" },
  { "off", "Off" },
}
function FT.chartKeyLabel()
  local k = (ForeverTickerDB and ForeverTickerDB.ui.chartKey) or "lctrl"
  for _, e in ipairs(FT.CHART_KEYS) do if e[1] == k then return e[2] end end
  return "Left Ctrl"
end
function FT.chartClickDown()
  local k = (ForeverTickerDB and ForeverTickerDB.ui.chartKey) or "lctrl"
  local shift = IsShiftKeyDown and IsShiftKeyDown()
  local alt = IsAltKeyDown and IsAltKeyDown()
  local ctrl = IsControlKeyDown and IsControlKeyDown()
  if k == "lctrl" then
    local left = IsLeftControlKeyDown and IsLeftControlKeyDown()
    if IsLeftControlKeyDown == nil then left = ctrl end
    return left and not shift and not alt
  elseif k == "alt" then
    return alt and not shift and not ctrl
  end
  return false
end
function FT.installTickerClicks()
  if FT._tickerHooked or not hooksecurefunc then return end
  FT._tickerHooked = true
  pcall(hooksecurefunc, "HandleModifiedItemClick", function(link)
    if FT.chartClickDown() then
      local id = FT.itemIdFromLink(link)
      if id then FT.openTicker(id) end
    end
  end)
end
