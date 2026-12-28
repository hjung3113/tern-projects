--!strict
-- Window-only actions for the same Projects plugin and Rust library protocol.
local wsl = require("./wsl")
local cli = require("./cli")
local chats = require("./open-chats")
local M = {}

local function here(cx: any): boolean
	return cx ~= nil and cx.hosts:current().kind == "local"
end
local function pick(cx: any, title: string, items: {any}, nextStep: any)
	if not here(cx) then return end
	if #items == 0 then cx:toast("info", title, "No matching local entries."); return end
	cx:pick({placeholder = title, items = items}):next(function(row: any, err: any, win: any)
		if row and not err and here(win) then nextStep(win, row) end
	end)
end
local function confirm(cx: any, title: string, detail: string, run: any)
	pick(cx, title, {{label="Cancel"}, {label=title, detail=detail, yes=true}}, function(win: any, row: any)
		if row.yes then run(win) end
	end)
end
local function read(cx: any, action: string, path: string?, done: any)
	if not here(cx) then return end
	local key = cx:window_key()
	cli.request({op="local-tools", action=action, cwd=path}, function(data, err)
		-- Reacquire a live window after the WSL subprocess, even if the tab changed.
		tern.timer(0, function(win: any)
			if not here(win) or win:window_key() ~= key then return end
			if err or not data then win:toast("error","Projects",err or "No response"); return end
			done(win, data)
		end)
	end)
end

local function spec(node: any, summary: {string}): any
	if not node.panes then
		local path = wsl.windows(node.cwd)
		assert(path ~= "", "Unsupported WSL workspace path")
		assert(node.command == nil or node.command == "omp", "Unsupported tool")
		table.insert(summary, node.command or "shell")
		return {name=node.name, cwd=path, launch={command=node.command}}
	end
	local function group(lo: number, hi: number): any
		if lo == hi then return spec(node.panes[lo], summary) end
		local mid = math.floor((lo + hi - 1) / 2)
		return {split=node.split, group(lo, mid), group(mid+1, hi)}
	end
	local result = group(1, #node.panes)
	result.name = node.name or result.name
	return result
end
function M.layout(cx: any, path: string)
	read(cx, "layout", wsl.linux(path), function(win: any, data: any)
		local plans, summary = {}, {}
		for _, tab in data.tabs do
			local ok, plan = pcall(spec, tab, summary)
			if not ok then win:toast("error", "Workspace", tostring(plan)); return end
			table.insert(plans, plan)
		end
		local omp = 0
		for _, tool in summary do if tool == "omp" then omp += 1 end end
		local title = string.format("Open %d tabs · %d panes · %d OMP", #plans, #summary, omp)
		confirm(win, title, data.root, function(w: any)
			for _, plan in plans do
				local id, err = w.layout:tab(plan)
				if not id or err then w:toast("error","Workspace partially opened",err or "Tab failed"); return end
			end
		end)
	end)
end

local function agents(cx: any, cwd: string?): {any}
	local ids, items = {}, {}
	for _, id in cx.hosts:current().panes do ids[id] = true end
	for _, agent in cx.agents:list() do
		local path = wsl.linux(agent.cwd)
		if ids[agent.pane] and path ~= "" and agent.state ~= "exited" and (not cwd or path == cwd) then
			table.insert(items, {label="#" .. agent.pane .. " · " .. (agent.command or "agent") .. " · " .. agent.state,
				detail=path, id=agent.pane, pid=agent.pid, file=agent.omp_session_file, command=agent.command})
		end
	end
	return items
end
local function apply(cx: any, row: any, fn: any)
	if not here(cx) then return end
	for _, a in agents(cx, row.detail) do
		if a.id == row.id and a.pid == row.pid and a.file == row.file and a.command == row.command then
			local ok, err = pcall(fn, a.id)
			if not ok then cx:toast("error","Agent action failed",tostring(err)) end
			return
		end
	end
	cx:toast("error","Agent changed","Select the target again.")
end
local function ask(cx: any, row: any, prefix: string)
	cx:prompt({placeholder="Task for #" .. row.id, value=prefix}):next(function(msg: any, err: any, win: any)
		if err or not here(win) or not msg or not msg:match("%S") then return end
		confirm(win, "Send to #" .. row.id, msg, function(w: any)
			apply(w, row, function(id: number)
				local response = w.agents:try_ask(id, msg)
				w:toast("info","Agent #" .. id, response.status)
			end)
		end)
	end)
end
local function manage(cx: any, row: any)
	pick(cx, row.label, {{label="Focus",op="focus"}, {label="Send task",op="task"},
		{label="Interrupt turn",op="interrupt"}}, function(win: any, action: any)
		if action.op == "task" then ask(win,row,"")
		elseif action.op == "focus" then apply(win,row,function(id: number) chats.focus(win,id) end)
		else
			confirm(win, "Interrupt #" .. row.id, row.detail, function(w: any)
				apply(w,row,function(id: number) w.agents:interrupt(id) end)
			end)
		end
	end)
end
function M.start()
	local function register(id: string, title: string, run: any)
		tern.command({id=id, title="Projects: " .. title, icon="folder", run=function(cx)
			if here(cx) then run(cx) end
		end})
	end
	register("workspace-layout","Open workspace layout",function(cx: any)
		for _, p in cx.session:panes() do
			if p.pane == cx.session:focused() then M.layout(cx, p.cwd or ""); return end
		end
	end)
	register("manage-agents","Manage local agents",function(cx: any)
		pick(cx, "Local agents", agents(cx), manage)
	end)
	register("workers","Worker records",function(cx: any)
		read(cx,"workers",nil,function(win: any, data: any)
			pick(win, "Recorded results, not live status", data.items, function(w: any, row: any)
				pick(w, "Select an agent in this folder", agents(w,row.detail), manage)
			end)
		end)
	end)
	register("skills","Send a local skill",function(cx: any)
		read(cx,"skills",nil,function(win: any, data: any)
			pick(win, "Local skills", data.items, function(w: any, row: any)
				pick(w, "Select a local agent", agents(w), function(v: any, target: any)
					ask(v,target,"Use only local steps from " .. row.detail .. ". No external services, push or publishing. Task: ")
				end)
			end)
		end)
	end)
end
return M
