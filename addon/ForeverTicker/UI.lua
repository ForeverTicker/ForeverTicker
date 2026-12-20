-- ForeverTicker Floor: the one-time sharing question, the settings page of the
-- ForeverTicker window, the Auction House tab or button, and the minimap button.
local _, FT = ...

local function darkFrame(f, w, h, title)
  f:SetSize(w, h)
  f:SetPoint("CENTER")
  f:SetMovable(true)
  f:EnableMouse(true)
  f:RegisterForDrag("LeftButton")
  f:SetScript("OnDragStart", f.StartMoving)
  f:SetScript("OnDragStop", f.StopMovingOrSizing)
  f:SetBackdrop({ bgFile = "Interface\\Buttons\\WHITE8x8", edgeFile = "Interface\\Buttons\\WHITE8x8", edgeSize = 1 })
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
  lbl:SetText("|cfff59e0bForever|r|cff38bdf8Ticker|r |cff94a3b8Floor  " .. (title or "") .. "|r")

  local close = CreateFrame("Button", nil, hdr, "UIPanelCloseButton")
  close:SetPoint("RIGHT", 2, 0)
  close:SetScript("OnClick", function() f:Hide() end)
  return f
end
FT.darkFrame = darkFrame

-- The sharing question: asked once, never on by default ------------------------------
function FT.showSharingPrompt()
  local db = ForeverTickerDB
  if db.shareData ~= nil then return end
  local f = CreateFrame("Frame", "ForeverTickerShareFrame", UIParent, "BackdropTemplate")
  f:SetFrameStrata("DIALOG")
  darkFrame(f, 540, 380, "Join the Floor?")
  tinsert(UISpecialFrames, "ForeverTickerShareFrame")

  local body = f:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
  body:SetPoint("TOPLEFT", 16, -42)
  body:SetWidth(508)
  body:SetJustifyH("LEFT")
  body:SetText(
    "|cfff59e0bFree  -  No ads  -  No accounts  -  Off unless you say yes|r\n\n"
    .. "Floor traders share what they see in game, anonymously, so ForeverTicker can check the numbers Blizzard doesn't publish and keep prices live between Blizzard's snapshots:\n\n"
    .. "|cff38bdf8-|r |cffe2e8f0AH prices you scan|r and |cffe2e8f0your AH buys, sales and posts|r\n"
    .. "|cff38bdf8-|r |cffe2e8f0Disenchant results|r, to replace the Classic odds with real ones\n"
    .. "|cff38bdf8-|r |cffe2e8f0Recipe colours, trainer costs, vendor prices|r and |cffe2e8f0items you vendor|r\n\n"
    .. "Each entry is an item or recipe, a number and the time. The ForeverTicker app sends them with a random ID it makes up, nothing more.\n"
    .. "|cfff87171Never shared:|r character, guild or account names, BattleTag, your gold, chat, location or IP address.\n\n"
    .. "Every field, and why: |cff38bdf8foreverticker.com/legal|r   -   Change it any time in |cff38bdf8/ft|r")

  local yes = CreateFrame("Button", nil, f, "UIPanelButtonTemplate")
  yes:SetSize(245, 26)
  yes:SetPoint("BOTTOMLEFT", 16, 16)
  yes:SetText("Yes, I'll share anonymously")
  yes:SetScript("OnClick", function()
    FT.setSharing(true); f:Hide()
    FT.print("Sharing is on. Thank you, Floor trader! Turn it off any time in /ft.", "4ade80")
  end)
  local no = CreateFrame("Button", nil, f, "UIPanelButtonTemplate")
  no:SetSize(245, 26)
  no:SetPoint("BOTTOMRIGHT", -16, 16)
  no:SetText("No, keep everything on my PC")
  no:SetScript("OnClick", function()
    FT.setSharing(false); f:Hide()
    FT.print("Sharing is off. Nothing leaves your PC. You can turn it on any time in /ft.", "94a3b8")
  end)
  -- Closing with X or Escape decides nothing; it asks again next login.
end

