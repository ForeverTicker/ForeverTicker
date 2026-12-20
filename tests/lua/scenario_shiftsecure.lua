-- Shift pressed over a tooltip: plain frames are redrawn, but an action button (secure) is never
-- re-entered from addon code, and nothing is re-entered in combat (ADDON_ACTION_BLOCKED).
ForeverTickerDB = { dbVersion = 4, shiftExpand = true }
local FT = loadAddon(ADDON_DIR)
fire("ADDON_LOADED", "ForeverTicker"); fire("PLAYER_LOGIN"); runTimers()
local entered = 0
local function owner(protected, attr)
  return { GetScript = function() return function() entered = entered + 1 end end,
           IsProtected = function() return protected end,
           GetAttribute = function(_, k) return k == "type" and attr or nil end }
end
local cur
GameTooltip.GetOwner = function() return cur end
GameTooltip._shown = true
cur = owner(false, nil); fire("MODIFIER_STATE_CHANGED", "LSHIFT", 1)
assert(entered == 1, "plain frame redrawn")
cur = owner(true, nil); fire("MODIFIER_STATE_CHANGED", "LSHIFT", 0)
assert(entered == 1, "protected button not re-entered")
cur = owner(false, "action"); fire("MODIFIER_STATE_CHANGED", "LSHIFT", 1)
assert(entered == 1, "secure action button not re-entered")
COMBAT = true; cur = owner(false, nil); fire("MODIFIER_STATE_CHANGED", "LSHIFT", 0)
assert(entered == 1, "nothing re-entered in combat")
COMBAT = false
print("ok")
