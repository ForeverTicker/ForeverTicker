-- Guild price questions: when a guildie asks what an item costs ("how much is [Black Lotus]?",
-- "pc arcanite bar", "?price Black Lotus"), offer a ready answer in a small pop-up. Nothing is ever
-- sent by itself: your click on "Reply in guild" sends it. Off unless switched on in /ft settings.
-- When one guildie's ForeverTicker answers, it tells the others' copies (an addon message with only
-- the item ID), so their pop-ups close and the guild gets one answer, not five.
local _, FT = ...

FT.GUILD_PREFIX = "FTGuild"
FT.GUILD_QUIET_S = 120        -- an item answered in guild isn't offered again for this long
FT.GUILD_POPUP_S = 60         -- an unanswered pop-up closes by itself after this long
FT.REPLY_TAG = "ForeverTicker:"

-- Words that make a message a price question (whole words or phrases, lower case)
local ASK = { "how much", "price", "prices", "pc", "p/c", "going for", "go for", "selling for", "sell for",
  "worth", "cost", "costs", "value", "what's", "whats", "what is", "ah price" }

local function secret(v) return issecretvalue and issecretvalue(v) end

-- lower case, links and colour codes out, punctuation to spaces, padded with spaces for whole-word finds
local function plain(s)
  s = s:gsub("|H.-|h%[(.-)%]|h", "%1"):gsub("|c%x%x%x%x%x%x%x%x", ""):gsub("|cn[%w_]*:", ""):gsub("|r", "")
  s = string.lower(s):gsub("[^%w%s'/]", " "):gsub("%s+", " ")
  return " " .. strtrim(s) .. " "
end

local function isQuestion(p, raw)
  if raw:find("?", 1, true) then return true end
  for _, w in ipairs(ASK) do
    if p:find(" " .. w .. " ", 1, true) then return true end
  end
  return false
end

-- The longest item name on the realm's price list that appears as whole words in the message
local function nameIn(p)
  local d = FT.data()
  if not d or not d.names then return nil end
  local best, bestLen
  for id, name in pairs(d.names) do
    if #name >= 4 and (not bestLen or #name > bestLen) then
      local n = plain(name)
      if p:find(n, 1, true) then best, bestLen = id, #name end
    end
  end
  return best
end

local function exactName(q)
  local d = FT.data()
  if not d or not d.names then return nil end
  q = string.lower(strtrim(q))
  for id, name in pairs(d.names) do
    if string.lower(name) == q then return id end
  end
  return nil
end

