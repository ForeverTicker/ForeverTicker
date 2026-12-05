-- Tooltip layout: ForeverTicker header, then your scan / 7-day avg / craft cost / disenchant / sell rate.
local function fire(ev, ...) for _, f in ipairs(FRAMES) do if f._events[ev] and f._scripts.OnEvent then f._scripts.OnEvent(f, ev, ...) end end end
local function clean(p) return (p:gsub("|c%x%x%x%x%x%x%x%x", ""):gsub("|r", "")) end
fire("ADDON_LOADED", "ForeverTicker")
ForeverTickerDB.localScan = { ts = NOW - 300, items = { [13468] = { min = 1090000, p5 = 1102000, qty = 95 }, [5] = { min = 250, p5 = 260, qty = 40 } } }

local function render(id, shift)
  SHIFT = shift
  GameTooltip:SetHyperlink("item:" .. id)
  local out = {}
  for _, l in ipairs(GameTooltip.lines) do out[#out + 1] = clean(l) end
  return out
end
local function labels(lines)
  local t = {}
  for _, l in ipairs(lines) do local lab = l:match("^(.-)  ==>") if lab then t[#t + 1] = lab end end
  return table.concat(t, " | ")
end

local lotus = render(13468, false)
assert(lotus[2] == "ForeverTicker", "header: " .. tostring(lotus[2]))
assert(labels(lotus) == "Your AH scan | 7-day avg | Sell rate", labels(lotus))
assert(lotus[3]:find("110g 20s %[5m ago, 95 listed%]"), lotus[3])
assert(lotus[4]:find("now 3%% below"), lotus[4])
assert(lotus[5]:find("Fast 5.7/day %(this realm%)"), lotus[5])
for _, l in ipairs(lotus) do assert(not l:find("FT "), "no FT prefix: " .. l) end

local potion = render(4, false)
assert(labels(potion) == "AH price | 7-day avg | Craft cost | Sell rate", labels(potion))
assert(potion[5]:find("3s 58c %(makes 2%)"), potion[5])
local potionShift = render(4, true)
assert(table.concat(potionShift, "\n"):find("1x Peacebloom  ==>  2s 60c %(your scan%)"), "reagents use your scan")
assert(labels(potionShift):find("Craft profit"), labels(potionShift))

local bracers = render(9001, false)
assert(labels(bracers) == "AH price | 7-day avg | Disenchant | Sell rate", labels(bracers))
assert(bracers[5]:find("~18s 50c +est%. %(76s 50c less than buying it%)"), bracers[5])
assert(#render(9002, false) == 0, "shirts can't be disenchanted and have no prices")

for _, p in ipairs(PRINTS) do assert(not p:find("tooltip error"), p) end
