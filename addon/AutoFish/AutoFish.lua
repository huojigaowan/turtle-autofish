-- AutoFish v2.0 (WoW 1.12 / Turtle + SuperWoW 2.2)
-- 钓鱼助手 + 给外部脚本 fish.py 的状态通道（需要 SuperWoW 的 ExportFile）
--
-- 注意：乌龟服会禁用"钩受保护函数"的插件（例如 TurnOrActionStart），
-- 所以本插件不钩任何受保护函数；抛竿用动作条钓鱼按钮或绑定键。
--
-- 状态通道 Imports\fishstate.txt：钓鱼中(0/1) 鼠标下是鱼漂(0/1) 拾取次数 抛竿次数 序号
-- 调试日志 Imports\fishdbg.txt：最近 80 条事件

AutoFishDB = AutoFishDB or {}

local BOBBER_NAMES = { ["鱼漂"] = true, ["Fishing Bobber"] = true }
local FISH_SPELLS  = { "钓鱼", "Fishing" }
local FISH_IDS     = { [7620] = true, [7731] = true, [7732] = true, [18248] = true }
local POLE_TYPES   = { ["鱼竿"] = true, ["Fishing Pole"] = true, ["Fishing Poles"] = true }

local enabled      = false
local channeling   = false
local savedCVars   = nil
local savedMain, savedOff = nil, nil
local stats        = { casts = 0, loots = 0, items = 0, start = 0 }
local fishName     = nil
local playerGUID   = nil

------------------------------------------------------------------------
-- 输出
------------------------------------------------------------------------
local dbgBuf = {}
function AutoFish_Dbg(line)
	table.insert(dbgBuf, string.format("%.2f %s", GetTime(), line))
	while table.getn(dbgBuf) > 80 do table.remove(dbgBuf, 1) end
	if ExportFile then ExportFile("fishdbg", table.concat(dbgBuf, "\n")) end
end

local function msg(s)
	DEFAULT_CHAT_FRAME:AddMessage("|cff66ccff[自动钓鱼]|r " .. s)
end

local function defaults()
	if AutoFishDB.sound == nil then AutoFishDB.sound = true end
	if AutoFishDB.pole == nil then AutoFishDB.pole = true end
end

------------------------------------------------------------------------
-- 工具
------------------------------------------------------------------------
local function findFishSpell()
	local i = 1
	while true do
		local name = GetSpellName(i, BOOKTYPE_SPELL)
		if not name then break end
		for _, f in ipairs(FISH_SPELLS) do
			if name == f then return name end
		end
		i = i + 1
	end
	return nil
end

local function itemIdFromLink(link)
	if not link then return nil end
	local _, _, id = string.find(link, "item:(%d+)")
	return id and tonumber(id)
end

local function isPoleLink(link)
	local id = itemIdFromLink(link)
	if not id then return false end
	local _, _, _, _, _, subType = GetItemInfo(id)
	return subType and POLE_TYPES[subType] or false
end

local function poleEquipped()
	return isPoleLink(GetInventoryItemLink("player", 16))
end

local function findInBags(test)
	for bag = 0, 4 do
		for slot = 1, GetContainerNumSlots(bag) do
			local link = GetContainerItemLink(bag, slot)
			if link and test(link) then return bag, slot end
		end
	end
	return nil
end

local function bobberUnderMouse()
	if not GameTooltip:IsVisible() then return false end
	if UnitExists("mouseover") then return false end
	local t = GameTooltipTextLeft1 and GameTooltipTextLeft1:GetText()
	if not t then return false end
	if BOBBER_NAMES[t] or string.find(t, "鱼漂", 1, true) or string.find(t, "Bobber", 1, true) then
		return true
	end
	return false
end

local SOUND_CVARS = {
	MasterSoundEffects = "1", SoundVolume = "1", MasterVolume = "1",
	EnableMusic = "0", AmbienceVolume = "0", BackgroundSound = "1",
}

local function soundOn()
	if savedCVars or not AutoFishDB.sound then return end
	savedCVars = {}
	for k, v in pairs(SOUND_CVARS) do
		local ok, old = pcall(GetCVar, k)
		if ok then savedCVars[k] = old end
		pcall(SetCVar, k, v)
	end
end

local function soundRestore()
	if not savedCVars then return end
	for k, v in pairs(savedCVars) do
		if v ~= nil then pcall(SetCVar, k, v) end
	end
	savedCVars = nil
end

------------------------------------------------------------------------
-- 换鱼竿 / 换回武器
------------------------------------------------------------------------
local function equipPole()
	if not AutoFishDB.pole or poleEquipped() then return true end
	if UnitAffectingCombat("player") then msg("战斗中无法换鱼竿") return false end
	local bag, slot = findInBags(isPoleLink)
	if not bag then msg("背包里没找到鱼竿") return false end
	savedMain = GetInventoryItemLink("player", 16)
	savedOff  = GetInventoryItemLink("player", 17)
	UseContainerItem(bag, slot)
	return true