-- A box with text to copy (Ctrl+A, Ctrl+C): Auctionator shopping lists -----------------------
local copyBox
function FT.showCopyBox(title, text, hint)
  if not copyBox then
    local f = CreateFrame("Frame", "ForeverTickerCopyBox", UIParent, "BackdropTemplate")
    f:SetFrameStrata("DIALOG")
    darkFrame(f, 520, 200, "")
    f.hint = f:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
    f.hint:SetPoint("TOPLEFT", 14, -40)
    f.hint:SetWidth(492)
    f.hint:SetJustifyH("LEFT")
    local bg = CreateFrame("Frame", nil, f, "BackdropTemplate")
    bg:SetPoint("TOPLEFT", 12, -84)
    bg:SetPoint("BOTTOMRIGHT", -12, 44)
    bg:SetBackdrop({ bgFile = "Interface\\Buttons\\WHITE8x8" })
    bg:SetBackdropColor(0.02, 0.04, 0.08, 1)
    f.eb = CreateFrame("EditBox", nil, bg)
    f.eb:SetPoint("TOPLEFT", 6, -6)
    f.eb:SetPoint("BOTTOMRIGHT", -6, 6)
    f.eb:SetMultiLine(true)
    f.eb:SetAutoFocus(true)
    f.eb:SetFontObject(ChatFontNormal)
    f.eb:SetScript("OnEscapePressed", function() f:Hide() end)
    f.eb:SetScript("OnTextChanged", function(self, user) if user then self:SetText(f.text or ""); self:HighlightText() end end)
    local close = CreateFrame("Button", nil, f, "UIPanelButtonTemplate")
    close:SetSize(120, 24)
    close:SetPoint("BOTTOMRIGHT", -12, 12)
    close:SetText("Done")
    close:SetScript("OnClick", function() f:Hide() end)
    tinsert(UISpecialFrames, "ForeverTickerCopyBox")
    copyBox = f
  end
  copyBox.text = text
  copyBox.hint:SetText("|cffe2e8f0" .. (title or "") .. "|r\n|cff94a3b8" .. (hint or "Press Ctrl+C to copy.") .. "|r")
  copyBox.eb:SetText(text)
  copyBox:Show()
  copyBox.eb:SetFocus()
  copyBox.eb:HighlightText()
end

function FT.copyAuctionatorList(name, ids)
  local str, n, missing = FT.auctionatorList(name, ids)
  if n == 0 then
    FT.print(missing > 0 and "Hover over those items once so the game knows their names, then try again."
      or "Nothing to buy on this list.", "fbbf24")
    return
  end
  FT.showCopyBox("Auctionator shopping list: " .. n .. " items" .. (missing > 0 and (" (" .. missing .. " not loaded yet: hover them, then copy again)") or ""), str,
    "Press Ctrl+C. In Auctionator: Shopping tab, Import, paste (Ctrl+V), OK. Quantities stay on ForeverTicker's list.")
end

-- "Scan the AH now?" when you open the Auction House -----------------------------------
-- Asked when your last scan is over an hour old (or you never scanned), at most once per AH
-- visit and never twice within 15 minutes. "Not now" waits for the next visit; the box in it,
-- or the setting in /ft, turns the question off for good. Nothing scans without your click.
FT.SCAN_ASK_AFTER_S = 3600
local askedAt = 0
local scanAsk

function FT.scanAskDue(now)
  local db = ForeverTickerDB
  if not db or db.askScan == false or FT.scanRunning() then return false end
  now = now or time()
  if now - askedAt < 900 then return false end
  local last = db.localScan and db.localScan.ts or 0
  if now - last < FT.SCAN_ASK_AFTER_S then return false end
  if not (C_AuctionHouse and C_AuctionHouse.ReplicateItems) and CanSendAuctionQuery then
    local ok, _, canAll = pcall(CanSendAuctionQuery, "list", true)
    if ok and not canAll then return false end          -- Blizzard's 15-minute full-scan cooldown
  end
  return true
end

