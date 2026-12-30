-- ForeverTicker Floor: what opted-in players record for the Floor, in the exact row
-- shapes the app forwards (upload format 1, web/floor.py on the server; PRIVACY.md
-- section 3 lists every field). Nothing is recorded unless sharing is on.
--
-- Read-only and passive: reads windows you open yourself and the results of your own
-- actions. Never clicks, buys, sells, trains or casts anything. No character, guild,
-- account, chat or location data, and no buyer or seller names.
local _, FT = ...

local CAP = 3000            -- rows kept per list until the app uploads them
local MAX_AGE = 29 * 86400  -- the server takes 30 days; older rows are dropped on login

local function queue(key) return ForeverTickerDB.floor[key] end

local function add(key, row)
  if not FT.sharing() then return end
  FT.push(queue(key), row, CAP)
  if FT.RefreshUI then FT.RefreshUI() end
end

local LISTS = { "trades", "disenchants", "skills", "trainers", "vendors", "vendorSales", "recipes" }

-- What the app has already uploaded: ForeverTicker_Data\Sent.lua, the newest row time per list
-- (app 2.3+). Nil with an older app, when every row still counts as waiting.
function FT.floorSent()
  local s = ForeverTickerSent
  if type(s) ~= "table" or type(s.at) ~= "number" then return nil end
  return s
end

