--!strict
-- Native window commands. Task bodies and routing data only cross stdin.
local cli = require("./cli")
local fmt = require("./fmt")
local wsl = require("./wsl")
local M = {}
local BOARD = "tern-projects.board"

local function localPane(cx: any, id: number?): boolean
	if not cx or not id then return false end
	local host = cx.hosts:current()
	return host.kind == "local" and table.find(host.panes, id) ~= nil
end

local function key(v: any): boolean
	return type(v) == "string" and #v == 24 and v:match("^[a-f0-9]+$") ~= nil
end

local function open(cx: any, path: string)
	local cwd = wsl.linux(path)
	local tab = cx.layout:new_tab({block=BOARD, args={cwd}})
	if not tab then cx:toast("error", "Dashboard", "Cannot create tab") end
end

local function refresh(cx: any)
	if not cx or cx.hosts:current().kind ~= "local" then return end
	local panes = cx.session:panes()
	local active
	for _, p in panes do if p.pane == cx.session:focused() then active = p.tab end end
	if not active then return end
	for _, p in panes do
		if p.tab ~= active or p.block ~= BOARD or not localPane(cx,p.pane) then continue end
		local rows = {}
		for _, agent in cx.agents:list() do
			if localPane(cx,agent.pane) and agent.state ~= "exited" then
				table.insert(rows, {pane=agent.pane, name=agent.command or "agent",
					state=agent.state, cwd=wsl.linux(agent.cwd)})
			end
		end
		cx.session:event(p.pane, {ev="action",id="main",act="tick",value=tern.json.encode(rows)})
	end
end

local function send(cx: any, payload: any, nextStep: any)
	local window = cx:window_key()
	cli.conductor(payload, function(data,err)
		tern.timer(0,function(win: any)
			if not win or win:window_key() ~= window or win.hosts:current().kind ~= "local" then return end
			if err or not data then win:toast("error","Conductor",err or "No response"); return end
			nextStep(win,data)
		end)
	end)
end

local function launch(win: any, data: any)
	if data.tokens then
		local path = wsl.windows(data.cwd)
		if path == "" or not key(data.id) or #data.tokens>4 then
			win:toast("error","Conductor","Invalid launch response")
			return
		end
		for _,token in data.tokens do
			if not key(token) then win:toast("error","Conductor","Invalid worker id"); return end
			-- No task, path or model supplied by a repository enters the shell command.
			local command = '/usr/bin/python3 -I "$HOME/.local/lib/tern-projects/conductor_bridge.py" run ' .. data.id .. " " .. token
			local ok, id = pcall(function()
				return win.layout:new_tab({cwd=path,command=command},{focus=false})
			end)
			if not ok or not id then
				win:toast("error","Worker tab failed","Cancel the queued worker before retrying.")
			end
		end
	end
	refresh(win)
end

local function confirm(cx: any, label: string, detail: string, payload: any)
	cx:pick({placeholder=label,items={{label="Cancel"},{label=label,detail=detail,confirm=true}}}):next(
		function(row: any, err: any, win: any)
			if not err and row and row.confirm and win and win.hosts:current().kind=="local" then
				send(win,payload,launch)
			end
		end)
end

local function start(cx: any, cwd: string)
	if cwd == "" then cx:toast("info","Conductor","Open from a WSL project folder."); return end
	send(cx,{action="options",cwd=cwd},function(win: any, data: any)
		win:pick({placeholder=data.cwd,items=data.items}):next(function(row: any,err: any,w: any)
			if err or not row or not w then return end
			w:prompt({placeholder="Describe the local task",action="Review"}):next(function(task: any,e: any,v: any)
				if e or not task or not task:match("%S") or not v then return end
				confirm(v,"Run "..row.detail.." · "..data.cwd,task,
					{action="create",kind=row.label,cwd=data.cwd,task=task,config=data.config})
			end)
		end)
	end)
end

local labels = {stop="Stop worker", retry="Retry with a fresh report", advance="Approve next stage", close="Archive workflow"}

function M.start()
	tern.command({id="agent-dashboard",title="Projects: Agent dashboard",icon="activity",run=function(cx: any)
		local id = cx.session:focused()
		if not localPane(cx,id) then return end
		for _,p in cx.session:panes() do
			if p.pane == id then
				if p.block==BOARD then refresh(cx) else open(cx,p.cwd or "") end
				return
			end
		end
	end})
	tern.route.link(function(link: any,cx: any)
		local raw = link.url:match("^tern%-projects://board%?(.*)$")
		if not raw then return nil end
		if not localPane(cx,link.pane) or link.pane ~= cx.session:focused() then return {handled=true} end
		local kind
		for _,p in cx.session:panes() do if p.pane==link.pane then kind=p.block end end
		if kind=="tern-projects.panel" and raw:sub(1,5)=="open:" then open(cx,fmt.unpct(raw:sub(6)))
		elseif kind==BOARD then
			if raw:sub(1,6)=="start:" then start(cx,wsl.linux(fmt.unpct(raw:sub(7))))
			elseif raw=="manage" then cx:command("plugin.tern-projects.manage-agents")
			else
				local op,id,rev,worker = raw:match("^(%a+):(%x+):(%d+):(%x*)$")
				if op and labels[op] and key(id) and (worker=="" or key(worker)) then
					send(cx,{action="board"},function(win: any,data: any)
						for _,r in data.runs do
							if r.id ~= id or r.rev ~= tonumber(rev) then continue end
							local desc = r.task
							for _,job in r.workers do if job.id==worker then desc=job.role.." · "..desc end end
							if op=="advance" then desc=r.next_step.." · "..desc end
							confirm(win,labels[op].." · "..r.cwd,desc,
								{action=op,id=id,rev=r.rev,worker=worker})
							return
						end
						win:toast("info","Workflow changed","Refresh and try again.")
					end)
				end
			end
		end
		return {handled=true}
	end)
	local function beat()
		tern.timer(4000,function(win: any)
			local ok, err = pcall(refresh,win)
			if not ok then tern.log.error(tostring(err)) end
			beat()
		end)
	end
	beat()
end
return M
