-- Stress: drive every page, command, event, theme and window under bad conditions and
-- collect every Lua error instead of stopping at the first. CONDITION picks the case:
--   full      normal price file
--   nodata    no price file at all (fresh install before the app's first sync)
--   nocache   price file, but the game has no item info cached yet (first login)
--   bare      price file without names, recipes or history (old app, format 1 extras missing)
--   odd       odd skills (0/0, over max), empty bags, watchlist of unknown items
local cond = CONDITION or "full"
local ERRORS = {}
local function try(label, fn, ...)
  local ok, err = pcall(fn, ...)
  if not ok then ERRORS[#ERRORS + 1] = label .. ": " .. tostring(err) end
end

if cond == "nodata" then ForeverTickerData = nil end
-- the item functions each tooltip hook checks for at load, as a real client has them
GetMerchantItemLink = function() return "item:13468" end
GetMerchantItemInfo = function() return "Vial", nil, 20, 5, -1 end
GetActionInfo = function() return "item", 13468 end
GetActionCount = function() return 3 end
GetLootSlotLink = function() return "item:13468" end
GetInboxItem = function() return "Black Lotus", 13468, nil, 2 end
GetInboxItemLink = function() return "item:13468" end
GetAuctionItemLink = function() return "item:13468" end
GetAuctionItemInfo = function() return "Black Lotus", nil, 2 end
local FT = loadAddon(ADDON_DIR)
if cond == "nodata" then ForeverTickerData = nil end
if cond == "bare" and ForeverTickerData then
  ForeverTickerData.names, ForeverTickerData.recipes, ForeverTickerData.profs = nil, nil, nil
  ForeverTickerData.hist, ForeverTickerData.histStart = nil, nil
end
if cond == "odd" then
  SKILLS = { { "Alchemy", 0, 0 }, { "Tailoring", 400, 300 }, { "Cooking", 1, 75 }, { "Fishing", 10, 75 } }
else
  SKILLS = { { "Alchemy", 80, 150 }, { "Enchanting", 200, 225 } }
end
BAGS = cond == "odd" and {} or { [0] = { { 13468, 2 }, { 4, 5 }, { 99999, 1 } } }
local savedItems = ITEMS
if cond == "nocache" then
  ITEMS = {}
end

try("ADDON_LOADED", fire, "ADDON_LOADED", "ForeverTicker")
try("PLAYER_LOGIN", function() fire("PLAYER_LOGIN"); runTimers() end)
try("PLAYER_ENTERING_WORLD", fire, "PLAYER_ENTERING_WORLD")
local db = ForeverTickerDB
if cond == "odd" then db.ui.watch = { 99999, 13468, 123456789 } end

local pages = { "welcome", "home", "prices", "crafting", "leveling", "consumes", "disenchant", "floor", "settings" }
local function allPages(tag)
  for _, p in ipairs(pages) do
    try(tag .. " page " .. p, function() FT.openWindow(p); FT.showPage(p); FT.refreshWindow() end)
  end
end

allPages("first")
for _, th in ipairs(FT.THEMES) do
  try("theme " .. th.key, function() db.ui.theme = th.key; FT.applyTheme(); FT.refreshWindow() end)
end
db.ui.theme = "midnight"

for _, cmd in ipairs({ "", "help", "?", "scan", "share on", "share off", "salvager on", "salvager off", "minimap",
    "minimap", "bar", "bar", "crafting", "leveling", "lvl", "prices", "raid", "de", "floor", "settings", "home", "nonsense words" }) do
  try("/ft " .. cmd, SlashCmdList.FOREVERTICKER, cmd)
end

-- events with no arguments, and the profession / vendor / mail / trainer windows
for _, e in ipairs({ "BAG_UPDATE_DELAYED", "PLAYER_MONEY", "SKILL_LINES_CHANGED", "MODIFIER_STATE_CHANGED",
    "AUCTION_HOUSE_SHOW", "AUCTION_ITEM_LIST_UPDATE", "REPLICATE_ITEM_LIST_UPDATE", "AUCTION_HOUSE_CLOSED",
    "COMMODITY_PURCHASE_SUCCEEDED", "AUCTION_HOUSE_PURCHASE_COMPLETED", "CHAT_MSG_SYSTEM",
    "TRADE_SKILL_SHOW", "TRADE_SKILL_UPDATE", "TRADE_SKILL_LIST_UPDATE", "TRADE_SKILL_CLOSE",
    "CRAFT_SHOW", "CRAFT_UPDATE", "CRAFT_CLOSE", "MERCHANT_SHOW", "MERCHANT_UPDATE", "MERCHANT_CLOSED",
    "MAIL_SHOW", "MAIL_INBOX_UPDATE", "MAIL_CLOSED", "TRAINER_SHOW", "TRAINER_UPDATE",
    "LOOT_READY", "LOOT_OPENED", "UNIT_SPELLCAST_SENT", "UNIT_SPELLCAST_SUCCEEDED",
    "UNIT_SPELLCAST_FAILED", "UNIT_SPELLCAST_INTERRUPTED" }) do
  try("event " .. e, function() fire(e); runTimers(); runTimers() end)
  try("bar after " .. e, FT.updateBar)
end
-- a profession window whose list holds headers, blanks and odd difficulty names
function GetTradeSkillLine() return "Alchemy", 80, 150 end
function GetNumTradeSkills() return 4 end
function GetTradeSkillInfo(i)
  return ({ "Potions", "Healing Potion", "", "Mystery" })[i], ({ "header", "medium", "trivial", "weird" })[i]
end
function GetTradeSkillItemLink(i) return i == 2 and "item:4" or nil end
function GetTradeSkillNumReagents() return 1 end
function GetTradeSkillReagentInfo() return "Linen Cloth", nil, 2, 1 end
function GetTradeSkillReagentItemLink() return "item:1" end
try("profession window", function() fire("TRADE_SKILL_SHOW"); runTimers(); runTimers(); FT.updateBar() end)
try("profession close", function() fire("TRADE_SKILL_CLOSE"); runTimers() end)

-- the price chart for a known item, one with no history, one nobody knows, and a non-number
for _, id in ipairs({ 13468, 4, 1, 99999, 0 }) do
  try("ticker " .. id, function() FT.openTicker(id); FT.toggleWatch(id); FT.toggleWatch(id) end)
end
for _, key in ipairs({ "lctrl", "alt", "off" }) do
  db.ui.chartKey = key
  for _, mods in ipairs({ { false, false }, { true, false }, { false, true }, { true, true } }) do
    ALT, LCTRL = mods[1], mods[2]
    try("click " .. key, HandleModifiedItemClick, "item:13468")
    try("click no-link " .. key, HandleModifiedItemClick, nil)
    try("click junk-link " .. key, HandleModifiedItemClick, "|cffffffff|Hbattlepet:1|h[x]|h|r")
  end
end
ALT, LCTRL = false, false
db.ui.chartKey = nil
try("click with no key saved", HandleModifiedItemClick, "item:13468")
db.ui.chartKey = "lctrl"

-- tooltips for known, unknown and odd links
for _, link in ipairs({ "item:13468", "item:99999", "item:4", "garbage" }) do
  try("tooltip " .. link, function()
    GameTooltip:SetHyperlink(link)
    local s = GameTooltip:GetScript("OnTooltipSetItem")
    if s then s(GameTooltip) end
  end)
end

-- every tooltip hook (bags, AH, vendor, loot, mail, professions, action bar) with the game's
-- functions for it missing, then with a newer client's C_ versions: never an error
local tipMethods = { "SetBagItem", "SetAuctionItem", "SetMerchantItem", "SetLootItem", "SetInboxItem",
  "SetTradeSkillItem", "SetCraftItem", "SetAction", "SetHyperlink", "SetItemByID", "SetBuybackItem",
  "SetQuestItem", "SetQuestLogItem", "SetSendMailItem", "SetTradePlayerItem", "SetInventoryItem" }
local saved = {}
-- (only what newer clients dropped or moved: the link functions stay, as they do in game)
for _, g in ipairs({ "GetMerchantItemInfo", "GetContainerItemInfo", "GetAuctionItemInfo", "GetInboxItem" }) do
  saved[g] = _G[g]; _G[g] = nil
end
for round = 1, 2 do
  if round == 2 then
    C_MerchantFrame = { GetItemInfo = function(i) return { name = "Vial", price = 20, stackCount = 5, numAvailable = -1 } end }
  end
  for _, m in ipairs(tipMethods) do
    try("tooltip " .. m .. " round " .. round, function() if GameTooltip[m] then GameTooltip[m](GameTooltip, 1, 1) end end)
  end
end
C_MerchantFrame = nil
for g, f in pairs(saved) do _G[g] = f end
try("vendor window without GetMerchantItemInfo", function()
  local keep = GetMerchantItemInfo; GetMerchantItemInfo = nil
  C_MerchantFrame = { GetItemInfo = function() return { price = 20, stackCount = 1, numAvailable = -1 } end }
  fire("MERCHANT_SHOW"); runTimers()
  GetMerchantItemInfo = keep; C_MerchantFrame = nil
end)

-- search on the Prices page with empty, odd and pattern characters
for _, q in ipairs({ "", "lotus", "%", "[", "(", "zzzzzz", "of the" }) do
  try("search '" .. q .. "'", function() if FT.searchPrice then FT.searchPrice(q) end end)
end

-- the install steps Core runs inside pcall: run them bare so a failure shows here
for _, fn in ipairs({ "installTradeLog", "installFloorLoggers", "installBar", "installTickerClicks" }) do
  if FT[fn] then try(fn, FT[fn]) end
end

-- every script on every frame the addon made: hover, leave, click, show, hide, typing
local scripts = { "OnEnter", "OnLeave", "OnClick", "OnShow", "OnHide", "OnTextChanged", "OnEnterPressed",
  "OnEscapePressed", "OnMouseDown", "OnMouseUp", "OnDragStart", "OnDragStop", "OnValueChanged", "OnMouseWheel",
  "OnSizeChanged", "OnUpdate" }
for round = 1, 2 do
  local n = #FRAMES
  for i = 1, n do
    local f = FRAMES[i]
    for _, sc in ipairs(scripts) do
      local fn = f._scripts and f._scripts[sc]
      if fn and not (sc == "OnClick" and f._ftNoFuzz) then
        local arg = (sc == "OnMouseWheel" and 1) or (sc == "OnUpdate" and 0.5) or (sc == "OnValueChanged" and 1) or "LeftButton"
        CALLS = (CALLS or 0) + 1
        try(("frame %d %s %s"):format(i, f._name or "", sc), fn, f, arg, false)
      end
    end
  end
  runTimers(); runTimers()
end

-- the shared minimap library (LibDBIcon), as another addon would load it: our button
-- registers there so button collectors can find it, and /ft minimap still hides and shows it
if cond == "full" then
  local reg, shown = {}, {}
  local objs = {}
  local ldb = { NewDataObject = function(_, name, o) objs[name] = o; return o end,
                GetDataObjectByName = function(_, name) return objs[name] end }
  local icon = { Register = function(_, name, o, store) reg[name] = { o = o, store = store }; shown[name] = not store.hide end,
                 IsRegistered = function(_, name) return reg[name] ~= nil end,
                 Show = function(_, name) shown[name] = true end, Hide = function(_, name) shown[name] = false end }
  LibStub = function(name, silent) return (name == "LibDataBroker-1.1" and ldb) or (name == "LibDBIcon-1.0" and icon) or nil end
  try("LibDBIcon register", function()
    fire("PLAYER_LOGIN"); runTimers()
    assert(reg.ForeverTicker and reg.ForeverTicker.o.type == "launcher" and reg.ForeverTicker.store == db.minimap, "registered")
    assert(not ForeverTickerMinimapBtn:IsShown(), "own button hidden when the library shows ours")
    SlashCmdList.FOREVERTICKER("minimap")
    assert(shown.ForeverTicker == not db.minimap.hidden, "minimap toggle reaches the library")
    SlashCmdList.FOREVERTICKER("minimap")
    assert(shown.ForeverTicker == true and not ForeverTickerMinimapBtn:IsShown(), "shown again, still through the library")
    reg.ForeverTicker.o.OnClick(nil, "LeftButton")
    local tt = { lines = {}, AddLine = function(self, t) self.lines[#self.lines + 1] = t end,
                 AddDoubleLine = function(self, a) self.lines[#self.lines + 1] = a end }
    reg.ForeverTicker.o.OnTooltipShow(tt)
    assert(#tt.lines >= 4, "tooltip lines")
  end)
  LibStub = nil
end

allPages("again")
try("close window", function() if ForeverTickerWindow then ForeverTickerWindow:Hide() end end)
ITEMS = savedItems

for _, p in ipairs(PRINTS) do if p:lower():find("error") or p:find("%.lua:%d") then ERRORS[#ERRORS + 1] = "printed: " .. p end end
if #ERRORS > 0 then
  io.write("ERRORS " .. cond .. "\n" .. table.concat(ERRORS, "\n") .. "\n")
else
  io.write("STRESS OK " .. cond .. " (" .. tostring(CALLS) .. " handler calls, " .. #FRAMES .. " frames)\n")
end