-- Drop rows the app already uploaded, and rows the server would refuse anyway (too old), on login
function FT.pruneFloor()
  local cutoff = time() - MAX_AGE
  local sent = FT.floorSent() or {}
  for _, key in ipairs(LISTS) do
    local list, keep, mark = queue(key), {}, tonumber(sent[key]) or 0
    for _, r in ipairs(list) do
      local at = type(r) == "table" and tonumber(r[1]) or 0
      if at >= cutoff and at > mark then keep[#keep + 1] = r end
    end
    ForeverTickerDB.floor[key] = keep
  end
end

-- Rows still waiting for the app (all of them, with an app that doesn't say what it sent)
function FT.floorQueued()
  local sent = FT.floorSent() or {}
  local n = 0
  for _, key in ipairs(LISTS) do
    local mark = tonumber(sent[key]) or 0
    for _, r in ipairs(queue(key)) do
      if type(r) == "table" and (tonumber(r[1]) or 0) > mark then n = n + 1 end
    end
  end
  local f = ForeverTickerDB.floor
  if FT.sharing() and (tonumber(f.scanAt) or 0) > (tonumber(sent.scan) or 0) then n = n + 1 end
  return n
end

-- Log a game fact only when it changed since it was last logged (keeps uploads small)
local function changed(key, value)
  local seen = ForeverTickerDB.gdSeen
  if seen[key] == value then return false end
  seen[key] = value
  return true
end

local function clean(s)
  s = tostring(s or ""):gsub("|", ""):gsub("%s+", " ")
  return s:sub(1, 80)
end

-- AH trades: [at, "buy"|"sell"|"post", item, qty, unit_c] ------------------------
function FT.logTrade(kind, itemId, qty, unit)
  itemId, qty, unit = tonumber(itemId), math.max(1, tonumber(qty) or 1), math.floor(tonumber(unit) or 0)
  if not itemId or itemId <= 0 or unit <= 0 then return end
  if not FT.warnOtherHouse("This AH trade") then return end   -- another faction's or region's prices
  add("trades", { time(), kind, itemId, qty, unit })
end

local pendingBuy = nil
local mailSeen = {}

-- An AH sale arrives as a mail invoice: item and amount only (the buyer's name is never read)
local function logMailInvoice(mailIndex)
  if not FT.sharing() or not GetInboxInvoiceInfo then return end
  local kind, itemName, _, bid, buyout, _, cut, _, _, _, count = GetInboxInvoiceInfo(mailIndex)
  if kind ~= "seller" or not itemName then return end
  local gross = math.max(tonumber(buyout) or 0, tonumber(bid) or 0)
  if gross <= 0 then return end
  local qty = math.max(1, tonumber(count) or 1)
  local _, link = FT.itemInfo(itemName)
  local id = FT.itemIdFromLink(link)
  if not id then return end
  local sig = id .. ":" .. qty .. ":" .. gross .. ":" .. tostring(cut)
  if mailSeen[sig] and time() - mailSeen[sig] < 120 then return end
  mailSeen[sig] = time()
  FT.logTrade("sell", id, qty, math.floor(gross / qty))
end

function FT.installTradeLog()
  if FT._tradeLog then return end
  FT._tradeLog = true
  if C_AuctionHouse and C_AuctionHouse.ConfirmCommoditiesPurchase then
    hooksecurefunc(C_AuctionHouse, "ConfirmCommoditiesPurchase", function(itemId, quantity)
      local total = C_AuctionHouse.GetCommodityPurchaseTotalPrice and C_AuctionHouse.GetCommodityPurchaseTotalPrice() or 0
      if itemId and quantity and total and total > 0 then
        pendingBuy = { modern = true, id = itemId, qty = quantity, total = total, ts = time() }
      end
    end)
  end
  if C_AuctionHouse and C_AuctionHouse.PlaceBid then
    hooksecurefunc(C_AuctionHouse, "PlaceBid", function(auctionID, amount)
      if not auctionID or not amount or amount <= 0 then return end
      local info = C_AuctionHouse.GetAuctionInfoByID and C_AuctionHouse.GetAuctionInfoByID(auctionID)
      local id = info and info.itemKey and info.itemKey.itemID
      if id then pendingBuy = { modern = true, id = id, qty = (info.quantity or 1), total = amount, ts = time() } end
    end)
  end
  if PlaceAuctionBid and GetAuctionItemInfo then
    hooksecurefunc("PlaceAuctionBid", function(listType, index, bid)
      if not FT.sharing() then return end
      local ok, _, _, count, _, _, _, _, _, _, buyout, _, _, _, _, _, _, id = pcall(GetAuctionItemInfo, listType, index)
      bid = tonumber(bid) or 0
      -- only buyouts are certain purchases; a plain bid can still be outbid
      if ok and id and buyout and buyout > 0 and bid >= buyout then
        pendingBuy = { modern = false, id = id, qty = math.max(1, tonumber(count) or 1), total = bid, ts = time() }
      end
    end)
  end
  if TakeInboxMoney then hooksecurefunc("TakeInboxMoney", logMailInvoice) end
  if AutoLootMailItem then hooksecurefunc("AutoLootMailItem", logMailInvoice) end
end

-- Called from Core.lua when the game confirms a purchase
function FT.confirmBuy(modern, systemMsg)
  if not pendingBuy or pendingBuy.modern ~= modern then return end
  if not modern then
    local won = ERR_AUCTION_WON_S and string.format(ERR_AUCTION_WON_S, "")
    local ok = systemMsg == ERR_AUCTION_BID_PLACED
      or (won and won ~= "" and type(systemMsg) == "string" and systemMsg:find(won:sub(1, 12), 1, true))
    if not ok then return end
  end
  if time() - pendingBuy.ts <= 15 then
    FT.logTrade("buy", pendingBuy.id, pendingBuy.qty, math.floor(pendingBuy.total / pendingBuy.qty))
  end
  pendingBuy = nil
end

-- Disenchant results: [at, src_item, [[mat, qty], ...]] --------------------------
local DE_SPELL = 13262
local deTarget, deCast, deName, deSnap = nil, nil, nil, nil

local function spellName(id)
  if C_Spell and C_Spell.GetSpellInfo then
    local ok, info = pcall(C_Spell.GetSpellInfo, id)
    if ok and type(info) == "table" then return info.name end
  end
  if GetSpellInfo then
    local ok, name = pcall(GetSpellInfo, id)
    if ok then return name end
  end
  return nil
end

local function isDisenchant(id)
  if not id then return false end
  if id == DE_SPELL then return true end
  deName = deName or spellName(DE_SPELL)
  return deName ~= nil and spellName(id) == deName
end

-- Enchanting materials: Classic's list plus anything the client classes as an enchanting trade good
local function isEnchantingMat(id)
  if FT.DUST[id] or FT.ESSENCE[id] then return true end
  local cls, sub = FT.itemClass(id)
  if cls == 7 and sub == 12 then return true end
  local shards = { [10978]=1, [11084]=1, [11138]=1, [11139]=1, [11177]=1, [11178]=1, [14343]=1, [14344]=1, [20725]=1 }
  return shards[id] ~= nil
end

local function bagItemId(bag, slot)
  if C_Container and C_Container.GetContainerItemID then
    local ok, id = pcall(C_Container.GetContainerItemID, bag, slot)
    if ok and id then return id end
  end
  if GetContainerItemID then
    local ok, id = pcall(GetContainerItemID, bag, slot)
    if ok and id then return id end
  end
  return nil
end

-- What's in the bags (bag..":"..slot -> item ID). Taken when a Disenchant starts, so the item
-- that's gone once the loot arrives is the one disenchanted, however it was clicked (Forever's
-- bag buttons are protected, and "of the Whale" names can't be looked up by name).
local function bagNumSlots(bag)
  if C_Container and C_Container.GetContainerNumSlots then
    local ok, n = pcall(C_Container.GetContainerNumSlots, bag)
    if ok and n then return n end
  end
  if GetContainerNumSlots then
    local ok, n = pcall(GetContainerNumSlots, bag)
    if ok and n then return n end
  end
  return 0
end

local function bagSnapshot()
  local snap = {}
  for bag = 0, 4 do
    for slot = 1, bagNumSlots(bag) do
      local id = bagItemId(bag, slot)
      if id then snap[bag .. ":" .. slot] = id end
    end
  end
  return snap
end

-- The one disenchantable item whose slot no longer holds it, or nil if that isn't clear
local function vanished(snap)
  if not snap then return nil end
  local found
  for key, id in pairs(snap) do
    local bag, slot = key:match("^(%d+):(%d+)$")
    if bagItemId(tonumber(bag), tonumber(slot)) ~= id and FT.canDisenchant(id) then
      if found and found ~= id then return nil end     -- two different items gone: don't guess
      found = id
    end
  end
  return found
end

local function noteTarget(bag, slot)
  if not FT.sharing() or not (SpellIsTargeting and SpellIsTargeting()) then return end
  local id = bagItemId(bag, slot)
  if id then deTarget = { id = id, t = GetTime() } end
end

-- Arcane Salvager (WoW: Forever): a camp object, 15 minutes, that improves disenchanting within
-- ~35 yards (the server does it; there may be no buff for it). So each disenchant notes whether one
-- was placed nearby in the last 15 minutes: by you, by your group (their ForeverTicker tells
-- yours), or by anyone the combat log shows casting it. 1 = with it, 0 = no Salvager and no camp
-- buff, 2 = a camp buff but no Salvager seen (a plain Lute, or one placed before you arrived).
FT.SALVAGER_S = 15 * 60
FT.CAMP_PREFIX = "FTCamp"
local salvagerAt, salvagerBy = nil, nil
local CAMP_WORDS = { "salvager", "lute", "campfire", "camp" }

local function spellName(id)
  if not id then return nil end
  if C_Spell and C_Spell.GetSpellName then
    local ok, n = pcall(C_Spell.GetSpellName, id)
    if ok and n then return n end
  end
  if GetSpellInfo then
    local ok, n = pcall(GetSpellInfo, id)
    if ok then return n end
  end
  return nil
end

local function isSalvagerName(n) return type(n) == "string" and n:lower():find("arcane salvager", 1, true) ~= nil end

function FT.noteSalvager(by)
  salvagerAt, salvagerBy = GetTime(), by or "you"
end

-- Your own buffs that look like a camp (Lute, Salvager, campfire): names and spell numbers
function FT.campBuffs()
  local out = {}
  for i = 1, 40 do
    local name, id
    if C_UnitAuras and C_UnitAuras.GetAuraDataByIndex then
      local ok, a = pcall(C_UnitAuras.GetAuraDataByIndex, "player", i, "HELPFUL")
      if not ok or not a then break end
      name, id = a.name, a.spellId
    elseif UnitBuff then
      local ok, n, _, _, _, _, _, _, _, sid = pcall(UnitBuff, "player", i)
      if not ok or not n then break end
      name, id = n, sid
    else
      break
    end
    if type(name) == "string" and not (issecretvalue and issecretvalue(name)) then
      local low = name:lower()
      for _, w in ipairs(CAMP_WORDS) do
        if low:find(w, 1, true) then out[#out + 1] = { name = name, id = id }; break end
      end
    end
  end
  return out
end

function FT.campCode()
  if salvagerAt and GetTime() - salvagerAt <= FT.SALVAGER_S then return 1 end
  local buffs = FT.campBuffs()
  for _, b in ipairs(buffs) do if isSalvagerName(b.name) then return 1 end end
  return #buffs > 0 and 2 or 0
end

function FT.salvagerStatus()
  local left = salvagerAt and (FT.SALVAGER_S - (GetTime() - salvagerAt)) or nil
  return (left and left > 0) and { by = salvagerBy, left = left } or nil
end

local function readDisenchantLoot()
  if not deCast or GetTime() - deCast.t > 6 then deCast = nil return end
  local src, snap = deCast.id, deCast.snap
  deCast = nil   -- one loot window per cast (LOOT_READY and LOOT_OPENED can both fire)
  local n = GetNumLootItems and GetNumLootItems() or 0
  if n < 1 or n > 3 then return end
  local mats = {}
  for slot = 1, n do
    if GetLootSourceInfo then
      local ok, guid = pcall(GetLootSourceInfo, slot)
      -- disenchant loot comes from an item, never a corpse or object
      if ok and type(guid) == "string" and guid ~= "" and not guid:find("^Item%-") then return end
    end
    local id = FT.itemIdFromLink(GetLootSlotLink and GetLootSlotLink(slot))
    local qty
    if GetLootSlotInfo then
      local ok, _, _, q = pcall(GetLootSlotInfo, slot)
      qty = ok and q or nil
    end
    qty = tonumber(qty) or 0
    if not id or not isEnchantingMat(id) or qty < 1 or qty > 12 then return end
    mats[#mats + 1] = { id, qty }
  end
  if #mats == 0 then return end
  local camp = FT.campCode()
  if src then add("disenchants", { time(), src, mats, camp }) return end
  -- Which item it was: the one gone from the bags. The bag update can land just after the
  -- loot, so look now and once more a moment later.
  local at = time()
  local function try(last)
    local id = vanished(snap)
    if id then add("disenchants", { at, id, mats, camp }) elseif not last and C_Timer then C_Timer.After(1, function() try(true) end) end
  end
  try(not C_Timer)
end

-- Recipe colours, trainers, vendors ------------------------------------------------
-- skills:   [at, profession, skill, color, recipe_id|0, item_id|0, name]   color 0 orange .. 3 gray
-- trainers: [at, profession, cost_c, skill_req, 0, item_id|0, name]
-- vendors:  [at, item, price_c, stack, limited 0/1]
-- recipes:  [at, profession, recipe_id|0, item_id|0, name, [[item, qty], ...]]  what the game says a
--           recipe takes, so a hotfix reaches the site as soon as players' games show it
local DIFFICULTY = { optimal = 0, medium = 1, easy = 2, trivial = 3 }

-- Reagents from a list of (item link or id, qty) pairs -> sorted {{item, qty}, ...} or nil
local function reagentRow(found)
  local seen, list = {}, {}
  for _, p in ipairs(found) do
    local id = tonumber(p[1]) or FT.itemIdFromLink(p[1])
    local q = tonumber(p[2])
    if not id or not q or q < 1 or q > 100 then return nil end
    seen[id] = (seen[id] or 0) + q
  end
  for id, q in pairs(seen) do list[#list + 1] = { id, q } end
  if #list == 0 or #list > 8 then return nil end
  table.sort(list, function(a, b) return a[1] < b[1] end)
  return list
end

local function logRecipe(now, profName, rid, out, name, reag)
  if not reag or not FT.sharing() then return end
  local key = {}
  for _, r in ipairs(reag) do key[#key + 1] = r[1] .. "x" .. r[2] end
  if changed("r:" .. profName .. ":" .. (rid ~= 0 and rid or name), table.concat(key, ",")) then
    add("recipes", { now, clean(profName), rid, out, clean(name), reag })
  end
end

-- Modern API: a recipe's reagents by recipe ID
local function modernReagents(rid)
  local pairsOut = {}
  if C_TradeSkillUI.GetRecipeSchematic then
    local ok, sch = pcall(C_TradeSkillUI.GetRecipeSchematic, rid, false)
    if ok and type(sch) == "table" and type(sch.reagentSlotSchematics) == "table" then
      for _, slot in ipairs(sch.reagentSlotSchematics) do
        local r = type(slot.reagents) == "table" and slot.reagents[1]
        if r and r.itemID and slot.quantityRequired then pairsOut[#pairsOut + 1] = { r.itemID, slot.quantityRequired } end
      end
      return reagentRow(pairsOut)
    end
  end
  if C_TradeSkillUI.GetRecipeNumReagents and C_TradeSkillUI.GetRecipeReagentInfo and C_TradeSkillUI.GetRecipeReagentItemLink then
    local okN, n = pcall(C_TradeSkillUI.GetRecipeNumReagents, rid)
    for j = 1, (okN and tonumber(n)) or 0 do
      local okI, _, _, count = pcall(C_TradeSkillUI.GetRecipeReagentInfo, rid, j)
      local okL, link = pcall(C_TradeSkillUI.GetRecipeReagentItemLink, rid, j)
      if not (okI and okL) then return nil end
      pairsOut[#pairsOut + 1] = { link, count }
    end
    return reagentRow(pairsOut)
  end
  return nil
end

-- Always read (your recipes and skill stay on your PC for the ForeverTicker window);
-- rows are only queued for upload when sharing is on.
local function myProfession(profName, skill)
  if not profName or not skill or not FT.char then return end
  local c = FT.char()
  local prev = c.profs[profName]
  c.profs[profName] = { rank = skill, max = prev and prev.max or skill }
end

local function readProfessionWindow()
  local share = FT.sharing()
  local now = time()
  if C_TradeSkillUI and C_TradeSkillUI.GetAllRecipeIDs and C_TradeSkillUI.GetRecipeInfo then
    local okP, prof = pcall(C_TradeSkillUI.GetBaseProfessionInfo)
    local profName = okP and type(prof) == "table" and prof.professionName
    local skill = okP and type(prof) == "table" and tonumber(prof.skillLevel)
    if (not profName or not skill) and C_TradeSkillUI.GetTradeSkillLine then
      local okL, a1, a2, a3 = pcall(C_TradeSkillUI.GetTradeSkillLine)
      if okL then
        if type(a1) == "number" then profName, skill = a2, tonumber(a3) else profName, skill = a1, tonumber(a2) end
      end
    end
    if profName and skill and skill > 0 then
      myProfession(profName, skill)
      local okIds, ids = pcall(C_TradeSkillUI.GetAllRecipeIDs)
      if okIds and type(ids) == "table" and #ids > 0 then FT.resetKnown(profName) end
      for _, rid in ipairs((okIds and ids) or {}) do
        local okI, info = pcall(C_TradeSkillUI.GetRecipeInfo, rid)
        if okI and type(info) == "table" and info.learned and info.name and info.relativeDifficulty ~= nil then
          local color = tonumber(info.relativeDifficulty)
          local out = 0
          if C_TradeSkillUI.GetRecipeItemLink then
            local okLk, lk = pcall(C_TradeSkillUI.GetRecipeItemLink, rid)
            if okLk then out = FT.itemIdFromLink(lk) or 0 end
          end
          FT.noteKnown(profName, rid, out, info.name)
          if share and color and color >= 0 and color <= 3 and changed("s:" .. profName .. ":" .. rid, skill .. ":" .. color) then
            add("skills", { now, clean(profName), skill, color, rid, out, clean(info.name) })
          end
          if share then logRecipe(now, profName, rid, out, info.name, modernReagents(rid)) end
        end
      end
      return
    end
  end
  -- Classic-style trade skill and craft (Enchanting) windows
  local function legacy(lineFn, numFn, infoFn, linkFn, nReagFn, reagInfoFn, reagLinkFn)
    if not (lineFn and numFn and infoFn) then return end
    local okL, profName, skill = pcall(lineFn)
    skill = tonumber(skill)
    if not okL or not profName or profName == "UNKNOWN" or not skill or skill < 1 then return end
    myProfession(profName, skill)
    local okN, n = pcall(numFn)
    if okN and (tonumber(n) or 0) > 0 then FT.resetKnown(profName) end
    for i = 1, (okN and tonumber(n)) or 0 do
      local okI, name, kind = pcall(infoFn, i)
      local color = okI and DIFFICULTY[kind or ""]
      if color and name then
        local out = 0
        if linkFn then
          local okLk, lk = pcall(linkFn, i)
          if okLk then out = FT.itemIdFromLink(lk) or 0 end
        end
        FT.noteKnown(profName, 0, out ~= 0 and out or nil, name)
        if share and changed("s:" .. profName .. ":" .. name, skill .. ":" .. color) then
          add("skills", { now, clean(profName), skill, color, 0, out, clean(name) })
        end
        if share and nReagFn and reagInfoFn and reagLinkFn then
          local okR, nr = pcall(nReagFn, i)
          local list, bad = {}, false
          for j = 1, (okR and tonumber(nr)) or 0 do
            local okI, _, _, count = pcall(reagInfoFn, i, j)
            local okL, link = pcall(reagLinkFn, i, j)
            if not (okI and okL) then bad = true break end
            list[#list + 1] = { link, count }
          end
          if not bad then logRecipe(now, profName, 0, out, name, reagentRow(list)) end
        end
      end
    end
  end
  legacy(GetTradeSkillLine, GetNumTradeSkills, function(i) local name, kind = GetTradeSkillInfo(i) return name, kind end,
    GetTradeSkillItemLink, GetTradeSkillNumReagents, GetTradeSkillReagentInfo, GetTradeSkillReagentItemLink)
  legacy(GetCraftDisplaySkillLine, GetNumCrafts, function(i) local name, _, kind = GetCraftInfo(i) return name, kind end, nil,
    GetCraftNumReagents, GetCraftReagentInfo, GetCraftReagentItemLink)
end

local function readTrainerWindow()
  if not FT.sharing() or not GetNumTrainerServices or not GetTrainerServiceInfo then return end
  local now = time()
  local okN, n = pcall(GetNumTrainerServices)
  for i = 1, (okN and tonumber(n)) or 0 do
    local okI, name, _, category = pcall(GetTrainerServiceInfo, i)
    if okI and name and category ~= "header" then
      local okR, profName, req = false, nil, nil
      if GetTrainerServiceSkillReq then okR, profName, req = pcall(GetTrainerServiceSkillReq, i) end
      local okC, cost = false, 0
      if GetTrainerServiceCost then okC, cost = pcall(GetTrainerServiceCost, i) end
      cost, req = (okC and tonumber(cost)) or 0, tonumber(req)
      local out = 0
      if GetTrainerServiceItemLink then
        local okLk, lk = pcall(GetTrainerServiceItemLink, i)
        if okLk then out = FT.itemIdFromLink(lk) or 0 end
      end
      -- only profession recipes carry a profession skill requirement; class spells are skipped
      if okR and profName and profName ~= "" and req and changed("t:" .. profName .. ":" .. name, req .. ":" .. cost) then
        add("trainers", { now, clean(profName), cost, req, 0, out, clean(name) })
      end
    end
  end
end

local function readVendorWindow()
  if not FT.sharing() or not GetMerchantNumItems then return end
  local now = time()
  local okN, n = pcall(GetMerchantNumItems)
  for i = 1, (okN and tonumber(n)) or 0 do
    local info = FT.merchantItem(i)
    local okI = info ~= nil
    local price, stack, available = info and info.price, info and info.stack, info and info.available
    local id
    if GetMerchantItemID then
      local ok, x = pcall(GetMerchantItemID, i)
      if ok then id = x end
    end
    if not id and GetMerchantItemLink then
      local ok, lk = pcall(GetMerchantItemLink, i)
      if ok then id = FT.itemIdFromLink(lk) end
    end
    local extra = (info and info.extended) and 1 or 0
    if extra == 0 and GetMerchantItemCostInfo then
      local ok, x = pcall(GetMerchantItemCostInfo, i)
      extra = (ok and tonumber(x)) or 0
    end
    price, stack, available = tonumber(price), tonumber(stack), tonumber(available)
    -- gold-only items (no tokens or currency)
    if okI and id and id > 0 and price and price > 0 and extra == 0 then
      stack = (stack and stack > 0) and stack or 1
      local limited = (available and available >= 0) and 1 or 0
      if changed("v:" .. id, price .. ":" .. stack .. ":" .. limited) then
        add("vendors", { now, id, price, stack, limited })
      end
    end
  end
end

-- Items you sell to a vendor, confirmed by the gold you receive: [at, item, qty, unit_c]
local merchantOpen, lastMoney, vendorPending = false, nil, {}
local lastSellKey, lastSellAt = nil, 0

local function noteVendorSale(bag, slot)
  if not merchantOpen or not FT.sharing() then return end
  bag, slot = tonumber(bag), tonumber(slot)
  if not bag or not slot then return end
  local key, t = bag .. ":" .. slot, GetTime()
  if key == lastSellKey and t - lastSellAt < 0.2 then return end   -- one click, two hooks
  lastSellKey, lastSellAt = key, t
  local id, qty, noValue
  if C_Container and C_Container.GetContainerItemInfo then
    local ok, info = pcall(C_Container.GetContainerItemInfo, bag, slot)
    if ok and type(info) == "table" then id, qty, noValue = info.itemID, info.stackCount, info.hasNoValue end
  elseif GetContainerItemInfo then
    local ok, _, c, _, _, _, _, _, _, nv, x = pcall(GetContainerItemInfo, bag, slot)
    if ok then id, qty, noValue = x, c, nv end
  end
  id, qty = tonumber(id), tonumber(qty)
  local unit = id and FT.vendorPrice(id)
  if not id or not qty or qty <= 0 or noValue or not unit then return end
  vendorPending[#vendorPending + 1] = { at = t, ts = time(), id = id, qty = qty, unit = unit }
end

local function confirmVendorSales()
  local money = GetMoney and GetMoney() or 0
  local gained = money - (lastMoney or money)
  lastMoney = money
  if #vendorPending == 0 then return end
  local t, keep = GetTime(), {}
  for _, p in ipairs(vendorPending) do
    local total = p.unit * p.qty
    if gained > 0 and gained >= total then
      gained = gained - total
      add("vendorSales", { p.ts, p.id, p.qty, p.unit })
    elseif t - p.at < 5 then
      keep[#keep + 1] = p
    end
  end
  vendorPending = keep
end

function FT.installFloorLoggers()
  if FT._floorLoggers then return end
  FT._floorLoggers = true
  local function onUse(bag, slot)
    pcall(noteTarget, bag, slot)
    pcall(noteVendorSale, bag, slot)
  end
  if C_Container and C_Container.UseContainerItem then hooksecurefunc(C_Container, "UseContainerItem", onUse) end
  if UseContainerItem then hooksecurefunc("UseContainerItem", onUse) end

  local pending = {}
  local function later(key, fn)
    -- windows fire several update events in a row; read once, shortly after the last
    if pending[key] then return end
    pending[key] = true
    C_Timer.After(0.75, function() pending[key] = nil; pcall(fn) end)
  end

  local f = CreateFrame("Frame")
  for _, ev in ipairs({ "UNIT_SPELLCAST_SENT", "UNIT_SPELLCAST_SUCCEEDED", "UNIT_SPELLCAST_FAILED",
      "UNIT_SPELLCAST_INTERRUPTED", "LOOT_READY", "LOOT_OPENED", "TRADE_SKILL_SHOW", "TRADE_SKILL_LIST_UPDATE",
      "TRADE_SKILL_UPDATE", "CRAFT_SHOW", "CRAFT_UPDATE", "TRAINER_SHOW", "TRAINER_UPDATE", "MERCHANT_SHOW",
      "MERCHANT_UPDATE", "MERCHANT_CLOSED", "PLAYER_MONEY", "CHAT_MSG_ADDON", "PLAYER_REGEN_DISABLED",
      "PLAYER_REGEN_ENABLED" }) do
    pcall(f.RegisterEvent, f, ev)
  end
  -- the combat log shows nearby players casting the Salvager; listened to only out of combat,
  -- so it costs nothing in a fight (you can't disenchant in combat anyway)
  local clog = CreateFrame("Frame")
  local function listenLog(on)
    if not CombatLogGetCurrentEventInfo then return end
    if on then pcall(clog.RegisterEvent, clog, "COMBAT_LOG_EVENT_UNFILTERED")
    else pcall(clog.UnregisterEvent, clog, "COMBAT_LOG_EVENT_UNFILTERED") end
  end
  clog:SetScript("OnEvent", function()
    local ok, _, sub, _, _, src, _, _, _, _, _, _, sid, sname = pcall(CombatLogGetCurrentEventInfo)
    if ok and (sub == "SPELL_CAST_SUCCESS" or sub == "SPELL_SUMMON" or sub == "SPELL_CREATE")
       and (isSalvagerName(sname) or isSalvagerName(spellName(sid))) then
      FT.noteSalvager(type(src) == "string" and src or "someone nearby")
    end
  end)
  if not (InCombatLockdown and InCombatLockdown()) then listenLog(true) end
  if C_ChatInfo and C_ChatInfo.RegisterAddonMessagePrefix then pcall(C_ChatInfo.RegisterAddonMessagePrefix, FT.CAMP_PREFIX) end
  f:SetScript("OnEvent", function(_, event, a1, a2, a3, a4)
    if event == "MERCHANT_SHOW" then
      merchantOpen, lastMoney, vendorPending = true, GetMoney and GetMoney() or 0, {}
    elseif event == "MERCHANT_CLOSED" then
      merchantOpen = false
    end
    if event:find("^TRADE_SKILL") or event:find("^CRAFT") then
      later("prof", function() pcall(readProfessionWindow) end)     -- your recipes, shared or not
      return
    end
    -- the Arcane Salvager: noticed (and told to your group) whether or not you share
    if event == "PLAYER_REGEN_DISABLED" then listenLog(false) return end
    if event == "PLAYER_REGEN_ENABLED" then listenLog(true) return end
    if event == "CHAT_MSG_ADDON" then
      if a1 == FT.CAMP_PREFIX and a2 == "S" and type(a4) == "string" and not (issecretvalue and issecretvalue(a4))
         and a4:match("^([^%-]+)") ~= UnitName("player") then
        FT.noteSalvager(a4:match("^([^%-]+)"))      -- a groupmate's ForeverTicker: "I just placed a Salvager"
      end
      return
    end
    if event == "UNIT_SPELLCAST_SUCCEEDED" and a1 == "player" and isSalvagerName(spellName(a3)) then
      FT.noteSalvager("you")
      local chan = (IsInRaid and IsInRaid()) and "RAID" or ((IsInGroup and IsInGroup()) and "PARTY") or nil
      if chan and C_ChatInfo and C_ChatInfo.SendAddonMessage then pcall(C_ChatInfo.SendAddonMessage, FT.CAMP_PREFIX, "S", chan) end
    end
    if not FT.sharing() then return end
    local ok = pcall(function()
      if event == "UNIT_SPELLCAST_SENT" then
        -- unit, target name, cast GUID, spell ID: fallback when the bag hook missed the target
        if a1 == "player" and isDisenchant(a4) then deSnap = { t = GetTime(), bags = bagSnapshot() } end
        if a1 == "player" and isDisenchant(a4) and (not deTarget or GetTime() - deTarget.t > 10)
           and type(a2) == "string" and a2 ~= "" then
          local _, link = FT.itemInfo(a2)
          local id = FT.itemIdFromLink(link)
          if id then deTarget = { id = id, t = GetTime() } end
        end
      elseif event == "UNIT_SPELLCAST_SUCCEEDED" then
        if a1 == "player" and isDisenchant(a3) then
          local snap = deSnap and GetTime() - deSnap.t <= 15 and deSnap.bags or nil
          if deTarget and GetTime() - deTarget.t <= 10 then deCast = { id = deTarget.id, t = GetTime(), snap = snap }
          elseif snap then deCast = { t = GetTime(), snap = snap } end
          deTarget, deSnap = nil, nil
        end
      elseif event == "UNIT_SPELLCAST_FAILED" or event == "UNIT_SPELLCAST_INTERRUPTED" then
        if a1 == "player" and isDisenchant(a3) then deTarget, deSnap = nil, nil end
      elseif event == "LOOT_READY" or event == "LOOT_OPENED" then
        readDisenchantLoot()
      elseif event:find("^TRAINER") then
        later("trainer", readTrainerWindow)
      elseif event == "MERCHANT_SHOW" or event == "MERCHANT_UPDATE" then
        later("vendor", readVendorWindow)
      elseif event == "PLAYER_MONEY" then
        confirmVendorSales()
      end
    end)
    if not ok then deTarget, deCast = nil, nil end
  end)
end
