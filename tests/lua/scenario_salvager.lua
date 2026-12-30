-- The Arcane Salvager on each disenchant: 1 = placed nearby in the last 15 minutes (by you, your
-- group, or anyone in the combat log), 0 = none and no camp buff, 2 = a camp buff but no Salvager seen.
ForeverTickerDB = { dbVersion = 4, shareData = true }
SENT = {}
C_ChatInfo = { RegisterAddonMessagePrefix = function() return true end,
  SendAddonMessage = function(p, m, c) SENT[#SENT + 1] = { p, m, c } end }
GetSpellInfo = function(id) return ({ [990001] = "Arcane Salvager", [13262] = "Disenchant" })[id] end
local LOG = {}
CombatLogGetCurrentEventInfo = function() return unpack(LOG) end
IsInGroup = function() return true end
local auras = {}
C_UnitAuras = { GetAuraDataByIndex = function(_, i) return auras[i] end }
local FT = loadAddon(ADDON_DIR)
fire("ADDON_LOADED", "ForeverTicker"); fire("PLAYER_LOGIN"); runTimers()
CLOCK = 1000

assert(FT.campCode() == 0, "nothing: without")
auras[1] = { name = "Enchanted Lute", spellId = 5 }
assert(FT.campCode() == 2, "a Lute's buff, no Salvager seen: unsure")

-- you place one: with it, and your group's ForeverTicker is told
fire("UNIT_SPELLCAST_SUCCEEDED", "player", "c1", 990001)
assert(FT.campCode() == 1, "your Salvager: with")
assert(#SENT == 1 and SENT[1][1] == "FTCamp" and SENT[1][2] == "S" and SENT[1][3] == "PARTY", "group told")
CLOCK = CLOCK + 14 * 60
assert(FT.campCode() == 1, "still on at 14 minutes")
CLOCK = CLOCK + 2 * 60
assert(FT.campCode() == 2, "gone after 15 minutes (the Lute buff is left)")

-- a friend placed it: his ForeverTicker tells yours
fire("CHAT_MSG_ADDON", "FTCamp", "S", "PARTY", "Thorg-Realm")
assert(FT.campCode() == 1 and FT.salvagerStatus().by == "Thorg", "a groupmate's Salvager counts")
CLOCK = CLOCK + 16 * 60

-- someone without ForeverTicker places one nearby: the combat log shows it
auras = {}
LOG = { 0, "SPELL_CAST_SUCCESS", false, "guid", "Stranger", 0, 0, "", "", 0, 0, 990001, "Arcane Salvager" }
for _, f in ipairs(FRAMES) do if f._events and f._events.COMBAT_LOG_EVENT_UNFILTERED then f._scripts.OnEvent(f, "COMBAT_LOG_EVENT_UNFILTERED") end end
assert(FT.campCode() == 1 and FT.salvagerStatus().by == "Stranger", "seen in the combat log")

-- in combat the combat log isn't listened to (costs raiders nothing)
CLOCK = CLOCK + 16 * 60
fire("PLAYER_REGEN_DISABLED")
local listening = false
for _, f in ipairs(FRAMES) do if f._events and f._events.COMBAT_LOG_EVENT_UNFILTERED then listening = true end end
assert(not listening, "combat log off in combat")
fire("PLAYER_REGEN_ENABLED")
print("ok")
