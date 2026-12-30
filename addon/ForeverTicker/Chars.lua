-- ForeverTicker: your characters (professions, skill, recipes known) and the recipe
-- maths the window and the bar share. Stays on your PC: none of this is uploaded.
local _, FT = ...

function FT.charKey()
  local name = UnitName and UnitName("player") or "?"
  local realm = GetRealmName and GetRealmName() or ""
  return (name or "?") .. (realm ~= "" and ("-" .. realm) or "")
end

function FT.char()
  local db = ForeverTickerDB
  db.chars = db.chars or {}
  local k = FT.charKey()
  db.chars[k] = db.chars[k] or { profs = {}, known = {}, consumes = {} }
  local c = db.chars[k]
  c.profs, c.known, c.consumes = c.profs or {}, c.known or {}, c.consumes or {}
  return c
end

local PROFESSIONS = { Alchemy = true, Blacksmithing = true, Cooking = true, Enchanting = true, Engineering = true,
  ["First Aid"] = true, Leatherworking = true, Tailoring = true, Mining = true, Jewelcrafting = true }

-- Profession skill from the skills list (both client API styles)
function FT.readProfessions()
  local c = FT.char()
  local found = {}
  if GetProfessions and GetProfessionInfo then
    local list = { GetProfessions() }
    for i = 1, 6 do
      local idx = list[i]
      if idx then
        local ok, name, _, rank, maxRank = pcall(GetProfessionInfo, idx)
        if ok and name and PROFESSIONS[name] then found[name] = { rank = rank, max = maxRank } end
      end
    end
  end
  if GetNumSkillLines and GetSkillLineInfo then
    for i = 1, (GetNumSkillLines() or 0) do
      local name, header, _, rank, _, _, maxRank = GetSkillLineInfo(i)
      if name and not header and PROFESSIONS[name] then found[name] = { rank = rank, max = maxRank } end
    end
  end
  if next(found) then c.profs = found end
  c.seen = time()
  return c.profs
end

-- Recipes from Data.lua -------------------------------------------------------------------
-- recipes[id] = { out|0, prof index, cost, yield, learn, yellow, green, gray, flags, {mat, qty, ...}, "name" }
local cache, cacheFor
function FT.recipes()
  local d = FT.data()
  if not d or type(d.recipes) ~= "table" or type(d.profs) ~= "table" then return {} end
  if cacheFor == d then return cache end
  cache, cacheFor = {}, d
  for rid, r in pairs(d.recipes) do
    local mats = {}
    local flat = r[10] or {}
    for i = 1, #flat - 1, 2 do mats[#mats + 1] = { flat[i], flat[i + 1] } end
    cache[#cache + 1] = {
      id = rid, out = (r[1] or 0) ~= 0 and r[1] or nil, prof = d.profs[r[2]], cost = r[3], yield = r[4] or 1,
      learn = r[5] or 0, yellow = r[6] or 0, green = r[7] or 0, gray = r[8] or 0,
      cooldown = ((r[9] or 0) % 2) == 1, farm = math.floor((r[9] or 0) / 2) % 2 == 1, mats = mats, name = r[11],
      how = type(r[12]) == "string" and r[12] or nil,     -- per material: b buy, v vendor, c craft, f farm
    }
  end
  return cache
end

