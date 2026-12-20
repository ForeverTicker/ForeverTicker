-- Guild price questions: spotted only when asked, answered only by your click, once per guild.
SENT, ADDONMSG = {}, {}
function SendChatMessage(text, chan) SENT[#SENT + 1] = { text, chan } end
C_ChatInfo = { RegisterAddonMessagePrefix = function() return true end,
  SendAddonMessage = function(p, m, c) ADDONMSG[#ADDONMSG + 1] = { p, m, c } end }
ForeverTickerDB = { dbVersion = 4 }
local FT = loadAddon(ADDON_DIR)
fire("ADDON_LOADED", "ForeverTicker"); fire("PLAYER_LOGIN"); runTimers()
local db = ForeverTickerDB
assert(db.guildAsk == false, "off by default")

local Q = FT.guildQuestion
local link = "|cffffffff|Hitem:13468::::::::60:::::|h[Black Lotus]|h|r"
assert(Q("how much is " .. link .. " going for?") == 13468, "link + question")
assert(Q("pc " .. link) == 13468, "pc + link")
assert(Q(link .. "?") == 13468, "link + ?")
assert(Q("WTS " .. link .. " pst") == nil, "selling, not asking")
assert(Q("how much is black lotus going for right now") == 13468, "typed name")
assert(Q("whats linen cloth worth") == 1, "typed name, lower case")
assert(Q("what's the price on Linen Cloth Scrap?") == 2589, "longest name wins")
assert(Q("?price Black Lotus") == 13468 and Q("!pc healing potion") == 4, "command")
assert(Q("?price Black") == nil, "command needs the exact name")
assert(Q("anyone want to run deadmines?") == nil, "a question about no item")
assert(Q("i love black lotus") == nil, "an item but no question")
assert(Q("ForeverTicker: [Black Lotus] 115.00g on the AH") == nil, "never answers an answer")
assert(Q(nil) == nil and Q("") == nil)

local a = FT.guildAnswer(13468)
assert(a:find("^ForeverTicker: ") and a:find("115%.00g on the AH") and not a:find("|c%x%x%x%x%x%x%x%x"), a)

-- switched off: nothing happens
fire("CHAT_MSG_GUILD", "how much is black lotus?", "Thorg-Realm")
assert(not (ForeverTickerGuildAsk and ForeverTickerGuildAsk:IsShown()), "off: no pop-up")

-- switched on: a pop-up, nothing sent until you click
db.guildAsk = true
fire("CHAT_MSG_GUILD", "how much is black lotus?", "Thorg-Realm")
local pop = ForeverTickerGuildAsk
assert(pop and pop:IsShown(), "pop-up shown")
assert(#SENT == 0, "nothing sent by itself")
FT.replyGuild()
assert(#SENT == 1 and SENT[1][2] == "GUILD" and SENT[1][1]:find("115%.00g"), "your click sends it")
assert(#ADDONMSG == 1 and ADDONMSG[1][2] == "A:13468" and ADDONMSG[1][3] == "GUILD", "tells the others: item ID only")
assert(not pop:IsShown(), "closes after replying")

-- the same item again soon: already answered, no pop-up
fire("CHAT_MSG_GUILD", "pc black lotus", "Mira")
assert(not pop:IsShown(), "recently answered")

-- someone else's ForeverTicker answered first: your pop-up closes
fire("CHAT_MSG_GUILD", "how much is linen cloth?", "Mira")
assert(pop:IsShown(), "pop-up for Linen Cloth")
fire("CHAT_MSG_ADDON", FT.GUILD_PREFIX, "A:1", "GUILD", "Thorg-Realm")
assert(not pop:IsShown(), "closed: another guildie answered")
fire("CHAT_MSG_GUILD", "how much is linen cloth?", "Mira")
assert(not pop:IsShown(), "and not offered again right away")

-- your own messages and combat: never
fire("CHAT_MSG_GUILD", "how much is healing potion?", "Gorty-Realm")
assert(not pop:IsShown(), "not for your own question")
COMBAT = true
fire("CHAT_MSG_GUILD", "how much is healing potion?", "Mira")
assert(not pop:IsShown(), "not in combat")
COMBAT = false
fire("CHAT_MSG_GUILD", "how much is healing potion?", "Mira")
assert(pop:IsShown(), "after combat, yes")
fire("PLAYER_REGEN_DISABLED")
assert(not pop:IsShown(), "closes when combat starts")
COMBAT = true; FT.replyGuild(); COMBAT = false
assert(#SENT == 1, "nothing sent in combat")

-- secret values (chat in instances during combat): ignored, no error
issecretvalue = function() return true end
assert(Q("how much is black lotus?") == nil, "secret message ignored")
issecretvalue = nil
print("ok")
