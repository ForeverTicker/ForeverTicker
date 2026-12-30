-- ForeverTicker: the main window (/ft, or click the minimap button). One window,
-- a sidebar of sections, everything built around your characters and this realm's
-- prices from Data.lua. Works offline: nothing here needs the internet.
local _, FT = ...

local W, H, SIDE = 800, 540, 156
local CW = W - SIDE - 30           -- content width
local win, content, nav = nil, nil, {}
local pages, order, current = {}, {}, nil

-- A section of the window: build(frame) once, refresh(frame) every time it is shown
function FT.addPage(key, label, icon, build, refresh)
  pages[key] = { key = key, label = label, icon = icon, build = build, refresh = refresh }
  order[#order + 1] = key
end

local function g(c) return FT.fmtGold(c) end
local function gs(c) return FT.fmtShort(c) end      -- lists
local function hx(role) return FT.hex(FT.theme()[role]) end

local function header(parent, text, x, y)
  local fs = FT.ui.text(parent, "gold", "normal")
  fs:SetPoint("TOPLEFT", x or 0, y or 0)
  fs:SetText(text)
  return fs
end

local function para(parent, role, w, x, y)
  local fs = FT.ui.text(parent, role or "muted", "small")
  fs:SetPoint("TOPLEFT", x or 0, y or 0)
  fs:SetWidth(w or CW)
  return fs
end

function FT.showPage(key)
  if not win then return end
  local p = pages[key] or pages.home
  if not p.frame then
    p.frame = CreateFrame("Frame", nil, content)
    p.frame:SetPoint("TOPLEFT", 14, -12)
    p.frame:SetPoint("BOTTOMRIGHT", -14, 12)
    p.build(p.frame)
  end
  for k, pg in pairs(pages) do
    if pg.frame then pg.frame:SetShown(k == p.key) end
    if nav[k] then nav[k]:Select(k == p.key) end
  end
  current = p.key
  ForeverTickerDB.ui.page = p.key
  if p.refresh then p.refresh(p.frame) end
end

function FT.refreshWindow()
  if win and win:IsShown() and current and pages[current].refresh then pages[current].refresh(pages[current].frame) end
  if FT.updateHeader then FT.updateHeader() end
end

local function buildWindow()
  local db = ForeverTickerDB
  win = FT.ui.panel(UIParent, "bg", "ForeverTickerWindow")
  win:SetSize(W, H)
  win:SetFrameStrata("HIGH")
  win:SetToplevel(true)
  win:SetMovable(true)
  win:SetClampedToScreen(true)
  win:EnableMouse(true)
  win:RegisterForDrag("LeftButton")
  win:SetScript("OnDragStart", win.StartMoving)
  win:SetScript("OnDragStop", function(self)
    self:StopMovingOrSizing()
    local p, _, rp, x, y = self:GetPoint()
    db.ui.winPos = { p, rp, x, y }
  end)
  local pos = db.ui.winPos
  if type(pos) == "table" and pos[1] then win:SetPoint(pos[1], UIParent, pos[2], pos[3], pos[4]) else win:SetPoint("CENTER") end
  win:Hide()
  tinsert(UISpecialFrames, "ForeverTickerWindow")

  -- header: name, realm and how fresh the prices are, close
  local top = FT.ui.panel(win, "panel")
  top:SetPoint("TOPLEFT", 1, -1)
  top:SetPoint("TOPRIGHT", -1, -1)
  top:SetHeight(34)
  local title = top:CreateFontString(nil, "OVERLAY", "GameFontNormalLarge")
  title:SetPoint("LEFT", 12, 0)
  title:SetText("|cfff59e0bForever|r|cff38bdf8Ticker|r")
  local fresh = FT.ui.text(top, "muted", "small")
  fresh:SetPoint("RIGHT", -36, 0)
  fresh:SetWidth(230)
  fresh:SetJustifyH("RIGHT")
  if fresh.SetWordWrap then fresh:SetWordWrap(false) end
  local reload = FT.ui.button(top, "Reload", 64, 22, FT.reloadForPrices)
  reload:SetPoint("RIGHT", fresh, "LEFT", -8, 0)
  -- search any item from every page: typing opens Prices with the results
  local hs = FT.ui.edit(top, 190)
  hs:SetPoint("CENTER", top, "CENTER", -40, 0)
  local hint = hs:CreateFontString(nil, "OVERLAY", "GameFontDisableSmall")
  hint:SetPoint("LEFT", 2, 0)
  hint:SetText("Search item price")
  local function showHint() hint:SetShown((hs:GetText() or "") == "" and not hs:HasFocus()) end
  hs:SetScript("OnEditFocusGained", function() hint:Hide() end)
  hs:SetScript("OnEditFocusLost", showHint)
  hs:SetScript("OnTextChanged", function(self, userInput)
    showHint()
    local q = strtrim(self:GetText() or "")
    if userInput and #q >= 2 then FT.searchText(q) end
  end)
  hs:SetScript("OnEnterPressed", function(self)
    local q = strtrim(self:GetText() or "")
    if #q >= 1 then FT.searchText(q) end
    self:ClearFocus()
  end)
  hs:SetScript("OnEscapePressed", function(self) self:SetText(""); self:ClearFocus() end)
  win.search = hs
  reload.tip = "The ForeverTicker app has fetched newer prices since the game loaded them. "
    .. "Reloading the UI (/reload) loads them. Takes a few seconds."
  reload:Hide()
  win.reload = reload
  FT.updateHeader = function()
    local d = FT.data()
    local f = FT.freshness()
    if f.none then
      fresh:SetText(hx("bad") .. "No prices yet: see Home|r")
    else
      fresh:SetText((d.realm or "") .. "  -  prices " .. hx(f.colour) .. f.text .. "|r")
    end
    reload:SetShown(f.reload == true)
  end
  -- keep the age and the Reload button current while the window is open
  local since = 0
  top:SetScript("OnUpdate", function(_, el)
    since = since + (el or 0)
    if since >= 30 then since = 0; FT.updateHeader() end
  end)
  local close = CreateFrame("Button", nil, top, "UIPanelCloseButton")
  close:SetPoint("RIGHT", 2, 0)
  close:SetScript("OnClick", function() win:Hide() end)

  -- sidebar
  local side = FT.ui.panel(win, "panel")
  side:SetPoint("TOPLEFT", 1, -35)
  side:SetPoint("BOTTOMLEFT", 1, 1)
  side:SetWidth(SIDE)
  for i, k in ipairs(order) do
    local p = pages[k]
    local b = FT.ui.button(side, "", SIDE - 16, 28, function() FT.showPage(k) end)
    b:SetPoint("TOPLEFT", 8, -10 - (i - 1) * 32)
    b.label:ClearAllPoints()
    b.label:SetPoint("LEFT", 10, 0)
    b:SetLabel((p.icon and ("|T" .. p.icon .. ":14:14:0:0|t  ") or "") .. p.label)
    nav[k] = b
  end
  local ver = FT.ui.text(side, "muted", "small")
  ver:SetPoint("BOTTOMLEFT", 10, 10)
  ver:SetText("v" .. FT.addonVersion() .. "  -  /ft help")

  content = CreateFrame("Frame", nil, win)
  content:SetPoint("TOPLEFT", SIDE + 2, -36)
  content:SetPoint("BOTTOMRIGHT", -2, 2)
  win:SetScript("OnShow", function() FT.updateHeader(); if current then FT.showPage(current) end end)
  FT.applyTheme()
end

-- The top bar's search: opens Prices (building it the first time) with these results
function FT.searchText(q)
  if current ~= "prices" then FT.openWindow("prices") end
  local p = pages.prices and pages.prices.frame
  if p and p.searchFor then p.searchFor(q) end
end

function FT.openWindow(page)
  if not win then buildWindow() end
  win:Show()
  FT.showPage(page or current or ForeverTickerDB.ui.page or (ForeverTickerDB.ui.welcomed and "home" or "welcome"))
end

function FT.toggleWindow(page)
  if win and win:IsShown() and (not page or page == current) then win:Hide() else FT.openWindow(page) end
end

-- ---------------------------------------------------------------------------
-- Welcome (first open only)
-- ---------------------------------------------------------------------------
FT.addPage("welcome", "Welcome", nil, function(f)
  header(f, "Welcome to ForeverTicker", 0, 0)
  local t = para(f, "text", CW - 20, 0, -26)
  t:SetText("Auction prices, craft costs and disenchant values for your realm, in your tooltips and here.\n\n"
    .. hx("accent") .. "1.|r Keep the " .. hx("gold") .. "ForeverTicker app|r running: it brings fresh prices every 10 minutes (then /reload).\n"
    .. hx("accent") .. "2.|r Open each of your " .. hx("gold") .. "profession windows|r once, so ForeverTicker knows your recipes and skill.\n"
    .. hx("accent") .. "3.|r Pick what you want to see below. You can change it any time in Settings.")
  local db = ForeverTickerDB
  local y = -150
  header(f, "The ForeverTicker bar", 0, y)
  local note = para(f, "muted", CW - 20, 0, y - 20)
  note:SetText("A small bar that follows what you're doing: at the AH (your shopping list and what to post), in a profession "
    .. "window (your next skill-up and best profit), at a vendor and at the mailbox.")
  local modes = { { "useful", "Show when useful" }, { "always", "Always show" }, { "hidden", "Don't show" } }
  local btns = {}
  for i, m in ipairs(modes) do
    local b = FT.ui.button(f, m[2], 160, 24, function()
      db.ui.bar = m[1]
      for _, x in ipairs(btns) do x:Select(x.mode == db.ui.bar) end
      if FT.updateBar then FT.updateBar() end
    end)
    b.mode = m[1]
    b:SetPoint("TOPLEFT", (i - 1) * 168, y - 56)
    btns[#btns + 1] = b
  end
  header(f, "Colours", 0, y - 96)
  local tb = {}
  for i, th in ipairs(FT.THEMES) do
    local b = FT.ui.button(f, th.label, 120, 24, function()
      db.ui.theme = th.key; FT.applyTheme()
      for _, x in ipairs(tb) do x:Select(x.key == db.ui.theme) end
    end)
    b.key = th.key
    b:SetPoint("TOPLEFT", (i - 1) * 128, y - 118)
    tb[#tb + 1] = b
  end
  local go = FT.ui.button(f, "Let's go", 160, 28, function()
    db.ui.welcomed = true
    if db.shareData == nil then pcall(FT.showSharingPrompt) end
    FT.showPage("home")
  end)
  go:SetPoint("TOPLEFT", 0, y - 170)
  f.sync = function()
    for _, x in ipairs(btns) do x:Select(x.mode == db.ui.bar) end
    for _, x in ipairs(tb) do x:Select(x.key == FT.theme().key) end
  end
end, function(f) f.sync() end)
-- the welcome page has no sidebar button
local function hideWelcomeNav() for i, k in ipairs(order) do if k == "welcome" then table.remove(order, i) return end end end

-- ---------------------------------------------------------------------------
-- Home: tiles
-- ---------------------------------------------------------------------------
local function tile(parent, title, x, y, w, h)
  local t = FT.ui.panel(parent, "panel")
  t:SetPoint("TOPLEFT", x, y)
  t:SetSize(w, h)
  t.title = FT.ui.text(t, "gold", "small")
  t.title:SetPoint("TOPLEFT", 10, -8)
  t.title:SetText(title)
  t.body = FT.ui.text(t, "text", "small")
  t.body:SetPoint("TOPLEFT", 10, -26)
  t.body:SetWidth(w - 20)
  t.body:SetSpacing(2)
  return t
end

-- a top tile: a big headline and a short explanation under it
local function statTile(parent, title, x, y, w, h)
  local t = tile(parent, title, x, y, w, h)
  t.big = t:CreateFontString(nil, "OVERLAY", "GameFontNormalLarge")
  t.big:SetPoint("TOPLEFT", 10, -24)
  t.big:SetJustifyH("LEFT")
  t.body:ClearAllPoints()
  t.body:SetPoint("TOPLEFT", 10, -46)
  -- never spill out of the tile: two lines at most, the rest cut with "..." (hover says it all)
  t.body:SetHeight(h - 52)
  if t.body.SetMaxLines then pcall(t.body.SetMaxLines, t.body, 2) end
  if t.body.SetWordWrap then t.body:SetWordWrap(true) end
  return t
end

-- Items listed well under their usual price right now, that actually sell
function FT.belowUsual(limit)
  local d = FT.data()
  if not d then return {} end
  local F, out = FT.FIELD, {}
  for id, row in pairs(d.items) do
    local m, mn, pd = row[F.market], row[F.min], row[F.perDay]
    if m and mn and pd and pd >= 2 and m >= 2000 and mn <= m * 0.85 and FT.hasRealName(id) then
      out[#out + 1] = { id = id, min = mn, market = m, off = 1 - mn / m, score = (m - mn) * math.min(pd, 50) }
    end
  end
  table.sort(out, function(a, b) return a.score > b.score end)
  for i = #out, (limit or 5) + 1, -1 do out[i] = nil end
  return out
end

-- The week's real movers: traded items worth something, not recipes, books or junk
function FT.movers(limit)
  local d = FT.data()
  if not d or not d.hist then return {}, {} end
  local up, down = {}, {}
  for id in pairs(d.hist) do
    local row = d.items[id]
    local pd, m = row and row[FT.FIELD.perDay], row and row[FT.FIELD.market]
    local classID = FT.itemClass(id)
    if pd and pd >= 5 and m and m >= 5000 and classID ~= 2 and classID ~= 4 and classID ~= 9 and classID ~= 12
        and classID ~= 15 and FT.hasRealName(id) then
      local h = FT.history(id)
      if h and h.change and math.abs(h.change) >= 0.08 and h.change <= 1.5 and h.change >= -0.6 then
        local e = { id = id, change = h.change, hist = h }
        if h.change > 0 then up[#up + 1] = e else down[#down + 1] = e end
      end
    end
  end
  table.sort(up, function(a, b) return a.change > b.change end)
  table.sort(down, function(a, b) return a.change < b.change end)
  for i = #up, (limit or 3) + 1, -1 do up[i] = nil end
  for i = #down, (limit or 3) + 1, -1 do down[i] = nil end
  return up, down
end

-- Suggestions while the watchlist is empty: what your professions make that sells best
local function suggestions(n)
  local out, seen = {}, {}
  for _, p in ipairs(FT.myProfessions()) do
    for _, b in ipairs(FT.bestRecipes(p.name, { known = FT.knownCount(p.name) > 0, limit = 6, skipCooldown = true })) do
      if b.r.out and b.profit and b.profit > 0 and not seen[b.r.out] and FT.history(b.r.out) then
        seen[b.r.out] = true
        out[#out + 1] = { id = b.r.out, suggested = true }
        if #out >= n then return out end
      end
    end
  end
  return out
end

-- rows of "icon name ... value" with an optional mini chart, clickable to open the ticker
local function tileRows(t, n, withSpark)
  t.rows = {}
  for i = 1, n do
    local r = CreateFrame("Button", nil, t)
    r:SetHeight(18)
    r:SetPoint("TOPLEFT", 8, -26 - (i - 1) * 19)
    r:SetPoint("RIGHT", t, "RIGHT", -8, 0)
    r.r = FT.ui.text(r, "text", "small"); r.r:SetPoint("RIGHT", -2, 0); r.r:SetJustifyH("RIGHT"); r.r:SetWidth(96)
    r.l = FT.ui.text(r, "text", "small"); r.l:SetPoint("LEFT", 2, 0); r.l:SetWordWrap(false)
    if withSpark then
      r.spark = FT.ui.chart(r, 54, 14, false)
      r.spark:SetPoint("RIGHT", r.r, "LEFT", -6, 0)
      r.l:SetPoint("RIGHT", r.spark, "LEFT", -6, 0)
    else
      r.l:SetPoint("RIGHT", r.r, "LEFT", -6, 0)
    end
    r:SetScript("OnClick", function(self) if self.id then FT.openTicker(self.id) end end)
    r:SetScript("OnEnter", function(self) if self.id then GameTooltip:SetOwner(self, "ANCHOR_RIGHT"); pcall(GameTooltip.SetHyperlink, GameTooltip, "item:" .. self.id); GameTooltip:AddLine("Click: 7-day chart", 0.6, 0.65, 0.7); GameTooltip:Show() end end)
    r:SetScript("OnLeave", function() GameTooltip:Hide() end)
    r:Hide()
    t.rows[i] = r
  end
end

local function fillRows(t, items, fn)
  for i, r in ipairs(t.rows) do
    local it = items[i]
    if it then r.id = it.id; fn(r, it); r:Show() else r.id = nil; r:Hide() end
  end
end

-- one profession: name and skill, a skill bar, then best profit and next skill-up
local function profRow(t, i, w)
  local r = CreateFrame("Frame", nil, t)
  r:SetSize(w - 20, 44)
  r:SetPoint("TOPLEFT", 10, -26 - (i - 1) * 46)
  r.name = FT.ui.text(r, "text", "small"); r.name:SetPoint("TOPLEFT", 0, 0)
  r.best = FT.ui.text(r, "text", "small"); r.best:SetPoint("TOPRIGHT", 0, 0); r.best:SetJustifyH("RIGHT")
  r.best:SetWidth(w - 150); r.best:SetWordWrap(false)
  local bg = r:CreateTexture(nil, "BACKGROUND")
  bg:SetTexture("Interface\\Buttons\\WHITE8x8")
  bg:SetPoint("TOPLEFT", 0, -16); bg:SetSize(w - 20, 4)
  r.bg = bg
  local bar = r:CreateTexture(nil, "ARTWORK")
  bar:SetTexture("Interface\\Buttons\\WHITE8x8")
  bar:SetPoint("TOPLEFT", 0, -16); bar:SetSize(1, 4)
  r.bar = bar
  r.next = FT.ui.text(r, "muted", "small"); r.next:SetPoint("TOPLEFT", 0, -24)
  r.next:SetWidth(w - 20); r.next:SetWordWrap(false)
  r:Hide()
  return r
end

FT.addPage("home", "Home", "Interface\\Icons\\INV_Misc_Coin_01", function(f)
  local w3 = math.floor((CW - 24) / 3)
  f.bags = statTile(f, "Your bags", 0, 0, w3, 84)
  f.prices = statTile(f, "Realm prices", w3 + 8, 0, w3, 84)
  f.scan = statTile(f, "Your scan", (w3 + 8) * 2, 0, w3, 84)
  f.scan:EnableMouse(true)
  f.scan:SetScript("OnEnter", function(self)
    GameTooltip:SetOwner(self, "ANCHOR_BOTTOM")
    GameTooltip:AddLine("Your scan", 1, 0.82, 0)
    GameTooltip:AddLine("Scanning at the Auction House gives you live prices in your own tooltips.", 1, 1, 1, true)
    GameTooltip:AddLine("Craft costs, profits, charts and this page use ForeverTicker's realm prices, which the app "
      .. "brings in every 10 minutes from Blizzard's auction data.", 0.8, 0.8, 0.8, true)
    GameTooltip:AddLine("With sharing on, your scan is also sent to ForeverTicker (anonymously). The more players share, "
      .. "the closer the realm prices get to live between Blizzard's hourly snapshots.", 0.6, 0.85, 0.6, true)
    GameTooltip:Show()
  end)
  f.scan:SetScript("OnLeave", function() GameTooltip:Hide() end)
  local w2 = math.floor((CW - 16) / 2)
  f.watch = tile(f, "Your watchlist", 0, -92, w2, 150)
  tileRows(f.watch, 6, true)
  f.profs = tile(f, "Your professions", w2 + 8, -92, w2, 150)
  f.profs.rows = { profRow(f.profs, 1, w2), profRow(f.profs, 2, w2), profRow(f.profs, 3, w2) }
  f.deals = tile(f, "Below usual price right now", 0, -250, w2, 128)
  tileRows(f.deals, 5, false)
  f.movers = tile(f, "Movers this week", w2 + 8, -250, w2, 128)
  tileRows(f.movers, 5, true)
  f.tips = para(f, "text", CW - 20, 0, -384)
  f.tips:SetSpacing(3)
  f.tips:SetText(FT.homeTip())
end, function(f)
  local db = ForeverTickerDB
  local th = FT.theme()
  f.tips:SetText(FT.homeTip())
  -- bags
  -- what the bags are worth: AH price after the cut, but a soulbound item (a bind-on-equip piece
  -- once worn) can't be sold there, so it counts at what you'd really get: vendor, or disenchanting
  -- when you're an enchanter and it's a near-sure win
  local total, n, nb = 0, 0, 0
  local noDE = not (FT.char().profs and FT.char().profs.Enchanting)
  for _, it in ipairs(FT.bagItems()) do
    if it.bound then
      local _, v = FT.bestUse(it.id, true, noDE)
      if v and v > 0 then total = total + v * (it.count or 1); nb = nb + 1 end
    else
      local p = FT.marketPrice(it.id)
      if p then total = total + p * (it.count or 1) * (1 - FT.AH_CUT); n = n + 1 end
    end
  end
  f.bags.big:SetText(FT.fmtShort(total))
  f.bags.body:SetText(hx("muted") .. n .. " to sell on the AH (after the 5% cut)"
    .. (nb > 0 and (", " .. nb .. " soulbound at vendor or disenchant value") or "") .. "|r")
  -- realm prices
  local d = FT.data()
  if d then
    local fr = FT.freshness()
    f.prices.big:SetText(hx(fr.colour) .. fr.text .. "|r")
    local nl = FT.liveCount()
    f.prices.body:SetText((fr.reload and hx("gold") or hx("muted")) .. fr.hint .. "|r" .. hx("muted")
      .. (nl > 0 and (". " .. hx("accent") .. "+" .. nl .. "|r" .. hx("muted") .. " newer from ForeverTicker players") or "")
      .. ".|r")
  else
    f.prices.big:SetText(hx("bad") .. "None yet|r")
    f.prices.body:SetText(hx("muted") .. "Free app or price file:\nforeverticker.com|r")
  end
  -- your scan
  local ls = db.localScan or {}
  local q = FT.floorQueued()
  local sent = FT.floorSent()
  f.scan.big:SetText((ls.ts or 0) > 0 and FT.fmtAge(ls.ts) or (hx("muted") .. "Not yet|r"))
  f.scan.body:SetText(hx("muted") .. "Live prices in your tooltips. " .. (FT.sharing()
    and (hx("good") .. "Shared|r" .. hx("muted") .. " with the Floor" .. ((q > 0 and (", " .. q .. " waiting for the app"))
      or (sent and (", all sent " .. FT.fmtAge(sent.at))) or "") .. ".")
    or "Sharing off.") .. "|r")
  -- watchlist (suggestions while it's empty)
  local w = {}
  for _, id in ipairs(db.ui.watch or {}) do w[#w + 1] = { id = id } end
  local sug = #w == 0
  if sug then w = suggestions(5) end
  f.watch.title:SetText(sug and "Suggested for you" or "Your watchlist")
  f.watch.body:SetText(#w == 0 and (hx("muted") .. FT.chartKeyLabel() .. "-click any item and press Watch to follow its price here.|r") or "")
  fillRows(f.watch, w, function(r, it)
    local h = FT.history(it.id)
    local now = FT.marketPrice(it.id)
    r.l:SetText(FT.itemLabel(it.id, 14))
    r.spark:SetHistory(h)
    r.r:SetText((now and FT.fmtShort(now) or "--") .. (h and (" " .. FT.fmtChange(h.change, 0)) or ""))
  end)
  -- professions
  local mine = FT.myProfessions()
  f.profs.body:SetText(#mine == 0 and (hx("muted") .. "Open your profession windows once to see your skill, next skill-up and best crafts here.|r") or "")
  for i, r in ipairs(f.profs.rows) do
    local p = mine[i]
    if not p then r:Hide() else
      local max = p.max > 0 and p.max or 300
      r.name:SetText(hx("text") .. p.name .. "|r  " .. hx("muted") .. p.rank .. "/" .. max .. "|r")
      local best = FT.bestRecipes(p.name, { known = FT.knownCount(p.name) > 0, limit = 1, skipCooldown = true })[1]
      r.best:SetText(best and best.profit and best.profit > 0
        and (hx("muted") .. "best: |r" .. FT.recipeName(best.r) .. " " .. hx("good") .. "+" .. FT.fmtShort(best.profit) .. "|r") or "")
      r.bg:SetColorTexture(th.line[1], th.line[2], th.line[3], 0.8)
      r.bar:SetColorTexture(th.accent[1], th.accent[2], th.accent[3], 1)
      r.bar:SetWidth(math.max(1, (r.bg:GetWidth() or 200) * math.min(1, p.rank / max)))
      local nxt = FT.nextSkillUp(p.name)
      r.next:SetText(nxt and ("next skill-up: " .. FT.SKILL_HEX[nxt.color] .. FT.recipeName(nxt.r) .. "|r " .. FT.fmtShort(nxt.per))
        or (FT.knownCount(p.name) == 0 and ("open your " .. p.name .. " window to load your recipes") or ""))
      r:Show()
    end
  end
  -- below usual
  local deals = FT.belowUsual(5)
  f.deals.body:SetText(#deals == 0 and (hx("muted") .. "Nothing well under its usual price right now.|r") or "")
  fillRows(f.deals, deals, function(r, it)
    r.l:SetText(FT.itemLabel(it.id, 14))
    r.r:SetText(FT.fmtShort(it.min) .. " " .. hx("good") .. "-" .. math.floor(it.off * 100 + 0.5) .. "%|r")
  end)
  -- movers
  local up, down = FT.movers(3)
  local mv = {}
  for _, e in ipairs(up) do mv[#mv + 1] = e end
  for i = 1, math.min(2, #down) do mv[#mv + 1] = down[i] end
  f.movers.body:SetText(#mv == 0 and (hx("muted") .. "Needs the 7-day history: update the app and let it sync.|r") or "")
  fillRows(f.movers, mv, function(r, it)
    r.l:SetText(FT.itemLabel(it.id, 14))
    r.spark:SetHistory(it.hist)
    r.r:SetText(FT.fmtChange(it.change, 0))
  end)
end)

-- ---------------------------------------------------------------------------
-- Prices: search any item
-- ---------------------------------------------------------------------------
local function priceDetail(id)
  local row = FT.row(id)
  local n = FT.num
  local h = FT.history(id)
  local lines = { FT.itemLabel(id, 18) .. (h and ("   " .. FT.fmtChange(h.change) .. hx("muted") .. " 7 days|r") or ""), "" }
  local mk, mn = FT.num(row, "market"), FT.num(row, "min")
  if mk and mn and mn <= mk * 0.85 then
    lines[#lines + 1] = hx("good") .. "Cheapest listing is " .. math.floor((1 - mn / mk) * 100 + 0.5) .. "% under its usual price|r"
  end
  -- grouped by where the numbers come from, like the tooltip
  local pending
  local function section(title, detail) pending = hx("gold") .. title .. "|r" .. (detail and (hx("muted") .. "  " .. detail .. "|r") or "") end
  local function add(label, val)
    if not val then return end
    if pending then if #lines > 2 then lines[#lines + 1] = "" end; lines[#lines + 1] = pending; pending = nil end
    lines[#lines + 1] = hx("muted") .. label .. "|r  " .. val
  end
  local d = FT.data()
  local snap = (d and tonumber(d.snapshot)) or FT.updated()
  local lv = FT.live(id)
  section("Blizzard API", snap > 0 and ("as of " .. FT.fmtClock(snap)) or nil)
  add("Price", n(row, "market") and g(n(row, "market")))
  add("7-day average", n(row, "avg7") and g(n(row, "avg7")))
  add("Cheapest listing", n(row, "min") and g(n(row, "min")))
  add("Typical listing", n(row, "p5") and g(n(row, "p5")))
  add("Listed", n(row, "qty") and tostring(n(row, "qty")))
  add("Region average", n(row, "region") and g(n(row, "region")))
  add("Sells", FT.sellRateText(id))
  section("ForeverTicker", lv and ("as of " .. FT.fmtClock(lv.at) .. ", shared by " .. lv.installs .. (lv.installs == 1 and " player" or " players")) or "shared scans")
  if lv then
    add("Price", g(lv.p5) .. hx("muted") .. "  cheapest " .. g(lv.min) .. ", " .. FT.fmtAge(lv.at) .. ", "
      .. lv.installs .. (lv.installs == 1 and " player" or " players") .. "|r")
  elseif row then
    add("Price", hx("muted") .. (FT.sharing() and "none newer than Blizzard's yet" or "share your scans in /ft to see players' prices here") .. "|r")
  end
  local sp, ts = FT.scanPrice(id)
  if sp then section("Your scan", "as of " .. FT.fmtClock(ts)); add("Price", g(sp)) end
  section("Value")
  local craft = n(row, "craft")
  add("Craft cost", craft and (g(craft) .. (n(row, "farm") and "  + farmed materials" or "")))
  local de = FT.deValue(id)
  add("Disenchant value", de and g(de))
  add("Vendor pays", FT.vendorPrice(id) and g(FT.vendorPrice(id)))
  pending = nil
  if FT.have(id) > 0 then lines[#lines + 1] = ""; lines[#lines + 1] = hx("muted") .. "You have|r  " .. FT.have(id) end
  if #lines == 2 then lines[#lines + 1] = hx("muted") .. "No prices for this item on your realm yet.|r" end
  return table.concat(lines, "\n")
end

-- The Home page's tip: the price chart is one of the best features, so it's said where everyone
-- looks first, with the key the player actually has set
function FT.homeTip()
  local key = FT.chartKeyLabel()
  return hx("gold") .. "Tip:|r  " .. hx("accent") .. key .. " + click|r any item, anywhere (your bags, a link in chat, "
    .. "the Auction House), for its 7-day price chart. Change the key in " .. hx("accent") .. "Settings|r.\n"
    .. hx("muted") .. "Click any item on this page for its chart too. Hover a tile for what it means.|r"
end

FT.addPage("prices", "Prices", "Interface\\Icons\\INV_Misc_Spyglass_03", function(f)
  header(f, "Search any item", 0, 0)
  local box = FT.ui.edit(f, 260)
  box:SetPoint("TOPLEFT", 6, -24)
  local hint = para(f, "muted", 300, 280, -28)
  hint:SetText("Shift-click an item in your bags to search it")
  local detail = FT.ui.panel(f, "panel")
  detail:SetPoint("TOPLEFT", 330, -54)
  detail:SetPoint("BOTTOMRIGHT", 0, 0)
  local chart = FT.ui.chart(detail, CW - 370, 90, true)
  chart:SetPoint("TOPLEFT", 12, -12)
  f.chart = chart
  local dt = FT.ui.text(detail, "text", "small")
  dt:SetPoint("TOPLEFT", 12, -112)
  dt:SetWidth(CW - 350)
  dt:SetSpacing(3)
  f.detail = dt
  local open = FT.ui.button(detail, "7-day ticker", 100, 20, function() if f.shown then FT.openTicker(f.shown) end end)
  open:SetPoint("BOTTOMLEFT", 12, 10)
  local watch
  watch = FT.ui.button(detail, "Watch", 70, 20, function()
    if f.shown then watch:Select(FT.toggleWatch(f.shown)) end
  end)
  watch:SetPoint("LEFT", open, "RIGHT", 6, 0)
  f.watchBtn = watch
  local L = FT.ui.list(f, 22, function(r)
    r.fs = FT.ui.text(r, "text", "small")
    r.fs:SetPoint("LEFT", 6, 0)
    r.fs:SetWidth(200)
    r.pr = FT.ui.text(r, "muted", "small")
    r.pr:SetPoint("RIGHT", -6, 0)
    r:SetScript("OnClick", function(self) f.pick = self.id; f.show(self.id) end)
  end, function(r, it)
    r.id = it.id
    r._sel = it.id == f.shown
    r.fs:SetText(it.name)
    local p = FT.marketPrice(it.id)
    r.pr:SetText(p and gs(p) or "")
  end)
  L.scroll:SetPoint("TOPLEFT", 0, -54)
  L.scroll:SetPoint("BOTTOMLEFT", 0, 0)
  L.scroll:SetWidth(300)
  f.list = L
  local function search()
    local q = string.lower(strtrim(box:GetText() or ""))
    local d = FT.data()
    local res = {}
    if d and d.names and #q >= 2 then
      for id, name in pairs(d.names) do
        local ln = string.lower(name)
        if ln:find(q, 1, true) then res[#res + 1] = { id = id, name = name, starts = ln:sub(1, #q) == q } end
      end
      table.sort(res, function(a, b)
        if a.starts ~= b.starts then return a.starts end
        return #a.name < #b.name
      end)
      for i = #res, 81, -1 do res[i] = nil end
    end
    L:SetItems(res, 276)
    if res[1] and not f.pick then f.show(res[1].id) end
  end
  f.show = function(id)
    f.shown = id
    for _, r in ipairs(L.rows) do r:SetSel(r:IsShown() and r.id == id) end
    dt:SetText(priceDetail(id))
    local h = FT.history(id)
    chart:SetHistory(h)
    watch:Select(FT.watching(id))
  end
  box:SetScript("OnTextChanged", function() f.pick = nil; search() end)
  f.box = box
  f.searchFor = function(q)
    if box:GetText() ~= q then box:SetText(q) end
  end
  FT.searchPrice = function(id)
    FT.openWindow("prices")
    local name = FT.itemName(id)
    if name then box:SetText(name) end
    f.pick = id
    f.show(id)
  end
end, function(f)
  if not FT.data() then f.detail:SetText(hx("bad") .. FT.NO_PRICES .. "|r")
  elseif not FT.data().names then f.detail:SetText(hx("muted") .. "Update the ForeverTicker app to search by name.|r") end
end)

-- ---------------------------------------------------------------------------
-- Crafting: your professions' recipes by profit
-- ---------------------------------------------------------------------------
FT.addPage("crafting", "Crafting", "Interface\\Icons\\Trade_BlackSmithing", function(f)
  local db = ForeverTickerDB
  f.tabs = {}
  f.knownOnly = FT.ui.check(f, "Only recipes I know", function() return db.ui.knownOnly end,
    function(v) db.ui.knownOnly = v; FT.refreshWindow() end)
  f.knownOnly:SetPoint("TOPLEFT", 0, -58)
  f.noCd = FT.ui.check(f, "Hide cooldown recipes", function() return db.ui.hideCd end,
    function(v) db.ui.hideCd = v; FT.refreshWindow() end)
  f.noCd:SetPoint("TOPLEFT", 200, -58)
  f.note = para(f, "muted", CW - 20, 0, -84)
  f.note:SetHeight(30)
  local cols = {
    { "Recipe", 6, "Coloured by your chance of a skill-up: orange always, yellow often, green rarely, grey never. Red: you can't learn it yet." },
    { "Cost each", 262, "What one costs to make: materials at today's prices, crafting any part you can make if that's cheaper." },
    { "Sells for", 352, "What one sells for on the AH, after the 5% AH cut." },
    { "Profit", 442, "Sells for minus Cost each, per item." },
    { "Sold/day", 532, "How many sell on your realm per day, from ForeverTicker's tracking of the AH." } }
  for _, c in ipairs(cols) do
    local h = CreateFrame("Frame", nil, f)
    h:SetPoint("TOPLEFT", c[2], -120)
    h:SetSize(84, 14)
    local fs = FT.ui.text(h, "muted", "small")
    fs:SetPoint("LEFT", 0, 0)
    fs:SetText(c[1])
    h:EnableMouse(true)
    h:SetScript("OnEnter", function(self)
      GameTooltip:SetOwner(self, "ANCHOR_TOP")
      GameTooltip:AddLine(c[1], 1, 0.82, 0)
      GameTooltip:AddLine(c[3], 0.9, 0.9, 0.9, true)
      GameTooltip:Show()
    end)
    h:SetScript("OnLeave", function() GameTooltip:Hide() end)
  end
  local L = FT.ui.list(f, 22, function(r)
    r.n = FT.ui.text(r, "text", "small"); r.n:SetPoint("LEFT", 6, 0); r.n:SetWidth(250); r.n:SetWordWrap(false)
    r.c = FT.ui.text(r, "text", "small"); r.c:SetPoint("LEFT", 262, 0)
    r.s = FT.ui.text(r, "text", "small"); r.s:SetPoint("LEFT", 352, 0)
    r.p = FT.ui.text(r, "text", "small"); r.p:SetPoint("LEFT", 442, 0)
    r.d = FT.ui.text(r, "muted", "small"); r.d:SetPoint("LEFT", 532, 0)
    r:SetScript("OnEnter", function(self)
      local it = self.it
      if not it then return end
      GameTooltip:SetOwner(self, "ANCHOR_RIGHT")
      GameTooltip:AddLine(FT.recipeName(it.r), 1, 0.82, 0)
      for _, m in ipairs(it.r.mats) do
        local have = FT.have(m[1])
        local p = FT.marketPrice(m[1]) or FT.vendorPrice(m[1])
        GameTooltip:AddDoubleLine(m[2] .. " x " .. (FT.itemName(m[1]) or ("item " .. m[1])),
          (have > 0 and ("have " .. have .. "  ") or "") .. (p and FT.fmtGold(p * m[2]) or "?"), 0.9, 0.9, 0.9, 0.8, 0.8, 0.8)
      end
      if it.r.yield and it.r.yield ~= 1 then GameTooltip:AddLine(string.format("Makes %.1f on average", it.r.yield), 0.6, 0.65, 0.7) end
      if it.r.farm then GameTooltip:AddLine("Leaves out soulbound materials you farm", 0.98, 0.75, 0.15) end
      if it.r.cooldown then GameTooltip:AddLine("Has a cooldown", 0.98, 0.75, 0.15) end
      if it.profit and it.per and it.per > 0 then
        GameTooltip:AddLine(string.format("Margin %d%% after the AH cut", math.floor(it.profit / it.per * 100 + 0.5)), 0.6, 0.85, 0.6)
      end
      if it.r.out then GameTooltip:AddLine("Click: 7-day chart", 0.6, 0.65, 0.7) end
      GameTooltip:Show()
    end)
    r:SetScript("OnLeave", function() GameTooltip:Hide() end)
    r:SetScript("OnClick", function(self) if self.it and self.it.r.out then FT.openTicker(self.it.r.out) end end)
  end, function(r, it)
    r.it = it
    local col = it.color and FT.SKILL_HEX[it.color] or ""
    local icon = it.r.out and select(10, FT.itemInfo(it.r.out))
    r.n:SetText((icon and ("|T" .. icon .. ":14:14:0:0|t ") or "") .. col .. FT.recipeName(it.r) .. (col ~= "" and "|r" or ""))
    r.c:SetText(gs(it.per))
    r.s:SetText(it.net and gs(it.net) or "--")
    r.p:SetText(it.profit and ((it.profit >= 0 and hx("good") .. "+" or hx("bad")) .. gs(it.profit) .. "|r") or "--")
    r.d:SetText(it.r.out and FT.speedTag(it.r.out) or "")
  end)
  L.scroll:SetPoint("TOPLEFT", 0, -136)
  L.scroll:SetPoint("BOTTOMRIGHT", -22, 0)
  f.list = L
end, function(f)
  local db = ForeverTickerDB
  local d = FT.data()
  if not d or not d.profs then
    f.note:SetText(hx("bad") .. "No recipes in your price file yet.|r Update the ForeverTicker app, let it sync, then /reload.")
    f.list:SetItems({})
    return
  end
  -- profession tabs: yours first, then the rest
  local mine, seen, profs = FT.myProfessions(), {}, {}
  local listed = {}
  for _, p in ipairs(d.profs) do listed[p] = not FT.GATHERING[p] end
  for _, p in ipairs(mine) do if listed[p.name] and not seen[p.name] then profs[#profs + 1] = p.name; seen[p.name] = true end end
  for _, p in ipairs(d.profs) do if listed[p] and not seen[p] then profs[#profs + 1] = p; seen[p] = true end end
  f.prof = (f.prof and seen[f.prof]) and f.prof or profs[1]
  local perRow, tw = 5, 112
  for i, p in ipairs(profs) do
    local b = f.tabs[i]
    if not b then
      b = FT.ui.button(f, "", tw, 22)
      f.tabs[i] = b
    end
    b:ClearAllPoints()
    b:SetPoint("TOPLEFT", ((i - 1) % perRow) * (tw + 4), -math.floor((i - 1) / perRow) * 26)
    b:SetLabel(p)
    b:SetScript("OnClick", function() f.prof = p; FT.refreshWindow() end)
    b:Select(p == f.prof)
    b:Show()
  end
  for i = #profs + 1, #f.tabs do f.tabs[i]:Hide() end
  local known = FT.knownCount(f.prof)
  if db.ui.knownOnly == nil then db.ui.knownOnly = known > 0 end
  f.knownOnly:Refresh(); f.noCd:Refresh()
  local only = db.ui.knownOnly and known > 0
  local list = FT.bestRecipes(f.prof, { known = only, skipCooldown = db.ui.hideCd })
  local rank = FT.char().profs[f.prof] and FT.char().profs[f.prof].rank
  local realm = (d.realm or "your realm"):gsub(" • ", " ")
  local intro = hx("text") .. "What each recipe costs to make and sells for on " .. realm .. " right now, most profitable first.|r"
  local status
  if known > 0 then
    status = (rank and (f.prof .. " " .. rank .. ":  ") or "") .. known .. " recipes you know with prices here"
      .. (only and "" or "  (showing all recipes)") .. ".  Hover a column name for what it means."
  else
    status = hx("gold") .. "Open your " .. f.prof .. " window once so ForeverTicker knows which recipes you have.|r"
      .. "  Showing every recipe meanwhile."
  end
  f.note:SetText(intro .. "\n" .. status)
  f.list:SetItems(list, CW - 30)
end)

-- ---------------------------------------------------------------------------
-- Leveling: the next steps of the cheapest route from your skill, and what to buy for them.
-- The full route (every step, costs, skipping recipes) is on the website.
-- ---------------------------------------------------------------------------
local LEVEL_SPAN = 25
FT.addPage("leveling", "Leveling", "Interface\\Icons\\INV_Misc_Book_09", function(f)
  f.tabs = {}
  f.note = para(f, "text", CW - 20, 0, -58)
  f.note:SetWordWrap(false)
  local scols = { { "Skill", 6 }, { "Craft", 70 }, { "Crafts", 362 }, { "Learn from", 430 } }
  for _, c in ipairs(scols) do
    local h = FT.ui.text(f, "muted", "small"); h:SetPoint("TOPLEFT", c[2], -80); h:SetText(c[1])
  end
  local S = FT.ui.list(f, 22, function(r)
    r.k = FT.ui.text(r, "muted", "small"); r.k:SetPoint("LEFT", 6, 0)
    r.n = FT.ui.text(r, "text", "small"); r.n:SetPoint("LEFT", 70, 0); r.n:SetWidth(284); r.n:SetWordWrap(false)
    r.c = FT.ui.text(r, "text", "small"); r.c:SetPoint("LEFT", 362, 0)
    r.l = FT.ui.text(r, "muted", "small"); r.l:SetPoint("LEFT", 430, 0)
    r:SetScript("OnEnter", function(self)
      local st = self.st
      if not st then return end
      GameTooltip:SetOwner(self, "ANCHOR_RIGHT")
      GameTooltip:AddLine(FT.stepName(st.s), 1, 0.82, 0)
      GameTooltip:AddLine("Skill " .. st.from .. " to " .. st.to .. ": about " .. st.left .. " crafts", 0.9, 0.9, 0.9)
      if st.s.r then
        for _, m in ipairs(st.s.r.mats) do
          GameTooltip:AddDoubleLine((m[2] * st.left) .. " x " .. (FT.itemName(m[1]) or ("item " .. m[1])),
            "have " .. FT.have(m[1]), 0.9, 0.9, 0.9, 0.7, 0.7, 0.7)
        end
      end
      GameTooltip:AddLine("Includes a few extra crafts for unlucky skill-ups.", 0.6, 0.65, 0.7)
      if st.s.r and st.s.r.out then GameTooltip:AddLine("Click: 7-day chart", 0.6, 0.65, 0.7) end
      GameTooltip:Show()
    end)
    r:SetScript("OnLeave", function() GameTooltip:Hide() end)
    r:SetScript("OnClick", function(self) if self.st and self.st.s.r and self.st.s.r.out then FT.openTicker(self.st.s.r.out) end end)
  end, function(r, st)
    r.st = st
    local rank = f.rank
    local col = st.s.r and FT.SKILL_HEX[FT.skillColor(st.s.r, rank) or ""] or ""
    local icon = st.s.r and st.s.r.out and FT.itemIcon(st.s.r.out)
    r.k:SetText(st.from .. "-" .. st.to)
    r.n:SetText((icon and ("|T" .. icon .. ":14:14:0:0|t ") or "") .. col .. FT.stepName(st.s) .. (col ~= "" and "|r" or ""))
    r.c:SetText(tostring(st.left))
    local known = FT.knows(f.prof, st.s.rid)
    local src = st.s.src == "Trainer?" and "Trainer" or st.s.src
    r.l:SetText(known and (hx("good") .. "known|r") or (src ~= "" and src or "--"))
  end)
  S.scroll:SetPoint("TOPLEFT", 0, -96)
  S.scroll:SetSize(CW - 22, 22 * 6)
  f.steps = S

  f.shopTitle = header(f, "To buy for these steps", 0, -238)
  f.total = FT.ui.text(f, "text", "small")
  f.total:SetPoint("TOPRIGHT", -24, -240)
  local bcols = { { "Item", 6 }, { "Need", 300 }, { "Have", 350 }, { "Buy", 400 }, { "Each", 446 }, { "Total", 516 } }
  for _, c in ipairs(bcols) do
    local h = FT.ui.text(f, "muted", "small"); h:SetPoint("TOPLEFT", c[2], -260); h:SetText(c[1])
  end
  local B = FT.ui.list(f, 22, function(r)
    r.n = FT.ui.text(r, "text", "small"); r.n:SetPoint("LEFT", 6, 0); r.n:SetWidth(288); r.n:SetWordWrap(false)
    r.nd = FT.ui.text(r, "muted", "small"); r.nd:SetPoint("LEFT", 300, 0)
    r.h = FT.ui.text(r, "muted", "small"); r.h:SetPoint("LEFT", 350, 0)
    r.b = FT.ui.text(r, "text", "small"); r.b:SetPoint("LEFT", 400, 0)
    r.ea = FT.ui.text(r, "text", "small"); r.ea:SetPoint("LEFT", 446, 0)
    r.t = FT.ui.text(r, "text", "small"); r.t:SetPoint("LEFT", 516, 0)
    r:SetScript("OnEnter", function(self)
      local e = self.item
      if not e then return end
      GameTooltip:SetOwner(self, "ANCHOR_RIGHT")
      GameTooltip:AddLine(FT.itemName(e.id) or ("item " .. e.id), 1, 0.82, 0)
      if e.kind ~= "mat" then GameTooltip:AddLine("Pattern for a step above, from the " .. (e.kind == "AH" and "auction house" or "vendor"), 0.9, 0.9, 0.9) end
      if e.vendor then GameTooltip:AddLine("Cheapest from a vendor", 0.9, 0.9, 0.9) end
      if e.craftable then GameTooltip:AddLine("You can also craft this yourself", 0.6, 0.85, 0.6) end
      GameTooltip:AddLine("Have = bags + bank on this character. Click: 7-day chart", 0.6, 0.65, 0.7)
      GameTooltip:Show()
    end)
    r:SetScript("OnLeave", function() GameTooltip:Hide() end)
    r:SetScript("OnClick", function(self) if self.item then FT.openTicker(self.item.id) end end)
  end, function(r, e)
    r.item = e
    local tag = e.kind ~= "mat" and (hx("gold") .. " (pattern)|r") or (e.vendor and (hx("muted") .. " (vendor)|r") or "")
    r.n:SetText(FT.itemLabel(e.id) .. tag)
    r.nd:SetText(tostring(e.need))
    r.h:SetText(tostring(e.have))
    r.b:SetText(e.buy > 0 and (hx("gold") .. e.buy .. "|r") or (hx("good") .. "done|r"))
    r.ea:SetText(e.each and gs(e.each) or (e.craftable and "craft" or "--"))
    r.t:SetText((e.buy > 0 and e.each) and gs(e.each * e.buy) or "")
  end)
  B.scroll:SetPoint("TOPLEFT", 0, -276)
  B.scroll:SetPoint("BOTTOMRIGHT", -22, 40)
  f.shop = B
  f.legacy = para(f, "text", CW - 20, 0, 0)
  f.legacy:ClearAllPoints()
  f.legacy:SetPoint("BOTTOMLEFT", 0, 22)
  f.legacy:SetWordWrap(false)
  f.foot = para(f, "muted", CW - 180, 0, 0)
  f.foot:ClearAllPoints()
  f.foot:SetPoint("BOTTOMLEFT", 0, 2)
  f.foot:SetText("Full route, costs and recipes you can skip: foreverticker.com, Leveling tab.")
  f.export = FT.ui.button(f, "Copy Auctionator list", 150, 20, function()
    local ids = {}
    for _, e in ipairs(f.shopItems or {}) do
      if e.buy > 0 and not e.vendor and e.kind ~= "Vendor" then ids[#ids + 1] = e.id end
    end
    FT.copyAuctionatorList("ForeverTicker " .. (f.prof or "Leveling"), ids)
  end)
  f.export.tip = "A shopping list for Auctionator with everything above you still need from the Auction House "
    .. "(not vendor goods)."
  f.export:SetPoint("BOTTOMRIGHT", -24, 0)
end, function(f)
  local profs = FT.routeProfessions()
  if #profs == 0 then
    f.note:SetText(hx("bad") .. "No leveling routes in your price file yet.|r Let the ForeverTicker app sync, then /reload.")
    f.steps:SetItems({}); f.shop:SetItems({}); f.total:SetText(""); f.legacy:SetText(""); f.shopItems = {}
    for _, b in ipairs(f.tabs) do b:Hide() end
    return
  end
  -- profession tabs: yours first, then the rest
  local has, seen, list = {}, {}, {}
  for _, p in ipairs(profs) do has[p] = true end
  for _, p in ipairs(FT.myProfessions()) do if has[p.name] and not seen[p.name] then list[#list + 1] = p.name; seen[p.name] = true end end
  for _, p in ipairs(profs) do if not seen[p] then list[#list + 1] = p; seen[p] = true end end
  f.prof = (f.prof and seen[f.prof]) and f.prof or list[1]
  local perRow, tw = 5, 112
  for i, p in ipairs(list) do
    local b = f.tabs[i]
    if not b then b = FT.ui.button(f, "", tw, 22); f.tabs[i] = b end
    b:ClearAllPoints()
    b:SetPoint("TOPLEFT", ((i - 1) % perRow) * (tw + 4), -math.floor((i - 1) / perRow) * 26)
    b:SetLabel(p)
    b:SetScript("OnClick", function() f.prof = p; FT.refreshWindow() end)
    b:Select(p == f.prof)
    b:Show()
  end
  for i = #list + 1, #f.tabs do f.tabs[i]:Hide() end

  local mine = FT.char().profs[f.prof]
  f.rank = mine and mine.rank or nil
  local rank = f.rank or 1
  local steps = FT.nextSteps(f.prof, rank, LEVEL_SPAN) or {}
  if #steps == 0 then
    f.note:SetText(hx("good") .. f.prof .. " " .. rank .. ": you're past the end of the route.|r")
    f.steps:SetItems({}); f.shop:SetItems({}); f.total:SetText(""); f.legacy:SetText(""); f.shopItems = {}
    return
  end
  local upto = steps[#steps].to
  if mine then
    f.note:SetText(f.prof .. " " .. rank .. (mine.max and mine.max > 0 and ("/" .. mine.max) or "")
      .. "  -  cheapest route to " .. upto .. hx("muted") .. "  (colour = skill-up at your skill)|r")
  else
    f.note:SetText(hx("gold") .. "You don't have " .. f.prof .. " on this character.|r Showing the route from skill 1 to " .. upto .. ".")
  end
  f.steps:SetItems(steps, CW - 30)
  local shop, total, unpriced = FT.levelShopping(f.prof, steps)
  f.total:SetText("Total " .. hx("gold") .. g(total) .. "|r" .. (unpriced > 0 and ("  " .. hx("bad") .. unpriced .. " without a price|r") or ""))
  f.shopItems = shop
  f.shop:SetItems(shop, CW - 30)
  -- Legacy Point: the next 150 / 225 / 300 milestone and what the route still needs bought to get there
  local m = mine and FT.nextLegacy(f.prof, rank)
  if m then
    local _, toM = FT.levelShopping(f.prof, FT.stepsTo(f.prof, rank, m))
    f.legacy:SetText(hx("accent") .. "Legacy Point at " .. m .. "|r  " .. (m - rank) .. " points away, about "
      .. hx("gold") .. g(toM) .. "|r to buy" .. hx("muted") .. " (if you haven't earned it on another character)|r")
  elseif mine and FT.LEGACY_PROFS[f.prof] then
    f.legacy:SetText(hx("good") .. "All three " .. f.prof .. " Legacy Points reached on this character.|r")
  else
    f.legacy:SetText(FT.LEGACY_PROFS[f.prof] and (hx("muted") .. f.prof .. " gives a Legacy Point at 150, 225 and 300.|r") or "")
  end
end)

-- ---------------------------------------------------------------------------
-- Raid Consumes: your kit, what you still need, buy or craft
-- ---------------------------------------------------------------------------
FT.KITS = {
  { "Tank", { { 13510, 1 }, { 250329, 6 }, { 13453, 3 }, { 20004, 3 }, { 9088, 6 }, { 250068, 12 }, { 12404, 6 }, { 13455, 4 }, { 13446, 4 }, { 5634, 2 } } },
  { "Physical DPS", { { 13510, 1 }, { 13452, 6 }, { 246948, 9 }, { 20452, 12 }, { 18262, 6 }, { 250943, 4 }, { 13446, 2 }, { 5634, 2 } } },
  { "Caster", { { 13512, 1 }, { 13454, 3 }, { 250337, 6 }, { 13933, 12 }, { 20749, 6 }, { 250937, 4 }, { 13444, 6 }, { 13446, 2 } } },
  { "Healer", { { 13511, 1 }, { 250333, 6 }, { 250341, 6 }, { 249870, 12 }, { 20748, 6 }, { 13444, 8 }, { 250949, 3 }, { 20520, 4 } } },
}

-- What you still need: { {id, want, have, need, buyEach, craftEach} }
function FT.consumesNeeds()
  local out = {}
  for _, e in ipairs(FT.char().consumes) do
    local have = FT.have(e[1])
    local need = math.max(0, (e[2] or 0) - have)
    local row = FT.row(e[1])
    out[#out + 1] = { id = e[1], want = e[2] or 0, have = have, need = need,
      buy = FT.marketPrice(e[1]), craft = row and FT.num(row, "craft") }
  end
  return out
end

FT.addPage("consumes", "Raid Consumes", "Interface\\Icons\\INV_Potion_97", function(f)
  header(f, "Your raid kit", 0, 0)
  local exp = FT.ui.button(f, "Copy Auctionator list", 150, 20, function()
    local ids = {}
    for _, e in ipairs(FT.consumesNeeds()) do if e.need > 0 then ids[#ids + 1] = e.id end end
    FT.copyAuctionatorList("ForeverTicker Raid Consumes", ids)
  end)
  exp.tip = "A shopping list for Auctionator with everything in your kit you're still short of."
  exp:SetPoint("TOPRIGHT", -24, 0)
  local c = FT.char()
  for i, k in ipairs(FT.KITS) do
    local b = FT.ui.button(f, "+ " .. k[1], 116, 24, function()
      for _, it in ipairs(k[2]) do
        local found = false
        for _, e in ipairs(c.consumes) do if e[1] == it[1] then found = true end end
        if not found then c.consumes[#c.consumes + 1] = { it[1], it[2] } end
      end
      FT.refreshWindow()
    end)
    b.tip = "Adds the usual " .. k[1] .. " raid consumables for one raid night. Change any amount in the list."
    b:SetPoint("TOPLEFT", (i - 1) * 122, -24)
  end
  local clear = FT.ui.button(f, "Clear", 70, 24, function() wipe(c.consumes); FT.refreshWindow() end)
  clear:SetPoint("TOPRIGHT", -10, -24)
  f.total = para(f, "text", CW - 20, 0, -58)
  local cols = { { "Item", 6 }, { "Want", 236 }, { "Have", 290 }, { "Need", 338 }, { "Buy each", 390 }, { "Craft each", 472 } }
  for _, col in ipairs(cols) do
    local h = FT.ui.text(f, "muted", "small"); h:SetPoint("TOPLEFT", col[2], -100); h:SetText(col[1])
  end
  local L = FT.ui.list(f, 24, function(r)
    r.n = FT.ui.text(r, "text", "small"); r.n:SetPoint("LEFT", 6, 0); r.n:SetWidth(224); r.n:SetWordWrap(false)
    r.q = FT.ui.edit(r, 40, true); r.q:SetPoint("LEFT", 236, 0)
    r.q:SetScript("OnEnterPressed", function(self)
      self:ClearFocus()
      local v = tonumber(self:GetText()) or 0
      for i, e in ipairs(FT.char().consumes) do
        if e[1] == r.id then if v <= 0 then table.remove(FT.char().consumes, i) else e[2] = v end break end
      end
      FT.refreshWindow()
    end)
    r.h = FT.ui.text(r, "muted", "small"); r.h:SetPoint("LEFT", 290, 0)
    r.nd = FT.ui.text(r, "text", "small"); r.nd:SetPoint("LEFT", 338, 0)
    r.b = FT.ui.text(r, "text", "small"); r.b:SetPoint("LEFT", 390, 0)
    r.c = FT.ui.text(r, "text", "small"); r.c:SetPoint("LEFT", 472, 0)
    r.x = FT.ui.button(r, "x", 20, 18, function()
      for i, e in ipairs(FT.char().consumes) do if e[1] == r.id then table.remove(FT.char().consumes, i) break end end
      FT.refreshWindow()
    end)
    r.x:SetPoint("RIGHT", -6, 0)
  end, function(r, it)
    r.id = it.id
    r.n:SetText(FT.itemLabel(it.id))
    r.q:SetText(tostring(it.want))
    r.h:SetText(tostring(it.have))
    r.nd:SetText(it.need > 0 and (hx("gold") .. it.need .. "|r") or (hx("good") .. "done|r"))
    local cheaperCraft = it.craft and it.buy and it.craft < it.buy
    r.b:SetText(it.buy and ((not cheaperCraft and it.craft) and (hx("good") .. "> |r" .. gs(it.buy)) or gs(it.buy)) or "--")
    r.c:SetText(it.craft and (cheaperCraft and (hx("good") .. "> |r" .. gs(it.craft)) or gs(it.craft)) or "--")
  end)
  L.scroll:SetPoint("TOPLEFT", 0, -116)
  L.scroll:SetPoint("BOTTOMRIGHT", -22, 0)
  f.list = L
end, function(f)
  local needs = FT.consumesNeeds()
  local buyAll, best, missing = 0, 0, 0
  for _, it in ipairs(needs) do
    if it.need > 0 then
      local cheapest = (it.buy and it.craft and math.min(it.buy, it.craft)) or it.buy or it.craft
      if it.buy then buyAll = buyAll + it.buy * it.need else missing = missing + 1 end
      if cheapest then best = best + cheapest * it.need end
    end
  end
  if #needs == 0 then
    f.total:SetText(hx("muted") .. "Add a kit above, then type how many of each you want. ForeverTicker counts what's in your "
      .. "bags and bank, and the bar shows what's left to buy when you open the AH.|r")
  else
    f.total:SetText("Still to get: buying it all " .. g(buyAll) .. "   -   cheapest mix (buy or craft each) "
      .. hx("good") .. g(best) .. "|r" .. (missing > 0 and ("   " .. hx("bad") .. missing .. " without an AH price|r") or "")
      .. "\n" .. hx("muted") .. hx("good") .. ">|r" .. hx("muted") .. " marks the cheaper way for each item. Have = bags + bank on this character.|r")
  end
  f.list:SetItems(needs, CW - 30)
end)

-- ---------------------------------------------------------------------------
-- Disenchant check: what in your bags to disenchant, sell or vendor
-- ---------------------------------------------------------------------------
FT.addPage("disenchant", "Disenchant", "Interface\\Icons\\INV_Enchant_Disenchant", function(f)
  local db = ForeverTickerDB
  header(f, "Disenchant, sell or vendor?", 0, 0)
  local sv = FT.ui.check(f, "I have the Arcane Salvager (+15% dust and essence)", function() return db.salvager end,
    function(v) db.salvager = v; FT.refreshWindow() end)
  sv:SetPoint("TOPLEFT", 0, -22)
  f.sv = sv
  f.total = para(f, "text", CW - 20, 0, -50)
  local cols = { { "Item in your bags", 6 }, { "Disenchant", 262 }, { "AH (after cut)", 352 }, { "Vendor", 452 }, { "Best", 522 } }
  for _, c in ipairs(cols) do
    local h = FT.ui.text(f, "muted", "small"); h:SetPoint("TOPLEFT", c[2], -86); h:SetText(c[1])
  end
  local L = FT.ui.list(f, 22, function(r)
    r.n = FT.ui.text(r, "text", "small"); r.n:SetPoint("LEFT", 6, 0); r.n:SetWidth(250); r.n:SetWordWrap(false)
    r.d = FT.ui.text(r, "text", "small"); r.d:SetPoint("LEFT", 262, 0)
    r.a = FT.ui.text(r, "text", "small"); r.a:SetPoint("LEFT", 352, 0)
    r.v = FT.ui.text(r, "text", "small"); r.v:SetPoint("LEFT", 452, 0)
    r.b = FT.ui.text(r, "text", "small"); r.b:SetPoint("LEFT", 522, 0)
  end, function(r, it)
    r.n:SetText(FT.itemLabel(it.id))
    r.d:SetText(it.de and gs(it.de) or "--")
    r.a:SetText(it.ah and gs(it.ah) or "--")
    r.v:SetText(it.vendor and gs(it.vendor) or "--")
    local col = it.best == "Disenchant" and hx("accent") or (it.best == "Sell on AH" and hx("good") or hx("muted"))
    r.b:SetText(col .. it.best .. "|r")
  end)
  L.scroll:SetPoint("TOPLEFT", 0, -102)
  L.scroll:SetPoint("BOTTOMRIGHT", -22, 0)
  f.list = L
end, function(f)
  f.sv:Refresh()
  local out, deSum, ahSum = {}, 0, 0
  for _, it in ipairs(FT.bagItems()) do
    local de = FT.deValue(it.id)
    if de then
      local m = (not it.bound) and FT.marketPrice(it.id) or nil      -- soulbound: no AH
      local ah = m and math.floor(m * (1 - FT.AH_CUT)) or nil
      local vendor = FT.vendorPrice(it.id)
      -- disenchant only when it's a near-sure win over the vendor or the AH, not just on average
      local best, bv = FT.bestUse(it.id, it.bound)
      out[#out + 1] = { id = it.id, de = de, ah = ah, vendor = vendor, best = best, bv = bv }
      if best == "Disenchant" then deSum = deSum + de end
      if best == "Sell on AH" then ahSum = ahSum + ah end
    end
  end
  table.sort(out, function(a, b) return a.bv > b.bv end)
  if #out == 0 then
    f.total:SetText(hx("muted") .. "No gear in your bags that can be disenchanted.|r")
  else
    f.total:SetText(#out .. " items  -  disenchanting the " .. hx("accent") .. "Disenchant|r ones is worth about " .. g(deSum)
      .. ", selling the " .. hx("good") .. "Sell on AH|r ones about " .. g(ahSum) .. ".\n"
      .. hx("muted") .. "Disenchant values are averages from the Classic odds until Floor traders confirm them.|r")
  end
  f.list:SetItems(out, CW - 30)
end)

-- ---------------------------------------------------------------------------
-- The Floor
-- ---------------------------------------------------------------------------
FT.addPage("floor", "The Floor", "Interface\\Icons\\INV_Misc_Note_01", function(f)
  header(f, "The Floor (optional, anonymous)", 0, 0)
  local cb = FT.ui.check(f, "Share anonymous market and game data", FT.sharing, function(v)
    FT.setSharing(v)
    FT.print(v and "Sharing is on." or "Sharing is off. Anything waiting to upload was deleted.", v and "4ade80" or "94a3b8")
    FT.refreshWindow()
  end)
  cb:SetPoint("TOPLEFT", 0, -24)
  f.cb = cb
  local what = para(f, "muted", CW - 20, 0, -56)
  what:SetText("Floor traders share what they see in game so ForeverTicker can check the numbers Blizzard doesn't publish: "
    .. "AH prices you scan, your AH buys, sales and posts, disenchant results, items you vendor, recipe colours, "
    .. "what your recipes take, trainer costs and vendor prices. The ForeverTicker app sends them with a random ID.\n"
    .. hx("bad") .. "Never shared:|r names, guild, account, BattleTag, your gold, chat, location or IP.  "
    .. "Every field and why: " .. hx("accent") .. "foreverticker.com/legal|r")
  f.status = para(f, "text", CW - 20, 0, -150)
end, function(f)
  f.cb:Refresh()
  local q, sent = FT.floorQueued(), FT.floorSent()
  local line
  if q > 0 then
    line = q .. " entries waiting for the app. It sends them a few seconds after you /reload or log out."
  else
    line = hx("good") .. "Everything you've shared is uploaded.|r"
  end
  if sent then line = line .. "\n" .. hx("muted") .. "Last upload check by the app: " .. FT.fmtAge(sent.at) .. "|r"
  else line = line .. "\n" .. hx("muted") .. "Update the ForeverTicker app to see what it has already sent.|r" end
  f.status:SetText(FT.sharing() and line or (hx("muted") .. "Sharing is off: nothing leaves your PC.|r"))
end)

-- ---------------------------------------------------------------------------
-- Settings (the settings panel from UI.lua, plus look and feel)
-- ---------------------------------------------------------------------------
FT.addPage("settings", "Settings", "Interface\\Icons\\INV_Misc_Gear_01", function(f)
  FT.buildSettings(f)
end, function() if FT.RefreshUI then FT.RefreshUI() end end)

hideWelcomeNav()
FT._pages = pages     -- for tests