-- The item a guild message asks the price of, or nil. Never guesses: an item link, an exact
-- "?price <name>", or a whole item name in a message that reads as a price question.
function FT.guildQuestion(msg)
  if type(msg) ~= "string" or secret(msg) or msg == "" then return nil end
  if msg:sub(1, #FT.REPLY_TAG) == FT.REPLY_TAG then return nil end
  local link = tonumber(msg:match("|Hitem:(%d+)"))
  local cmd = msg:match("^%s*[%?!]price%s+(.+)$") or msg:match("^%s*[%?!]pc%s+(.+)$")
  if cmd then return link or exactName(cmd:gsub("|H.-|h%[(.-)%]|h", "%1"):gsub("|c%x+", ""):gsub("|r", "")) end
  local p = plain(msg)
  if not isQuestion(p, msg) then return nil end
  if link then return link end
  return nameIn(p)
end

local function chatMoney(c)
  return (FT.fmtGold(c):gsub("|c%x%x%x%x%x%x%x%x", ""):gsub("|r", ""))
end

-- The one-line answer, plain text plus the item link (chat allows links, not colours)
function FT.guildAnswer(id)
  local price, isNew = FT.currentPrice(id)
  if not price then return nil end
  local _, link = GetItemInfo(id)
  local label = link or ("[" .. (FT.itemName(id) or ("item " .. id)) .. "]")
  local d = FT.data()
  local snap = (d and tonumber(d.snapshot)) or FT.updated()
  local out = FT.REPLY_TAG .. " " .. label .. " " .. chatMoney(price) .. " on the AH"
    .. (isNew and " (live)" or (snap > 0 and (" (as of " .. FT.fmtClock(snap) .. ")") or ""))
  local avg = FT.num(FT.row(id), "avg7")
  if avg then out = out .. ", 7-day avg " .. chatMoney(avg) end
  return out
end

local answered = {}            -- item ID -> when someone in the guild last answered it
local popup, current

local function quiet(id) return answered[id] and time() - answered[id] < FT.GUILD_QUIET_S end

local function closePopup() if popup then popup:Hide() end; current = nil end
FT.closeGuildAsk = closePopup

local function buildPopup()
  local f = CreateFrame("Frame", "ForeverTickerGuildAsk", UIParent, "BackdropTemplate")
  f:SetFrameStrata("DIALOG")
  FT.darkFrame(f, 380, 132, "Guild price question")
  f.body = f:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
  f.body:SetPoint("TOPLEFT", 14, -40)
  f.body:SetWidth(352)
  f.body:SetJustifyH("LEFT")
  f.yes = CreateFrame("Button", nil, f, "UIPanelButtonTemplate")
  f.yes:SetSize(170, 24)
  f.yes:SetPoint("BOTTOMLEFT", 14, 12)
  f.yes:SetText("Reply in guild")
  f.no = CreateFrame("Button", nil, f, "UIPanelButtonTemplate")
  f.no:SetSize(170, 24)
  f.no:SetPoint("BOTTOMRIGHT", -14, 12)
  f.no:SetText("Ignore")
  f.yes:SetScript("OnClick", function() FT.replyGuild() end)
  f.no:SetScript("OnClick", closePopup)
  tinsert(UISpecialFrames, "ForeverTickerGuildAsk")
  return f
end

-- Your click: send the answer to guild chat and tell the other ForeverTickers it's answered
function FT.replyGuild()
  local c = current
  closePopup()
  if not c or InCombatLockdown() then return end
  answered[c.id] = time()
  pcall(SendChatMessage, c.text, "GUILD")
  if C_ChatInfo and C_ChatInfo.SendAddonMessage then
    pcall(C_ChatInfo.SendAddonMessage, FT.GUILD_PREFIX, "A:" .. c.id, "GUILD")
  end
end

local function me(sender)
  if type(sender) ~= "string" or secret(sender) then return true end
  local name = UnitName("player")
  return sender == name or sender:match("^([^%-]+)") == name
end

function FT.onGuildChat(msg, sender)
  local db = ForeverTickerDB
  if not db or not db.guildAsk or InCombatLockdown() or me(sender) then return end
  local ok, id = pcall(FT.guildQuestion, msg)
  if not ok or not id or quiet(id) then return end
  local text = FT.guildAnswer(id)
  if not text then return end
  popup = popup or buildPopup()
  local who = (sender:match("^([^%-]+)")) or sender
  current = { id = id, text = text, at = time() }
  popup.body:SetText("|cfffbbf24" .. who .. "|r asked about |cffe2e8f0" .. (FT.itemName(id) or ("item " .. id))
    .. "|r.\n\n|cff94a3b8Your reply:|r " .. text:sub(#FT.REPLY_TAG + 2))
  popup:ClearAllPoints()
  popup:SetPoint("TOP", UIParent, "TOP", 0, -140)
  popup:Show()
  local mine = current
  C_Timer.After(FT.GUILD_POPUP_S, function() if current == mine then closePopup() end end)
end

function FT.onGuildAddonMessage(prefix, msg, sender)
  if prefix ~= FT.GUILD_PREFIX or type(msg) ~= "string" or secret(msg) or me(sender) then return end
  local id = tonumber(msg:match("^A:(%d+)$"))
  if not id then return end
  answered[id] = time()
  if current and current.id == id then closePopup() end
end

local ev = CreateFrame("Frame")
for _, e in ipairs({ "CHAT_MSG_GUILD", "CHAT_MSG_ADDON", "PLAYER_REGEN_DISABLED", "PLAYER_LOGIN" }) do
  pcall(ev.RegisterEvent, ev, e)
end
ev:SetScript("OnEvent", function(_, event, a1, a2, a3, a4, a5)
  if event == "CHAT_MSG_GUILD" then
    pcall(FT.onGuildChat, a1, a2)
  elseif event == "CHAT_MSG_ADDON" then
    pcall(FT.onGuildAddonMessage, a1, a2, a4)   -- prefix, text, channel, sender
  elseif event == "PLAYER_REGEN_DISABLED" then
    closePopup()                     -- never in your way in combat
  elseif event == "PLAYER_LOGIN" and C_ChatInfo and C_ChatInfo.RegisterAddonMessagePrefix then
    pcall(C_ChatInfo.RegisterAddonMessagePrefix, FT.GUILD_PREFIX)
  end
end)
