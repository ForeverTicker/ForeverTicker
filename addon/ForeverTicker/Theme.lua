-- ForeverTicker: colour themes and the small set of widgets every ForeverTicker
-- window is built from, so the main window, the bar and panels look like one thing.
local _, FT = ...

-- r, g, b (0-1). bg = window, panel = cards and the sidebar, line = borders,
-- text / muted, accent = selection and links, gold = headings, good / bad = profit / loss.
FT.THEMES = {
  { key = "midnight", label = "Midnight",
    bg = { 0.043, 0.071, 0.125 }, panel = { 0.071, 0.110, 0.188 }, line = { 0.165, 0.235, 0.361 },
    text = { 0.886, 0.910, 0.941 }, muted = { 0.580, 0.639, 0.722 }, accent = { 0.220, 0.741, 0.973 },
    gold = { 0.961, 0.620, 0.043 }, good = { 0.290, 0.871, 0.502 }, bad = { 0.973, 0.443, 0.443 } },
  { key = "ember", label = "Ember",
    bg = { 0.090, 0.055, 0.047 }, panel = { 0.141, 0.086, 0.070 }, line = { 0.329, 0.184, 0.133 },
    text = { 0.957, 0.906, 0.871 }, muted = { 0.702, 0.604, 0.557 }, accent = { 0.984, 0.573, 0.235 },
    gold = { 0.992, 0.796, 0.341 }, good = { 0.518, 0.886, 0.431 }, bad = { 0.984, 0.443, 0.412 } },
  { key = "grove", label = "Grove",
    bg = { 0.047, 0.086, 0.071 }, panel = { 0.071, 0.133, 0.106 }, line = { 0.161, 0.302, 0.239 },
    text = { 0.886, 0.941, 0.910 }, muted = { 0.561, 0.678, 0.620 }, accent = { 0.408, 0.859, 0.620 },
    gold = { 0.937, 0.792, 0.373 }, good = { 0.533, 0.937, 0.494 }, bad = { 0.973, 0.494, 0.443 } },
  { key = "parchment", label = "Parchment",
    bg = { 0.914, 0.882, 0.812 }, panel = { 0.863, 0.820, 0.733 }, line = { 0.643, 0.573, 0.451 },
    text = { 0.180, 0.141, 0.098 }, muted = { 0.400, 0.341, 0.267 }, accent = { 0.553, 0.243, 0.090 },
    gold = { 0.557, 0.380, 0.035 }, good = { 0.110, 0.459, 0.180 }, bad = { 0.667, 0.141, 0.141 } },
}

function FT.theme()
  local key = ForeverTickerDB and ForeverTickerDB.ui and ForeverTickerDB.ui.theme
  for _, t in ipairs(FT.THEMES) do if t.key == key then return t end end
  return FT.THEMES[1]
end

-- "|cffRRGGBB" for a theme colour
function FT.hex(c)
  return string.format("|cff%02x%02x%02x", math.floor(c[1] * 255 + 0.5), math.floor(c[2] * 255 + 0.5),
    math.floor(c[3] * 255 + 0.5))
end

