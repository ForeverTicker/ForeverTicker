-- Tooltip: per-item normally, whole stack with Shift (docs/addon-v2.md), v2 Data.lua fields only.
local FT = loadAddon(ADDON_DIR)
fire("ADDON_LOADED", "ForeverTicker")
ForeverTickerDB.localScan = { ts = NOW - 300, items = { [13468] = { min = 1090000, p5 = 1102000, qty = 95 } } }
assert(ForeverTickerData and ForeverTickerData.format == 2, "fixture loaded")

local function render(id, shift, n)
  SHIFT = shift
  GameTooltip.lines = {}; GameTooltip._ftSig = nil
  FT.enrichTooltip(GameTooltip, id, n)
  local out = {}
  for _, l in ipairs(GameTooltip.lines) do out[#out + 1] = clean(l) end
  return out
end
local function labels(lines)
  local t = {}
  for _, l in ipairs(lines) do local lab = l:match("^(.-)  ==>") if lab then t[#t + 1] = (lab:gsub(" %(([^%(]*)%)$", function(x) if x ~= "Blizzard" then return "" end end)) end end
  return table.concat(t, " | ")
end
local function find(lines, pat) for _, l in ipairs(lines) do if l:find(pat) then return l end end return nil end

local lotus = render(13468, false)
assert(lotus[2] == "ForeverTicker", "header: " .. tostring(lotus[2]))
assert(labels(lotus) == "Market (Blizzard) | 7-day avg | Sells | Vendor", labels(lotus))
assert(find(lotus, "^Market %(Blizzard%)  ==>  115g$"), table.concat(lotus, "\n"))
assert(find(lotus, "^7%-day avg %(now 3%% below%)  ==>  [%d gsc]+$"), "7-day comparison beside the label, price alone: " .. table.concat(lotus, "\n"))
assert(find(lotus, "^Sells %(43/day, 31%% of listings sell%)  ==>  Fast$"), table.concat(lotus, "\n"))
assert(find(lotus, "^Vendor  ==>  10s$"), "vendor price from the game")
assert(lotus[#lotus] == "Shift: more", lotus[#lotus])

local stack = render(13468, true, 5)
assert(stack[2] == "ForeverTicker (x5 stack)", stack[2])
assert(find(stack, "^Market %(Blizzard%) x5 %(115g each%)  ==>  575g$"), table.concat(stack, "\n"))
assert(find(stack, "^Vendor x5 %(10s each%)  ==>  50s$"), "vendor stack")
assert(find(stack, "^Your AH scan x5 %(.- ago, 95 listed, .- each%)  ==>  [%d gsc]+$"), table.concat(stack, "\n"))
-- the right column is only ever a number (or a speed word): details never push prices sideways
for _, l in ipairs(stack) do
  local right = l:match("  ==>  (.*)$")
  if right then assert(not right:find("[%(%[]"), "detail on the right: " .. l) end
end
assert(find(stack, "^Listed now  ==>  112$"), "qty not multiplied")
assert(not find(stack, "Shift:"), "no hint while Shift is held")
local single = render(13468, false, 5)
assert(find(single, "Shift: stack prices & more"), "stack hint")
assert(find(single, "^Market %(Blizzard%)  ==>  115g$"), "per item without Shift")

local potion = render(4, false)
assert(labels(potion) == "Market (Blizzard) | 7-day avg | Craft cost | Sells | Vendor", labels(potion))
assert(find(potion, "^Craft cost  ==>  3s 58c$"), table.concat(potion, "\n"))
local farm = render(13468 + 1, false)
assert(#farm == 0, "unknown item, no lines")

local bracers = render(9001, false)
assert(labels(bracers) == "Market (Blizzard) | Disenchant | Vendor", labels(bracers))
assert(find(bracers, "^Disenchant %(59c less than buying it%)  ==>  ~94s 41c$"), table.concat(bracers, "\n"))
ForeverTickerDB.salvager = true
bracers = render(9001, false)
assert(find(bracers, "^Disenchant %(11s 43c more than buying it%)  ==>  ~1g 6s 43c$"), table.concat(bracers, "\n"))
ForeverTickerDB.salvager = false

local shirt = render(9002, false)
assert(labels(shirt) == "Vendor", "shirts can't be disenchanted and have no price: " .. labels(shirt))

-- turning a line off hides it
ForeverTickerDB.lines.vendor = { enabled = false, label = "Vendor" }
assert(labels(render(13468, false)) == "Market (Blizzard) | 7-day avg | Sells", "vendor line off")

for _, p in ipairs(PRINTS) do assert(not p:find("tooltip error"), p) end
for _, l in ipairs(render(13468, true, 5)) do assert(not l:lower():find("tsm"), l) end

-- Price spike: a listing at 2x+ its 7-day average gets a warning line; ordinary prices don't
assert(not find(lotus, "^Price spike"), "no spike at a normal price")
assert(FT.spikeRatio(300, 100) == 3 and FT.spikeRatio(150, 100) == nil, "2x is the line")
assert(FT.spikeRatio(80, 30) == nil, "copper items never warn")
local keep = ForeverTickerDB.localScan
ForeverTickerDB.localScan = { ts = NOW - 60, items = { [13468] = { min = 3400000, p5 = 3500000, qty = 3 } } }
local spiked = render(13468, false)
assert(find(spiked, "^Price spike %(think twice before buying%)  ==>  3%.%dx usual$"), table.concat(spiked, "\n"))
ForeverTickerDB.lines = ForeverTickerDB.lines or {}
ForeverTickerDB.lines.spike = { enabled = false }
assert(not find(render(13468, false), "^Price spike"), "the line can be switched off")
ForeverTickerDB.lines.spike = nil
ForeverTickerDB.localScan = keep
