-- Minimal WoW API mock: enough to load the addon, fire its events and render tooltips.
-- Runs under Lua 5.1 (WoW's version).
function strtrim(s) return (s:gsub("^%s+", ""):gsub("%s+$", "")) end
tinsert = table.insert
UISpecialFrames = {}
SHIFT = false
function IsShiftKeyDown() return SHIFT end
RELOADED = 0
function ReloadUI() RELOADED = RELOADED + 1 end
COMBAT = false
function InCombatLockdown() return COMBAT end
CLOCK = 1000
function GetTime() return CLOCK end
NOW = 1800000000
time = function() return NOW end
PRINTS = {}
print = function(...) local t = {} for i = 1, select("#", ...) do t[#t+1] = tostring(select(i, ...)) end PRINTS[#PRINTS+1] = table.concat(t, " ") end
TIMERS = {}
C_Timer = { After = function(_, fn) TIMERS[#TIMERS+1] = fn end }
function runTimers() local t = TIMERS; TIMERS = {}; for _, f in ipairs(t) do f() end end
HOOKS = {}
function hooksecurefunc(a, b, c)
  if type(a) == "string" then
    local orig = _G[a]
    HOOKS[a] = b
    _G[a] = function(...) local r = { orig(...) }; b(...); return unpack(r) end
  else
    local orig = a[b]
    a[b] = function(...) local r = { orig(...) }; c(...); return unpack(r) end
  end
end
FRAMES = {}
local function newFrame(name)
  local f = { _scripts = {}, _events = {} }
  setmetatable(f, { __index = function(t, k)
    if type(k) == "string" and k:match("^%u") then return function() return nil end end
    return nil
  end })
  f.SetScript = function(self, ev, fn) self._scripts[ev] = fn end
  f.GetScript = function(self, ev) return self._scripts[ev] end
  f.HookScript = function(self, ev, fn) self._scripts[ev] = fn end
  f.RegisterEvent = function(self, ev) self._events[ev] = true end
  f.UnregisterEvent = function(self, ev) self._events[ev] = nil end
  f.CreateFontString = function() local x = newFrame(); FRAMES[#FRAMES+1] = x; return x end
  f.CreateTexture = function() return newFrame() end
  f.GetChecked = function(self) return self._checked end
  f.SetChecked = function(self, v) self._checked = v end
  f.SetText = function(self, t) self._text = t end
  f.GetText = function(self) return self._text end
  f.Show = function(self) self._shown = true end
  f.Hide = function(self) self._shown = false end
  f.IsShown = function(self) return self._shown == true end
  f.SetShown = function(self, v) self._shown = v end
  f.GetEffectiveScale = function() return 1 end
  f.GetCenter = function() return 0, 0 end
  if name then _G[name] = f end
  return f
end
function CreateFrame(kind, name) local f = newFrame(name); FRAMES[#FRAMES+1] = f; return f end
Minimap = newFrame(); UIParent = newFrame(); UIErrorsFrame = newFrame()
GameTooltip = newFrame("GameTooltip")
GameTooltip.lines = {}
GameTooltip.AddLine = function(self, t) self.lines[#self.lines+1] = t end
GameTooltip.AddDoubleLine = function(self, l, r) self.lines[#self.lines+1] = l .. "  ==>  " .. r end
GameTooltip.GetName = function() return "GameTooltip" end
GameTooltip.SetHyperlink = function(self, link) self.lines = {}; self._ftSig = nil end
GameTooltip.SetBagItem = function(self) self.lines = {}; self._ftSig = nil end
ItemRefTooltip = newFrame("ItemRefTooltip")
-- name, link, quality, ilvl, reqLevel, type, subtype, stack, equipLoc, icon, sellPrice, classID, subclassID
ITEMS = {
  [13468] = { "Black Lotus", "item:13468", 1, 60, 0, "Trade Goods", "Herb", 20, "", 0, 1000, 7, 9 },
  [4]     = { "Healing Potion", "item:4", 1, 22, 12, "Consumable", "Potion", 5, "", 0, 100, 0, 0 },
  [1]     = { "Linen Cloth", "item:1", 1, 5, 0, "Trade Goods", "Cloth", 20, "", 0, 13, 7, 5 },
  [9001]  = { "Green Bracers of the Owl", "item:9001", 2, 63, 58, "Armor", "Cloth", 1, "INVTYPE_WRIST", 0, 450, 4, 1 },
  [9002]  = { "Plain Shirt", "item:9002", 2, 25, 0, "Armor", "Misc", 1, "INVTYPE_BODY", 0, 10, 4, 0 },
  [16204] = { "Illusion Dust", "item:16204", 1, 55, 0, "Trade Goods", "Enchanting", 20, "", 0, 0, 7, 12 },
  [16203] = { "Greater Eternal Essence", "item:16203", 2, 55, 0, "Trade Goods", "Enchanting", 10, "", 0, 0, 7, 12 },
  [14344] = { "Large Brilliant Shard", "item:14344", 3, 55, 0, "Trade Goods", "Enchanting", 20, "", 0, 0, 7, 12 },
}
function GetItemInfo(id)
  if type(id) == "string" then
    local n = tonumber(id:match("item:(%d+)"))
    if n then id = n else for k, r in pairs(ITEMS) do if r[1] == id then id = k end end end
  end
  local r = ITEMS[id]; if not r then return nil end
  return r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], r[10], r[11]
end
function GetItemInfoInstant(id) local r = ITEMS[id]; if not r then return nil end return id, r[6], r[7], r[9], r[10], r[12], r[13] end
function GetAddOnMetadata() return "2.0.0-test" end
SlashCmdList = {}

-- Load the addon the way WoW does: each .toc file with (addonName, sharedTable)
function loadAddon(dir)
  local ns = {}
  for line in io.lines(dir .. "/ForeverTicker.toc") do
    if line:match("%.lua$") then
      local f = assert(loadfile(dir .. "/" .. line))
      f("ForeverTicker", ns)
    end
  end
  return ns
end
function fire(ev, ...) for _, f in ipairs(FRAMES) do if f._events[ev] and f._scripts.OnEvent then f._scripts.OnEvent(f, ev, ...) end end end
function printed(pat) for _, p in ipairs(PRINTS) do if p:find(pat) then return true end end return false end
function clean(p) return (p:gsub("|c%x%x%x%x%x%x%x%x", ""):gsub("|r", "")) end

-- Used by the window and the bar (addon 2.1)
function wipe(t) for k in pairs(t) do t[k] = nil end return t end
function UnitName() return "Gorty" end
REALM, FACTION, REGION_ID = "Forever", "Alliance", 1
function GetRealmName() return REALM end
function UnitFactionGroup() return FACTION end
function GetCurrentRegion() return REGION_ID end
COUNTS = {}
function GetItemCount(id) return COUNTS[id] or 0 end
SKILLS = {}
function GetNumSkillLines() return #SKILLS end
function GetSkillLineInfo(i) local s = SKILLS[i]; return s[1], false, nil, s[2], nil, nil, s[3] end
BAGS = {}   -- [bag] = { {id, count}, ... }
function GetContainerNumSlots(bag) return BAGS[bag] and #BAGS[bag] or 0 end
function GetContainerItemInfo(bag, slot)
  local it = BAGS[bag] and BAGS[bag][slot]
  if not it then return nil end
  return nil, it[2], nil, nil, nil, nil, "item:" .. it[1], nil, nil, it[1]
end
function GetCursorPosition() return 0, 0 end
ALT = false
function IsAltKeyDown() return ALT end
LCTRL = false
function IsControlKeyDown() return LCTRL end
function IsLeftControlKeyDown() return LCTRL end
function HandleModifiedItemClick(link) return false end
date = os.date
