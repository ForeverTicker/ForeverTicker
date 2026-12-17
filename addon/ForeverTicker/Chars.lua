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
    }
  end
  return cache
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

function FT.noteKnown(prof, rid, out, name)
  if not prof then return end
  local c = FT.char()
  c.known[prof] = c.known[prof] or {}
  if (not rid or rid == 0) then
    indexes()
    rid = (out and byOut and byOut[prof .. ":" .. out]) or (name and byName and byName[prof .. ":" .. string.lower(name)])
  end
  if rid and rid ~= 0 then c.known[prof][rid] = true end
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
      local id, count, link
      if C_Container and C_Container.GetContainerItemInfo then
        local info = C_Container.GetContainerItemInfo(bag, slot)
        if info then id, count, link = info.itemID, info.stackCount, info.hyperlink end
      elseif GetContainerItemInfo then
        local _, c, _, _, _, _, l, _, _, i = GetContainerItemInfo(bag, slot)
        id, count, link = i or FT.itemIdFromLink(l), c, l
      end
      if id then out[#out + 1] = { id = id, count = count or 1, link = link, bag = bag, slot = slot } end
    end
  end
  return out
end
