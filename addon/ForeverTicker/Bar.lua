-- ForeverTicker: the bar. A small window that follows what you're doing:
--   Auction House     scan, your raid shopping list (click to search), what in your bags to post
--   profession window your skill, the next skill-up you know, your best profit
--   vendor            what this vendor sells that you still need
--   mailbox           what sold and what came back
-- "When useful" shows it only in those places; "Always" adds a summary the rest of the time.
-- Draggable, collapses to its title, remembers where you put it.
local _, FT = ...

local BW, ROW = 270, 18
local bar, rows, ctx = nil, {}, nil
local state = { ah = false, prof = nil, merchant = false, mail = false }

local function hx(role) return FT.hex(FT.theme()[role]) end
local function g(c) return FT.fmtShort(c) end

-- Search the open Auction House for an item (a click, so it's allowed)
function FT.searchAH(id)
  local name = FT.itemName(id)
  if not name then return end
  if AuctionHouseFrame and AuctionHouseFrame:IsShown() and AuctionHouseFrame.SearchBar then
    local sb = AuctionHouseFrame.SearchBar
    pcall(function()
      if sb.SearchBox then sb.SearchBox:SetText(name) end
      if sb.StartSearch then sb:StartSearch() end
    end)
  elseif AuctionFrame and AuctionFrame:IsShown() then
    pcall(function()
      if AuctionFrameTab1 and AuctionFrameTab1.Click then AuctionFrameTab1:Click() end
      if BrowseName then BrowseName:SetText(name) end
      if AuctionFrameBrowse_Search then AuctionFrameBrowse_Search() elseif QueryAuctionItems then QueryAuctionItems(name) end
    end)
  end
end

local function getRow(i)
  local r = rows[i]
  if r then return r end
  r = CreateFrame("Button", nil, bar.body)
  r:SetHeight(ROW)
  r:SetPoint("TOPLEFT", 0, -(i - 1) * ROW)
  r:SetPoint("RIGHT", bar.body, "RIGHT", 0, 0)
  r.l = FT.ui.text(r, "text", "small"); r.l:SetPoint("LEFT", 2, 0); r.l:SetWidth(BW - 96)
  r.r = FT.ui.text(r, "muted", "small"); r.r:SetPoint("RIGHT", -2, 0); r.r:SetJustifyH("RIGHT")
  r.btn = FT.ui.button(r, "", 54, 16)
  r.btn:SetPoint("RIGHT", -2, 0)
  r:SetScript("OnEnter", function(self) if self.id then GameTooltip:SetOwner(self, "ANCHOR_LEFT"); pcall(GameTooltip.SetHyperlink, GameTooltip, "item:" .. self.id); GameTooltip:Show() end end)
  r:SetScript("OnLeave", function() GameTooltip:Hide() end)
  r:SetScript("OnClick", function(self) if self.id then FT.openTicker(self.id) end end)
  rows[i] = r
  return r
end

-- lines: { {left, right, id, button = {label, fn}} }
local function render(title, lines)
  bar.title:SetText(hx("gold") .. title .. "|r")
  local n = 0
  if not ForeverTickerDB.ui.barCollapsed then
    for i, ln in ipairs(lines) do
      local r = getRow(i)
      r.id = ln.id
      r.l:SetText(ln[1] or "")
      r.r:SetText(ln[2] or "")
      if ln.button then
        r.btn:SetLabel(ln.button[1]); r.btn:SetScript("OnClick", ln.button[2]); r.btn.tip = ln.tip; r.btn:Show(); r.r:Hide()
      else
        r.btn:Hide(); r.r:Show()
      end
      r:Show()
      n = i
    end
  end
  for i = n + 1, #rows do rows[i]:Hide() end
  bar.body:SetHeight(math.max(1, n * ROW))
  bar:SetHeight(28 + (n > 0 and (n * ROW + 8) or 0))
  bar.collapse:SetLabel(ForeverTickerDB.ui.barCollapsed and "+" or "-")
  FT.applyTheme()
end

-- ---------------------------------------------------------------------------
-- What each place shows
-- ---------------------------------------------------------------------------
local function ahLines()
  local db, lines = ForeverTickerDB, {}
  local ls = db.localScan or {}
  lines[#lines + 1] = { "Your scan: " .. ((ls.ts or 0) > 0 and FT.fmtAge(ls.ts) or "none yet"), nil,
    button = { FT.scanning and "..." or "Scan", function() FT.startScan() end },
    tip = "Scan for live prices in your own tooltips. With sharing on, it also helps ForeverTicker's realm prices stay "
      .. "closer to live for everyone. Craft costs and profits use the realm prices." }
  local need = {}
  for _, it in ipairs(FT.consumesNeeds()) do if it.need > 0 then need[#need + 1] = it end end
  if #need > 0 then
    lines[#lines + 1] = { hx("accent") .. "Raid shopping list|r" }
    for i, it in ipairs(need) do
      if i > 8 then lines[#lines + 1] = { hx("muted") .. "+" .. (#need - 8) .. " more in /ft|r" } break end
      local id = it.id
      lines[#lines + 1] = { FT.itemLabel(id, 12) .. " x" .. it.need, nil, id = id, button = { "Search", function() FT.searchAH(id) end } }
    end
  end
  -- what in your bags is worth posting (AH value well above vendor)
  local post = {}
  for _, it in ipairs(FT.bagItems()) do
    local m = (not it.bound) and FT.marketPrice(it.id) or nil      -- soulbound items can't be posted
    local v = FT.vendorPrice(it.id) or 0
    if m and m * (1 - FT.AH_CUT) > v * 1.5 + 100 then
      post[#post + 1] = { id = it.id, n = it.count or 1, total = m * (it.count or 1) }
    end
  end
  table.sort(post, function(a, b) return a.total > b.total end)
  if #post > 0 then
    lines[#lines + 1] = { hx("accent") .. "Worth posting from your bags|r" }
    for i = 1, math.min(5, #post) do
      local p = post[i]
      lines[#lines + 1] = { FT.itemLabel(p.id, 12) .. (p.n > 1 and (" x" .. p.n) or ""), g(FT.marketPrice(p.id)) .. " ea", id = p.id }
    end
  end
  return "Auction House", lines
end

local function profLines(prof)
  local lines = {}
  local p = FT.char().profs[prof]
  lines[#lines + 1] = { prof .. (p and ("  " .. p.rank .. (p.max and p.max > 0 and ("/" .. p.max) or "")) or ""),
    nil, button = { "Open", function() FT.openWindow("crafting") end } }
  local nxt = FT.nextSkillUp(prof)
  if nxt then
    lines[#lines + 1] = { hx("accent") .. "Next skill-up|r" }
    lines[#lines + 1] = { FT.SKILL_HEX[nxt.color] .. FT.recipeName(nxt.r) .. "|r", g(nxt.per), id = nxt.r.out }
    for _, m in ipairs(nxt.r.mats) do
      local have = FT.have(m[1])
      local short = m[2] - have
      lines[#lines + 1] = { "   " .. m[2] .. " x " .. (FT.itemName(m[1]) or ("item " .. m[1])),
        short > 0 and (hx("gold") .. "need " .. short .. "|r") or (hx("good") .. "have|r"), id = m[1] }
    end
  end
  local steps = p and FT.nextSteps(prof, p.rank, 1)
  local st = steps and steps[1]
  if st and not (nxt and nxt.r.id == st.s.rid) then
    lines[#lines + 1] = { hx("accent") .. "Cheapest route|r  " .. FT.stepName(st.s) .. " x" .. st.left
      .. (FT.knows(prof, st.s.rid) and "" or (hx("muted") .. " (learn it)|r")), nil,
      button = { "Route", function() FT.openWindow("leveling") end } }
  end
  local best = FT.bestRecipes(prof, { known = FT.knownCount(prof) > 0, limit = 5, skipCooldown = true })
  local shown = 0
  for _, b in ipairs(best) do
    if b.profit and b.profit > 0 then
      if shown == 0 then lines[#lines + 1] = { hx("accent") .. "Best profit" .. (FT.knownCount(prof) > 0 and " you know" or "") .. "|r" } end
      lines[#lines + 1] = { FT.recipeName(b.r), hx("good") .. "+" .. g(b.profit) .. "|r", id = b.r.out }
      shown = shown + 1
    end
  end
  if not nxt and shown == 0 then lines[#lines + 1] = { hx("muted") .. "No prices for these recipes yet.|r" } end
  return prof, lines
end

local function merchantLines()
  local lines = {}
  local wanted = {}
  for _, it in ipairs(FT.consumesNeeds()) do if it.need > 0 then wanted[it.id] = it.need end end
  local nxtMats = {}
  for _, p in ipairs(FT.myProfessions()) do
    local nxt = FT.nextSkillUp(p.name)
    if nxt then for _, m in ipairs(nxt.r.mats) do nxtMats[m[1]] = (nxtMats[m[1]] or 0) + m[2] end end
  end
  if GetMerchantNumItems and GetMerchantItemLink then
    for i = 1, (GetMerchantNumItems() or 0) do
      local id = FT.itemIdFromLink(GetMerchantItemLink(i))
      local need = id and ((wanted[id] or 0) + math.max(0, (nxtMats[id] or 0) - FT.have(id)))
      if need and need > 0 then
        lines[#lines + 1] = { FT.itemLabel(id, 12), hx("gold") .. "need " .. need .. "|r", id = id }
      end
    end
  end
  -- grey items to sell
  local junk = 0
  for _, it in ipairs(FT.bagItems()) do
    local _, _, q = FT.itemInfo(it.id)
    if q == 0 then junk = junk + (FT.vendorPrice(it.id) or 0) * (it.count or 1) end
  end
  if junk > 0 then lines[#lines + 1] = { "Grey items in your bags", g(junk) } end
  if #lines == 0 then return nil end
  return "Vendor", lines
end

local function mailLines()
  if not GetInboxNumItems or not GetInboxHeaderInfo then return nil end
  local sold, soldMoney, expired = 0, 0, 0
  for i = 1, (GetInboxNumItems() or 0) do
    local _, _, sender, subject, money = GetInboxHeaderInfo(i)
    local invoice = GetInboxInvoiceInfo and select(1, GetInboxInvoiceInfo(i))
    if invoice == "seller" or (subject and subject:find("successful")) then
      sold = sold + 1; soldMoney = soldMoney + (money or 0)
    elseif subject and (subject:find("expired") or subject:find("cancelled")) then
      expired = expired + 1
    end
  end
  if sold == 0 and expired == 0 then return nil end
  local lines = {}
  if sold > 0 then lines[#lines + 1] = { hx("good") .. sold .. " sold|r", g(soldMoney) } end
  if expired > 0 then lines[#lines + 1] = { hx("gold") .. expired .. " came back|r", "relist at the AH" } end
  return "Mailbox", lines
end

local function idleLines()
  local lines = {}
  local upd = FT.updated()
  lines[#lines + 1] = { "Prices", upd > 0 and FT.fmtAge(upd) or (hx("bad") .. "none yet|r") }
  for i, p in ipairs(FT.myProfessions()) do
    if i > 2 then break end
    local nxt = FT.nextSkillUp(p.name)
    if nxt then lines[#lines + 1] = { p.name .. ": " .. FT.SKILL_HEX[nxt.color] .. FT.recipeName(nxt.r) .. "|r", g(nxt.per) } end
  end
  for i, id in ipairs(ForeverTickerDB.ui.watch or {}) do
    if i > 4 then break end
    local h = FT.history(id)
    local now = FT.currentPrice(id)
    lines[#lines + 1] = { FT.itemLabel(id, 12), (now and g(now) or "--") .. (h and (" " .. FT.fmtChange(h.change, 0)) or ""), id = id }
  end
  local need = 0
  for _, it in ipairs(FT.consumesNeeds()) do if it.need > 0 then need = need + 1 end end
  if need > 0 then lines[#lines + 1] = { "Raid kit", hx("gold") .. need .. " items to get|r" } end
  return "ForeverTicker", lines
end

-- ---------------------------------------------------------------------------
function FT.updateBar()
  if not bar then return end
  local mode = ForeverTickerDB.ui.bar or "useful"
  if mode == "hidden" then bar:Hide() return end
  local title, lines
  if state.ah then title, lines = ahLines()
  elseif state.prof then title, lines = profLines(state.prof)
  elseif state.merchant then title, lines = merchantLines()
  elseif state.mail then title, lines = mailLines() end
  if not title then
    if mode ~= "always" then bar:Hide() return end
    title, lines = idleLines()
  end
  render(title, lines or {})
  bar:Show()
end

function FT.resetBar()
  if not bar then return end
  bar:ClearAllPoints()
  bar:SetPoint("RIGHT", UIParent, "RIGHT", -60, 120)
end

local function build()
  local db = ForeverTickerDB
  bar = FT.ui.panel(UIParent, "bg", "ForeverTickerBar")
  bar:SetSize(BW, 28)
  bar:SetFrameStrata("MEDIUM")
  bar:SetMovable(true)
  bar:SetClampedToScreen(true)
  bar:EnableMouse(true)
  bar:RegisterForDrag("LeftButton")
  bar:SetScript("OnDragStart", bar.StartMoving)
  bar:SetScript("OnDragStop", function(self)
    self:StopMovingOrSizing()
    local p, _, rp, x, y = self:GetPoint()
    db.ui.barPos = { p, rp, x, y }
  end)
  local pos = db.ui.barPos
  if type(pos) == "table" and pos[1] then bar:SetPoint(pos[1], UIParent, pos[2], pos[3], pos[4]) else FT.resetBar() end
  bar.title = FT.ui.text(bar, "gold", "small")
  bar.title:SetPoint("TOPLEFT", 8, -8)
  bar.collapse = FT.ui.button(bar, "-", 18, 16, function()
    db.ui.barCollapsed = not db.ui.barCollapsed; FT.updateBar()
  end)
  bar.collapse:SetPoint("TOPRIGHT", -26, -6)
  bar.open = FT.ui.button(bar, "x", 18, 16, function()
    db.ui.bar = "hidden"; bar:Hide()
    FT.print("Bar hidden. Turn it back on in /ft > Settings.", "94a3b8")
  end)
  bar.open:SetPoint("TOPRIGHT", -6, -6)
  bar.open.tip = "Hide the bar (turn it back on in /ft > Settings)"
  bar.body = CreateFrame("Frame", nil, bar)
  bar.body:SetPoint("TOPLEFT", 8, -26)
  bar.body:SetPoint("RIGHT", bar, "RIGHT", -8, 0)
  bar.body:SetHeight(1)
  bar:Hide()
end

local pending = false
local function soon()
  if pending then return end
  pending = true
  C_Timer.After(0.3, function() pending = false; pcall(FT.updateBar) end)
end
FT.barSoon = soon

function FT.installBar()
  if bar then return end
  build()
  local ev = CreateFrame("Frame")
  for _, e in ipairs({ "AUCTION_HOUSE_SHOW", "AUCTION_HOUSE_CLOSED", "TRADE_SKILL_SHOW", "TRADE_SKILL_CLOSE",
      "CRAFT_SHOW", "CRAFT_CLOSE", "MERCHANT_SHOW", "MERCHANT_CLOSED", "MAIL_SHOW", "MAIL_CLOSED", "MAIL_INBOX_UPDATE",
      "BAG_UPDATE_DELAYED", "SKILL_LINES_CHANGED", "PLAYER_ENTERING_WORLD", "TRADE_SKILL_LIST_UPDATE" }) do
    pcall(ev.RegisterEvent, ev, e)
  end
  ev:SetScript("OnEvent", function(_, event)
    if event == "AUCTION_HOUSE_SHOW" then state.ah = true
    elseif event == "AUCTION_HOUSE_CLOSED" then state.ah = false
    elseif event == "TRADE_SKILL_SHOW" or event == "CRAFT_SHOW" or event == "TRADE_SKILL_LIST_UPDATE" then
      local name
      if C_TradeSkillUI and C_TradeSkillUI.GetBaseProfessionInfo then
        local ok, info = pcall(C_TradeSkillUI.GetBaseProfessionInfo)
        name = ok and type(info) == "table" and info.professionName or nil
      end
      if not name and event == "CRAFT_SHOW" and GetCraftDisplaySkillLine then name = GetCraftDisplaySkillLine() end
      if not name and GetTradeSkillLine then name = GetTradeSkillLine() end
      if name and name ~= "UNKNOWN" then state.prof = name end
    elseif event == "TRADE_SKILL_CLOSE" or event == "CRAFT_CLOSE" then state.prof = nil
    elseif event == "MERCHANT_SHOW" then state.merchant = true
    elseif event == "MERCHANT_CLOSED" then state.merchant = false
    elseif event == "MAIL_SHOW" then state.mail = true
    elseif event == "MAIL_CLOSED" then state.mail = false
    elseif event == "SKILL_LINES_CHANGED" or event == "PLAYER_ENTERING_WORLD" then pcall(FT.readProfessions) end
    soon()
    if FT.refreshWindow and (event == "BAG_UPDATE_DELAYED" or event == "SKILL_LINES_CHANGED") then pcall(FT.refreshWindow) end
  end)
  FT._barState = state     -- for tests
end
