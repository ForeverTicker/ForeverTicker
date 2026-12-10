-- ForeverTicker Floor: Loss Guard. Stops an Auction House post priced below the
-- floor (vendor price, or craft cost for crafted items) after the 5% AH cut.
-- Holding Shift while posting overrides it once. Posts are logged for the Floor when sharing is on.
local _, FT = ...

-- true = let the post go ahead
function FT.guardAllows(unitPrice, itemId)
  local db = ForeverTickerDB
  if not db.guard or not db.guard.on then return true end
  itemId = tonumber(itemId)
  if not itemId and C_AuctionHouse and C_AuctionHouse.GetQuoteSellItemInfo then
    local q = C_AuctionHouse.GetQuoteSellItemInfo()
    itemId = q and q.itemID
  end
  if not itemId and GetAuctionSellItemInfo then
    local link = select(7, GetAuctionSellItemInfo())
    itemId = FT.itemIdFromLink(link)
  end
  if not itemId then return true end
  local floor, why = FT.floorPrice(itemId)
  if not floor then return true end
  local net = (tonumber(unitPrice) or 0) * (1 - FT.AH_CUT)
  if net >= floor then return true end
  if IsShiftKeyDown and IsShiftKeyDown() then
    FT.print("Loss Guard: Shift held, posting anyway.", "fbbf24")
    return true
  end
  FT.print(string.format("Loss Guard stopped this post: %s each after the 5%% AH cut is below the %s floor of %s. Hold Shift while posting to post anyway.",
    FT.fmtGold(net), why, FT.fmtGold(floor)), "f87171")
  if UIErrorsFrame and UIErrorsFrame.AddMessage then
    UIErrorsFrame:AddMessage("ForeverTicker Loss Guard: below your " .. why .. " floor. Hold Shift to post anyway.", 1.0, 0.45, 0.45)
  end
  return false
end

local function itemFromLocation(loc)
  if loc and C_Item and C_Item.GetItemID then
    local ok, id = pcall(C_Item.GetItemID, loc)
    if ok then return id end
  end
  return nil
end

-- Wraps the post functions so a blocked post never reaches the server. Installed once
-- the AH UI exists (Core.lua). Never posts, buys or clicks anything itself.
function FT.installGuard()
  if C_AuctionHouse and C_AuctionHouse.PostItem and not FT._guardItem then
    FT._guardItem = true
    local orig = C_AuctionHouse.PostItem
    C_AuctionHouse.PostItem = function(loc, duration, quantity, bid, buyout, ...)
      local id, unit = itemFromLocation(loc), tonumber(buyout) or 0
      if unit > 0 and not FT.guardAllows(unit, id) then return end
      if id and unit > 0 then FT.logTrade("post", id, math.max(1, tonumber(quantity) or 1), unit) end
      return orig(loc, duration, quantity, bid, buyout, ...)
    end
  end
  if C_AuctionHouse and C_AuctionHouse.PostCommodity and not FT._guardCommodity then
    FT._guardCommodity = true
    local orig = C_AuctionHouse.PostCommodity
    C_AuctionHouse.PostCommodity = function(loc, duration, quantity, unitPrice, ...)
      local id, unit = itemFromLocation(loc), tonumber(unitPrice) or 0
      if unit > 0 and not FT.guardAllows(unit, id) then return end
      if id and unit > 0 then FT.logTrade("post", id, math.max(1, tonumber(quantity) or 1), unit) end
      return orig(loc, duration, quantity, unitPrice, ...)
    end
  end
  if PostAuction and not FT._guardClassic then
    FT._guardClassic = true
    local orig = PostAuction
    PostAuction = function(minBid, buyout, runTime, stackSize, numStacks, ...)
      local size = math.max(1, tonumber(stackSize) or 1)
      local unit = (tonumber(buyout) or 0) / size
      if unit > 0 and not FT.guardAllows(unit) then return end
      if unit > 0 and GetAuctionSellItemInfo then
        local link = select(7, GetAuctionSellItemInfo())
        local id = FT.itemIdFromLink(link)
        if id then FT.logTrade("post", id, size * math.max(1, tonumber(numStacks) or 1), unit) end
      end
      return orig(minBid, buyout, runTime, stackSize, numStacks, ...)
    end
  end
end
