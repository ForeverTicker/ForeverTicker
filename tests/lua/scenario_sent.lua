-- The app's ForeverTicker_Data\Sent.lua (what it already uploaded) against the SavedVariables
-- it uploaded from: the addon then counts nothing waiting and drops the sent rows on login.
dofile(SV_FILE)
local db = ForeverTickerDB
local before = 0
for _, k in ipairs({ "trades", "disenchants", "skills", "trainers", "vendors", "vendorSales", "recipes" }) do
  before = before + #(db.floor[k] or {})
end
assert(before > 0, "the flows scenario recorded rows")
local FT = loadAddon(ADDON_DIR)
-- without Sent.lua (older app) every row is still waiting
fire("ADDON_LOADED", "ForeverTicker")
assert(FT.floorSent() == nil and FT.floorQueued() >= before, "no marker: all waiting")
dofile(SENT_FILE)
assert(FT.floorSent() and FT.floorSent().at == 1800000000, "marker read")
assert(FT.floorQueued() == 0, "everything the app sent is done: " .. FT.floorQueued())
FT.pruneFloor()
for _, k in ipairs({ "trades", "disenchants", "skills", "trainers", "vendors", "vendorSales", "recipes" }) do
  assert(#db.floor[k] == 0, k .. " still held after the app sent it")
end
-- a new row after the upload waits again
db.floor.trades[1] = { NOW + 60, "sell", 13468, 1, 1000 }
assert(FT.floorQueued() == 1, "new row waits")
io.write("SENT OK\n")