end

local function restoreWeapons()
	if not AutoFishDB.pole then return end
	if UnitAffectingCombat("player") then msg("战斗中，稍后用 /fish off 换回武器") return end
	if savedMain then
		local b, s = findInBags(function(l) return l == savedMain end)
		if b then UseContainerItem(b, s) end
	end
	if savedOff then
		local b, s = findInBags(function(l) return l == savedOff end)
		if b then
			ClearCursor()
			PickupContainerItem(b, s)
			PickupInventoryItem(17)
			ClearCursor()
		end
	end
	savedMain, savedOff = nil, nil
end

------------------------------------------------------------------------
-- 开关 / 抛竿（只在按键或命令里调用，属于玩家操作）
------------------------------------------------------------------------
function AutoFish_StatsText()
	local mins = (GetTime() - (stats.start or GetTime())) / 60
	local rate = stats.casts > 0 and math.floor(stats.loots * 100 / stats.casts) or 0
	return string.format("抛竿 %d 次，上钩 %d 次（%d%%），获得物品 %d 个，用时 %.1f 分钟",
		stats.casts, stats.loots, rate, stats.items, mins)
end

function AutoFish_Toggle(force)
	local want = force
	if want == nil then want = not enabled end
	if want == enabled then return end
	enabled = want
	if enabled then
		defaults()
		fishName = fishName or findFishSpell()
		if SetAutoloot then SetAutoloot(1) end
		soundOn()
		equipPole()
		stats = { casts = 0, loots = 0, items = 0, start = GetTime() }
		msg("|cff00ff00钓鱼模式开启|r")
	else
		soundRestore()
		restoreWeapons()
		msg("|cffff6666钓鱼模式关闭|r " .. AutoFish_StatsText())
	end
end

function AutoFish_Cast()
	if not enabled then AutoFish_Toggle(true) end
	fishName = fishName or findFishSpell()
	if not fishName then msg("你还没学会钓鱼") return end
	if channeling then return end
	if AutoFishDB.pole and not poleEquipped() then
		if equipPole() then msg("已换上鱼竿，再按一次抛竿") end
		return
	end
	CastSpellByName(fishName)
end

------------------------------------------------------------------------
-- 事件
------------------------------------------------------------------------
local function startChannel(src)
	if not channeling then
		channeling = true
		stats.casts = stats.casts + 1
		if not enabled then
			-- 用动作条抛竿时也进入钓鱼模式（只开自动拾取，不动音量和装备）
			enabled = true
			defaults()
			if SetAutoloot then SetAutoloot(1) end
			if stats.start == 0 then stats.start = GetTime() end
		end
		AutoFish_Dbg("CHANNEL ON via " .. src)
	end
end

local lootCloseAt, lootRetryAt = nil, nil

local function fishingSkill()
	if not GetNumSkillLines then return nil end
	for i = 1, GetNumSkillLines() do
		local name, header, _, rank, _, mod, maxRank = GetSkillLineInfo(i)
		if not header and name and (name == "钓鱼" or name == "Fishing") then
			return tostring(rank) .. "+" .. tostring(mod or 0) .. "/" .. tostring(maxRank)
		end
	end
	return nil
end

local f = CreateFrame("Frame", "AutoFishFrame")
for _, e in ipairs({ "VARIABLES_LOADED", "PLAYER_ENTERING_WORLD", "SPELLCAST_CHANNEL_START",
	"SPELLCAST_CHANNEL_STOP", "SPELLCAST_START", "SPELLCAST_STOP", "SPELLCAST_FAILED",
	"SPELLCAST_INTERRUPTED", "UI_ERROR_MESSAGE", "LOOT_OPENED", "PLAYER_REGEN_DISABLED", "CHAT_MSG_LOOT",
	"UI_INFO_MESSAGE", "CHAT_MSG_SYSTEM", "LOOT_CLOSED", "CHAT_MSG_SKILL" }) do
	f:RegisterEvent(e)
end
if SpellInfo then f:RegisterEvent("UNIT_CASTEVENT") end

