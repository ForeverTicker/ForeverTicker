-- ForeverTicker Floor: your own Auction House scan (one full snapshot, Blizzard's own API).
-- Results are kept in ForeverTickerDB.localScan; with sharing on, the app uploads them.
local _, FT = ...

local running, token = false, 0
local buckets, units = {}, {}
local SCAN_TIMEOUT_S = 90
FT.ahOpen = false

function FT.isAuctionHouseOpen()
  if FT.ahOpen then return true end
  if AuctionHouseFrame and AuctionHouseFrame.IsShown and AuctionHouseFrame:IsShown() then return true end
  if AuctionFrame and AuctionFrame.IsShown and AuctionFrame:IsShown() then return true end
  return false
end

function FT.scanRunning() return running end

local function record(itemId, unitPrice, qty)
  itemId, unitPrice = tonumber(itemId), tonumber(unitPrice)
  if not itemId or itemId <= 0 or not unitPrice or unitPrice <= 0 then return end
  local b = buckets[itemId]
  if not b then b = {}; buckets[itemId] = b end
  units[itemId] = (units[itemId] or 0) + math.max(1, tonumber(qty) or 1)
  -- weight each listing by its stack size (capped) so the 5th-cheapest price reflects units, not listings
  local copies = math.max(1, math.min(tonumber(qty) or 1, 20))
  for _ = 1, copies do b[#b + 1] = math.floor(unitPrice) end
end

local function finish()
  if not running then return end
  running = false
  local items, count = {}, 0
  for id, prices in pairs(buckets) do
    table.sort(prices)
    local n = #prices
    if n > 0 then
      items[id] = { min = prices[1], p5 = prices[math.max(1, math.ceil(n * 0.05))], qty = units[id] or n }
      count = count + 1
    end
  end
  buckets, units = {}, {}
  if count == 0 then
    -- an empty result means the AH didn't answer, not that it's empty
    FT.print("The Auction House returned no listings. Your previous scan was kept; try again in a moment.", "fbbf24")
    return
  end
  local db = ForeverTickerDB
  db.localScan = { ts = time(), items = items, key = FT.charHouseKey() }
  db.scans = type(db.scans) == "table" and db.scans or {}
  db.scans[db.localScan.key] = db.localScan
  -- shared only when this character is on the app's realm (see FT.charOnPriceFileHouse)
  local here = FT.warnOtherHouse("This scan")
  db.floor.scanAt = (FT.sharing() and here) and db.localScan.ts or 0
  FT.print(string.format("AH scan done: %d items.", count))
  if FT.RefreshUI then FT.RefreshUI() end
end

local function ingestReplicate()
  if not (C_AuctionHouse and C_AuctionHouse.GetNumReplicateItems and C_AuctionHouse.GetReplicateItemInfo) then return end
  local n = C_AuctionHouse.GetNumReplicateItems() or 0
  for i = 0, n - 1 do
    -- count is the 3rd value, buyout the 10th, itemID the 17th (seller names are never read)
    local _, _, count, _, _, _, _, _, _, buyout, _, _, _, _, _, _, itemId = C_AuctionHouse.GetReplicateItemInfo(i)
    if itemId and buyout and buyout > 0 then
      local c = (count and count > 0) and count or 1
      record(itemId, buyout / c, c)
    end
  end
end

function FT.startScan()
  if running then FT.print("A scan is already running.") return end
  if not FT.isAuctionHouseOpen() then FT.print("Open the Auction House first, then scan.", "f87171") return end
  buckets, units = {}, {}
  running = true
  token = token + 1
  local mine = token
  C_Timer.After(SCAN_TIMEOUT_S, function()
    if running and token == mine then pcall(ingestReplicate); finish() end
  end)
  if C_AuctionHouse and C_AuctionHouse.ReplicateItems then
    FT.print("Asking the Auction House for a full snapshot (up to a minute)...")
    C_AuctionHouse.ReplicateItems()
    return
  end
  if CanSendAuctionQuery then
    local _, canAll = CanSendAuctionQuery("list", true)
    if not canAll then
      running = false
      FT.print("A full scan is on Blizzard's 15-minute cooldown. Try again later.", "f87171")
      return
    end
  end
  if not QueryAuctionItems then
    running = false
    FT.print("This client can't do a full Auction House scan.", "f87171")
    return
  end
  FT.print("Starting a full Auction House scan (up to a minute)...")
  QueryAuctionItems("", nil, nil, nil, nil, nil, nil, nil, nil, true)
end

-- Events (wired in Core.lua)
function FT.onReplicateUpdate()
  if running then ingestReplicate(); finish() end
end

function FT.onAuctionListUpdate()
  if not running or not GetNumAuctionItems or not GetAuctionItemInfo then return end
  local n = GetNumAuctionItems("list") or 0
  for i = 1, n do
    -- count 3rd, buyout 10th, itemId 17th; owner/bidder names are never read
    local _, _, count, _, _, _, _, _, _, buyout, _, _, _, _, _, _, itemId = GetAuctionItemInfo("list", i)
    if itemId and itemId > 0 and buyout and buyout > 0 then
      local c = (count and count > 0) and count or 1
      record(itemId, buyout / c, c)
    end
  end
  if n > 0 then finish() end
end
