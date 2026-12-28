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

local function open(cx: any, path: string, scope: string?)
	local cwd = wsl.linux(path)
	local tab = cx.layout:new_tab({block=BOARD, args={cwd,scope or ""}})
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

local function spawn(win: any, data: any)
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
end

local function launch(win:any,data:any)
	if data.batch then
		for _,job in data.batch do spawn(win,job) end
	else spawn(win,data) end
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

local function batch(cx: any, raw: string)
	local scope, version, ids=raw:match("^batch:(%d+%-%d+):(%x+):([R%d,]+)$")
	if not scope or not version or not ids or not key(version) then return end
	local payload:any={action="team-options",scope=scope,version=version,aliases=string.split(ids,",")}
	send(cx,payload,function(win:any,data:any)
		local paths={}
		for _,repo in data.repos do
			local gaps={}
			for _,need in repo.needs or {} do
				if not table.find(payload.aliases,need.alias) then table.insert(gaps,need.name) end
			end
			local note=if #gaps>0 then " (의존 레포 미포함 "..table.concat(gaps,", ")..")" else ""
			table.insert(paths,repo.alias.." "..repo.cwd..note)
		end
		local summary=table.concat(paths,"  ·  ")
		win:pick({placeholder=summary,items=data.items}):next(function(row:any,err:any,w:any)
			if err or not row or not w then return end
			w:prompt({placeholder="공동 목표와 레포별 역할을 입력하세요  ·  "..summary,action="확인"}):next(function(task:any,e:any,v:any)
				if e or not task or not task:match("%S") or not v then return end
				payload.action="team-create"
				payload.task=task
				payload.kind=row.label
				payload.config=data.config
				confirm(v,"선택한 레포 "..#paths.."개 실행 · "..row.detail,summary.."  ·  "..task,payload)
			end)
		end)
	end)
end

local function pickRepo(win:any,room:any,exclude:string?,callback:any)
	local items={}
	for _,repo in room.members do
		if repo.alias~=exclude then table.insert(items,{label=repo.alias,detail=repo.cwd}) end
	end
	win:pick({placeholder=if exclude then "받는 레포" else "요청하는 레포",items=items}):next(function(row:any,err:any,cx:any)
		if row and not err and cx then callback(cx,row.label) end
	end)
end

local function teamAction(cx:any,raw:string)
	local op,id,rev,mid=raw:match("^team:(%a+):(%x+):(%d+):(%x*)$")
	if not op or not id or not key(id) or not rev or not mid then return end
	send(cx,{action="board"},function(win:any,data:any)
		for _,room in data.teams do
			if room.id~=id or room.rev~=tonumber(rev) then continue end
			local q:any={action="team-action",op=op,team=id,revision=room.rev,parent=mid}
			local title=room.name.." · "..id:sub(1,8)
			local function write(w:any,route:string)
				w:prompt({placeholder=route.." · 내용 입력 (최대 1200자)",action="검토"}):next(function(body:any,err:any,v:any)
					if err or not body or not body:match("%S") or not v then return end
					q.body=body
					confirm(v,title.." · "..route,body,q)
				end)
			end
			if op=="archive" then
				confirm(win,title.." · 묶음 보관","미해결 "..room.pending.."건 · 기록은 남고 대화와 작업이 종료됩니다.",q)
			elseif op=="ask" then
				pickRepo(win,room,nil,function(a:any,sender:string)
					pickRepo(a,room,sender,function(b:any,target:string)
						q.sender=sender; q.to=target
						local kinds={{label="누락 보완",kind="missing"},{label="의존 작업",kind="dependency"},{label="질문",kind="question"}}
						b:pick({placeholder="요청 유형",items=kinds}):next(function(row:any,err:any,w:any)
							if not row or err or not w then return end
							q.subject=row.kind
							write(w,sender.." → "..target.." · "..row.label)
						end)
					end)
				end)
			else
				for _,m in room.messages do
					if m.id~=mid then continue end
					q.sender=m.recipient
					if op=="assist" then
						confirm(win,title.." · "..m.recipient.." 확인 워커 실행",m.body,q)
					elseif op=="reply" then
						write(win,m.recipient.." → "..m.sender.." · 답변")
					elseif op=="resolve" then
						q.sender=m.sender
						for _,response in room.messages do
							if response.parent==m.id then confirm(win,title.." · "..m.sender.." 해결 확인",response.body,q); break end
						end
					end
					return
				end
			end
			return
		end
		win:toast("info","대화가 변경됐습니다","새로고침 후 다시 선택하세요.")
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
		elseif kind=="tern-projects.panel" and raw:sub(1,8)=="project:" then
			local scope,path=raw:match("^project:(%d+%-%d+):(.+)$")
			if scope and path then open(cx,fmt.unpct(path),scope) end
		elseif kind==BOARD then
			if raw:sub(1,6)=="start:" then start(cx,wsl.linux(fmt.unpct(raw:sub(7))))
			elseif raw:sub(1,6)=="batch:" then batch(cx,raw)
			elseif raw:sub(1,5)=="team:" then teamAction(cx,raw)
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
