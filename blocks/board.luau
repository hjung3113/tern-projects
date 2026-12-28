--!strict
-- Read-only summaries are refreshed from the focused local window. A separate
-- window confirmation is required before any lifecycle transition.
local ui = tern.ui
local cli = require("../lib/cli")
local fmt = require("../lib/fmt")
local function group(cls: string, children: {any}): any
	return ui.el("div",{class=cls},children)
end
local function label(value: string, cls: string?): any
	return ui.el("span",{class=cls or "cd-label",text=value})
end
local function btn(value: string, act: string, tone: string?): any
	return ui.el("button",{class="cd-btn "..(tone or ""),actions={click=act},aria=value},{label(value)})
end
local function pull(s: any)
	if s.pending then return end
	s.pending=true
	cli.conductor({action="board"},function(data,err)
		if not s.alive then return end
		s.pending=false
		s.error=err
		if data then s.runs=data.runs; s.at=os.time() end
		s.cx:render()
	end)
end
local function elapsed(w: any): string
	local secs=math.max(0, math.floor((w["end"] or os.time()) - w.start))
	return string.format("%02d:%02d:%02d",math.floor(secs/3600),math.floor(secs/60)%60,secs%60)
end

local states: {[string]:string} = {
	running="진행 중", stopping="중단 중", stopped="중단됨", blocked="차단됨", queued="실행 대기",
	failed="실패", lost="실행 확인 필요", done="완료", active="진행 중", changes="수정 요청",
	approve="승인 대기", complete="검토 완료", idle="대기", working="작업 중", waiting_input="입력 대기",
}
local function act(r: any,w: any?): string
	return ":"..r.id..":"..tostring(r.rev)..":"..(if w then w.id else "")
end
local function worker(r: any,w: any): any
	local detail = w.verdict ~= "" and w.verdict or w.reason
	if w.status=="running" then
		detail=if w.report_time then string.format("초안 %d B · %d초 전 갱신",w.report_bytes,
			math.max(0,os.time()-math.floor(w.report_time))) else "첫 보고서 대기 중"
	end
	local cells = {
		label(w.role,"cd-strong cd-cell"), label(states[w.status] or w.status,"cd-status cd-"..w.status),
		label(elapsed(w),"cd-clock"), label(detail,"cd-note cd-grow"),
	}
	if w.status=="running" or w.status=="queued" then
		if w.report_time then table.insert(cells,btn("초안","report"..act(r,w))) end
		table.insert(cells,btn("중단","stop"..act(r,w),"cd-danger"))
	elseif w.status~="stopping" then
		table.insert(cells,btn("보고서","report"..act(r,w)))
		if r.phase=="blocked" and w.status~="done" then table.insert(cells,btn("재시도","retry"..act(r,w))) end
	end
	return group("cd-row",cells)
end
local function card(r: any): any
	local heading={label(r.kind.."   "..r.step.."/"..r.count,"cd-clock"),label(r.task,"cd-grow cd-strong"),
		label(states[r.phase] or r.phase,"cd-status cd-"..r.phase)}
	if r.phase=="approve" or (r.phase=="changes" and r.can_fix) then
		table.insert(heading,btn(if r.phase=="approve" then "리뷰 승인" else "수정 승인","advance"..act(r),"cd-primary"))
	end
	if r.phase~="active" then table.insert(heading,btn("보관","close"..act(r))) end
	local rows={group("cd-heading",heading),label(r.cwd.."   ·   "..r.id:sub(1,8).."   ·   총 "..r.history.."회 실행","cd-note")}
	for _,w in r.workers do table.insert(rows,worker(r,w)) end
	return group("cd-card",rows)
end
local function metric(n: number, name: string, cls: string): any
	return group("cd-metric",{label(tostring(n),"cd-number "..cls),label(name,"cd-note")})
end
local function view(s: any): any
	local work, hold, problem, done = 0,0,0,0
	for _,r in s.runs do
		if r.phase=="active" then work+=1
		elseif r.phase=="approve" then hold+=1
		elseif r.phase=="complete" then done+=1
		else problem+=1 end
	end
	local list={
		group("cd-heading",{label("Conductor","cd-title"),label("워크플로우","cd-note cd-grow"),
			btn("새로고침","refresh"), btn("워크플로우 시작","start","cd-primary")}),
		label(if s.cwd~="" then s.cwd else "프로젝트를 선택한 뒤 현황판을 열면 새 작업을 시작할 수 있습니다.","cd-note"),
		group("cd-summary",{metric(work,"진행 중","cd-active"),metric(hold,"승인 대기","cd-approve"),
			metric(problem,"확인 필요","cd-blocked"),metric(done,"검토 완료","cd-done")}),
	}
	if s.error then table.insert(list,label("갱신 실패 · 이전 표시를 확인하세요   "..s.error,"cd-failed")) end
	if s.report then
		table.insert(list,group("cd-card",{group("cd-heading",{label("보고서 미리보기","cd-strong cd-grow"),btn("닫기","dismiss")}),
			label(s.report,"cd-report")}))
	end
	if #s.runs==0 then
		table.insert(list,label(if s.at then "열린 워크플로우가 없습니다." else "기록 확인 중…","cd-note"))
	end
	for _,r in s.runs do table.insert(list,card(r)) end
	table.insert(list,group("cd-heading",{label("Tern 로컬 에이전트","cd-strong cd-grow"),btn("작업 전달 · 중단","manage")}))
	if #s.agents==0 then table.insert(list,label("Tern이 감지한 로컬 에이전트가 없습니다.","cd-note")) end
	for _,a in s.agents do
		table.insert(list,group("cd-row",{label("#"..a.pane.."  "..a.name,"cd-cell cd-strong"),
			label(states[a.state] or a.state,"cd-status cd-"..a.state),label(a.cwd,"cd-note cd-grow")}))
	end
	local stamp=if s.at then os.date("%H:%M:%S",s.at) else "—"
	return {main=ui.col({group("cd-body",list)}),
		dock=ui.col({label("마지막 조회  "..tostring(stamp).."    ·    활성 탭에서 4초마다 갱신    ·    단계 변경은 수동 승인","cd-note")})}
end
local function event(s: any,ev: any,cx: any)
	if ev.ev~="action" or type(ev.act)~="string" then return end
	local a=ev.act
	if a=="tick" then
		local ok,rows=pcall(tern.json.decode,ev.value)
		if ok then s.agents=rows or {} end
		pull(s)
	elseif a=="refresh" then pull(s)
	elseif a=="dismiss" then s.report=nil; cx:render()
	elseif a=="start" then cx:open("tern-projects://board?start:"..fmt.pct(s.cwd))
	elseif a:sub(1,7)=="report:" then
		local id,rev,w=a:match("^report:(%x+):(%d+):(%x+)$")
		cli.conductor({action="report",id=id,rev=tonumber(rev),worker=w},function(data,err)
			if not s.alive then return end
			s.report=if data then data.body..(if data.more then "\n…" else "") else err
			s.cx:render()
		end)
	else cx:open("tern-projects://board?"..a) end
end
return {
	init=function(cx: any,args: any,saved: any)
		local s:any={alive=true,cx=cx,runs={},agents={},cwd=(args and args[1]) or (saved and saved.cwd) or ""}
		pull(s)
		return s
	end,
	save=function(s: any) return {cwd=s.cwd} end,
	unmount=function(s: any) s.alive=false end,
	title=function() return "Conductor · Agent dashboard" end,
	view=view,event=event,
}