local function onEvent()
	if event ~= "UNIT_CASTEVENT" or arg1 == playerGUID then
		AutoFish_Dbg("EV " .. event .. " " .. tostring(arg1) .. " " .. tostring(arg2) .. " " .. tostring(arg3) .. " " .. tostring(arg4))
	end
	if event == "VARIABLES_LOADED" then
		defaults()
	elseif event == "PLAYER_ENTERING_WORLD" then
		fishName = findFishSpell()
		local _, g = UnitExists("player")
		playerGUID = g
		AutoFish_Dbg("PEW fishName=" .. tostring(fishName) .. " guid=" .. tostring(g) .. " pole=" .. tostring(poleEquipped()) .. " skill=" .. tostring(fishingSkill()))
	elseif event == "UNIT_CASTEVENT" then
		if arg1 == playerGUID and (arg3 == "CHANNEL" or arg3 == "CAST" or arg3 == "START") and arg4 then
			local n = SpellInfo and SpellInfo(arg4)
			if FISH_IDS[arg4] or (n and fishName and n == fishName) then
				-- 每次真正抛竿都会来一次 CHANNEL：就算上一竿的引导还没结束（提前再抛），也算新的一竿
				if arg3 == "CHANNEL" then channeling = false end
				startChannel("UCE " .. arg3)
			end
		end
	elseif event == "SPELLCAST_CHANNEL_START" then
		if (fishName and arg2 == fishName) or poleEquipped() then startChannel("CHANNEL_START") end
	elseif event == "SPELLCAST_CHANNEL_STOP" or event == "SPELLCAST_INTERRUPTED" or event == "SPELLCAST_FAILED" then
		if channeling then AutoFish_Dbg("CHANNEL OFF via " .. event) end
		channeling = false
	elseif event == "LOOT_OPENED" then
		-- 钓到了：先计数（脚本靠它判断成功），再逐格拾取。
		-- 不立刻 CloseLoot：物品信息可能还没到，关早了鱼会丢；拿空后游戏会自己关窗。
		stats.loots = stats.loots + 1
		channeling = false
		local n = GetNumLootItems()
		local names = ""
		for i = n, 1, -1 do
			local _, name = GetLootSlotInfo(i)
			names = names .. " " .. tostring(name)
			LootSlot(i)
		end
		AutoFish_Dbg("LOOT n=" .. tostring(n) .. names)
		lootCloseAt = GetTime() + 2.5
		lootRetryAt = GetTime() + 0.3
	elseif event == "CHAT_MSG_LOOT" then
		-- 自动拾取时可能不弹拾取窗口，以"你获得了物品"为准计数
		if arg1 and (string.find(arg1, "你获得了物品", 1, true) or string.find(arg1, "You receive loot", 1, true)) then
			stats.items = stats.items + 1
		end
	elseif event == "PLAYER_REGEN_DISABLED" then
		if enabled then msg("|cffff0000进入战斗！|r") end
	end
end

f:SetScript("OnEvent", function()
	local ok, err = pcall(onEvent)
	if not ok then AutoFish_Dbg("ERR " .. tostring(err)) end
end)

local lastState, lastTip, seq = "", nil, 0
f:SetScript("OnUpdate", function()
	if lootCloseAt then
		local now = GetTime()
		local left = GetNumLootItems and GetNumLootItems() or 0
		if now > lootCloseAt then
			lootCloseAt = nil
			if left > 0 then
				AutoFish_Dbg("LOOT still " .. left .. " items -> CloseLoot")
				CloseLoot()
			end
		elseif left > 0 and now > (lootRetryAt or 0) then
			-- 还没拿走就再拿一次
			lootRetryAt = now + 0.3
			for i = left, 1, -1 do LootSlot(i) end
			AutoFish_Dbg("LOOT retry " .. left)
		end
	end
	if not ExportFile then return end
	local tip = GameTooltip:IsVisible() and GameTooltipTextLeft1 and GameTooltipTextLeft1:GetText() or nil
	if tip ~= lastTip then
		lastTip = tip
		AutoFish_Dbg("TIP " .. tostring(tip))
	end
	local st = (channeling and "1" or "0") .. " " .. (bobberUnderMouse() and "1" or "0")
		.. " " .. stats.loots .. " " .. stats.casts
	if st ~= lastState then
		lastState = st
		seq = seq + 1
		ExportFile("fishstate", st .. " " .. seq)
	end
end)

------------------------------------------------------------------------
-- 命令 / 按键
------------------------------------------------------------------------
BINDING_HEADER_AUTOFISH = "自动钓鱼"
BINDING_NAME_AUTOFISH_CAST = "抛竿（自动开启钓鱼模式）"
BINDING_NAME_AUTOFISH_TOGGLE = "开 / 关钓鱼模式"

local function onoff(v) return v and "|cff00ff00开|r" or "|cffff6666关|r" end

SLASH_AUTOFISH1 = "/fish"
SLASH_AUTOFISH2 = "/af"
SlashCmdList["AUTOFISH"] = function(cmd)
	cmd = string.lower(cmd or "")
	defaults()
	if cmd == "" or cmd == "cast" then
		AutoFish_Cast()
	elseif cmd == "on" then
		AutoFish_Toggle(true)
	elseif cmd == "off" then
		AutoFish_Toggle(false)
	elseif cmd == "stats" then
		msg(AutoFish_StatsText())
	elseif cmd == "sound" then
		AutoFishDB.sound = not AutoFishDB.sound
		if not AutoFishDB.sound then soundRestore() elseif enabled then soundOn() end
		msg("钓鱼音效模式：" .. onoff(AutoFishDB.sound))
	elseif cmd == "pole" then
		AutoFishDB.pole = not AutoFishDB.pole
		msg("自动换鱼竿：" .. onoff(AutoFishDB.pole))
	else
		msg("/fish 抛竿  /fish on|off  /fish stats  /fish sound  /fish pole")
	end
end