-- Everything built here re-colours when the theme changes
local themed = {}
local function track(obj, fn) themed[#themed + 1] = { obj = obj, fn = fn }; fn(obj, FT.theme()) end
function FT.applyTheme()
  local t = FT.theme()
  for _, e in ipairs(themed) do pcall(e.fn, e.obj, t) end
end

local BACKDROP = { bgFile = "Interface\\Buttons\\WHITE8x8", edgeFile = "Interface\\Buttons\\WHITE8x8", edgeSize = 1 }

local function backdrop(f)
  if not f.SetBackdrop and BackdropTemplateMixin and Mixin then Mixin(f, BackdropTemplateMixin) end
  if f.SetBackdrop then f:SetBackdrop(BACKDROP) end
end

FT.ui = {}

-- A plain panel (window body, card, sidebar). kind: "bg" or "panel"
function FT.ui.panel(parent, kind, name)
  local f = CreateFrame("Frame", name, parent, "BackdropTemplate")
  backdrop(f)
  track(f, function(o, t)
    local c = t[kind or "panel"]
    if o.SetBackdropColor then o:SetBackdropColor(c[1], c[2], c[3], kind == "bg" and 0.97 or 1) end
    if o.SetBackdropBorderColor then o:SetBackdropBorderColor(t.line[1], t.line[2], t.line[3], 1) end
  end)
  return f
end

-- Text. role: "text", "muted", "gold", "accent", "good", "bad"; size: "small", "normal", "large"
function FT.ui.text(parent, role, size, layer)
  local font = (size == "large" and "GameFontNormalLarge") or (size == "small" and "GameFontHighlightSmall")
    or "GameFontHighlight"
  local fs = parent:CreateFontString(nil, layer or "OVERLAY", font)
  fs:SetJustifyH("LEFT")
  track(fs, function(o, t) local c = t[role or "text"]; o:SetTextColor(c[1], c[2], c[3]) end)
  return fs
end

-- A flat button. selected state is kept for sidebar and tab buttons.
function FT.ui.button(parent, label, w, h, onClick)
  local b = CreateFrame("Button", nil, parent, "BackdropTemplate")
  backdrop(b)
  b:SetSize(w or 100, h or 22)
  local fs = b:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
  fs:SetPoint("CENTER")
  b.label = fs
  fs:SetText(label or "")
  b.SetLabel = function(self, s) self.label:SetText(s) end
  local function paint(o, t)
    local sel, hover = o._selected, o._hover
    local c = sel and t.accent or t.panel
    if o.SetBackdropColor then o:SetBackdropColor(c[1], c[2], c[3], sel and 0.28 or 1) end
    local e = (sel or hover) and t.accent or t.line
    if o.SetBackdropBorderColor then o:SetBackdropBorderColor(e[1], e[2], e[3], 1) end
    local tc = sel and t.accent or t.text
    o.label:SetTextColor(tc[1], tc[2], tc[3])
  end
  b.Select = function(self, on) self._selected = on and true or false; paint(self, FT.theme()) end
  b:SetScript("OnEnter", function(self) self._hover = true; paint(self, FT.theme())
    if self.tip then GameTooltip:SetOwner(self, "ANCHOR_RIGHT"); GameTooltip:AddLine(self.tip, 1, 1, 1, true); GameTooltip:Show() end end)
  b:SetScript("OnLeave", function(self) self._hover = false; paint(self, FT.theme()); GameTooltip:Hide() end)
  if onClick then b:SetScript("OnClick", onClick) end
  track(b, paint)
  return b
end

-- A checkbox with a label
function FT.ui.check(parent, label, get, set)
  local cb = CreateFrame("CheckButton", nil, parent, "UICheckButtonTemplate")
  cb:SetSize(22, 22)
  local fs = FT.ui.text(parent, "text", "small")
  fs:SetPoint("LEFT", cb, "RIGHT", 4, 0)
  fs:SetText(label)
  cb.text = fs
  cb:SetChecked(get())
  cb:SetScript("OnClick", function(self) set(self:GetChecked() and true or false) end)
  cb.Refresh = function(self) self:SetChecked(get()) end
  return cb
end

-- A one-line text box
function FT.ui.edit(parent, w, numeric)
  local e = CreateFrame("EditBox", nil, parent, "InputBoxTemplate")
  e:SetSize(w or 120, 20)
  e:SetAutoFocus(false)
  if numeric then e:SetNumeric(true); e:SetMaxLetters(4) end
  e:SetScript("OnEscapePressed", function(self) self:ClearFocus() end)
  e:SetScript("OnEnterPressed", function(self) self:ClearFocus() end)
  return e
end

-- A scrolling list of reusable rows. buildRow(row) once per row frame; fill(row, item, index) per refresh.
function FT.ui.list(parent, rowH, buildRow, fill)
  local scroll = CreateFrame("ScrollFrame", nil, parent, "UIPanelScrollFrameTemplate")
  local child = CreateFrame("Frame", nil, scroll)
  child:SetSize(10, 10)
  scroll:SetScrollChild(child)
  local rows = {}
  local L = { scroll = scroll, child = child, rows = rows }
  function L:SetItems(items, width)
    width = width or 400
    child:SetWidth(width)
    for i, it in ipairs(items) do
      local r = rows[i]
      if not r then
        r = CreateFrame("Button", nil, child, "BackdropTemplate")
        backdrop(r)
        r:SetHeight(rowH)
        -- selected rows (SetSel) get the accent fill and border, like a selected button
        local function paint(o, t)
          local c = o._sel and t.accent or ((o._i or 0) % 2 == 0 and t.panel or t.bg)
          if o.SetBackdropColor then o:SetBackdropColor(c[1], c[2], c[3], o._sel and 0.28 or 0.9) end
          local e = o._sel and t.accent or c
          if o.SetBackdropBorderColor then o:SetBackdropBorderColor(e[1], e[2], e[3], o._sel and 1 or 0) end
        end
        r.SetSel = function(self, on) self._sel = on and true or false; paint(self, FT.theme()) end
        track(r, paint)
        buildRow(r)
        rows[i] = r
      end
      r._i = i
      r:ClearAllPoints()
      r:SetPoint("TOPLEFT", 0, -(i - 1) * rowH)
      r:SetPoint("RIGHT", child, "RIGHT", 0, 0)
      r:Show()
      fill(r, it, i)
    end
    for i = #items + 1, #rows do rows[i]:Hide() end
    child:SetHeight(math.max(1, #items * rowH))
    FT.applyTheme()
  end
  return L
end

-- Item icon (14px) + name as text, from the item cache or Data.lua names
-- An item's icon without needing the item cache (GetItemInfoInstant)
function FT.itemIcon(id)
  local fn = (C_Item and C_Item.GetItemInfoInstant) or GetItemInfoInstant
  if fn then
    local ok, _, _, _, _, icon = pcall(fn, tonumber(id))
    if ok and icon then return icon end
  end
  return select(10, FT.itemInfo(id))
end

-- A real item name (not a placeholder for items Blizzard hasn't named)
function FT.hasRealName(id)
  local n = FT.itemName(id)
  return n ~= nil and not n:find("^%(") and not n:find("^item %d")
end

function FT.itemLabel(id, size)
  local name = FT.itemName(id)
  local icon = FT.itemIcon(id)
  local tex = icon and string.format("|T%s:%d:%d:0:0|t ", tostring(icon), size or 14, size or 14) or ""
  return tex .. (name or ("item " .. tostring(id)))
end

function FT.itemName(id)
  local n = FT.itemInfo(id)
  if n then return n end
  local d = FT.data()
  return d and d.names and d.names[tonumber(id)] or nil
end
