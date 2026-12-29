-- The ForeverTicker window and bar (addon 2.1): pages build and fill, recipes and
-- professions come from Data.lua and your own profession windows, the raid kit counts
-- what you have, the bar follows the AH / profession window / vendor.
local FT = loadAddon(ADDON_DIR)
fire("ADDON_LOADED", "ForeverTicker")
SKILLS = { { "Alchemy", 80, 150 }, { "Herbalism", 120, 150 } }
fire("PLAYER_LOGIN"); runTimers()
local db = ForeverTickerDB
assert(db.ui and db.ui.theme == "midnight" and db.ui.bar == "useful", "ui defaults")

-- Data.lua extras
local d = FT.data()
assert(d.names[13468] == "Black Lotus", "names in Data.lua")
local rs = FT.recipes()
assert(#rs == 3, "3 recipes, got " .. #rs)
local hp
for _, r in ipairs(rs) do if r.id == 2337 then hp = r end end
assert(hp.prof == "Alchemy" and hp.out == 4 and hp.mats[1][1] == 1 and hp.mats[1][2] == 2, "recipe decoded")
assert(FT.skillColor(hp, 80) == "yellow" and FT.skillColor(hp, 60) == "orange" and FT.skillColor(hp, 120) == "gray")
assert(FT.skillColor(hp, 40) == "red", "below the learn skill: can't learn yet")
assert(clean(FT.fmtShort(1327066)) == "133g" and clean(FT.fmtShort(11483)) == "1.14g" and clean(FT.fmtShort(-11483)) == "-1.14g")
assert(clean(FT.fmtShort(9921)) == "99.21s" and clean(FT.fmtGold(42)) == "42c" and clean(FT.fmtGold(0)) == "0c")
assert(clean(FT.fmtGold(1234567890)) == "123,456.78g" and clean(FT.fmtGold(10000)) == "1.00g" and clean(FT.fmtGold(1005)) == "10.05s")
assert(clean(FT.fmtShort(123456789)) == "12,346g", clean(FT.fmtShort(123456789)))
local per, net, profit = FT.recipeMath(hp)
assert(per == 358 and net == 1900 and profit == 1542, "profit: " .. tostring(profit))

-- professions read from the skill list; Herbalism has no recipes and isn't a crafting profession we track
FT.readProfessions()
assert(FT.char().profs.Alchemy.rank == 80, "Alchemy 80")
assert(FT.char().profs.Herbalism == nil, "gathering skills aren't professions here")

-- opening the profession window marks recipes known (sharing off: still recorded locally, nothing queued)
assert(not FT.sharing())
function GetTradeSkillLine() return "Alchemy", 80, 150 end
function GetNumTradeSkills() return 1 end
function GetTradeSkillInfo(i) return "Healing Potion", "medium" end
function GetTradeSkillItemLink(i) return "item:4" end
fire("TRADE_SKILL_SHOW"); runTimers(); runTimers()
assert(FT.knows("Alchemy", 2337), "Healing Potion known by output item")
assert(#db.floor.skills == 0, "nothing queued while sharing is off")

-- Forever's profession window numbers recipes by spell (3447 for Healing Potion), not by the
-- price file's recipe ID: matched by the item made, and a stale wrong number is dropped
FT.char().known.Alchemy[3447] = true
C_TradeSkillUI = {
  GetBaseProfessionInfo = function() return { professionName = "Alchemy", skillLevel = 80 } end,
  GetAllRecipeIDs = function() return { 3447 } end,
  GetRecipeInfo = function() return { learned = true, name = "Healing Potion", relativeDifficulty = 1 } end,
  GetRecipeItemLink = function() return "item:4" end,
}
fire("TRADE_SKILL_SHOW"); runTimers(); runTimers()
assert(FT.knows("Alchemy", 2337) and not FT.knows("Alchemy", 3447) and FT.knownCount("Alchemy") == 1,
  "known by the price file's ID, the game's spell number not kept")
C_TradeSkillUI = nil
local nxt = FT.nextSkillUp("Alchemy")
assert(nxt and nxt.r.id == 2337 and nxt.color == "yellow", "next skill-up")
fire("TRADE_SKILL_CLOSE"); runTimers()
local best = FT.bestRecipes("Alchemy", { known = true })
assert(#best == 1 and best[1].profit == 1542, "best known recipe")

-- leveling route (Data.lua routes): cut at your skill, crafts scaled to what's left of a step
local route = FT.route("Alchemy")
assert(route and #route == 2 and route[1].from == 1 and route[2].rid == 2337, "route decoded in skill order")
assert(FT.stepName(route[1]) == "Minor Healing Potion", "a recipe not in recipes keeps its shipped name")
assert(FT.route("Tailoring") == nil and FT.routeProfessions()[1] == "Alchemy", "only professions with a route")
local steps = FT.nextSteps("Alchemy", 80, 25)
assert(#steps == 1 and steps[1].from == 80 and steps[1].to == 100 and steps[1].left == 25,
  "halfway through 60-100: 25 of 50 crafts left, got " .. tostring(steps[1] and steps[1].left))
assert(#FT.nextSteps("Alchemy", 1, 100) == 2 and #FT.nextSteps("Alchemy", 30, 1) == 1, "span")
assert(#FT.nextSteps("Alchemy", 100, 25) == 0, "past the end of the route")
-- Healing Potion is known (opened above): no pattern; Linen Cloth is cheaper from the vendor (80c < AH)
local shop, total, unpriced = FT.levelShopping("Alchemy", steps)
assert(#shop == 1 and shop[1].id == 1 and shop[1].need == 50 and shop[1].vendor and shop[1].each == 80, "shopping")
assert(total == 4000 and unpriced == 0, "total " .. tostring(total))
COUNTS[1] = 20
shop, total = FT.levelShopping("Alchemy", steps)
assert(shop[1].buy == 30 and total == 2400, "what you have is taken off")
COUNTS[1] = nil
-- a pattern you don't know yet is on the list (once)
local fresh = FT.nextSteps("Alchemy", 1, 100)
FT.char().known.Alchemy[2337] = nil
shop = FT.levelShopping("Alchemy", fresh)
assert(shop[1].id == 9002 and shop[1].kind == "Vendor" and shop[1].need == 1, "pattern first")
FT.char().known.Alchemy[2337] = true

-- Legacy Points: 150 / 225 / 300 in the six crafting professions only
assert(FT.nextLegacy("Alchemy", 80) == 150 and FT.nextLegacy("Alchemy", 150) == 225 and FT.nextLegacy("Alchemy", 300) == nil, "milestones")
assert(FT.nextLegacy("Mining", 10) == nil and FT.nextLegacy("Cooking", 10) == nil, "gathering and secondary give none")
local toM = FT.stepsTo("Alchemy", 80, 90)
assert(#toM == 1 and toM[1].to == 90 and toM[1].left == math.ceil(25 * 10 / 20), "steps cut at the milestone: " .. tostring(toM[1] and toM[1].left))

-- Auctionator shopping list: List^"Exact name"^..., names only, unknown names left out
local str, n, missing = FT.auctionatorList("ForeverTicker Alchemy", { 1, 1, 424242 })
assert(str == 'ForeverTicker Alchemy^"' .. FT.itemName(1) .. '"' and n == 1 and missing == 1, str)
FT.copyAuctionatorList("ForeverTicker Test", { 1 })
assert(ForeverTickerCopyBox:IsShown() and ForeverTickerCopyBox.eb:GetText() == 'ForeverTicker Test^"' .. FT.itemName(1) .. '"', "copy box")
ForeverTickerCopyBox:Hide()

-- the window: every page builds and refreshes
FT.openWindow()
assert(ForeverTickerWindow:IsShown(), "window open")
assert(FT._pages.welcome.frame and FT._pages.welcome.frame:IsShown(), "first open shows the welcome page")
for _, k in ipairs({ "home", "prices", "crafting", "leveling", "consumes", "disenchant", "floor", "settings" }) do
  FT.showPage(k)
  assert(FT._pages[k].frame:IsShown(), k .. " shown")
  assert(not FT._pages.welcome.frame:IsShown(), "welcome hidden on " .. k)
end
-- home text mentions your profession and the next skill-up
FT.showPage("home")
local prow = FT._pages.home.frame.profs.rows[1]
assert(prow:IsShown() and clean(prow.name:GetText()) == "Alchemy  80/150", clean(prow.name:GetText()))
assert(clean(prow.next:GetText()):find("next skill%-up: Healing Potion"), clean(prow.next:GetText()))
assert(clean(prow.best:GetText()):find("best: Healing Potion %+15%.42s"), clean(prow.best:GetText()))
assert(clean(FT._pages.home.frame.prices.big:GetText()) == "30m ago", "realm prices tile")

-- prices search by name, from Data.lua names
FT.showPage("prices")
-- the top bar's search, from any page: typing opens Prices with the results
FT.openWindow("home")
local hs = ForeverTickerWindow.search
hs:SetText("li"); hs._scripts.OnTextChanged(hs, true)
assert(FT._pages.prices.frame and FT._pages.prices.frame:IsShown() ~= false, "Prices opened")
assert(FT._pages.prices.frame.box:GetText() == "li", "Prices box filled from the top bar")
hs:SetText(""); FT._pages.prices.frame.box:SetText("")
FT.openWindow("home")
local pf = FT._pages.prices.frame
pf.box:SetText("lotus"); pf.box:GetScript("OnTextChanged")(pf.box)
assert(pf.list.rows[1] and pf.list.rows[1]:IsShown() and pf.list.rows[1].id == 13468, "search finds Black Lotus")
local dt = clean(pf.detail:GetText())
assert(dt:find("Blizzard API  as of %d+:%d%d[ap]m") and dt:find("Price  115%.00g"), dt)
assert(dt:find("ForeverTicker  shared scans") and dt:find("Price  share your scans"), "the ForeverTicker block invites: " .. dt)
assert(dt:find("Blizzard API") < dt:find("ForeverTicker  shared") and dt:find("ForeverTicker  shared") < (dt:find("Value") or math.huge), "block order")
-- the shown item is highlighted in the list, and the highlight follows a click
assert(pf.list.rows[1]._sel, "first result highlighted")
for i = 2, #pf.list.rows do assert(not pf.list.rows[i]._sel, "only one row highlighted") end
pf.box:SetText("o"); pf.box:GetScript("OnTextChanged")(pf.box)
pf.box:SetText("on"); pf.box:GetScript("OnTextChanged")(pf.box)
local r2 = pf.list.rows[2]
assert(r2 and r2:IsShown(), "a second result to click")
do
  r2:GetScript("OnClick")(r2)
  assert(r2._sel and not pf.list.rows[1]._sel, "highlight moves to the clicked row")
end

-- raid kit: adds the healer kit, counts what you have
COUNTS[13444] = 5
FT.showPage("consumes")
local healer = FT.KITS[4][2]
for _, it in ipairs(healer) do FT.char().consumes[#FT.char().consumes + 1] = { it[1], it[2] } end
local needs = FT.consumesNeeds()
local mana
for _, n in ipairs(needs) do if n.id == 13444 then mana = n end end
assert(mana.want == 8 and mana.have == 5 and mana.need == 3, "Major Mana Potion: want 8, have 5, need 3")
FT.refreshWindow()

-- disenchant check over your bags
BAGS[0] = { { 9001, 1 }, { 1, 20 } }
FT.showPage("disenchant")
local dtext = clean(FT._pages.disenchant.frame.total:GetText())
assert(dtext:find("^1 items"), dtext)

-- the Leveling page shows the next Legacy Point and exports what's left to buy
FT.showPage("leveling")
local lv = FT._pages.leveling.frame
local mineA = FT.char().profs.Alchemy
local legacyText = clean(lv.legacy:GetText() or "")
if mineA and mineA.rank < 300 then
  assert(legacyText:find("Legacy Point at " .. FT.nextLegacy("Alchemy", mineA.rank)), legacyText)
end
lv.export._scripts.OnClick(lv.export)       -- never errors, whatever the list holds
if ForeverTickerCopyBox then ForeverTickerCopyBox:Hide() end
FT._pages.consumes = FT._pages.consumes

-- the bar: hidden until useful, then follows the AH
assert(not ForeverTickerBar:IsShown(), "bar hidden when nothing is open")
fire("AUCTION_HOUSE_SHOW"); runTimers()
assert(ForeverTickerBar:IsShown(), "bar at the AH")
assert(clean(ForeverTickerBar.title:GetText()) == "Auction House", clean(ForeverTickerBar.title:GetText() or ""))
fire("AUCTION_HOUSE_CLOSED"); runTimers()
assert(not ForeverTickerBar:IsShown(), "bar hides after the AH")

-- "Scan the AH now?": asked when the AH opens and your scan is over an hour old, never forced
local replicated = 0
C_AuctionHouse = C_AuctionHouse or {}
local oldRep = C_AuctionHouse.ReplicateItems
C_AuctionHouse.ReplicateItems = function() replicated = replicated + 1 end
local keepScan, keepNow = db.localScan, NOW
assert(not FT.scanAskDue(), "the bar test's AH visit just asked: not again within 15 minutes")
NOW = NOW + 1000
db.localScan = { ts = NOW - 7200, items = {} }
fire("AUCTION_HOUSE_SHOW"); runTimers()
assert(ForeverTickerScanAsk and ForeverTickerScanAsk:IsShown(), "asks when the last scan is 2 hours old")
assert(clean(ForeverTickerScanAsk.body:GetText()):find("Your last scan: 2"), clean(ForeverTickerScanAsk.body:GetText()))
assert(replicated == 0, "nothing scans before you click")
local askText = clean(ForeverTickerScanAsk.body:GetText())
assert(askText:find(FT.sharing() and "Thanks, Floor trader" or "stays on your PC"), askText)
assert(askText:find("foreverticker.com"), "says what scans are for")
local tick = clean(ForeverTickerScanAsk.ticker.text:GetText() or "")
assert(tick:find("THIS WEEK") or tick:find("FOREVERTICKER"), "ticker strip: " .. tick)
local up, down = FT.movers(5)
if #up + #down > 0 then
  local first = up[1] or down[1]
  assert(tick:find(FT.itemName(first.id), 1, true), "ticker shows this week's movers: " .. tick)
end
ForeverTickerScanAsk.ticker._scripts.OnUpdate(ForeverTickerScanAsk.ticker, 0.5)   -- scrolling never errors
ForeverTickerScanAsk.yes._scripts.OnClick(ForeverTickerScanAsk.yes)
assert(replicated == 1 and FT.scanRunning() and not ForeverTickerScanAsk:IsShown(), "Scan now starts the scan")
fire("AUCTION_HOUSE_CLOSED"); runTimers()
fire("AUCTION_HOUSE_SHOW"); runTimers()
assert(not ForeverTickerScanAsk:IsShown(), "not while a scan runs, and not twice within 15 minutes")
fire("AUCTION_HOUSE_CLOSED"); runTimers()
-- a fresh scan: no question; "don't ask again" turns it off for good
db.localScan = { ts = NOW - 2000, items = {} }
assert(not FT.scanAskDue(NOW + 1000), "a 50-minute-old scan is fresh enough")
assert(FT.scanAskDue(NOW + 2000), "a 67-minute-old one is asked about")
db.localScan = { ts = 0, items = {} }
FT.SCAN_ASK_AFTER_S = 3600
ForeverTickerScanAsk.never:SetChecked(true)
ForeverTickerScanAsk.no._scripts.OnClick(ForeverTickerScanAsk.no)
assert(db.askScan == false and not FT.scanAskDue(NOW + 99999), "Don't ask me again")
db.askScan = true
db.localScan, NOW = keepScan, keepNow
C_AuctionHouse.ReplicateItems = oldRep
-- profession window
fire("TRADE_SKILL_SHOW"); runTimers(); runTimers()
assert(ForeverTickerBar:IsShown() and clean(ForeverTickerBar.title:GetText()) == "Alchemy", "bar in the profession window")
fire("TRADE_SKILL_CLOSE"); runTimers()
-- always mode keeps a summary up
db.ui.bar = "always"; FT.updateBar()
assert(ForeverTickerBar:IsShown() and clean(ForeverTickerBar.title:GetText()) == "ForeverTicker", "always: summary")
-- themes apply without errors
for _, th in ipairs(FT.THEMES) do db.ui.theme = th.key; FT.applyTheme() end
-- /ft opens sections
SlashCmdList.FOREVERTICKER("raid")
assert(FT._pages.consumes.frame:IsShown(), "/ft raid")
SlashCmdList.FOREVERTICKER("bar")
assert(db.ui.bar == "hidden" and not ForeverTickerBar:IsShown(), "/ft bar hides it")
-- gathering professions get no crafting tab
FT.showPage("crafting")
for _, b in ipairs(FT._pages.crafting.frame.tabs) do
  if b:IsShown() then assert(not FT.GATHERING[b.label:GetText()], "no tab for " .. tostring(b.label:GetText())) end
end
-- the 7-day ticker
local h = FT.history(13468)
assert(h and h.n == 28 and h.sold == 301, "history decoded")
assert(h.change > 0.12 and h.change < 0.15, "Black Lotus up about 13% day to day: " .. tostring(h.change))
assert(FT.history(9001) == nil, "no history for an untraded item")
FT.openTicker(13468)
assert(ForeverTickerTicker:IsShown(), "ticker opens")
assert(clean(ForeverTickerTicker.change:GetText()):find("^%+1[23]%.%d%%"), clean(ForeverTickerTicker.change:GetText()))
assert(clean(ForeverTickerTicker.range:GetText()):find("7%-day high 114g   low 100g"), clean(ForeverTickerTicker.range:GetText()))
-- Left Ctrl-click opens it by default; Alt is left to loot addons unless chosen
ForeverTickerTicker:Hide()
ALT = true; HandleModifiedItemClick("item:1"); ALT = false
assert(not ForeverTickerTicker:IsShown(), "alt-click is free for other addons by default")
LCTRL = true; HandleModifiedItemClick("item:1"); LCTRL = false
assert(ForeverTickerTicker:IsShown() and ForeverTickerTicker.id == 1, "left ctrl-click opens the ticker")
ForeverTickerTicker:Hide(); db.ui.chartKey = "alt"
ALT = true; HandleModifiedItemClick("item:1"); ALT = false
assert(ForeverTickerTicker:IsShown(), "alt when chosen in Settings")
ForeverTickerTicker:Hide(); db.ui.chartKey = "off"
LCTRL = true; HandleModifiedItemClick("item:1"); LCTRL = false
assert(not ForeverTickerTicker:IsShown(), "off means off")
db.ui.chartKey = "lctrl"
-- watchlist feeds Home and the bar
assert(FT.toggleWatch(13468) == true and FT.watching(13468))
db.ui.bar = "always"; FT.updateBar()
FT.showPage("home")
local wrow = FT._pages.home.frame.watch.rows[1]
assert(wrow:IsShown() and wrow.id == 13468, "watchlist row on Home")
assert(FT.toggleWatch(13468) == false and not FT.watching(13468))
-- below usual price: Black Lotus min 106g vs market 115g is only 8% off -> not listed
assert(#FT.belowUsual(5) == 0, "nothing far enough under its usual price")
local up = FT.movers(3)
assert(up[1] and up[1].id == 13468, "Black Lotus is this week's mover")
-- prices freshness: the fixture is 30 minutes old (fresh); with the app running and the game
-- loaded 13 minutes ago, newer prices are on disk: the header offers a Reload
ForeverTickerSent = nil
FT.loadedAt = NOW
local fr = FT.freshness()
assert(fr.colour == "good" and not fr.reload and fr.hint:find("price file"), "no app: " .. fr.hint)
ForeverTickerSent = { at = NOW - 120 }
FT.loadedAt = NOW - 13 * 60
fr = FT.freshness()
assert(fr.reload and fr.hint:find("/reload"), "app running, loaded 13m ago: reload")
FT.openWindow("home"); FT.updateHeader()
assert(ForeverTickerWindow.reload:IsShown(), "Reload button in the header")
COMBAT = true; ForeverTickerWindow.reload._scripts.OnClick(ForeverTickerWindow.reload)
assert(RELOADED == 0 and printed("After combat"), "no reload in combat")
COMBAT = false; ForeverTickerWindow.reload._scripts.OnClick(ForeverTickerWindow.reload)
assert(RELOADED == 1, "reloads")
FT.loadedAt = NOW - 5 * 60
FT.updateHeader()
assert(not ForeverTickerWindow.reload:IsShown(), "just loaded: nothing newer yet")
ForeverTickerSent = { at = NOW - 3 * 3600 }    -- the app stopped hours before this load
FT.loadedAt = NOW - 20 * 60
fr = FT.freshness()
assert(not fr.reload and fr.hint:find("app running"), "app stopped: " .. fr.hint)
ForeverTickerSent = nil
-- the Floor's live prices (Live.lua): used for right-now prices only while newer than Data.lua's
-- snapshot (the fixture has none: updated - 15 min), for the same realm, and under 90 minutes old
local house = FT.data().house
ForeverTickerLive = { format = 1, house = house, base = 0, items = {
  [13468] = { 1000000, 1050000, 7, NOW - 600, 2 },        -- 10 minutes old: live
  [1]     = { 80, 85, 300, NOW - 3000, 1 },               -- older than Data.lua's prices: ignored
} }
local lv = FT.live(13468)
assert(lv and lv.p5 == 1050000 and lv.installs == 2, "live row read")
assert(FT.live(1) == nil, "older than the synced prices: not live")
assert(FT.liveCount() == 1)
local cp, newer = FT.currentPrice(13468)
assert(cp == 1050000 and newer, "right-now price prefers live over the market value")
assert(FT.marketPrice(13468) == 1150000, "market value stays Blizzard's")
GameTooltip:SetHyperlink("item:13468")
local tipText = table.concat(GameTooltip.lines, "\n")
assert(clean(tipText):find("ForeverTicker %(as of ") and clean(tipText):find("2 players")
  and clean(tipText):find("Blizzard API %(as of ") and clean(tipText):find("   Price  ==>  115%.00g"), clean(tipText))
ForeverTickerLive.house = house + 1
assert(FT.live(13468) == nil, "another realm's live prices are ignored")
ForeverTickerLive = { format = 1, house = house, base = 0, items = { [13468] = { 1, 2, 3, NOW - 100 * 60, 1 } } }
assert(FT.live(13468) == nil, "over 90 minutes old: ignored")
ForeverTickerLive = nil
-- the AH tab: never named like Blizzard's tabs, never in their list, and anchored only to the
-- AH frame (another addon's tab anchored to "the previous tab" must not loop back to ours)
AuctionHouseFrame = CreateFrame("Frame", "AuctionHouseFrame")
AuctionHouseFrame.GetLeft = function() return 100 end
local function tabAt(right) local t = CreateFrame("Button"); t:Show(); t.GetRight = function() return right end; return t end
AuctionHouseFrame.Tabs = { tabAt(180), tabAt(260), tabAt(340) }
AuctionHouseFrame:Show()
FT.attachAuctionHouse()
local tab = _G.ForeverTickerAHTab
assert(tab and _G.AuctionHouseFrameTab4 == nil, "own name, not AuctionHouseFrameTab4")
for _, t in ipairs(AuctionHouseFrame.Tabs) do assert(t ~= tab, "not in Blizzard's tab list") end
local anchors = {}
tab.SetPoint = function(_, p, rel, rp, x, y) anchors[#anchors + 1] = { p, rel, rp, x, y } end
AuctionHouseFrame._scripts.OnShow(AuctionHouseFrame); runTimers(); runTimers()
assert(#anchors > 0, "positioned")
for _, a in ipairs(anchors) do assert(a[2] == AuctionHouseFrame, "anchored to the AH frame only") end
assert(anchors[#anchors][4] == 243, "after the last tab: " .. tostring(anchors[#anchors][4]))
-- another addon's tab attached to ours (RXPGuides, Waylaid) sits further right: ours must not
-- chase it, and clicking ours must not move anything
local theirs = tabAt(500)
theirs.GetNumPoints = function() return 1 end
theirs.GetPoint = function() return "LEFT", tab, "RIGHT", 3, 0 end
local chained = tabAt(600)            -- attached to theirs, so to ours through a chain
chained.GetNumPoints = function() return 1 end
chained.GetPoint = function() return "LEFT", theirs, "RIGHT", 3, 0 end
table.insert(AuctionHouseFrame.Tabs, theirs); table.insert(AuctionHouseFrame.Tabs, chained)
anchors = {}
AuctionHouseFrame._scripts.OnShow(AuctionHouseFrame); runTimers(); runTimers()
assert(anchors[#anchors][4] == 243, "ignores tabs attached to ours: " .. tostring(anchors[#anchors][4]))
anchors = {}
tab._scripts.OnClick(tab); tab._scripts.OnClick(tab); tab._scripts.OnClick(tab)
assert(#anchors == 0, "clicking doesn't reposition")
AuctionHouseFrame = nil
io.write("WINDOW OK\n")
