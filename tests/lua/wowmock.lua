-- Minimal WoW API mock: enough to load Core.lua, fire its events and render tooltips.
unpack = table.unpack
math.atan2 = math.atan2 or math.atan
function strtrim(s) return (s:gsub("^%s+", ""):gsub("%s+$", "")) end
tinsert = table.insert
UISpecialFrames = {}
SHIFT = false
function IsShiftKeyDown() return SHIFT end
function GetTime() return os.clock() end
NOW = os.time()
time = function() return NOW end
PRINTS = {}
print = function(...) local t = {} for i = 1, select("#", ...) do t[#t+1] = tostring(select(i, ...)) end PRINTS[#PRINTS+1] = table.concat(t, " ") end
TIMERS = {}
C_Timer = { After = function(_, fn) TIMERS[#TIMERS+1] = fn end }
HOOKS = {}
function hooksecurefunc(a, b, c)
  if type(a) == "string" then HOOKS[a] = c else HOOKS[tostring(a) .. b] = c; a["_hook_" .. b] = c end
end
local function newFrame(name)
  local f = { _scripts = {}, _events = {} }
  setmetatable(f, { __index = function(t, k)
    if type(k) == "string" and k:match("^%u") then return function(self, ...) return nil end end
    return nil
  end })
  f.SetScript = function(self, ev, fn) self._scripts[ev] = fn end
  f.GetScript = function(self, ev) return self._scripts[ev] end
  f.HookScript = function(self, ev, fn) self._scripts[ev] = fn end
  f.RegisterEvent = function(self, ev) self._events[ev] = true end
  f.CreateFontString = function() local x = newFrame(); FRAMES[#FRAMES+1] = x; return x end
  f.CreateTexture = function() return newFrame() end
  f.GetChecked = function(self) return self._checked end
  f.SetChecked = function(self, v) self._checked = v end
  f.SetText = function(self, t) self._text = t end
  f.GetText = function(self) return self._text end
  f.Show = function(self) self._shown = true end
  f.Hide = function(self) self._shown = false end
  f.IsShown = function() return false end
  f.GetEffectiveScale = function() return 1 end
  f.GetCenter = function() return 0, 0 end
  if name then _G[name] = f end
  return f
end
FRAMES = {}
function CreateFrame(kind, name) local f = newFrame(name) FRAMES[#FRAMES+1] = f return f end
Minimap = newFrame(); UIParent = newFrame()
UIErrorsFrame = newFrame()
-- Tooltip that records lines and calls hooks like the real SetHyperlink
GameTooltip = newFrame("GameTooltip")
GameTooltip.lines = {}
GameTooltip.AddLine = function(self, t) self.lines[#self.lines+1] = t end
GameTooltip.AddDoubleLine = function(self, l, r) self.lines[#self.lines+1] = l .. "  ==>  " .. r end
GameTooltip.GetName = function() return "GameTooltip" end
GameTooltip.SetHyperlink = function(self, link)
  self.lines = {}; self._ftRenderedSig = nil
  if self._hook_SetHyperlink then self._hook_SetHyperlink(self, link) end
end
ItemRefTooltip = newFrame("ItemRefTooltip")
-- Items: name, link, quality, ilvl, reqLevel, type, subtype, stack, equipLoc, icon, sellPrice
ITEMS = {
  [13468] = { "Black Lotus", "item:13468", 1, 60, 0, "Trade Goods", "Herb", 20, "", 0, 1000, 7 },
  [4]     = { "Healing Potion", "item:4", 1, 22, 12, "Consumable", "Potion", 5, "", 0, 100, 0 },
  [1]     = { "Linen Cloth", "item:1", 1, 5, 0, "Trade Goods", "Cloth", 20, "", 0, 13, 7 },
  [5]     = { "Peacebloom", "item:5", 1, 5, 0, "Trade Goods", "Herb", 20, "", 0, 4, 7 },
  [6]     = { "Empty Vial", "item:6", 1, 1, 0, "Trade Goods", "Parts", 20, "", 0, 1, 7 },
  [9001]  = { "Green Bracers of the Owl", "item:9001", 2, 25, 20, "Armor", "Cloth", 1, "INVTYPE_WRIST", 0, 450, 4 },
  [9002]  = { "Plain Shirt", "item:9002", 2, 25, 0, "Armor", "Misc", 1, "INVTYPE_BODY", 0, 10, 4 },
}
function GetItemInfo(id)
  if type(id) == "string" then id = tonumber(id:match("item:(%d+)")) or id end
  local r = ITEMS[id]; if not r then return nil end
  return r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], r[10], r[11]
end
function GetItemInfoInstant(id) local r = ITEMS[id]; if not r then return nil end return id, r[6], r[7], r[9], r[10], r[12], 0 end
SlashCmdList = {}
