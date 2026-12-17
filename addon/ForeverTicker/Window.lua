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
  FT.updateHeader = function()
    local d, upd = FT.data(), FT.updated()
    if not d then
      fresh:SetText(hx("bad") .. "No prices yet: run the ForeverTicker app, then /reload|r")
    else
      local old = time() - upd > FT.STALE_S
      fresh:SetText((d.realm or "") .. "  -  prices " .. (old and hx("bad") or hx("good")) .. FT.fmtAge(upd) .. "|r")
    end
  end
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
-- Home
-- ---------------------------------------------------------------------------
FT.addPage("home", "Home", "Interface\\Icons\\INV_Misc_Coin_01", function(f)
  header(f, "Today", 0, 0)
  f.status = para(f, "text", CW - 20, 0, -22)
  header(f, "Your professions", 0, -90)
  f.profs = para(f, "text", CW - 20, 0, -112)
  header(f, "Your bags", 0, -300)
  f.bags = para(f, "text", CW - 20, 0, -322)
  local b = FT.ui.button(f, "Crafting", 110, 22, function() FT.showPage("crafting") end)
  b:SetPoint("TOPRIGHT", -10, -88)
  local d2 = FT.ui.button(f, "Disenchant check", 130, 22, function() FT.showPage("disenchant") end)
  d2:SetPoint("TOPRIGHT", -10, -298)
end, function(f)
  local db = ForeverTickerDB
  local ls = db.localScan or {}
  local lines = {}
  local upd = FT.updated()
  if not FT.data() then
    lines[#lines + 1] = hx("bad") .. "No prices yet.|r Run the ForeverTicker app, then /reload."
  else
    lines[#lines + 1] = "Prices for " .. hx("accent") .. (FT.data().realm or "your realm") .. "|r, " .. FT.fmtAge(upd)
      .. ((time() - upd > FT.STALE_S) and (hx("bad") .. "  (old: is the app running?)|r") or "")
  end
  lines[#lines + 1] = "Your own AH scan: " .. ((ls.ts or 0) > 0 and FT.fmtAge(ls.ts) or hx("muted") .. "none yet (scan at the AH)|r")
  lines[#lines + 1] = "The Floor: " .. (FT.sharing() and hx("good") .. "sharing anonymously|r" or hx("muted") .. "off|r")
  f.status:SetText(table.concat(lines, "\n"))

  -- professions: skill, next skill-up you know, best profit you know
  local mine = FT.myProfessions()
  local out = {}
  if #mine == 0 then
    out[1] = hx("muted") .. "Open each of your profession windows once and ForeverTicker will show your skill, "
      .. "your next skill-up and your best crafts here.|r"
  end
  for i, p in ipairs(mine) do
    if i > 4 then break end
    local s = hx("gold") .. p.name .. "|r  " .. p.rank .. (p.max > 0 and ("/" .. p.max) or "")
    local nxt = FT.nextSkillUp(p.name)
    if nxt then
      s = s .. "\n   Next skill-up: " .. FT.SKILL_HEX[nxt.color] .. FT.recipeName(nxt.r) .. "|r  (" .. g(nxt.per) .. " each)"
    elseif FT.knownCount(p.name) == 0 then
      s = s .. "\n   " .. hx("muted") .. "Open your " .. p.name .. " window once to load your recipes.|r"
    end
    local best = FT.bestRecipes(p.name, { known = true, limit = 1, skipCooldown = true })[1]
    if best and best.profit and best.profit > 0 then
      s = s .. "\n   Best profit you know: " .. FT.recipeName(best.r) .. "  " .. hx("good") .. "+" .. g(best.profit) .. "|r each"
    end
    out[#out + 1] = s
  end
  f.profs:SetText(table.concat(out, "\n\n"))

  -- bags: AH value and the most valuable stacks
  local total, list = 0, {}
  for _, it in ipairs(FT.bagItems()) do
    local p = FT.marketPrice(it.id)
    if p then
      local v = p * (it.count or 1) * (1 - FT.AH_CUT)
      total = total + v
      list[#list + 1] = { id = it.id, v = v, n = it.count or 1 }
    end
  end
  table.sort(list, function(a, b) return a.v > b.v end)
  local bl = { "Worth about " .. g(total) .. " on the AH after the 5% cut." }
  for i = 1, math.min(5, #list) do
    bl[#bl + 1] = "   " .. FT.itemLabel(list[i].id) .. (list[i].n > 1 and (" x" .. list[i].n) or "") .. "  " .. g(list[i].v)
  end
  f.bags:SetText(table.concat(bl, "\n"))
end)

-- ---------------------------------------------------------------------------
-- Prices: search any item
-- ---------------------------------------------------------------------------
local function priceDetail(id)
  local row = FT.row(id)
  local n = FT.num
  local lines = { FT.itemLabel(id, 18), "" }
  local function add(label, val) if val then lines[#lines + 1] = hx("muted") .. label .. "|r  " .. val end end
  add("Market value", n(row, "market") and g(n(row, "market")))
  add("Cheapest listing", n(row, "min") and g(n(row, "min")))
  add("Typical listing", n(row, "p5") and g(n(row, "p5")))
  add("Listed now", n(row, "qty") and tostring(n(row, "qty")))
  add("7-day average", n(row, "avg7") and g(n(row, "avg7")))
  add("Region average", n(row, "region") and g(n(row, "region")))
  add("Sells", FT.sellRateText(id))
  local craft = n(row, "craft")
  add("Craft cost", craft and (g(craft) .. (n(row, "farm") and "  + farmed materials" or "")))
  local de = FT.deValue(id)
  add("Disenchant value", de and g(de))
  add("Vendor pays", FT.vendorPrice(id) and g(FT.vendorPrice(id)))
  local sp, ts = FT.scanPrice(id)
  add("Your scan", sp and (g(sp) .. "  " .. FT.fmtAge(ts)))
  add("You have", FT.have(id) > 0 and tostring(FT.have(id)) or nil)
  if #lines == 2 then lines[#lines + 1] = hx("muted") .. "No prices for this item on your realm yet.|r" end
  return table.concat(lines, "\n")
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
  local dt = FT.ui.text(detail, "text", "small")
  dt:SetPoint("TOPLEFT", 12, -12)
  dt:SetWidth(CW - 350)
  dt:SetSpacing(3)
  f.detail = dt
  local L = FT.ui.list(f, 22, function(r)
    r.fs = FT.ui.text(r, "text", "small")
    r.fs:SetPoint("LEFT", 6, 0)
    r.fs:SetWidth(200)
    r.pr = FT.ui.text(r, "muted", "small")
    r.pr:SetPoint("RIGHT", -6, 0)
    r:SetScript("OnClick", function(self) f.pick = self.id; dt:SetText(priceDetail(self.id)) end)
  end, function(r, it)
    r.id = it.id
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
    if res[1] and not f.pick then dt:SetText(priceDetail(res[1].id)) end
  end
  box:SetScript("OnTextChanged", function() f.pick = nil; search() end)
  f.box = box
  FT.searchPrice = function(id)
    FT.openWindow("prices")
    local name = FT.itemName(id)
    if name then box:SetText(name) end
    f.pick = id
    dt:SetText(priceDetail(id))
  end
end, function(f)
  if not FT.data() then f.detail:SetText(hx("bad") .. "No prices yet.|r Run the ForeverTicker app, then /reload.")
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
  f.note = para(f, "muted", CW - 20, 0, -86)
  f.note:SetWordWrap(false)
  local cols = { { "Recipe", 6 }, { "Cost each", 262 }, { "Sells for", 352 }, { "Profit", 442 }, { "Sold/day", 532 } }
  for _, c in ipairs(cols) do
    local h = FT.ui.text(f, "muted", "small")
    h:SetPoint("TOPLEFT", c[2], -108)
    h:SetText(c[1])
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
      if it.r.out then GameTooltip:AddLine("Click: price details", 0.6, 0.65, 0.7) end
      GameTooltip:Show()
    end)
    r:SetScript("OnLeave", function() GameTooltip:Hide() end)
    r:SetScript("OnClick", function(self) if self.it and self.it.r.out then FT.searchPrice(self.it.r.out) end end)
  end, function(r, it)
    r.it = it
    local col = it.color and FT.SKILL_HEX[it.color] or ""
    r.n:SetText(col .. FT.recipeName(it.r) .. (col ~= "" and "|r" or ""))
    r.c:SetText(gs(it.per))
    r.s:SetText(it.net and gs(it.net) or "--")
    r.p:SetText(it.profit and ((it.profit >= 0 and hx("good") .. "+" or hx("bad")) .. gs(it.profit) .. "|r") or "--")
    local row = it.r.out and FT.row(it.r.out)
    local pd = row and FT.num(row, "perDay")
    r.d:SetText(pd and string.format(pd >= 10 and "%d" or "%.1f", pd) or "")
  end)
  L.scroll:SetPoint("TOPLEFT", 0, -124)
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
  f.note:SetText((rank and (f.prof .. " " .. rank .. "  -  ") or "")
    .. (known > 0 and (known .. " recipes known  -  colour = skill-up at your skill, red = can't learn yet")
      or (hx("gold") .. "Open your " .. f.prof .. " window once to mark the recipes you know|r")))
  f.list:SetItems(list, CW - 30)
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
      local m = FT.marketPrice(it.id)
      local ah = m and math.floor(m * (1 - FT.AH_CUT)) or nil
      local vendor = FT.vendorPrice(it.id)
      local best, bv = "Disenchant", de
      if ah and ah > bv then best, bv = "Sell on AH", ah end
      if vendor and vendor > bv then best, bv = "Vendor", vendor end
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
  local q = ForeverTickerDB.floor or {}
  local parts = {}
  for _, k in ipairs({ "trades", "disenchants", "skills", "recipes", "trainers", "vendors", "vendorSales" }) do
    parts[#parts + 1] = k .. " " .. #(q[k] or {})
  end
  f.status:SetText(FT.sharing()
    and ("Waiting for the app to upload: " .. table.concat(parts, ", ") .. "\nThe app uploads a few seconds after you /reload or log out.")
    or (hx("muted") .. "Sharing is off: nothing leaves your PC.|r"))
end)

-- ---------------------------------------------------------------------------
-- Settings (the settings panel from UI.lua, plus look and feel)
-- ---------------------------------------------------------------------------
FT.addPage("settings", "Settings", "Interface\\Icons\\INV_Misc_Gear_01", function(f)
  FT.buildSettings(f)
end, function() if FT.RefreshUI then FT.RefreshUI() end end)

hideWelcomeNav()
FT._pages = pages     -- for tests
