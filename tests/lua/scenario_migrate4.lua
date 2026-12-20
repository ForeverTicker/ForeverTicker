-- Settings 3 -> 4: the new tooltip layout starts every line switch from its default, once,
-- and says so; everything else is kept.
ForeverTickerDB = { dbVersion = 3, shareData = true, guard = { on = false, vendor = true, craft = true },
  lines = { market = { enabled = false, label = "Market (Blizzard)" }, sellRate = { enabled = false, label = "Sells" } },
  localScan = { ts = NOW - 60, items = { [1] = { min = 9, p5 = 10, qty = 5 } } }, minimap = { angle = 100 } }
local FT = loadAddon(ADDON_DIR)
fire("ADDON_LOADED", "ForeverTicker"); fire("PLAYER_LOGIN")
local db = ForeverTickerDB
assert(db.dbVersion == 4, "upgraded")
assert(next(db.lines) == nil and FT.lineCfg("market").enabled and FT.lineCfg("sellRate").enabled, "line switches back to defaults")
assert(db.shareData == true and db.guard.on == false and db.minimap.angle == 100 and db.localScan.items[1], "everything else kept")
runTimers()
assert(printed("Your tooltip%-line choices were reset"), "said once in chat")
-- a second load changes nothing and says nothing
local before = #PRINTS
fire("ADDON_LOADED", "ForeverTicker"); fire("PLAYER_LOGIN"); runTimers()
for i = before + 1, #PRINTS do assert(not PRINTS[i]:find("were reset"), "only once") end

-- times: today's as a clock, any other day's with the date
assert(FT.fmtClock(NOW):find("^%d+:%d%d[ap]m$"), FT.fmtClock(NOW))
assert(FT.fmtClock(NOW - 3 * 86400):find("^%a%a%a %d+ %d+:%d%d[ap]m$"), FT.fmtClock(NOW - 3 * 86400))
assert(FT.fmtClock(0) == "never")