-- The pop-up's stock-ticker strip: this week's real movers on your realm, scrolling.
-- "Peacebloom 27c +12%  ·  Linen Cloth 1s 40c -9%  ·  ..." (falls back to the mission line)
function FT.scanTickerText()
  local up, down = {}, {}
  if FT.movers then up, down = FT.movers(5) end
  local parts = {}
  local n = math.max(#up, #down)
  for i = 1, n do                                   -- alternate risers and fallers
    for _, e in ipairs({ up[i], down[i] }) do
      local price = FT.currentPrice(e.id) or FT.marketPrice(e.id)
      if price then
        parts[#parts + 1] = "|cffe2e8f0" .. (FT.itemName(e.id) or ("item " .. e.id)) .. "|r "
          .. FT.fmtGold(price) .. " " .. FT.fmtChange(e.change, 0)
      end
    end
  end
  if #parts == 0 then
    return "|cff38bdf8FOREVERTICKER|r  |cff94a3b8live prices between Blizzard's hourly updates, in game and on foreverticker.com|r"
  end
  return "|cff38bdf8THIS WEEK|r  " .. table.concat(parts, "  |cff475569·|r  ")
end

local function buildTickerStrip(f)
  local strip = CreateFrame("Frame", nil, f, "BackdropTemplate")
  strip:SetPoint("TOPLEFT", 1, -31)
  strip:SetPoint("TOPRIGHT", -1, -31)
  strip:SetHeight(20)
  strip:SetBackdrop({ bgFile = "Interface\\Buttons\\WHITE8x8" })
  strip:SetBackdropColor(0.02, 0.04, 0.08, 1)
  if strip.SetClipsChildren then strip:SetClipsChildren(true) end
  local fs = strip:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
  fs:SetWordWrap(false)
  fs:SetPoint("LEFT", strip, "LEFT", 0, 0)
  strip.text, strip.x, strip.loop = fs, 0, 0
  strip:SetScript("OnUpdate", function(self, el)
    if self.loop <= 0 then return end
    self.x = self.x - (el or 0) * 45                  -- pixels per second
    if self.x <= -self.loop then self.x = self.x + self.loop end
    self.text:ClearAllPoints()
    self.text:SetPoint("LEFT", self, "LEFT", self.x, 0)
  end)
  function strip:SetTicker(text)
    local seg = text .. "          "
    self.text:SetText(seg)
    local w = self.text.GetStringWidth and self.text:GetStringWidth() or 0
    self.loop = (w and w > 0) and w or 0
    self.text:SetText(seg .. seg .. seg)              -- long enough to fill the strip while it wraps round
    self.x = 0
  end
  return strip
end

function FT.askScan()
  if not FT.scanAskDue() or not FT.isAuctionHouseOpen() then return end
  askedAt = time()
  local db = ForeverTickerDB
  if not scanAsk then
    local f = CreateFrame("Frame", "ForeverTickerScanAsk", UIParent, "BackdropTemplate")
    f:SetFrameStrata("DIALOG")
    darkFrame(f, 400, 222, "Auction House")
    f.ticker = buildTickerStrip(f)
    f.body = f:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
    f.body:SetPoint("TOPLEFT", 14, -60)
    f.body:SetWidth(372)
    f.body:SetJustifyH("LEFT")
    f.never = CreateFrame("CheckButton", nil, f, "UICheckButtonTemplate")
    f.never:SetSize(20, 20)
    f.never:SetPoint("BOTTOMLEFT", 12, 44)
    local nl = f:CreateFontString(nil, "OVERLAY", "GameFontDisableSmall")
    nl:SetPoint("LEFT", f.never, "RIGHT", 2, 0)
    nl:SetText("Don't ask me again (scan from /ft or the minimap button)")
    f.yes = CreateFrame("Button", nil, f, "UIPanelButtonTemplate")
    f.yes:SetSize(170, 24)
    f.yes:SetPoint("BOTTOMLEFT", 14, 12)
    f.yes:SetText("Scan now")
    f.no = CreateFrame("Button", nil, f, "UIPanelButtonTemplate")
    f.no:SetSize(170, 24)
    f.no:SetPoint("BOTTOMRIGHT", -14, 12)
    f.no:SetText("Not now")
    local function done(scan)
      if f.never:GetChecked() then
        ForeverTickerDB.askScan = false
        FT.print("ForeverTicker won't ask to scan again. Turn it back on in /ft settings.", "94a3b8")
      end
      f:Hide()
      if scan then FT.startScan() end
    end
    f.yes:SetScript("OnClick", function() done(true) end)
    f.no:SetScript("OnClick", function() done(false) end)
    tinsert(UISpecialFrames, "ForeverTickerScanAsk")
    scanAsk = f
  end
  local last = db.localScan and db.localScan.ts or 0
  scanAsk.body:SetText("Scan the Auction House now?\n"
    .. "|cff94a3b8Your last scan: " .. (last > 0 and FT.fmtAge(last) or "never") .. ". It takes up to a minute and you can "
    .. "keep using the AH. You get prices from right now in your tooltips.|r\n\n"
    .. (FT.sharing()
      and "|cff38bdf8Thanks, Floor trader!|r |cffe2e8f0Blizzard updates prices about once an hour. Shared scans keep "
        .. "ForeverTicker live in between, in game and on foreverticker.com, for everyone. Anonymous, always.|r"
      or "|cffe2e8f0Your scan stays on your PC.|r |cff94a3b8Blizzard updates prices about once an hour; players who "
        .. "share their scans keep ForeverTicker live in between, in game and on foreverticker.com. Join them any time "
        .. "in /ft (anonymous, off unless you say yes).|r"))
  scanAsk.ticker:SetTicker(FT.scanTickerText())
  scanAsk.never:SetChecked(false)
  scanAsk:ClearAllPoints()
  local ah = AuctionHouseFrame or AuctionFrame
  if ah and ah.IsShown and ah:IsShown() then scanAsk:SetPoint("TOP", ah, "TOP", 0, -60) else scanAsk:SetPoint("CENTER") end
  scanAsk:Show()
end

function FT.hideScanAsk() if scanAsk then scanAsk:Hide() end end

-- Settings: a page of the ForeverTicker window (Window.lua) --------------------------------
local settings
function FT.buildSettings(f)
  if settings then return settings end
  local scanBtn = FT.ui.button(f, "Scan AH now", 120, 22, FT.startScan)
  scanBtn.tip = "Live prices in your tooltips. With sharing on, your scan also helps ForeverTicker's realm prices "
    .. "stay closer to live. Craft costs and profits use the realm prices from the app."
  scanBtn:SetPoint("TOPRIGHT", -24, 0)

  local scroll = CreateFrame("ScrollFrame", nil, f, "UIPanelScrollFrameTemplate")
  scroll:SetPoint("TOPLEFT", 0, -28)
  scroll:SetPoint("BOTTOMRIGHT", -24, 0)
  local child = CreateFrame("Frame", nil, scroll)
  child:SetSize(560, 1000)
  scroll:SetScrollChild(child)

  local y = -2
  local status = FT.ui.text(child, "text", "small")
  status:SetPoint("TOPLEFT", 4, y)
  status:SetWidth(530)
  status:SetJustifyH("LEFT")
  y = y - 80

  local function section(title)
    local h = FT.ui.text(child, "gold", "normal")
    h:SetPoint("TOPLEFT", 2, y)
    h:SetText(title)
    y = y - 22
  end
  local function check(x, text, get, set)
    local cb = CreateFrame("CheckButton", nil, child, "UICheckButtonTemplate")
    cb:SetPoint("TOPLEFT", x, y)
    cb:SetSize(20, 20)
    cb:SetChecked(get())
    local fs = FT.ui.text(child, "text", "small")
    fs:SetPoint("LEFT", cb, "RIGHT", 4, 0)
    fs:SetText(text)
    cb:SetScript("OnClick", function(self) set(self:GetChecked() and true or false) end)
    return cb
  end
  local function note(x, w, text, h)
    local fs = FT.ui.text(child, "text", "small")
    fs:SetPoint("TOPLEFT", x, y)
    fs:SetWidth(w)
    fs:SetJustifyH("LEFT")
    fs:SetText(text)
    y = y - (h or 18)
  end

  local db = ForeverTickerDB
  section("Look and feel")
  local themeBtns = {}
  for i, th in ipairs(FT.THEMES) do
    local b = FT.ui.button(child, th.label, 100, 22, function()
      db.ui.theme = th.key; FT.applyTheme()
      for _, x in ipairs(themeBtns) do x:Select(x.key == db.ui.theme) end
    end)
    b.key = th.key
    b:Select(FT.theme().key == th.key)
    b:SetPoint("TOPLEFT", (i - 1) * 106, y)
    themeBtns[#themeBtns + 1] = b
  end
  y = y - 30
  note(4, 160, "The ForeverTicker bar:", 0)
  local barBtns = {}
  for i, m in ipairs({ { "useful", "When useful" }, { "always", "Always" }, { "hidden", "Hidden" } }) do
    local b = FT.ui.button(child, m[2], 100, 22, function()
      db.ui.bar = m[1]
      for _, x in ipairs(barBtns) do x:Select(x.mode == db.ui.bar) end
      if FT.updateBar then FT.updateBar() end
    end)
    b.mode = m[1]
    b:Select(db.ui.bar == m[1])
    b:SetPoint("TOPLEFT", 160 + (i - 1) * 106, y + 4)
    barBtns[#barBtns + 1] = b
  end
  y = y - 30
  note(4, 160, "Price chart on click:", 0)
  local keyBtns = {}
  for i, m in ipairs(FT.CHART_KEYS) do
    local b = FT.ui.button(child, m[2], 100, 22, function()
      db.ui.chartKey = m[1]
      for _, x in ipairs(keyBtns) do x:Select(x.mode == db.ui.chartKey) end
      if FT.refreshWindow then FT.refreshWindow() end
    end)
    b.mode = m[1]
    b.tip = m[1] == "off" and "No click opens the chart; use the Prices page instead." or (m[2] .. "-click any item to open its 7-day chart.")
    b:Select((db.ui.chartKey or "lctrl") == m[1])
    b:SetPoint("TOPLEFT", 160 + (i - 1) * 106, y + 4)
    keyBtns[#keyBtns + 1] = b
  end
  y = y - 26
  local resetPos = FT.ui.button(child, "Reset window positions", 180, 22, function()
    db.ui.winPos, db.ui.barPos = nil, nil
    if ForeverTickerWindow then ForeverTickerWindow:ClearAllPoints(); ForeverTickerWindow:SetPoint("CENTER") end
    if FT.resetBar then FT.resetBar() end
  end)
  resetPos:SetPoint("TOPLEFT", 0, y)
  y = y - 36

  section("The Floor (optional, anonymous)")
  local shareCb = check(0, "Share anonymous market and game data (one switch for everything)", FT.sharing, function(v)
    FT.setSharing(v)
    FT.print(v and "Sharing is on." or "Sharing is off. Anything waiting to upload was deleted.", v and "4ade80" or "94a3b8")
  end)
  y = y - 22
  note(4, 530, "|cff94a3b8Shares: AH prices you scan, your AH buys / sales / posts, disenchant results, items you vendor, "
    .. "and recipe colours / trainer / vendor lists you open. |cfff87171Never|r names, guild, account, BattleTag, gold, chat, "
    .. "location or IP. Turning it off deletes anything not yet uploaded.|r", 46)

  section("Loss Guard (stops you posting at a loss)")
  check(0, "Block AH posts below the floor", function() return db.guard.on end, function(v) db.guard.on = v end)
  check(280, "Floor = vendor price", function() return db.guard.vendor end, function(v) db.guard.vendor = v end)
  y = y - 22
  check(0, "Floor = craft cost (crafted items)", function() return db.guard.craft end, function(v) db.guard.craft = v end)
  note(280, 250, "|cff94a3b8Hold Shift while posting to post anyway.|r", 28)

  section("Tooltip")
  check(0, "Keep tooltips short (Shift shows the rest)", function() return db.shiftExpand end, function(v) db.shiftExpand = v end)
  check(280, "Always show whole-stack prices", function() return db.stackAlways end, function(v) db.stackAlways = v end)
  y = y - 22
  check(0, "I have the Arcane Salvager (+15% dust & essence)", function() return db.salvager end, function(v) db.salvager = v end)
  check(280, "Show the minimap button", function() return not db.minimap.hidden end, function(v)
    FT.setMinimapShown(v)
  end)
  y = y - 22
  check(0, "Ask to scan the AH when I open it (if my scan is over an hour old)", function() return db.askScan ~= false end,
    function(v) db.askScan = v end)
  y = y - 22
  check(0, "Offer to answer guild price questions (a pop-up; you click to send)", function() return db.guildAsk end,
    function(v) db.guildAsk = v; if not v and FT.closeGuildAsk then FT.closeGuildAsk() end end)
  y = y - 30

  section("Tooltip lines (tick to show)")
  local boxes = {}
  for _, l in ipairs(FT.LINES) do
    db.lines[l.key] = db.lines[l.key] or { enabled = l.on, label = l.label }
    local cb = check(0, "|cffe2e8f0" .. l.label .. "|r", function() return db.lines[l.key].enabled end,
      function(v) db.lines[l.key].enabled = v end)
    local n = FT.ui.text(child, "text", "small")
    n:SetPoint("TOPLEFT", 150, y - 3)
    n:SetWidth(385)
    n:SetJustifyH("LEFT")
    n:SetText((l.shift and "|cfffbbf24[Shift]|r " or "") .. "|cff94a3b8" .. l.note .. "|r")
    boxes[#boxes + 1] = { def = l, cb = cb }
    y = y - 26
  end
  local reset = FT.ui.button(child, "Reset tooltip lines", 200, 22, function()
    for _, b in ipairs(boxes) do
      db.lines[b.def.key] = { enabled = b.def.on, label = b.def.label }
      b.cb:SetChecked(b.def.on)
    end
  end)
  reset:SetPoint("TOPLEFT", 0, y - 4)
  y = y - 36
  child:SetHeight(-y + 10)

  FT.RefreshUI = function()
    shareCb:SetChecked(FT.sharing())
    local d = FT.data()
    local upd = FT.updated()
    local dataLine
    if not d then
      dataLine = "|cfff87171" .. FT.NO_PRICES .. "|r"
    elseif time() - upd > FT.STALE_S then
      dataLine = string.format("Prices for |cffe2e8f0%s|r are |cfffbbf24%s|r old. Is the ForeverTicker app running? Then /reload.",
        d.realm or "your realm", FT.fmtAge(upd))
    else
      dataLine = string.format("Prices for |cffe2e8f0%s|r from |cff4ade80%s|r.", d.realm or "your realm", FT.fmtAge(upd))
    end
    local ls = ForeverTickerDB.localScan or {}
    local count = 0
    for _ in pairs(ls.items or {}) do count = count + 1 end
    local queued = FT.floorQueued()
    status:SetText(string.format("|cfff59e0bStatus|r\n%s\nYour own AH scan: %s\nSharing: %s%s\n|cff64748b/ft help for commands|r",
      dataLine,
      (ls.ts or 0) > 0 and string.format("|cff38bdf8%d items|r, %s", count, FT.fmtAge(ls.ts)) or "|cff94a3b8none yet (open the AH and press Scan AH now)|r",
      FT.sharing() and "|cff4ade80On (anonymous)|r" or "|cff94a3b8Off (nothing leaves your PC)|r",
      (FT.sharing() and queued > 0) and string.format("  -  %d waiting for the app", queued) or ""))
  end
  FT.RefreshUI()
  settings = f
  return f
end

function FT.toggleSettings(show)
  if show then FT.openWindow("settings") else FT.toggleWindow("settings") end
end

-- Auction House: a tab on the modern AH, a button on the classic one --------------------
-- Our tab has its own name and never joins AuctionHouseFrame.Tabs, and it is only ever anchored
-- to the AH frame itself (placed after the last tab by measuring, not by anchoring to it). Other
-- addons (Auctionator...) add tabs anchored to "the previous tab": anchoring ours to theirs
-- made a loop WoW refuses ("Cannot anchor to a region dependent on it").
local ahTab

-- true when frame is anchored to target, directly or through a chain of anchors
local function anchoredTo(frame, target, depth)
  if not frame or depth > 8 or not frame.GetNumPoints then return false end
  local okN, n = pcall(frame.GetNumPoints, frame)
  for i = 1, (okN and tonumber(n)) or 0 do
    local ok, _, rel = pcall(frame.GetPoint, frame, i)
    if ok and rel then
      if rel == target or anchoredTo(rel, target, depth + 1) then return true end
    end
  end
  return false
end

-- Place our tab after the AH's tabs, once each time the AH opens. Tabs other addons attached to
-- ours (RXPGuides, Waylaid...) are ignored when measuring, or ours would chase them along the row.
local function positionTab()
  if not ahTab or not AuctionHouseFrame then return end
  local left = AuctionHouseFrame.GetLeft and AuctionHouseFrame:GetLeft()
  local x = 15
  if left and type(AuctionHouseFrame.Tabs) == "table" then
    for _, t in ipairs(AuctionHouseFrame.Tabs) do
      if t ~= ahTab and t.IsShown and t:IsShown() and not anchoredTo(t, ahTab, 0) then
        local r = t.GetRight and t:GetRight()
        if r and r - left + 3 > x then x = r - left + 3 end
      end
    end
  end
  ahTab:ClearAllPoints()
  local ok = pcall(ahTab.SetPoint, ahTab, "TOPLEFT", AuctionHouseFrame, "BOTTOMLEFT", x, 2)
  if not ok then pcall(ahTab.SetPoint, ahTab, "TOPRIGHT", AuctionHouseFrame, "TOPRIGHT", -34, -24) end
  if PanelTemplates_TabResize then pcall(PanelTemplates_TabResize, ahTab, 0) end
  if PanelTemplates_DeselectTab then pcall(PanelTemplates_DeselectTab, ahTab) end
  ahTab:Show()
end

function FT.attachAuctionHouse()
  if AuctionHouseFrame and not ahTab then
    local ok, tab = pcall(CreateFrame, "Button", "ForeverTickerAHTab", AuctionHouseFrame, "AuctionHouseFrameTabTemplate")
    if not ok or not tab then
      tab = CreateFrame("Button", "ForeverTickerAHTab", AuctionHouseFrame, "UIPanelButtonTemplate")
      tab:SetSize(110, 24)
    end
    tab:SetText("ForeverTicker")
    tab:SetScript("OnClick", function() FT.toggleWindow() end)
    ahTab = tab
    -- after other addons have added their tabs (they do it on show, too)
    AuctionHouseFrame:HookScript("OnShow", function()
      FT.ahOpen = true
      C_Timer.After(0, positionTab)
      C_Timer.After(0.5, positionTab)
    end)
    AuctionHouseFrame:HookScript("OnHide", function() FT.ahOpen = false; if ahTab then ahTab:Hide() end end)
    if AuctionHouseFrame:IsShown() then C_Timer.After(0, positionTab) end
  end
  if AuctionFrame and not FT._classicAHButton then
    local b = CreateFrame("Button", "ForeverTickerClassicAHButton", AuctionFrame, "UIPanelButtonTemplate")
    b:SetSize(120, 22)
    b:SetPoint("TOPRIGHT", AuctionFrame, "TOPRIGHT", -34, -14)
    b:SetText("ForeverTicker")
    b:SetScript("OnClick", function() FT.toggleWindow() end)
    FT._classicAHButton = b
  end
end

-- Minimap button ------------------------------------------------------------------------
local ICON = "Interface\\AddOns\\ForeverTicker\\icon.tga"

local function minimapClick(_, button)
  if button == "RightButton" then FT.startScan()
  elseif IsShiftKeyDown and IsShiftKeyDown() and FT.freshness().reload then FT.reloadForPrices()
  else FT.toggleWindow() end
end

local function minimapTooltip(tt)
  local db = ForeverTickerDB
  tt:AddLine("|cfff59e0bForever|r|cff38bdf8Ticker|r Floor")
  local fr = FT.freshness()
  local c = FT.theme()[fr.colour]
  tt:AddDoubleLine("Prices:", fr.text, 0.75, 0.8, 0.85, c[1], c[2], c[3])
  if fr.reload then tt:AddLine("Newer prices are ready: Shift-click or /reload", 0.96, 0.62, 0.04, true) end
  tt:AddDoubleLine("Your scan:", FT.fmtAge(db.localScan and db.localScan.ts), 0.75, 0.8, 0.85, 0.3, 0.9, 0.5)
  tt:AddLine(" ")
  tt:AddLine("|cff94a3b8Left-click: open ForeverTicker|r")
  tt:AddLine("|cff94a3b8Right-click: scan the open AH|r")
  tt:AddLine("|cff94a3b8Drag: move this button|r")
end

-- The standard minimap-button library, when any addon has loaded it: minimap button
-- collectors and square-minimap skins know how to find and place its buttons.
local function libIcon()
  if not LibStub then return nil end
  local ldb = LibStub("LibDataBroker-1.1", true)
  local icon = LibStub("LibDBIcon-1.0", true)
  if not (ldb and icon) then return nil end
  return ldb, icon
end

function FT.setMinimapShown(show)
  local db = ForeverTickerDB
  db.minimap.hidden = not show
  db.minimap.hide = not show                 -- LibDBIcon's own key, in the same table
  local _, icon = libIcon()
  if FT._ldbIcon and icon then
    if show then icon:Show("ForeverTicker") else icon:Hide("ForeverTicker") end
  end
  if ForeverTickerMinimapBtn then ForeverTickerMinimapBtn:SetShown(show and not FT._ldbIcon) end
end

function FT.buildMinimapButton()
  local db = ForeverTickerDB
  db.minimap.hide = db.minimap.hidden and true or false
  local ldb, icon = libIcon()
  if ldb and icon and not FT._ldbIcon then
    local ok = pcall(function()
      local obj = ldb:GetDataObjectByName("ForeverTicker") or ldb:NewDataObject("ForeverTicker", {
        type = "launcher", label = "ForeverTicker", icon = ICON,
        OnClick = minimapClick, OnTooltipShow = minimapTooltip,
      })
      if not icon:IsRegistered("ForeverTicker") then icon:Register("ForeverTicker", obj, db.minimap) end
    end)
    if ok then
      FT._ldbIcon = true
      if ForeverTickerMinimapBtn then ForeverTickerMinimapBtn:Hide() end
      return
    end
  end
  if ForeverTickerMinimapBtn or FT._ldbIcon then return end

  -- Our own button, on the minimap's edge whatever its size
  local btn = CreateFrame("Button", "ForeverTickerMinimapBtn", Minimap)
  btn:SetSize(31, 31)
  btn:SetFrameStrata("MEDIUM")
  btn:SetFrameLevel(8)
  btn:RegisterForClicks("LeftButtonUp", "RightButtonUp")
  btn:RegisterForDrag("LeftButton")
  local bg = btn:CreateTexture(nil, "BACKGROUND")
  bg:SetTexture("Interface\\Minimap\\UI-Minimap-Background")
  bg:SetSize(20, 20)
  bg:SetPoint("TOPLEFT", 7, -5)
  local ic = btn:CreateTexture(nil, "ARTWORK")
  ic:SetTexture(ICON)
  ic:SetSize(17, 17)
  ic:SetPoint("TOPLEFT", 7, -6)
  local border = btn:CreateTexture(nil, "OVERLAY")
  border:SetTexture("Interface\\Minimap\\MiniMap-TrackingBorder")
  border:SetSize(53, 53)
  border:SetPoint("TOPLEFT")
  btn:SetHighlightTexture("Interface\\Minimap\\UI-Minimap-ZoomButton-Highlight")

  local function place()
    local a = math.rad(db.minimap.angle or 215)
    local r = ((Minimap:GetWidth() or 140) / 2) + 10
    btn:ClearAllPoints()
    btn:SetPoint("CENTER", Minimap, "CENTER", math.cos(a) * r, math.sin(a) * r)
  end
  btn:SetScript("OnDragStart", function(self) self._drag = true end)
  btn:SetScript("OnDragStop", function(self) self._drag = false end)
  btn:SetScript("OnUpdate", function(self)
    if not self._drag then return end
    local mx, my = Minimap:GetCenter()
    local cx, cy = GetCursorPosition()
    local s = Minimap:GetEffectiveScale()
    db.minimap.angle = math.deg(math.atan2(cy / s - my, cx / s - mx))
    db.minimap.minimapPos = db.minimap.angle
    place()
  end)
  btn:SetScript("OnClick", minimapClick)
  btn:SetScript("OnEnter", function(self)
    GameTooltip:SetOwner(self, "ANCHOR_LEFT")
    minimapTooltip(GameTooltip)
    GameTooltip:Show()
  end)
  btn:SetScript("OnLeave", function() GameTooltip:Hide() end)
  Minimap:HookScript("OnSizeChanged", place)
  btn:SetShown(not db.minimap.hidden)
  place()
end