-- What it costs to craft one RIGHT NOW: the engine's own choice of how to get each material
-- (buy, vendor, craft), re-priced at the newest price there is for it: your scan, players'
-- scans (the Floor) or Blizzard's, whichever is newest. Parts the engine crafts are re-priced the
-- same way. nil when a bought material has no price at all (never guessed). Returns cost per
-- item and whether any price in it is newer than Blizzard's.
local craftNowCache, craftNowFor = {}, nil
local function recipesFor(out)
  local d = FT.data()
  if craftNowFor ~= d then craftNowCache, craftNowFor = {}, d end
  local key = "r" .. out
  if craftNowCache[key] == nil then
    local list = {}
    for _, r in ipairs(FT.recipes()) do
      if r.out == out and not r.cooldown then list[#list + 1] = r end
    end
    craftNowCache[key] = list
  end
  return craftNowCache[key]
end

function FT.craftNow(id, depth)
  depth = depth or 0
  if not id or depth > 4 then return nil end
  local d = FT.data()
  local vendor = d and type(d.matVendor) == "table" and d.matVendor or {}
  local best, bestFresh
  for _, r in ipairs(recipesFor(id)) do
    local total, fresh, ok = 0, false, true
    for i, m in ipairs(r.mats) do
      local how = r.how and r.how:sub(i, i) or "b"
      local unit, f
      if how == "f" then
        unit = 0                                   -- farmed or soulbound: costed as the engine does, without it
      elseif how == "v" and vendor[m[1]] then
        unit = vendor[m[1]]
      else
        if how == "c" then unit, f = FT.craftNow(m[1], depth + 1) end
        local buy, bf = FT.currentPrice(m[1])
        if buy and (not unit or buy < unit) then unit, f = buy, bf end
        if not unit and how == "v" then unit = FT.vendorBuyPrice and FT.vendorBuyPrice(m[1]) end
      end
      if not unit then ok = false break end
      total = total + unit * m[2]
      fresh = fresh or f or false
    end
    if ok then
      local per = total / math.max(r.yield or 1, 0.01)
      if not best or per < best then best, bestFresh = per, fresh end
    end
  end
  return best, bestFresh
end

function FT.recipeName(r)
  return r.name or (r.out and FT.itemName(r.out)) or ("recipe " .. r.id)
end

-- Per item made: cost, what it sells for after the AH cut, profit (nil when unknown)
function FT.recipeMath(r)
  local per = r.cost / math.max(r.yield or 1, 0.01)
  local sell = r.out and FT.marketPrice(r.out)
  if not sell then return per, nil, nil end
  local net = math.floor(sell * (1 - FT.AH_CUT))
  return per, net, net - per
end

-- Skill-up colour for a recipe at your skill: "orange", "yellow", "green", "gray", or nil when unknown
function FT.skillColor(r, rank)
  if not rank then return nil end
  if (r.learn or 0) > 0 and rank < r.learn then return "red" end      -- can't learn it yet
  if (r.yellow or 0) <= 0 then return nil end
  if rank >= (r.gray or 0) and r.gray > 0 then return "gray" end
  if rank >= (r.green or 0) and r.green > 0 then return "green" end
  if rank >= r.yellow then return "yellow" end
  return "orange"
end
FT.SKILL_HEX = { red = "|cffd05050", orange = "|cffff8040", yellow = "|cffffff00", green = "|cff40bf40", gray = "|cff808080" }
FT.GATHERING = { Fishing = true, Herbalism = true, Skinning = true }     -- no crafts worth listing

-- Recipes you know -----------------------------------------------------------------------
-- Called from the profession window readers in Floor.lua (always, sharing or not).
local byOut, byName
local function indexes()
  if byOut and cacheFor == FT.data() then return end
  byOut, byName = {}, {}
  for _, r in ipairs(FT.recipes()) do
    if r.out then byOut[r.prof .. ":" .. r.out] = r.id end
    byName[r.prof .. ":" .. string.lower(FT.recipeName(r))] = r.id
  end
end

-- The game's profession window numbers recipes by spell, Blizzard's web data (and so the price
-- file) by its own recipe ID: different numbers. So a known recipe is matched to the price file
-- by the item it makes, or by name (enchants make no item), never by the game's number.
function FT.noteKnown(prof, rid, out, name)
  if not prof then return end
  local c = FT.char()
  c.known[prof] = c.known[prof] or {}
  indexes()
  local id = (out and out ~= 0 and byOut[prof .. ":" .. out])
    or (name and byName[prof .. ":" .. string.lower(name)])
  if id then c.known[prof][id] = true end
end

-- A full read of a profession window starts the list afresh (drops recipes noted under the
-- wrong numbers by older versions, and any you no longer have)
function FT.resetKnown(prof)
  if prof then FT.char().known[prof] = {} end
end

function FT.knows(prof, rid)
  local k = FT.char().known[prof]
  return k and k[rid] == true
end

function FT.knownCount(prof)
  local n = 0
  for _ in pairs(FT.char().known[prof] or {}) do n = n + 1 end
  return n
end

-- Your professions that have recipes in Data.lua, most skilled first
function FT.myProfessions()
  local out = {}
  for name, p in pairs(FT.char().profs or {}) do out[#out + 1] = { name = name, rank = p.rank or 0, max = p.max or 0 } end
  table.sort(out, function(a, b) return a.rank > b.rank end)
  return out
end

-- Recipes of one profession, best profit first. opts: { known = true, limit = n }
function FT.bestRecipes(prof, opts)
  opts = opts or {}
  local rank = FT.char().profs[prof] and FT.char().profs[prof].rank
  local list = {}
  for _, r in ipairs(FT.recipes()) do
    if r.prof == prof and (not opts.known or FT.knows(prof, r.id)) and not (opts.skipCooldown and r.cooldown) then
      local per, net, profit = FT.recipeMath(r)
      list[#list + 1] = { r = r, per = per, net = net, profit = profit, color = FT.skillColor(r, rank) }
    end
  end
  table.sort(list, function(a, b)
    if (a.profit ~= nil) ~= (b.profit ~= nil) then return a.profit ~= nil end
    return (a.profit or -a.per) > (b.profit or -b.per)
  end)
  if opts.limit then for i = #list, opts.limit + 1, -1 do list[i] = nil end end
  return list
end

-- The cheapest recipe you know that still gives skill (orange first, then yellow), for the bar
function FT.nextSkillUp(prof)
  local rank = FT.char().profs[prof] and FT.char().profs[prof].rank
  if not rank then return nil end
  local best
  for _, r in ipairs(FT.recipes()) do
    if r.prof == prof and FT.knows(prof, r.id) and not r.cooldown then
      local col = FT.skillColor(r, rank)
      if col == "orange" or col == "yellow" then
        local per = r.cost / math.max(r.yield or 1, 0.01)
        local score = per * (col == "yellow" and 1.6 or 1)       -- yellow only sometimes gives a point
        if not best or score < best.score then best = { r = r, color = col, per = per, score = score } end
      end
    end
  end
  return best
end

-- How many of an item you have (bags + bank for this character)
function FT.have(id)
  local fn = (C_Item and C_Item.GetItemCount) or GetItemCount
  if not fn then return 0 end
  local ok, n = pcall(fn, id, true)
  return ok and tonumber(n) or 0
end

-- Your bags: { {id, count, link}, ... }
function FT.bagItems()
  local out = {}
  local numSlots = (C_Container and C_Container.GetContainerNumSlots) or GetContainerNumSlots
  if not numSlots then return out end
  for bag = 0, 4 do
    for slot = 1, (numSlots(bag) or 0) do
      local id, count, link, bound
      if C_Container and C_Container.GetContainerItemInfo then
        local info = C_Container.GetContainerItemInfo(bag, slot)
        if info then id, count, link, bound = info.itemID, info.stackCount, info.hyperlink, info.isBound end
      elseif GetContainerItemInfo then
        local _, c, _, _, _, _, l, _, _, i = GetContainerItemInfo(bag, slot)
        id, count, link = i or FT.itemIdFromLink(l), c, l
      end
      -- soulbound (a bind-on-equip item once worn, quest rewards...): can't go on the AH
      if id and bound == nil and C_Item and C_Item.IsBound and ItemLocation and ItemLocation.CreateFromBagAndSlot then
        local ok, b = pcall(function() return C_Item.IsBound(ItemLocation:CreateFromBagAndSlot(bag, slot)) end)
        if ok then bound = b end
      end
      if id then out[#out + 1] = { id = id, count = count or 1, link = link, bag = bag, slot = slot, bound = bound and true or false } end
    end
  end
  return out
end

-- Leveling route ------------------------------------------------------------------------
-- Data.lua routes[prof] = { {from, to, recipeId, crafts, "source", patternItem, "name"}, ... }: the cheapest
-- 1-300 route the site plans (web/leveling.py), cut here at your skill. The full route, skips and costs
-- stay on the website.
local byId, byIdFor
local function recipeById(rid)
  if byIdFor ~= FT.data() then
    byId, byIdFor = {}, FT.data()
    for _, r in ipairs(FT.recipes()) do byId[r.id] = r end
  end
  return byId[rid]
end

function FT.route(prof)
  local d = FT.data()
  local raw = d and type(d.routes) == "table" and d.routes[prof]
  if type(raw) ~= "table" then return nil end
  local out = {}
  for _, s in ipairs(raw) do
    if type(s) == "table" and s[1] and s[2] and s[3] then
      out[#out + 1] = { from = s[1], to = s[2], rid = s[3], crafts = s[4] or 1, src = s[5] or "",
        pattern = s[6], name = s[7], r = recipeById(s[3]) }
    end
  end
  return #out > 0 and out or nil
end

function FT.routeProfessions()
  local d = FT.data()
  local out = {}
  if d and type(d.routes) == "table" then
    for p in pairs(d.routes) do out[#out + 1] = p end
  end
  table.sort(out)
  return out
end

function FT.stepName(s)
  return (s.r and FT.recipeName(s.r)) or s.name or ("recipe " .. tostring(s.rid))
end

-- The steps that take you from rank over the next `span` points (at least one step).
-- left = crafts still to do in that step, scaled down when you're partway through it.
function FT.nextSteps(prof, rank, span)
  local route = FT.route(prof)
  if not route then return nil end
  rank, span = math.max(1, rank or 1), span or 25
  local out, stop = {}, rank + span
  for _, s in ipairs(route) do
    if s.to > rank and (s.from < stop or #out == 0) then
      local left = s.crafts
      if rank > s.from then
        left = math.max(1, math.ceil(s.crafts * (s.to - rank) / math.max(1, s.to - s.from)))
      end
      out[#out + 1] = { s = s, left = left, from = math.max(s.from, rank), to = s.to }
    end
  end
  return out
end

-- What to buy for those steps: materials (minus what you have) and patterns you don't know yet.
-- Returns list, total copper, count without a price. An item this profession can craft is marked.
function FT.levelShopping(prof, steps)
  local need, order, pats = {}, {}, {}
  local function add(id, n, kind)
    if not need[id] then need[id] = { id = id, need = 0, kind = kind }; order[#order + 1] = need[id] end
    need[id].need = need[id].need + n
  end
  for _, st in ipairs(steps or {}) do
    local s = st.s
    if s.r then
      for _, m in ipairs(s.r.mats) do add(m[1], m[2] * st.left, "mat") end
    end
    if s.pattern and (s.src == "AH" or s.src == "Vendor") and not FT.knows(prof, s.rid) and not pats[s.pattern] then
      pats[s.pattern] = true
      add(s.pattern, 1, s.src)
    end
  end
  local makes = {}
  for _, r in ipairs(FT.recipes()) do if r.prof == prof and r.out and not r.cooldown then makes[r.out] = true end end
  local d = FT.data()
  local vend = d and type(d.routeVendor) == "table" and d.routeVendor or {}
  local total, unpriced, list = 0, 0, {}
  for _, e in ipairs(order) do
    e.have = FT.have(e.id)
    e.buy = math.max(0, e.need - e.have)
    e.vendor = vend[e.id] ~= nil and (not FT.marketPrice(e.id) or vend[e.id] < FT.marketPrice(e.id))
    e.each = e.vendor and vend[e.id] or FT.marketPrice(e.id)
    e.craftable = makes[e.id] == true
    if e.buy > 0 then
      if e.each then total = total + e.each * e.buy elseif not e.craftable then unpriced = unpriced + 1 end
    end
    list[#list + 1] = e
  end
  table.sort(list, function(a, b)
    if (a.kind ~= "mat") ~= (b.kind ~= "mat") then return a.kind ~= "mat" end
    if (a.buy > 0) ~= (b.buy > 0) then return a.buy > 0 end
    return (a.each or 0) * a.buy > (b.each or 0) * b.buy
  end)
  return list, total, unpriced
end


-- Legacy Points ---------------------------------------------------------------------------
-- WoW: Forever gives 1 account-wide Legacy Point the first time you reach skill 150, 225 and 300
-- in each of the six crafting professions (Blizzard's Legacy System announcement). The addon can't
-- see whether another character already earned one, so it says "if not earned yet".
FT.LEGACY_PROFS = { Alchemy = true, Blacksmithing = true, Enchanting = true, Engineering = true,
  Leatherworking = true, Tailoring = true }
FT.LEGACY_AT = { 150, 225, 300 }

function FT.nextLegacy(prof, rank)
  if not FT.LEGACY_PROFS[prof] then return nil end
  for _, m in ipairs(FT.LEGACY_AT) do if (rank or 0) < m then return m end end
  return nil
end

-- The route's steps from rank up to (not past) the milestone, crafts scaled for a part-step.
function FT.stepsTo(prof, rank, upto)
  local out = {}
  for _, st in ipairs(FT.nextSteps(prof, rank, math.max(1, upto - (rank or 1))) or {}) do
    if st.from < upto then
      if st.to > upto then
        st = { s = st.s, from = st.from, to = upto,
          left = math.max(1, math.ceil(st.left * (upto - st.from) / math.max(1, st.to - st.from))) }
      end
      out[#out + 1] = st
    end
  end
  return out
end

-- Auctionator shopping list -----------------------------------------------------------------
-- Auctionator imports "List name^"Exact item"^"Exact item"": ^ between search terms, quotes for
-- an exact-name search. Quantities aren't included (their field isn't documented); the
-- ForeverTicker list shows how many to buy. Items whose name isn't cached yet are left out.
function FT.auctionatorList(name, ids)
  local terms, seen, missing = { (name:gsub("[%^\"]", "")) }, {}, 0
  for _, id in ipairs(ids) do
    if not seen[id] then
      seen[id] = true
      local n = FT.itemName(id)
      if n and n ~= "" then terms[#terms + 1] = '"' .. n:gsub('[%^"]', "") .. '"' else missing = missing + 1 end
    end
  end
  return table.concat(terms, "^"), #terms - 1, missing
end
