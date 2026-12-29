-- Tooltip: three short blocks (Blizzard API, ForeverTicker, your scan), each with its time;
-- everything else behind Shift. Per item normally, whole stack with Shift. v2 Data.lua fields only.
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
-- the labels of the value lines, details (in brackets) dropped
local function labels(lines)
  local t = {}
  for _, l in ipairs(lines) do
    local lab = l:match("^%s*(.-)  ==>")
    if lab then t[#t + 1] = (lab:gsub(" %(.*%)$", "")) end
  end
  return table.concat(t, " | ")
end
local function find(lines, pat) for _, l in ipairs(lines) do if l:find(pat) then return l end end return nil end
local function at(lines, pat) for i, l in ipairs(lines) do if l:find(pat) then return i end end return 0 end
local CLOCK = "%d+:%d%d[ap]m"

-- Black Lotus, no shared scans: Blizzard API, then your scan; nothing else without Shift
local lotus = render(13468, false)
assert(lotus[1] == " ", "a spacer under the game's own lines")
assert(find(lotus, "^Blizzard API %(as of " .. CLOCK .. "%)$"), table.concat(lotus, "\n"))
assert(labels(lotus) == "Price | 7D Avg | Price", labels(lotus))
assert(find(lotus, "^   Price  ==>  115%.00g$"), "Blizzard price alone on the right")
assert(find(lotus, "^   7D Avg %(%+1%%%)  ==>  113%.40g$"), "7D avg with today vs the average: " .. table.concat(lotus, "\n"))
assert(find(lotus, "^Gorty's scan %(as of " .. CLOCK .. "%)$"), "your scan, by your character's name")
assert(at(lotus, "^Blizzard API") < at(lotus, "^Gorty's scan"), "Blizzard first")
assert(not find(lotus, "^ForeverTicker"), "no ForeverTicker block without shared scans")
assert(not find(lotus, "Vendor") and not find(lotus, "Sells"), "the rest waits for Shift")
assert(lotus[#lotus] == "Shift: more", lotus[#lotus])
assert(#lotus <= 8, "short: " .. #lotus .. " lines")

-- shared scans: a ForeverTicker block between Blizzard and your scan, with its time and players
ForeverTickerLive = { format = 1, house = FT.data().house, base = 0, items = { [13468] = { 1080000, 1043000, 40, NOW - 120, 3 } } }
local live = render(13468, false)
assert(find(live, "^ForeverTicker %(as of " .. CLOCK .. ", 3 players%)$"), table.concat(live, "\n"))
assert(at(live, "^Blizzard API") < at(live, "^ForeverTicker") and at(live, "^ForeverTicker") < at(live, "^Gorty's scan"), "order")
assert(find(live, "^   Price %(%-8%%%)  ==>  104%.30g$"), "shared price vs the 7-day average: " .. table.concat(live, "\n"))
ForeverTickerLive = nil

-- Shift: the More block, every number alone on the right
local stack = render(13468, true, 5)
assert(find(stack, "^Blizzard API %(as of " .. CLOCK .. "%) %(x5%)$"), "stack size on the first block: " .. table.concat(stack, "\n"))
assert(find(stack, "^   Price  ==>  575%.00g$"), "stack total")
assert(find(stack, "^More$"), table.concat(stack, "\n"))
assert(find(stack, "^   Sells %(43/day, 31%% of listings sell%)  ==>  Fast$"), table.concat(stack, "\n"))
assert(find(stack, "^   Vendor  ==>  50%.00s$"), "vendor stack")
assert(find(stack, "^   Listed  ==>  112$"), "qty not multiplied")
assert(find(stack, "^   Loss Guard floor %(vendor%)  ==>  50%.00s$"), table.concat(stack, "\n"))
for _, l in ipairs(stack) do
  local right = l:match("  ==>  (.*)$")
  if right then assert(not right:find("[%(%[]"), "detail on the right: " .. l) end
end
assert(not find(stack, "Shift:"), "no hint while Shift is held")
local single = render(13468, false, 5)
assert(find(single, "Shift: stack prices & more"), "stack hint")
assert(find(single, "^   Price  ==>  115%.00g$"), "per item without Shift")

-- price spike: the 7D line turns red with how many times its usual price
assert(FT.spikeRatio(300, 100) == 3 and FT.spikeRatio(150, 100) == nil, "2x is the line")
assert(FT.spikeRatio(80, 30) == nil, "copper items never warn")
ForeverTickerDB.localScan = { ts = NOW - 60, items = { [13468] = { min = 3400000, p5 = 3500000, qty = 3 } } }
local spiked = render(13468, false)
assert(find(spiked, "^   Price %(3%.1x usual%)  ==>  350%.00g$"), "your scan at 3x: " .. table.concat(spiked, "\n"))
ForeverTickerDB.lines.spike = { enabled = false }
assert(find(render(13468, false), "^   Price %(%+%d+%%%)  ==>  350%.00g$"), "spike marking can be switched off")
ForeverTickerDB.lines.spike = nil
ForeverTickerDB.localScan = { ts = NOW - 300, items = { [13468] = { min = 1090000, p5 = 1102000, qty = 95 } } }

-- crafted items: the Craft block is always there (a chat link can't be Shift-clicked), at the
-- newest prices for its materials (2 Linen Cloth at 1s = 2s), against buying it (20s)
local potion = render(4, false)
assert(labels(potion) == "Price | 7D Avg | Cost", labels(potion))
assert(find(potion, "^Craft %(Blizzard prices%)$"), table.concat(potion, "\n"))
assert(find(potion, "^   Cost %(18%.00s less than buying%)  ==>  2%.00s$"), table.concat(potion, "\n"))
-- a newer price from your own scan is used for the material
ForeverTickerDB.localScan.items[1] = { min = 150, p5 = 150, qty = 50 }
potion = render(4, false)
assert(find(potion, "^Craft %(newest prices%)$") and find(potion, "==>  3%.00s$"), table.concat(potion, "\n"))
ForeverTickerDB.localScan.items[1] = nil
local farm = render(13468 + 1, false)
assert(#farm == 0, "unknown item, no lines")

-- disenchant: an average, and how often ONE disenchant beats the sure alternative (here selling
-- it on the AH for 90.25s after the cut). With the Salvager the average beats selling (1.06g),
-- but a single disenchant still only does 1 time in 4, so it isn't recommended.
local bracers = render(9001, true)
assert(find(bracers, "^   Disenchant %(avg; beats selling it 25%% of the time%)  ==>  ~94%.41s$"), table.concat(bracers, "\n"))
ForeverTickerDB.salvager = true
bracers = render(9001, true)
assert(find(bracers, "^   Disenchant %(avg; beats selling it 25%% of the time%)  ==>  ~1%.06g$"), table.concat(bracers, "\n"))
assert(FT.bestUse(9001) == "Sell on AH", "not a sure win: sell it")
ForeverTickerDB.salvager = false

-- an item with only a vendor price: one Shift hint, the vendor line under Shift
local shirt = render(9002, false)
assert(labels(shirt) == "" and shirt[#shirt] == "Shift: more", table.concat(shirt, "\n"))
assert(labels(render(9002, true)) == "Vendor | Loss Guard floor", labels(render(9002, true)))

-- turning a line off hides it
ForeverTickerDB.lines.avg7 = { enabled = false }
assert(labels(render(13468, false)) == "Price | Price", "7D line off")
ForeverTickerDB.lines.avg7 = nil

for _, p in ipairs(PRINTS) do assert(not p:find("tooltip error"), p) end
for _, l in ipairs(render(13468, true, 5)) do assert(not l:lower():find("tsm"), l) end
